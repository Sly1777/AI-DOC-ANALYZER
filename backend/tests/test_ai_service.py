import pytest

from ai_service import AIError, AIService


def test_unconfigured_key_raises_503():
    svc = AIService()
    svc.api_key = ""
    with pytest.raises(AIError) as e:
        svc.generate("x")
    assert e.value.status_code == 503


def test_placeholder_key_counts_as_unconfigured():
    svc = AIService()
    svc.api_key = "your_actual_key_here"
    assert not svc.configured
