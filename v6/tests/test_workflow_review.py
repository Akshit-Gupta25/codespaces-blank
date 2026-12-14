import json

import pytest

pytest.importorskip("langgraph")
from app.agents import judges, prompting
from app.graph import workflow as workflow_module
from app.planning import depth_profile

PLAN = {"agents": ["it"], "mode": "explain", "depth": "standard", "reason": "test"}


def test_single_agent_response_is_not_judged_twice(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("final judge should not run for a single already-reviewed specialist")

    monkeypatch.setattr(workflow_module, "judge", fail_if_called)
    candidate = {"summary": "Detailed specialist response", "sections": [], "sources": [], "cited_ids": []}
    result = workflow_module.compose({
        "query": "Explain this",
        "plan": PLAN,
        "agent_results": {"it": candidate},
        "agent_reviews": {"it": {"approved": True, "issues": []}},
    })
    assert result["response"]["summary"] == "Detailed specialist response"
    assert result["response"]["mode"] == "explain"
    assert "cited_ids" not in result["response"]
    assert result["status"] == "completed"


def test_multi_agent_sections_are_tagged_and_not_duplicated(monkeypatch):
    monkeypatch.setattr(workflow_module, "judge", lambda *a, **k: {"approved": True, "issues": []})
    results = {
        "business": {"summary": "B", "sections": [{"heading": "Fix", "style": "bullets", "items": ["b1"]}], "confidence": "high"},
        "finance": {"summary": "F", "sections": [{"heading": "Data points", "style": "bullets", "items": ["f1"]}], "confidence": "low"},
    }
    approved = {"approved": True, "issues": []}
    result = workflow_module.compose({"query": "q", "plan": {**PLAN, "agents": ["business", "finance"]}, "agent_results": results,
                                      "agent_reviews": {"business": approved, "finance": approved}, "registry": {}})
    body = result["response"]
    assert [s["domain"] for s in body["sections"]] == ["BUSINESS", "FINANCE"]
    assert "specialist_results" not in body
    assert body["confidence"] == "low"


def test_pipeline_scales_effort_and_builds_sources_from_citations(monkeypatch):
    calls = []

    def fake_router(system, user, purpose="agent", effort=None, max_tokens=None, **kw):
        calls.append(("router", effort, max_tokens, user))
        return json.dumps({"agents": ["finance"], "mode": "data", "depth": "standard", "reason": "records"})

    def fake_agent(system, user, purpose="agent", effort=None, max_tokens=None, **kw):
        calls.append(("agent", effort, max_tokens, user))
        return json.dumps({"summary": "Two transactions failed [T1] [T2].", "sections": [
            {"heading": "Data points", "style": "data", "items": [
                {"label": "Failed", "value": "TXN-A", "source": "T1"}, {"label": "Failed", "value": "TXN-B", "source": "[T2]"}]}],
            "confidence": "high", "follow_up": None})

    def fake_judge(system, user, purpose="agent", effort=None, max_tokens=None, **kw):
        calls.append(("judge", effort, max_tokens, user))
        return json.dumps({"approved": True, "issues": []})

    monkeypatch.setattr(workflow_module, "invoke_text", fake_router)
    monkeypatch.setattr(prompting, "invoke_text", fake_agent)
    monkeypatch.setattr(judges, "invoke_text", fake_judge)
    monkeypatch.setattr(workflow_module, "get_transactions", lambda status=None, limit=20: [
        {"reference": "TXN-A", "status": status}, {"reference": "TXN-B", "status": status}])

    history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": json.dumps({"summary": "Earlier answer"})}]
    result = workflow_module.run_workflow("Briefly, list failed transactions", history)

    brief = depth_profile("brief")
    assert result["depth"] == "brief"  # the user's own cue beats the router's "standard"
    assert result["mode"] == "data"
    router, agent, judge_call = calls
    assert agent[1:3] == (brief.agent_effort, brief.agent_tokens)
    assert judge_call[1:3] == (brief.judge_effort, brief.judge_tokens)
    assert "[T1] Transaction record: reference=TXN-A, status=failed" in agent[3]
    assert "AURA: Earlier answer" in agent[3] and '{"summary"' not in agent[3]  # plain-text history
    assert "RESPONSE PLAN - mode: data" in agent[3]
    assert "[T2]" in judge_call[3]
    response = result["response"]
    assert response["sources"] == [{"ids": ["T1", "T2"], "kind": "record", "title": "Transaction records: TXN-A, TXN-B"}]
    assert response["sections"][0]["items"][0]["source"] == "[T1]"
    assert any("Transaction lookup: 2 record(s)" in n for n in response["notes"])
    assert result["status"] == "completed"


def test_planner_failure_is_logged_and_uses_fallback(monkeypatch, caplog):
    def broken(*args, **kwargs):
        raise RuntimeError("rate limited")

    monkeypatch.setattr(workflow_module, "invoke_text", broken)
    with caplog.at_level("WARNING"):
        out = workflow_module.plan_request({"query": "Debug this Python traceback", "history": []})
    assert out["plan"]["agents"] == ["it"]
    assert out["plan"]["mode"] == "troubleshoot"
    assert "fallback" in out["plan"]["reason"]
    assert any("Planner model unavailable" in r.message for r in caplog.records)


def _wire(monkeypatch, judge_verdicts, agent_answers):
    """Fake router, specialist and judge calls; returns the recorded calls."""
    calls = []

    def fake_router(system, user, purpose="agent", effort=None, max_tokens=None, **kw):
        calls.append(("router", user))
        return json.dumps({"agents": ["it"], "mode": "explain", "depth": "standard", "reason": "r",
                           "intent": "Understand binary search", "criteria": ["includes runnable Python code"]})

    def fake_agent(system, user, purpose="agent", effort=None, max_tokens=None, **kw):
        calls.append(("agent", user))
        return json.dumps(agent_answers.pop(0))

    def fake_judge(system, user, purpose="agent", effort=None, max_tokens=None, **kw):
        calls.append(("judge", user))
        return json.dumps(judge_verdicts.pop(0))

    monkeypatch.setattr(workflow_module, "invoke_text", fake_router)
    monkeypatch.setattr(prompting, "invoke_text", fake_agent)
    monkeypatch.setattr(judges, "invoke_text", fake_judge)
    return calls


def test_judge_feedback_is_looped_back_and_revised_answer_is_returned(monkeypatch):
    monkeypatch.setattr(workflow_module.settings, "max_revisions", 1)
    first = {"summary": "Binary search halves the range.", "sections": []}
    second = {"summary": "Binary search halves the range.", "sections": [
        {"heading": "Example", "style": "code", "language": "python", "text": "def bs(a, x): ..."}]}
    calls = _wire(monkeypatch,
                  [{"approved": False, "issues": [{"problem": "No code although criteria require it", "fix": "Add a runnable Python example"}]},
                   {"approved": True, "issues": []}],
                  [first, second])
    result = workflow_module.run_workflow("Explain binary search with code")

    assert [c[0] for c in calls] == ["router", "agent", "judge", "agent", "judge"]
    first_prompt, revision_prompt = calls[1][1], calls[3][1]
    # The planner's intent and criteria ground both the specialist and the judge.
    assert "USER INTENT: Understand binary search" in first_prompt
    assert "- includes runnable Python code" in first_prompt and "- includes runnable Python code" in calls[2][1]
    assert "REVISION REQUIRED" not in first_prompt
    assert "REVISION REQUIRED" in revision_prompt
    assert "No code although criteria require it -> Fix: Add a runnable Python example" in revision_prompt
    assert '"summary":"Binary search halves the range."' in revision_prompt  # previous answer included
    assert result["status"] == "completed"
    assert result["revisions"] == {"it": 1}
    assert result["response"]["sections"][0]["style"] == "code"
    assert "feedback" not in result["agent_reviews"]["it"]


def test_answer_is_blocked_after_revision_budget_is_spent(monkeypatch):
    monkeypatch.setattr(workflow_module.settings, "max_revisions", 1)
    reject = {"approved": False, "issues": [{"problem": "Wrong complexity", "fix": "State O(log n)"}]}
    calls = _wire(monkeypatch, [reject, dict(reject)], [{"summary": "a"}, {"summary": "b"}])
    result = workflow_module.run_workflow("Explain binary search")
    assert [c[0] for c in calls] == ["router", "agent", "judge", "agent", "judge"]
    assert result["status"] == "review_blocked"
    assert result["response"]["sections"][0]["items"] == ["Wrong complexity Fix: State O(log n)"]


def test_no_revision_when_loop_disabled(monkeypatch):
    monkeypatch.setattr(workflow_module.settings, "max_revisions", 0)
    calls = _wire(monkeypatch, [{"approved": False, "issues": ["bad"]}], [{"summary": "a"}])
    result = workflow_module.run_workflow("Explain binary search")
    assert [c[0] for c in calls] == ["router", "agent", "judge"]
    assert result["status"] == "review_blocked"
