import pytest

from document_service import ExtractionError, parse_document
from tests.conftest import make_docx, make_pdf, make_rtf, make_xlsx


def test_pdf_keeps_page_numbers():
    pages = parse_document(make_pdf(["alpha text", "beta text"]), "r.pdf")
    assert [(p.location, p.text.strip()) for p in pages] == [("p. 1", "alpha text"), ("p. 2", "beta text")]
    assert all(p.filename == "r.pdf" for p in pages)


def test_docx():
    pages = parse_document(make_docx(["First", "Second"]), "a.docx")
    assert len(pages) == 1 and "First" in pages[0].text and "Second" in pages[0].text


def test_rtf():
    pages = parse_document(make_rtf("Hello world"), "a.rtf")
    assert "Hello world" in pages[0].text


def test_xlsx_one_page_per_sheet():
    data = make_xlsx({"Budget": [["Item", 10]], "Notes": [["hello"]]})
    pages = parse_document(data, "b.xlsx")
    assert [p.location for p in pages] == ["sheet Budget", "sheet Notes"]
    assert "Item | 10" in pages[0].text


def test_xls_is_unsupported():
    with pytest.raises(ExtractionError):
        parse_document(b"data", "old.xls")


def test_corrupt_file_raises_extraction_error():
    with pytest.raises(ExtractionError):
        parse_document(b"not a pdf", "bad.pdf")
