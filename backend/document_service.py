import io
import logging
import re
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

import docx
import openpyxl
import pdfplumber
from striprtf.striprtf import rtf_to_text

from ai_service import AIError, ai_service
from chunking import Chunk, Page
from search import BM25Index, tokenize

logger = logging.getLogger("uvicorn.error")

SUPPORTED_EXTENSIONS = {"pdf", "docx", "rtf", "xlsx"}

NOT_FOUND_MESSAGE = "I couldn't find the answer to that in your documents."
NOT_FOUND_TOKEN = "NOT_FOUND"

TONE_INSTRUCTIONS = {
    "detailed": "Provide a comprehensive and detailed summary.",
    "simplified": "Explain the content in simple terms suitable for a non-expert.",
    "executive": "Provide a high-level executive summary, focusing on key insights.",
}

# Roughly 2k tokens of source text per AI call when summarizing in parts.
SUMMARY_PART_CHARS = 8000
SUMMARY_WORKERS = 4
TOP_K = 6

# Limits that keep one upload from exhausting memory, CPU or the AI budget.
MAX_TEXT_CHARS = 600_000  # about 100,000 words
TOO_MUCH_TEXT = f"Too much text to analyze at once (limit: {MAX_TEXT_CHARS:,} characters)."
MAX_PDF_PAGES = 500
MAX_PDF_SECONDS = 90
MAX_UNZIPPED_BYTES = 100 * 1024 * 1024


class ExtractionError(Exception):
    """The file cannot be used. The message is shown to the user."""


# ---------- parsing ----------

def parse_document(content: bytes, filename: str) -> list[Page]:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    parsers = {"pdf": _parse_pdf, "docx": _parse_docx, "rtf": _parse_rtf, "xlsx": _parse_xlsx}
    if ext not in parsers:
        raise ExtractionError(f"Unsupported file type: .{ext}")
    try:
        if ext in ("docx", "xlsx"):
            _check_unzipped_size(content, filename)
        pages = parsers[ext](content, filename)
    except ExtractionError:
        raise
    except Exception as e:
        logger.warning("Could not parse a .%s upload: %s", ext, type(e).__name__)
        raise ExtractionError(f"Could not read {filename}. It may be damaged or password-protected.") from e
    check_text_size(sum(len(p.text) for p in pages))
    return pages


def check_text_size(chars: int) -> None:
    if chars > MAX_TEXT_CHARS:
        raise ExtractionError(TOO_MUCH_TEXT)


def _check_unzipped_size(content: bytes, filename: str) -> None:
    """DOCX and XLSX are zip files; refuse ones that expand to an enormous size."""
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED_BYTES:
            raise ExtractionError(f"{filename} is too large once unpacked.")


def _parse_pdf(content: bytes, filename: str) -> list[Page]:
    pages, chars = [], 0
    deadline = time.monotonic() + MAX_PDF_SECONDS
    # A PDF ends right after its last "startxref". The parser looks for that marker backwards
    # line by line, so megabytes of trailing junk would keep it busy for minutes.
    end = content.rfind(b"startxref")
    if end != -1:
        content = content[: end + 64]
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        if len(pdf.pages) > MAX_PDF_PAGES:
            raise ExtractionError(f"{filename} has more than {MAX_PDF_PAGES} pages.")
        for number, page in enumerate(pdf.pages, start=1):
            if time.monotonic() > deadline:
                raise ExtractionError(f"{filename} takes too long to read. Try splitting it into smaller files.")
            text = page.extract_text()
            page.close()  # free the cached layout
            if text and text.strip():
                chars += len(text)
                check_text_size(chars)
                pages.append(Page(filename, f"p. {number}", text))
    return pages


def _parse_docx(content: bytes, filename: str) -> list[Page]:
    document = docx.Document(io.BytesIO(content))
    lines = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                lines.append(" | ".join(cells))
    text = "\n".join(lines)
    return [Page(filename, "", text)] if text.strip() else []


def _parse_rtf(content: bytes, filename: str) -> list[Page]:
    text = rtf_to_text(content.decode("ascii", errors="ignore"))
    return [Page(filename, "", text)] if text.strip() else []


def _parse_xlsx(content: bytes, filename: str) -> list[Page]:
    wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    pages, chars = [], 0
    for sheet in wb.worksheets:
        sheet.reset_dimensions()  # the declared size can be wrong or absurdly large
        lines = []
        for row in sheet.iter_rows(values_only=True):
            cells = [str(c) for c in row if c is not None]
            if cells:
                lines.append(" | ".join(cells))
                chars += len(lines[-1])
                check_text_size(chars)
        if lines:
            pages.append(Page(filename, f"sheet {sheet.title}", "\n".join(lines)))
    return pages


