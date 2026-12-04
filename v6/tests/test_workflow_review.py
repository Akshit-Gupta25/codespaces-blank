import pytest
pytest.importorskip("langgraph")
from app.graph import workflow as workflow_module


def test_single_agent_response_is_not_judged_twice(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("final judge should not run for a single already-reviewed specialist")

    monkeypatch.setattr(workflow_module, "judge", fail_if_called)
    candidate = {"summary": "Detailed specialist response", "findings": ["Evidence one", "Evidence two"]}
    result = workflow_module.final_review({
        "query": "Explain this",
        "agent_results": {"it": candidate},
        "agent_reviews": {"it": {"approved": True, "issues": []}},
    })
    assert result["response"] is candidate
    assert result["status"] == "completed"
