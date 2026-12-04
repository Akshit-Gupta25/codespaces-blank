from app.planning import depth_profile, explicit_depth, fallback_depth, fallback_mode, finalize_plan
from app.response_modes import MODES, response_plan


def test_explicit_cues_set_depth():
    assert explicit_depth("Explain this in detail") == "deep"
    assert explicit_depth("Briefly, what is EBITDA?") == "brief"
    assert explicit_depth("What is EBITDA?") is None


def test_fallback_depth_uses_size_and_shape():
    assert fallback_depth("What is working capital?") == "brief"
    assert fallback_depth("How should we restructure dealer incentives given falling spare-parts margins and rising warranty claims across regions?") == "standard"
    assert fallback_depth("Traceback (most recent call last):\n  File x\nValueError: bad") == "standard"


def test_fallback_mode_matches_the_kind_of_request():
    assert fallback_mode("Debug this Python traceback") == "troubleshoot"
    assert fallback_mode("Show me failed transactions") == "data"
    assert fallback_mode("How can we improve dealer retention?") == "advisory"
    assert fallback_mode("Explain binary search") == "explain"
    assert fallback_mode("SAP vs Oracle for our finance stack") == "compare"
    assert fallback_mode("Prepare a departmental budget") == "plan"
    assert fallback_mode("Who founded the company?") == "answer"


def test_finalize_plan_repairs_invalid_router_output_and_honours_user_cue():
    plan = finalize_plan({"agents": ["it", "hr"], "mode": "poem", "depth": "huge"}, "Quickly debug this error")
    assert plan["agents"] == ["it"]
    assert plan["mode"] == "troubleshoot"
    assert plan["depth"] == "brief"
    plan = finalize_plan({"agents": "finance", "mode": "data", "depth": "brief"}, "Give a detailed breakdown of failed transactions")
    assert plan == {**plan, "agents": ["finance"], "mode": "data", "depth": "deep"}
    assert finalize_plan(None, "Retrieve successful transactions")["agents"] == ["finance"]


def test_depth_scales_effort_and_budgets_monotonically():
    brief, standard, deep = (depth_profile(d) for d in ("brief", "standard", "deep"))
    assert (brief.agent_effort, standard.agent_effort) == ("low", "medium")
    assert brief.agent_tokens < standard.agent_tokens < deep.agent_tokens
    assert brief.judge_tokens < standard.judge_tokens < deep.judge_tokens
    assert brief.max_items < standard.max_items < deep.max_items
    assert brief.evidence_chars < standard.evidence_chars < deep.evidence_chars


def test_brief_plan_offers_optional_sections_only_when_criteria_need_them():
    brief = response_plan("explain", depth_profile("brief"))
    assert '"Explanation" [paragraph] required' in brief
    assert '"Example" [code|paragraph] only if an acceptance criterion needs it' in brief
    assert "At most 2 sections" in brief
    deep = response_plan("advisory", depth_profile("deep"))
    assert all(f'"{s.heading}"' in deep for s in MODES["advisory"].sections)
    assert "only if an acceptance criterion" not in deep
    assert "the summary is the whole answer" in response_plan("answer", depth_profile("brief"))


def test_plan_carries_grounding_intent_and_criteria():
    plan = finalize_plan({"agents": ["it"], "intent": "Fix the KeyError", "criteria": ["names the missing key", "", 5, "gives a patch", "x", "y"]}, "q")
    assert plan["intent"] == "Fix the KeyError"
    assert plan["criteria"] == ["names the missing key", "5", "gives a patch"]
    fallback = finalize_plan(None, "Why does my build fail?")
    assert fallback["intent"] == "Why does my build fail?" and fallback["criteria"] == []
