import json

import pytest

from app import loop_control as lc
from app.config import settings
from app.planning import depth_profile

FIX = {"problem": "Complexity analysis is missing", "fix": "State O(log n) time", "severity": "blocking", "owner": "specialist"}
NEED = {"problem": "No salary figures were supplied", "fix": "Ask for salary bands", "severity": "blocking", "owner": "user"}
CALL = {"component": "finance", "purpose": "agent", "prompt_tokens": 1000, "completion_tokens": 800}
JUDGE_CALL = {"component": "judge", "purpose": "judge", "prompt_tokens": 700, "completion_tokens": 100}


def decide(review, answer=None, revisions=0, previous=None, calls=None, depth="standard", pending=0):
    return lc.revision_decision(review=review, answer=answer or {"confidence": "medium"}, revisions=revisions,
                                previous_fixable=previous or [], calls=calls if calls is not None else [CALL, JUDGE_CALL],
                                component="finance", depth=depth, pending_revisions=pending)


def test_revises_only_for_a_blocking_issue_the_specialist_can_fix(monkeypatch):
    monkeypatch.setattr(settings, "max_revisions", 1)
    assert decide({"approved": False, "fixable": [FIX]}) == (True, "")
    assert decide({"approved": True}) == (False, lc.STOP_APPROVED)
    assert decide({"approved": False, "fixable": [], "needs_user_input": [NEED]}) == (False, lc.STOP_NEEDS_USER)
    assert decide({"approved": False, "fixable": []}) == (False, lc.STOP_NOTHING_FIXABLE)


def test_low_confidence_request_for_input_is_negative_feedback(monkeypatch):
    monkeypatch.setattr(settings, "max_revisions", 3)
    answer = {"confidence": "low", "follow_up": "Please share the salary bands."}
    assert decide({"approved": False, "fixable": [FIX]}, answer=answer) == (False, lc.STOP_LOW_CONFIDENCE)
    # Low confidence alone, without asking the user anything, may still be fixed.
    assert decide({"approved": False, "fixable": [FIX]}, answer={"confidence": "low"}) == (True, "")


def test_repeated_issue_stops_the_loop_before_the_limit(monkeypatch):
    monkeypatch.setattr(settings, "max_revisions", 3)
    reworded = {"problem": "The complexity analysis is still missing", "fix": "State the O(log n) time complexity"}
    assert decide({"approved": False, "fixable": [reworded]}, revisions=1, previous=[FIX]) == (False, lc.STOP_REPEATED)
    other = {"problem": "Edge case for an empty list is not handled", "fix": "Return -1 for empty input"}
    assert decide({"approved": False, "fixable": [other]}, revisions=1, previous=[FIX]) == (True, "")
    assert decide({"approved": False, "fixable": [other]}, revisions=3, previous=[FIX]) == (False, lc.STOP_LIMIT)


def test_call_and_token_budgets(monkeypatch):
    monkeypatch.setattr(settings, "max_revisions", 1)
    monkeypatch.setattr(settings, "max_model_calls_per_request", 4)
    assert decide({"approved": False, "fixable": [FIX]}, calls=[CALL, JUDGE_CALL]) == (True, "")
    assert decide({"approved": False, "fixable": [FIX]}, calls=[CALL, JUDGE_CALL], pending=1) == (False, lc.STOP_CALL_BUDGET)
    monkeypatch.setattr(settings, "max_model_calls_per_request", 50)
    monkeypatch.setattr(settings, "request_token_budget_standard", 4000)
    # spent 2,600; estimated revision 1,800 x 1.3 + 800 = 3,140 -> over 4,000
    assert decide({"approved": False, "fixable": [FIX]}) == (False, lc.STOP_TOKEN_BUDGET)


def test_revisions_run_one_effort_step_lower_with_a_right_sized_budget():
    assert lc.revision_settings(depth_profile("deep"), [CALL], "finance") == ("medium", 1200)
    assert lc.revision_settings(depth_profile("brief"), [], "finance") == ("low", depth_profile("brief").agent_tokens)
    big = {**CALL, "completion_tokens": 9000}
    assert lc.revision_settings(depth_profile("standard"), [big], "finance") == ("low", depth_profile("standard").agent_tokens)


def test_fingerprints_ignore_filler_words():
    assert lc.repeats([{"problem": "Answer does not include amounts"}], [{"problem": "The response must include amounts"}])
    assert not lc.repeats([{"problem": "Wrong ROI formula"}], [{"problem": "Missing owner for each action"}])


# --- judge classification -----------------------------------------------------

def _judge(monkeypatch, payload):
    from app.agents import judges
    monkeypatch.setattr(judges, "invoke_text", lambda *a, **k: json.dumps(payload))
    return judges.judge("q", {"summary": "s"}, "finance")


