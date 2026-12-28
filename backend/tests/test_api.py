import document_service as docsvc
from tests.conftest import make_docx, make_pdf, make_xlsx

PDF = ("report.pdf", make_pdf(["The product launch is planned for March.", "Budget is ten dollars."]), "application/pdf")


def upload(client, file=PDF):
    return client.post("/api/documents", files={"file": file})


def documents(client, *files):
    return [c for f in (files or [PDF]) for c in upload(client, f).json()["chunks"]]


def ask(client, question, chunks, summary=""):
    return client.post("/api/ask", json={"question": question, "chunks": chunks, "summary": summary})


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_upload_returns_passages_without_ai(client, fake_ai):
    r = upload(client)
    assert r.status_code == 200
    body = r.json()
    assert body["document"]["filename"] == "report.pdf"
    assert body["document"]["units"] == 2 and body["document"]["words"] > 5
    assert [c["location"] for c in body["chunks"]] == ["p. 1", "p. 2"]
    assert fake_ai.prompts == []


def test_summarize_covers_all_files(client, fake_ai):
    chunks = documents(client, PDF, ("notes.docx", make_docx(["Meeting notes"]), "x"),
                       ("b.xlsx", make_xlsx({"S": [["a", 1]]}), "x"))
    r = client.post("/api/summarize", json={"chunks": chunks, "tone": "simplified"})
    assert r.status_code == 200
    assert r.json()["summary"] == "Fake summary." and len(r.json()["takeaways"]) == 5
    assert len(fake_ai.prompts) == 2  # one summary and one takeaways call, not per file
    assert "simple terms" in fake_ai.prompts[0]
    assert all(name in fake_ai.prompts[0] for name in ("report.pdf", "notes.docx", "b.xlsx"))


def test_long_document_is_summarized_in_parts(client, fake_ai, monkeypatch):
    monkeypatch.setattr(docsvc, "SUMMARY_PART_CHARS", 500)
    chunks = documents(client, ("big.docx", make_docx([f"Paragraph {i} " + "filler " * 30 for i in range(40)]), "x"))
    assert client.post("/api/summarize", json={"chunks": chunks}).status_code == 200
    assert len(fake_ai.prompts) > 3
    assert "Summarize this section" in fake_ai.prompts[0]
    assert "Document content" in fake_ai.prompts[-2]


def test_rejects_bad_uploads(client, monkeypatch):
    import main
    assert upload(client, ("old.xls", b"x", "application/vnd.ms-excel")).status_code == 400
    assert upload(client, ("bad.pdf", b"nope", "application/pdf")).status_code == 422
    assert upload(client, ("empty.docx", make_docx([]), "x")).status_code == 422
    monkeypatch.setattr(main, "MAX_FILE_SIZE", 10)
    assert upload(client).status_code == 400


def test_rejects_bad_requests(client, fake_ai):
    chunks = documents(client)
    assert client.post("/api/summarize", json={"chunks": chunks, "tone": "pirate"}).status_code == 400
    assert client.post("/api/summarize", json={"chunks": []}).status_code == 422
    assert ask(client, "", chunks).status_code == 422
    assert ask(client, "launch", [{"filename": "a", "location": "", "text": "x" * 2001}]).status_code == 422
    assert fake_ai.prompts == []


def test_ai_failure_is_http_error_not_summary(client, fake_ai):
    chunks = documents(client)
    fake_ai.fail = True
    r = client.post("/api/summarize", json={"chunks": chunks})
    assert r.status_code == 502 and "provider down" in r.json()["detail"]
    assert ask(client, "launch", chunks).status_code == 502


def test_ask_returns_answer_with_sources(client):
    body = ask(client, "When is the product launch?", documents(client)).json()
    assert "March" in body["answer"]
    source = body["sources"][0]
    assert source["filename"] == "report.pdf" and source["location"] == "p. 1" and "March" in source["quote"]


def test_ask_sends_a_few_passages_best_match_first(client, fake_ai):
    pages = [f"Section {i} covers topic{i}." for i in range(30)]
    ask(client, "Explain topic17", documents(client, ("long.pdf", make_pdf(pages), "application/pdf")))
    prompt = fake_ai.prompts[0]
    assert "[1] (long.pdf, p. 18)" in prompt
    assert prompt.count("(long.pdf, p.") == docsvc.TOP_K


def test_broad_question_reaches_ai_with_summary_and_passages(client, fake_ai):
    r = ask(client, "What are the key points?", documents(client), summary="An overview.")
    assert "March" in r.json()["answer"]
    assert "An overview." in fake_ai.prompts[0] and "Budget is ten dollars" in fake_ai.prompts[0]


def test_grouped_citations_all_become_sources(client, fake_ai):
    fake_ai.reply = "March, ten dollars [1, 2]."
    r = ask(client, "product launch budget", documents(client)).json()
    assert r["answer"].endswith("[1][2].") and len(r["sources"]) == 2


def test_uncited_answer_without_keyword_match_has_no_sources(client, fake_ai):
    fake_ai.reply = "It is about planning."
    r = ask(client, "What are the key points?", documents(client))
    assert r.json() == {"answer": "It is about planning.", "sources": []}


def test_ask_model_says_not_found(client, fake_ai):
    fake_ai.reply = "NOT_FOUND"
    r = ask(client, "product launch budget", documents(client))
    assert r.json() == {"answer": docsvc.NOT_FOUND_MESSAGE, "sources": []}


def test_cors_allows_only_configured_origin(client):
    ok = client.get("/api/health", headers={"Origin": "http://localhost:4200"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:4200"
    bad = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in bad.headers