# ---------- summaries ----------

def _group_by_size(texts: list[str], limit: int) -> list[str]:
    groups, current = [], ""
    for t in texts:
        if current and len(current) + len(t) + 2 > limit:
            groups.append(current)
            current = t
        else:
            current = f"{current}\n\n{t}" if current else t
    if current:
        groups.append(current)
    return groups


def _generate_all(prompts: list[str]) -> list[str]:
    """Run prompts a few at a time, keeping their order. Stops at the first failure."""
    pool = ThreadPoolExecutor(max_workers=SUMMARY_WORKERS)
    try:
        return list(pool.map(ai_service.generate, prompts))
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def generate_summary(chunks: list[Chunk], tone: str) -> str:
    """Summarize the whole corpus: one call if it fits, otherwise map-reduce in parts."""
    if not chunks:
        raise AIError("No readable text to summarize.", 422)
    style = TONE_INSTRUCTIONS.get((tone or "executive").lower(), TONE_INSTRUCTIONS["executive"])
    cite = "Mention the source file name when stating specific facts, e.g. (report.pdf)."

    parts = _group_by_size([f"[{c.label}]\n{c.text}" for c in chunks], SUMMARY_PART_CHARS)
    while len(parts) > 1:
        partials = _generate_all([
            "Summarize this section of a larger document set. Keep names, numbers and "
            f"file names. {cite}\n\n{part}"
            for part in parts
        ])
        regrouped = _group_by_size(partials, SUMMARY_PART_CHARS)
        if len(regrouped) >= len(parts):  # not shrinking; force a final pass
            regrouped = ["\n\n".join(partials)[:SUMMARY_PART_CHARS]]
        parts = regrouped
    return ai_service.generate(f"{style} {cite}\n\nDocument content:\n{parts[0]}")


def extract_takeaways(summary: str) -> list[str]:
    res = ai_service.generate(
        "From the summary below, write EXACTLY 5 key takeaways. Each is a single sentence "
        "of at most 20 words. Return them separated by pipes (|) and nothing else.\n\n"
        f"Summary:\n{summary}"
    )
    items = res.split("|") if "|" in res else res.split("\n")
    cleaned = [re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", t).strip() for t in items]
    return [t for t in cleaned if len(t) > 10][:5]


# ---------- question answering ----------

def _best_quote(text: str, query_terms: set[str], max_len: int = 300) -> str:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n", text) if s.strip()]
    if not sentences:
        return text[:max_len]
    best = max(sentences, key=lambda s: len(query_terms & set(tokenize(s))))
    return best if len(best) <= max_len else best[:max_len].rsplit(" ", 1)[0] + "..."


def _with_spread(matches: list[Chunk], chunks: list[Chunk]) -> list[Chunk]:
    """Top matches up to TOP_K with passages spread evenly over the documents.

    Broad questions ("What are the key points?") share few words with the text, so
    keyword search alone would find little or nothing.
    """
    seen = {c.id for c in matches}
    rest = [c for c in chunks if c.id not in seen]
    count = min(TOP_K - len(matches), len(rest))
    return matches + [rest[i * len(rest) // count] for i in range(count)]


def answer_question(index: BM25Index, question: str, summary: str = "") -> dict:
    matches = [c for c, _ in index.search(question, TOP_K)]
    selected = _with_spread(matches, index.chunks)

    excerpts = "\n\n".join(f"[{i}] ({c.label})\n{c.text}" for i, c in enumerate(selected, start=1))
    overview = f"Overview of all documents:\n{summary}\n\n" if summary else ""
    prompt = (
        "Answer the question using ONLY the overview and numbered excerpts below. Cite the "
        "excerpts you used inline like [1] or [2]. If they do not contain the answer, reply with "
        f"exactly {NOT_FOUND_TOKEN} and nothing else.\n\n"
        f"{overview}Excerpts:\n{excerpts}\n\nQuestion: {question}"
    )
    answer = ai_service.generate(prompt)
    if NOT_FOUND_TOKEN in answer:
        return {"answer": NOT_FOUND_MESSAGE, "sources": []}

    # Split grouped citations, "[1, 2]", into "[1][2]".
    answer = re.sub(
        r"\[(\d+(?:\s*,\s*\d+)+)\]", lambda m: "".join(f"[{n}]" for n in re.findall(r"\d+", m[1])), answer
    )
    cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", answer) if 1 <= int(n) <= len(selected)})
    # Without citations, only a real keyword match is a credible source.
    chosen = [selected[n - 1] for n in cited] or matches[:1]
    terms = set(tokenize(question))
    sources = [
        {"filename": c.filename, "location": c.location, "quote": _best_quote(c.text, terms)}
        for c in chosen
    ]
    return {"answer": answer, "sources": sources}
