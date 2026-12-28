from chunking import Page, chunk_pages
from search import BM25Index, tokenize


def test_chunks_keep_metadata_and_respect_size():
    text = "\n".join(f"Line number {i} with some filler words." for i in range(200))
    chunks = chunk_pages([Page("a.pdf", "p. 3", text)], max_chars=300, overlap=0)
    assert len(chunks) > 5
    assert all(c.filename == "a.pdf" and c.location == "p. 3" for c in chunks)
    assert all(len(c.text) <= 300 for c in chunks)
    assert [c.id for c in chunks] == list(range(len(chunks)))


def test_long_single_line_is_split():
    chunks = chunk_pages([Page("a.docx", "", "word " * 1000)], max_chars=200, overlap=0)
    assert len(chunks) > 10 and all(len(c.text) <= 200 for c in chunks)


def test_empty_pages_skipped():
    assert chunk_pages([Page("a", "", "   \n ")]) == []


def test_label():
    c = chunk_pages([Page("a.pdf", "p. 2", "hi")])[0]
    assert c.label == "a.pdf, p. 2"
    assert chunk_pages([Page("a.docx", "", "hi")])[0].label == "a.docx"


def test_tokenize_drops_stopwords():
    assert len(tokenize("What is the Revenue?")) == 1


def test_word_forms_match():
    for group in ("launch launches launched launching", "date dates dated", "plan plans planned planning",
                  "company companies", "class classes"):
        assert len(set(tokenize(group))) == 1, group
    assert tokenize("2024 Q3 bus") == ["2024", "q3", "bus"]


def _index():
    pages = [
        Page("a.pdf", "p. 1", "The company revenue grew strongly in the third quarter."),
        Page("a.pdf", "p. 2", "Employees receive twenty vacation days per year."),
        Page("b.pdf", "p. 1", "Revenue revenue revenue from subscriptions and revenue recognition."),
    ]
    return BM25Index(chunk_pages(pages))


def test_search_ranks_relevant_first():
    hits = _index().search("vacation days")
    assert hits[0][0].location == "p. 2" and hits[0][0].filename == "a.pdf"


def test_search_term_frequency_boosts_score():
    hits = _index().search("revenue")
    assert hits[0][0].filename == "b.pdf"
    assert len(hits) == 2


def test_search_no_match_returns_empty():
    assert _index().search("capital of France") == []


def test_search_empty_index():
    assert BM25Index([]).search("anything") == []
