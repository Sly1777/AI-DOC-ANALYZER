"""Protections that matter once the app is on the public internet."""
import io
import tempfile
import time
import zipfile

import openai
import pytest
from fastapi.testclient import TestClient

import document_service as docsvc
import main
from ai_service import AIError, AIService
from ratelimit import RateLimiter
from tests.conftest import make_docx, make_pdf, make_xlsx
from tests.test_api import ask, documents, upload


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def test_rate_limiter_per_client_and_window():
    clock = Clock()
    limiter = RateLimiter(per_client=2, total=100, clock=clock)
    assert [limiter.check("a") for _ in range(2)] == [0, 0]
    assert limiter.check("a") > 0
    assert limiter.check("b") == 0
    clock.now = 61
    assert limiter.check("a") == 0


def test_rate_limiter_total_cap_covers_many_clients():
    limiter = RateLimiter(per_client=2, total=3, clock=Clock())
    assert [limiter.check(c) for c in "abc"] == [0, 0, 0]
    assert limiter.check("d") > 0


def test_api_returns_429_with_retry_after(client, fake_ai, monkeypatch):
    monkeypatch.setattr(main, "limiter", RateLimiter(per_client=1, total=10))
    chunks = documents(client)
    r = ask(client, "launch", chunks)
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    assert fake_ai.prompts == []
    assert client.get("/api/health").status_code == 200


def test_daily_limit_counts_ai_requests_only(client, fake_ai, monkeypatch):
    monkeypatch.setattr(main, "daily_limiter", RateLimiter(per_client=1, total=10, window=86400))
    chunks = documents(client)
    assert ask(client, "launch", chunks).status_code == 200
    calls = len(fake_ai.prompts)
    r = ask(client, "launch", chunks)
    assert r.status_code == 429 and "24 hour" in r.json()["detail"]
    assert len(fake_ai.prompts) == calls
    assert upload(client).status_code == 200


def test_visitor_address_on_vercel(client, monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setattr(main, "limiter", RateLimiter(per_client=1, total=10))
    codes = [client.post("/api/ask", json={}, headers={"X-Forwarded-For": ip}).status_code
             for ip in ("1.1.1.1", "2.2.2.2", "1.1.1.1")]
    assert codes == [422, 422, 429]


def test_large_upload_never_touches_disk(client, monkeypatch):
    rolled = []
    original = tempfile.SpooledTemporaryFile.rollover
    monkeypatch.setattr(
        tempfile.SpooledTemporaryFile, "rollover", lambda self: (rolled.append(1), original(self))[1]
    )
    # 3MB of trailing bytes after a valid PDF: over Starlette's 1MB default.
    data = make_pdf(["The product launch is planned for March."]) + b"\n" * (3 * 1024 * 1024)
    started = time.monotonic()
    assert upload(client, ("big.pdf", data, "application/pdf")).status_code == 200
    assert rolled == []
    assert time.monotonic() - started < 20  # trailing junk used to stall the PDF parser for a minute


def test_slow_pdf_is_stopped(monkeypatch):
    monkeypatch.setattr(docsvc, "MAX_PDF_SECONDS", -1)
    with pytest.raises(docsvc.ExtractionError, match="too long"):
        docsvc.parse_document(make_pdf(["a"]), "a.pdf")


def test_body_size_limits(client):
    assert client.post("/api/ask", content=b"x" * (main.MAX_BODY + 1)).status_code == 413
    assert client.post("/api/documents", content=iter([b"x"])).status_code == 411


def test_rate_limit_ignores_client_supplied_address(client, monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setattr(main, "limiter", RateLimiter(per_client=1, total=10))
    codes = [client.post("/api/ask", json={}, headers={"X-Real-IP": ip, "X-Forwarded-For": ip}).status_code
             for ip in ("1.1.1.1", "2.2.2.2")]
    assert codes == [422, 429]


def test_security_headers_and_no_public_docs(client):
    r = client.get("/api/health")
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"
    assert client.get("/openapi.json").status_code == 404


def test_zip_bomb_is_rejected():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"0" * (docsvc.MAX_UNZIPPED_BYTES + 1))
    assert len(buf.getvalue()) < main.MAX_FILE_SIZE
    with pytest.raises(docsvc.ExtractionError, match="once unpacked"):
        docsvc.parse_document(buf.getvalue(), "bomb.docx")


def test_too_much_text_and_too_many_pages(monkeypatch):
    monkeypatch.setattr(docsvc, "MAX_TEXT_CHARS", 20)
    for data, name in [
        (make_pdf(["a long line of text here"]), "a.pdf"),
        (make_docx(["a long line of text here"]), "a.docx"),
        (make_xlsx({"S": [["a long line of text here"]]}), "a.xlsx"),
    ]:
        with pytest.raises(docsvc.ExtractionError, match="Too much text"):
            docsvc.parse_document(data, name)
    monkeypatch.setattr(docsvc, "MAX_PDF_PAGES", 1)
    with pytest.raises(docsvc.ExtractionError, match="more than 1 pages"):
        docsvc.parse_document(make_pdf(["a", "b"]), "a.pdf")


def test_text_limit_applies_across_files(client, fake_ai, monkeypatch):
    chunks = [{"filename": "a", "location": "", "text": "x" * 1000}] * 3
    monkeypatch.setattr(docsvc, "MAX_TEXT_CHARS", 2000)
    assert ask(client, "x", chunks).status_code == 422
    assert client.post("/api/summarize", json={"chunks": chunks}).status_code == 422
    assert fake_ai.prompts == []


def test_parser_errors_do_not_leak_details():
    with pytest.raises(docsvc.ExtractionError) as e:
        docsvc.parse_document(b"nope", "bad.pdf")
    assert str(e.value) == "Could not read bad.pdf. It may be damaged or password-protected."


def test_provider_errors_do_not_leak_details():
    class Completions:
        def create(self, **_):
            raise openai.OpenAIError("org_secret123 quota exceeded")

    svc = AIService()
    svc.api_key = "test-key"
    svc._client = type("C", (), {"chat": type("Ch", (), {"completions": Completions()})()})()
    with pytest.raises(AIError) as e:
        svc.generate("x")
    assert e.value.status_code == 502 and "org_secret123" not in str(e.value)


def test_error_pages_for_visitors_and_json_for_the_api(monkeypatch, tmp_path):
    for code in (404, 500):
        (tmp_path / f"{code}.html").write_text(f"page {code}")
    monkeypatch.setattr(main, "FRONTEND_DIR", tmp_path)

    def broken(*_):
        raise RuntimeError("secret detail")

    client = TestClient(main.app, raise_server_exceptions=False)
    page = client.get("/nowhere")
    assert page.status_code == 404 and (page.text == "page 404" or "Page not found" in page.text)
    assert client.get("/api/nowhere").json() == {"detail": "Not Found"}

    monkeypatch.setattr(main, "_reject", broken)
    assert client.get("/").status_code == 500 and client.get("/").text == "page 500"
    api = client.get("/api/health")
    assert api.status_code == 500 and "secret" not in api.text and api.json()["detail"]
    assert api.headers["x-content-type-options"] == "nosniff"
