import document_service as docsvc
from tests.conftest import make_docx, make_pdf, make_xlsx

PDF = ("report.pdf", make_pdf(["The product launch is planned for March.", "Budget is ten dollars."]), "application/pdf")


def upload(client, files=None, tone="executive"):
    return client.post("/api/sessions", files=[("files", f) for f in (files or [PDF])], data={"tone": tone})


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_create_session(client, fake_ai):
    r = upload(client)
    assert r.status_code == 200
    body = r.json()
    assert body["summary"] == "Fake summary."
    assert len(body["takeaways"]) == 5
    assert body["filenames"] == ["report.pdf"]
    assert body["sessionId"]
    # one summary call + one takeaways call for a short document
    assert len(fake_ai.prompts) == 2
    doc = body["documents"][0]
    assert doc["filename"] == "report.pdf" and doc["units"] == 2 and doc["words"] > 5


def test_multiple_files_single_request(client, fake_ai):
    docx_file = ("notes.docx", make_docx(["Meeting notes"]), "application/vnd.openxmlformats")
    xlsx_file = ("b.xlsx", make_xlsx({"S": [["a", 1]]}), "application/vnd.ms-excel")
    r = upload(client, [PDF, docx_file, xlsx_file])
    assert r.status_code == 200
    assert r.json()["filenames"] == ["report.pdf", "notes.docx", "b.xlsx"]
    assert len(fake_ai.prompts) == 2  # not per file


def test_long_document_is_summarized_in_parts(client, fake_ai, monkeypatch):
    monkeypatch.setattr(docsvc, "SUMMARY_PART_CHARS", 500)
    big = ("big.docx", make_docx([f"Paragraph {i} " + "filler " * 30 for i in range(40)]), "x")
    r = upload(client, [big])
    assert r.status_code == 200
    assert len(fake_ai.prompts) > 3
    assert "Summarize this section" in fake_ai.prompts[0]
    assert "Document content" in fake_ai.prompts[-2]


def test_rejects_xls(client):
    r = upload(client, [("old.xls", b"x", "application/vnd.ms-excel")])
    assert r.status_code == 400


def test_rejects_too_many_files(client):
    r = upload(client, [PDF] * 6)
    assert r.status_code == 400


def test_rejects_oversize(client, monkeypatch):
    import main
    monkeypatch.setattr(main, "MAX_FILE_SIZE", 10)
    assert upload(client).status_code == 400


def test_rejects_bad_tone(client):
    assert upload(client, tone="pirate").status_code == 400


def test_corrupt_file_is_422(client):
    r = upload(client, [("bad.pdf", b"nope", "application/pdf")])
    assert r.status_code == 422


def test_ai_failure_is_http_error_not_summary(client, fake_ai):
    fake_ai.fail = True
    r = upload(client)
    assert r.status_code == 502
    assert "provider down" in r.json()["detail"]
    assert "summary" not in r.json()


def test_ai_failure_leaves_no_session(client, fake_ai):
    import main
    fake_ai.fail = True
    upload(client)
    assert len(main.store) == 0


def test_ask_returns_answer_with_sources(client):
    sid = upload(client).json()["sessionId"]
    r = client.post(f"/api/sessions/{sid}/ask", json={"question": "When is the product launch?"})
    assert r.status_code == 200
    body = r.json()
    assert "March" in body["answer"]
    assert body["sources"][0]["filename"] == "report.pdf"
    assert body["sources"][0]["location"] == "p. 1"
    assert "March" in body["sources"][0]["quote"]


def test_ask_sends_a_few_passages_best_match_first(client, fake_ai):
    pages = [f"Section {i} covers topic{i}." for i in range(30)]
    sid = upload(client, [("long.pdf", make_pdf(pages), "application/pdf")]).json()["sessionId"]
    fake_ai.prompts.clear()
    client.post(f"/api/sessions/{sid}/ask", json={"question": "Explain topic17"})
    prompt = fake_ai.prompts[0]
    assert "[1] (long.pdf, p. 18)" in prompt
    assert prompt.count("(long.pdf, p.") == docsvc.TOP_K


def test_broad_question_reaches_ai_with_summary_and_passages(client, fake_ai):
    sid = upload(client).json()["sessionId"]
    fake_ai.prompts.clear()
    r = client.post(f"/api/sessions/{sid}/ask", json={"question": "What are the key points?"})
    assert "March" in r.json()["answer"]
    prompt = fake_ai.prompts[0]
    assert "Fake summary." in prompt and "Budget is ten dollars" in prompt


def test_grouped_citations_all_become_sources(client, fake_ai):
    sid = upload(client).json()["sessionId"]
    fake_ai.reply = "March, ten dollars [1, 2]."
    r = client.post(f"/api/sessions/{sid}/ask", json={"question": "product launch budget"}).json()
    assert r["answer"].endswith("[1][2].") and len(r["sources"]) == 2


def test_uncited_answer_without_keyword_match_has_no_sources(client, fake_ai):
    sid = upload(client).json()["sessionId"]
    fake_ai.reply = "It is about planning."
    r = client.post(f"/api/sessions/{sid}/ask", json={"question": "What are the key points?"})
    assert r.json() == {"answer": "It is about planning.", "sources": []}


def test_ask_model_says_not_found(client, fake_ai):
    sid = upload(client).json()["sessionId"]
    fake_ai.reply = "NOT_FOUND"
    r = client.post(f"/api/sessions/{sid}/ask", json={"question": "product launch budget"})
    assert r.json() == {"answer": docsvc.NOT_FOUND_MESSAGE, "sources": []}


def test_ask_ai_failure(client, fake_ai):
    sid = upload(client).json()["sessionId"]
    fake_ai.fail = True
    r = client.post(f"/api/sessions/{sid}/ask", json={"question": "product launch"})
    assert r.status_code == 502


def test_ask_unknown_session(client):
    assert client.post("/api/sessions/nope/ask", json={"question": "hi"}).status_code == 404


def test_ask_empty_question(client):
    sid = upload(client).json()["sessionId"]
    assert client.post(f"/api/sessions/{sid}/ask", json={"question": ""}).status_code == 422


def test_resummarize(client, fake_ai):
    sid = upload(client).json()["sessionId"]
    fake_ai.prompts.clear()
    r = client.post(f"/api/sessions/{sid}/summarize", json={"tone": "simplified"})
    assert r.status_code == 200 and r.json()["summary"] == "Fake summary."
    assert "simple terms" in fake_ai.prompts[0]


def test_resummarize_bad_tone_and_session(client):
    sid = upload(client).json()["sessionId"]
    assert client.post(f"/api/sessions/{sid}/summarize", json={"tone": "x"}).status_code == 400
    assert client.post("/api/sessions/nope/summarize", json={"tone": "executive"}).status_code == 404


def test_delete_session(client):
    sid = upload(client).json()["sessionId"]
    assert client.delete(f"/api/sessions/{sid}").status_code == 204
    assert client.post(f"/api/sessions/{sid}/ask", json={"question": "launch"}).status_code == 404


def test_cors_allows_only_configured_origin(client):
    ok = client.get("/api/health", headers={"Origin": "http://localhost:4200"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:4200"
    bad = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in bad.headers
