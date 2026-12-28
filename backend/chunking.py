from dataclasses import dataclass


@dataclass(frozen=True)
class Page:
    """A unit of extracted text: a PDF page, an Excel sheet, or a whole document."""
    filename: str
    location: str  # "p. 4", "sheet Budget", or "" when there is no natural location
    text: str


@dataclass(frozen=True)
class Chunk:
    id: int
    filename: str
    location: str
    text: str

    @property
    def label(self) -> str:
        return f"{self.filename}, {self.location}" if self.location else self.filename


def _split_long(text: str, max_chars: int, overlap: int) -> list[str]:
    """Split text on line boundaries into pieces <= max_chars, with a little overlap."""
    units: list[str] = []
    for line in (ln.strip() for ln in text.splitlines()):
        if not line:
            continue
        # A single line longer than a chunk is cut at sentence ends, else hard-cut.
        while len(line) > max_chars:
            cut = line.rfind(". ", 0, max_chars)
            cut = cut + 1 if cut > max_chars // 2 else max_chars
            units.append(line[:cut].strip())
            line = line[cut:].strip()
        if line:
            units.append(line)

    pieces: list[str] = []
    current = ""
    for unit in units:
        if current and len(current) + len(unit) + 1 > max_chars:
            pieces.append(current)
            tail = current[-overlap:] if overlap else ""
            current = f"{tail} {unit}".strip()
        else:
            current = f"{current}\n{unit}" if current else unit
    if current:
        pieces.append(current)
    return pieces


def chunk_pages(pages: list[Page], max_chars: int = 1000, overlap: int = 100) -> list[Chunk]:
    chunks: list[Chunk] = []
    for page in pages:
        if not page.text.strip():
            continue
        for piece in _split_long(page.text, max_chars, overlap):
            chunks.append(Chunk(len(chunks), page.filename, page.location, piece))
    return chunks