def test_judge_verdict_follows_issue_severity(monkeypatch):
    minor = _judge(monkeypatch, {"approved": False, "issues": [{"problem": "Could cite more", "severity": "minor", "owner": "specialist"}]})
    assert minor["approved"] is True and minor["fixable"] == []
    hidden = _judge(monkeypatch, {"approved": True, "issues": [{"problem": "Invented figure", "severity": "blocking", "owner": "specialist"}]})
    assert hidden["approved"] is False and len(hidden["fixable"]) == 1
    user = _judge(monkeypatch, {"approved": False, "issues": [NEED]})
    assert user["fixable"] == [] and user["needs_user_input"][0]["owner"] == "user"
    legacy = _judge(monkeypatch, {"approved": False, "issues": ["Unlabelled issue"]})
    assert legacy["fixable"][0]["severity"] == "blocking"  # conservative default


# --- whole-workflow scenarios ------------------------------------------------

pytest.importorskip("langgraph")


def _usage(purpose, component, effort=None, max_tokens=None, prompt=800, completion=400):
    """Record a fake call in the active usage trackers, exactly as a real Groq call would."""
    import time
    from types import SimpleNamespace
    from app.agents import common
    response = SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop")],
                               usage=SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion))
    common._record_usage(purpose, effort or "low", max_tokens or 0, time.perf_counter(), response, component=component)


def _wire(monkeypatch, plan, answers, verdicts):
    from app.agents import judges, prompting
    from app.graph import workflow
    calls = []

    def router(system, user, purpose="agent", effort=None, max_tokens=None, **kw):
        calls.append(("router", effort))
        _usage("router", "router", effort, max_tokens, completion=80)
        if plan is None:
            raise RuntimeError("planner down")
        return json.dumps(plan)

    def agent(system, user, purpose="agent", effort=None, max_tokens=None, component="", **kw):
        calls.append((purpose, component, effort, max_tokens))
        _usage(purpose, component, effort, max_tokens)
        return json.dumps(answers[component].pop(0) if isinstance(answers[component], list) else answers[component])

    def judge_fn(system, user, purpose="agent", effort=None, max_tokens=None, **kw):
        calls.append(("judge",))
        _usage("judge", "judge", effort, max_tokens, completion=60)
        return json.dumps(verdicts.pop(0))

    monkeypatch.setattr(workflow, "invoke_text", router)
    monkeypatch.setattr(prompting, "invoke_text", agent)
    monkeypatch.setattr(judges, "invoke_text", judge_fn)
    return workflow, calls


BUDGET_PLAN = {"agents": ["business", "finance"], "mode": "plan", "depth": "standard", "intent": "Budget outline",
               "criteria": ["labelled illustrative estimates and the figures needed"], "reason": "r"}
OK = {"approved": True, "issues": []}


def test_budget_request_needing_user_figures_takes_5_calls_not_10(monkeypatch):
    monkeypatch.setattr(settings, "max_revisions", 1)
    answer = {"summary": "Outline with labelled estimates.", "sections": [], "confidence": "medium"}
    wf, calls = _wire(monkeypatch, BUDGET_PLAN, {"business": answer, "finance": answer},
                      [{"approved": False, "issues": [NEED]}, {"approved": False, "issues": [NEED]}])
    out = wf.run_workflow("Prepare a quarterly budget outline for a 12-person after-sales team.")
    assert len(calls) == 5 and out["model_calls"] == 5
    assert out["status"] == "needs_input" and out["revisions"] == {"business": 0, "finance": 0}
    assert out["agent_reviews"]["finance"]["stop_reason"] == lc.STOP_NEEDS_USER
    assert "salary" in out["response"]["follow_up"].lower()
    assert any(s["heading"] == "Needed from you" for s in out["response"]["sections"])


def test_low_confidence_follow_up_is_not_revised(monkeypatch):
    monkeypatch.setattr(settings, "max_revisions", 2)
    plan = {**BUDGET_PLAN, "agents": ["finance"]}
    answer = {"summary": "Cannot budget without figures.", "sections": [], "confidence": "low", "follow_up": "Share salary bands?"}
    wf, calls = _wire(monkeypatch, plan, {"finance": answer}, [{"approved": False, "issues": [FIX]}])
    out = wf.run_workflow("Prepare a quarterly budget outline.")
    assert [c[0] for c in calls] == ["router", "agent", "judge"]
    assert out["agent_reviews"]["finance"]["stop_reason"] == lc.STOP_LOW_CONFIDENCE


