import pytest

from ai_service import AIError, AIService, clean_reply


def test_unconfigured_key_raises_503():
    svc = AIService()
    svc.api_key = ""
    with pytest.raises(AIError) as e:
        svc.generate("x")
    assert e.value.status_code == 503


def test_clean_reply_normalizes_citations_and_markdown():
    raw = "## Dates\n- **3\u202fMarch** launch【1】, payment【2†falcon.pdf】"
    assert clean_reply(raw) == "Dates\n- 3 March launch[1], payment[2]"
    assert clean_reply("2 * 3 ** 2 and #tag [1]") == "2 * 3 ** 2 and #tag [1]"


def test_placeholder_key_counts_as_unconfigured():
    svc = AIService()
    svc.api_key = "your_actual_key_here"
    assert not svc.configured
