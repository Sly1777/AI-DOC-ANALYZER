import io
import re

import docx
import openpyxl
import pdfplumber
from striprtf.striprtf import rtf_to_text

from ai_service import AIError, ai_service
from chunking import Chunk, Page
from search import BM25Index, tokenize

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
TOP_K = 6


class ExtractionError(Exception):
    pass


# ---------- parsing ----------

def parse_document(content: bytes, filename: str) -> list[Page]:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    parsers = {"pdf": _parse_pdf, "docx": _parse_docx, "rtf": _parse_rtf, "xlsx": _parse_xlsx}
    if ext not in parsers:
        raise ExtractionError(f"Unsupported file type: .{ext}")
    try:
        return parsers[ext](content, filename)
    except Exception as e:
        raise ExtractionError(f"Could not read {filename}: {e}") from e


def _parse_pdf(content: bytes, filename: str) -> list[Page]:
    pages = []
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        for number, page in enumerate(pdf.pages, start=1):
            text = page.extract_text()
            if text and text.strip():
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
    pages = []
    for sheet in wb.worksheets:
        lines = []
        for row in sheet.iter_rows(values_only=True):
            cells = [str(c) for c in row if c is not None]
            if cells:
                lines.append(" | ".join(cells))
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


def generate_summary(chunks: list[Chunk], tone: str) -> str:
    """Summarize the whole corpus: one call if it fits, otherwise map-reduce in parts."""
    if not chunks:
        raise AIError("No readable text to summarize.", 422)
    style = TONE_INSTRUCTIONS.get((tone or "executive").lower(), TONE_INSTRUCTIONS["executive"])
    cite = "Mention the source file name when stating specific facts, e.g. (report.pdf)."

    parts = _group_by_size([f"[{c.label}]\n{c.text}" for c in chunks], SUMMARY_PART_CHARS)
    while len(parts) > 1:
        partials = [
            ai_service.generate(
                "Summarize this section of a larger document set. Keep names, numbers and "
                f"file names. {cite}\n\n{part}"
            )
            for part in parts
        ]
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
    best = max(sentences, key=lambda s: sum(t in s.lower() for t in query_terms))
    return best if len(best) <= max_len else best[:max_len].rsplit(" ", 1)[0] + "..."


def answer_question(index: BM25Index, question: str) -> dict:
    hits = index.search(question, TOP_K)
    if not hits:
        return {"answer": NOT_FOUND_MESSAGE, "sources": []}

    excerpts = "\n\n".join(f"[{i}] ({c.label})\n{c.text}" for i, (c, _) in enumerate(hits, start=1))
    prompt = (
        "Answer the question using ONLY the numbered excerpts below. Cite the excerpts you "
        "used inline like [1] or [2]. If the excerpts do not contain the answer, reply with "
        f"exactly {NOT_FOUND_TOKEN} and nothing else.\n\n"
        f"Excerpts:\n{excerpts}\n\nQuestion: {question}"
    )
    answer = ai_service.generate(prompt)
    if NOT_FOUND_TOKEN in answer:
        return {"answer": NOT_FOUND_MESSAGE, "sources": []}

    cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", answer) if 1 <= int(n) <= len(hits)})
    chosen = [hits[n - 1][0] for n in cited] or [hits[0][0]]
    terms = set(tokenize(question))
    sources = [
        {"filename": c.filename, "location": c.location, "quote": _best_quote(c.text, terms)}
        for c in chosen
    ]
    return {"answer": answer, "sources": sources}