def test_revision_is_leaner_and_mixed_outcomes_skip_the_final_judge(monkeypatch):
    monkeypatch.setattr(settings, "max_revisions", 1)
    monkeypatch.setattr(settings, "max_model_calls_per_request", 12)
    biz = {"summary": "Business view", "sections": [], "confidence": "medium"}
    fin = [{"summary": "First", "sections": [], "confidence": "medium"}, {"summary": "Second", "sections": [], "confidence": "medium"}]
    verdicts = [OK, {"approved": False, "issues": [FIX]}, {"approved": False, "issues": [{**FIX, "problem": "Totals do not add up"}]}]
    wf, calls = _wire(monkeypatch, BUDGET_PLAN, {"business": biz, "finance": fin}, verdicts)
    out = wf.run_workflow("Prepare a quarterly budget outline.")
    kinds = [c[0] for c in calls]
    assert kinds == ["router", "agent", "agent", "judge", "judge", "revision", "judge"]  # no final judge
    revision = next(c for c in calls if c[0] == "revision")
    assert revision[2] == "low"  # medium -> low
    assert out["status"] == "partial"
    assert "Business view" in out["response"]["summary"]


def test_call_budget_caps_a_two_agent_round(monkeypatch):
    monkeypatch.setattr(settings, "max_revisions", 1)
    monkeypatch.setattr(settings, "max_model_calls_per_request", 7)
    ans = {"summary": "a", "sections": [], "confidence": "medium"}
    reject = {"approved": False, "issues": [FIX]}
    wf, calls = _wire(monkeypatch, BUDGET_PLAN, {"business": [ans, ans], "finance": [ans, ans]}, [reject, dict(reject), OK])
    out = wf.run_workflow("Prepare a quarterly budget outline.")
    assert len(calls) == 7  # router, 2 agents, 2 judges, 1 revision, 1 judge
    assert out["revisions"] == {"business": 1, "finance": 0}
    assert out["agent_reviews"]["finance"]["stop_reason"] == lc.STOP_CALL_BUDGET


def test_empty_route_asks_for_context_without_running_specialists(monkeypatch):
    wf, calls = _wire(monkeypatch, None, {}, [])
    out = wf.run_workflow("Hmm, thoughts on that?")
    assert [c[0] for c in calls] == ["router"]
    assert out["status"] == "needs_input" and out["agents"] == []
    assert out["response"]["follow_up"]


def test_outer_usage_tracker_still_sees_every_call(monkeypatch):
    from app.agents.common import track_usage
    wf, calls = _wire(monkeypatch, None, {}, [])
    with track_usage() as outer:  # the eval harness wraps requests like this
        out = wf.run_workflow("Hmm, thoughts on that?")
    assert len(outer) == len(calls) == out["model_calls"] == 1  # seen by both trackers, counted once each


# --- scope gate, API wiring, component config ---------------------------------

def test_scope_gate_uses_items_and_inherits_follow_ups():
    from app.scope.gate import scope_gate
    _, gated = scope_gate("What are today's cricket scores?")
    assert gated["status"] == "out_of_scope" and gated["response"]["sections"][0]["items"]
    assert "content" not in gated["response"]["sections"][0]
    history = [{"role": "user", "content": "Which transactions failed?"}]
    assert scope_gate("What type is the most recent one?", history)[1] is None
    assert scope_gate("Tell me cricket scores", history)[1]["status"] == "out_of_scope"
    assert scope_gate("Which transactions failed?")[1] is None  # plural forms match
    assert scope_gate("What's the average time complexity of quicksort?")[1] is None
    assert scope_gate("Hi")[1]["status"] == "clarification_required"


def test_chat_endpoint_returns_gated_response_without_model_calls():
    from fastapi.testclient import TestClient
    from app.main import app
    body = TestClient(app).post("/api/chat", json={"message": "Recommend a vacation itinerary"}).json()
    assert body["status"] == "out_of_scope" and body["model_calls"] == 0
    assert body["response"]["sections"][0]["items"]


def test_component_temperatures_come_from_defaults_json(monkeypatch):
    from types import SimpleNamespace
    from app.agents import common
    from app.optimization import component_temperature
    assert component_temperature("finance", 0.6) == 0.1 and component_temperature("unknown", 0.6) == 0.6
    sent = []
    choice = SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content="{}"))
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
        create=lambda **kw: sent.append(kw) or SimpleNamespace(choices=[choice], usage=None))))
    monkeypatch.setattr(common, "_groq_client", lambda: client)
    common.invoke_text("s", "u", purpose="agent", component="finance")
    common.invoke_text("s", "u", purpose="judge", component="judge")
    assert [k["temperature"] for k in sent] == [0.1, 0.1]
