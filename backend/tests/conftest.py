import io

import docx
import openpyxl
import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

import main
from ai_service import AIError, ai_service
from ratelimit import RateLimiter
from sessions import SessionStore


class FakeAI:
    """Stands in for the real provider: deterministic, free, records every prompt."""

    def __init__(self):
        self.prompts: list[str] = []
        self.fail = False
        self.reply = None

    def generate(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if self.fail:
            raise AIError("provider down")
        if self.reply is not None:
            return self.reply
        if "EXACTLY 5 key takeaways" in prompt:
            return "|".join(f"Takeaway number {i} is here." for i in range(1, 6))
        if "numbered excerpts" in prompt:
            return "The launch is planned for March [1]."
        return "Fake summary."


@pytest.fixture
def fake_ai(monkeypatch):
    fake = FakeAI()
    monkeypatch.setattr(ai_service, "generate", fake.generate)
    return fake


@pytest.fixture
def client(fake_ai, monkeypatch):
    monkeypatch.setattr(main, "store", SessionStore(ttl_seconds=3600))
    for name in ("limiter", "daily_limiter"):
        monkeypatch.setattr(main, name, RateLimiter(per_client=1000, total=1000))
    return TestClient(main.app)


def make_pdf(pages: list[str]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for text in pages:
        c.drawString(72, 750, text)
        c.showPage()
    c.save()
    return buf.getvalue()


def make_docx(paragraphs: list[str]) -> bytes:
    d = docx.Document()
    for p in paragraphs:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def make_xlsx(sheets: dict[str, list[list]]) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def make_rtf(text: str) -> bytes:
    return ("{\\rtf1\\ansi " + text + "}").encode()
