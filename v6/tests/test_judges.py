import json
from app.agents import judges


def test_judge_preserves_original_detailed_candidate(monkeypatch):
    candidate = {"summary": "Detailed answer", "findings": ["A", "B"], "recommendations": []}
    monkeypatch.setattr(judges, "invoke_text", lambda *args, **kwargs: json.dumps({"approved": True, "issues": []}))
    result = judges.judge("Explain this", candidate, "it")
    assert result["approved"] is True
    assert result["corrected_response"] is candidate


def test_judge_rejects_non_boolean_approval(monkeypatch):
    candidate = {"summary": "Candidate"}
    monkeypatch.setattr(judges, "invoke_text", lambda *args, **kwargs: json.dumps({"approved": "yes", "issues": []}))
    import pytest
    with pytest.raises(ValueError):
        judges.judge("Explain this", candidate, "it")
