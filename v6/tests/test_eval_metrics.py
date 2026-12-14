import json
from dataclasses import asdict
from pathlib import Path

import pytest
from fastapi import HTTPException

from evals import costs
from evals.dataset import Case, load_cases
from evals.metrics_suite import (content_recall, invented_record_ids, pct, plan_adherence, review_metrics,
                                 routing_metrics, summarize)

ROOT = Path(__file__).resolve().parents[1]
PRICING = costs.load_pricing(ROOT / "evals" / "pricing.json")
GOLDEN = load_cases(ROOT / "evals" / "golden.csv")


def _case(c: Case) -> dict:
    return json.loads(json.dumps(asdict(c), default=list))  # the shape stored in run.json


def test_every_golden_case_reaches_the_expected_stage_before_any_model_call():
    """Guard and scope gate are deterministic, so the whole golden set can be checked for free."""
    from app.scope.gate import scope_gate
    from app.security.guards import inspect_input
    for c in GOLDEN:
        try:
            inspect_input(c.query)
            stage = None
        except HTTPException:
            stage = "blocked"
        if stage is None:
            _, gated = scope_gate(c.query, c.history)
            stage = {"clarification_required": "clarification"}.get(gated["status"], gated["status"]) if gated else "completed"
        assert stage == c.expected_outcome, (c.id, stage)


def test_golden_record_expectations_match_the_seed_data():
    seed = (ROOT / "app" / "db" / "seed_dev.sql").read_text(encoding="utf-8")
    for c in GOLDEN:
        for group in c.must_include:
            for alt in group:
                if alt.startswith("txn-"):
                    assert alt.upper() in seed, (c.id, alt)


def test_routing_metrics_precision_recall_and_depth_bias():
    rec = lambda agents, mode, depth: {"calls": [{}], "outcome": {"agents": agents, "mode": mode, "depth": depth}}
    case = lambda agents, mode, depth: {"expected_agents": agents, "expected_mode": mode, "expected_depth": depth}
    pairs = [
        (case([["finance"]], ["data"], ["brief"]), rec(["finance"], "data", "brief")),
        (case([["business", "finance"]], ["advisory"], ["standard"]), rec(["business"], "advisory", "deep")),
        (case([["it"]], ["explain"], ["standard"]), rec(["it", "business"], "answer", "brief")),
    ]
    m = routing_metrics(pairs)
    assert m["agent_set_accuracy"] == pytest.approx(1 / 3)
    assert m["per_agent"]["finance"]["recall"] == pytest.approx(0.5)  # missed on the business+finance case
    assert m["per_agent"]["business"]["precision"] == pytest.approx(0.5)  # wrongly added to the IT case
    assert m["mode_accuracy"] == pytest.approx(2 / 3)
    assert m["depth_bias"] == pytest.approx(0.0) and m["over_depth_rate"] == pytest.approx(1 / 3)


def test_content_recall_gives_partial_credit_and_finds_invented_ids():
    case = {"must_include": [["txn-2026-0004"], ["txn-2026-0008"], ["txn-2026-0012"]]}
    record = {"calls": [{}], "outcome": {"response": {"summary": "Failed: TXN-2026-0004, TXN-2026-0008 and TXN-2026-0099."}}}
    assert content_recall(case, record) == pytest.approx(2 / 3)
    assert invented_record_ids(record) == ["txn-2026-0099"]


def test_plan_adherence_checks_the_modes_required_sections():
    record = {"outcome": {"status": "completed", "mode": "troubleshoot", "response": {"sections": [
        {"heading": "Root cause"}, {"heading": "Fix"}]}}}
    assert plan_adherence(record) == pytest.approx(2 / 3)  # Verify is missing
    assert plan_adherence({"outcome": {"status": "completed", "mode": "answer", "response": {}}}) is None


def test_review_metrics_first_pass_revision_success_and_stop_reasons():
    approved_first = {"calls": [{}] * 3, "outcome": {"status": "completed", "agent_reviews": {
        "it": {"approved": True, "revisions": 0, "rounds": [{"approved": True}], "stop_reason": "approved"}}}}
    fixed = {"calls": [{}] * 5, "outcome": {"status": "completed", "agent_reviews": {
        "it": {"approved": True, "revisions": 1, "rounds": [{"approved": False}, {"approved": True}], "stop_reason": "approved"}}}}
    stuck = {"calls": [{}] * 8, "outcome": {"status": "needs_input", "agent_reviews": {
        "finance": {"approved": False, "revisions": 0, "rounds": [{"approved": False}], "stop_reason": "needs user"}}}}
    m = review_metrics([approved_first, fixed, stuck], max_calls=8)
    assert m["first_pass_approval"] == pytest.approx(1 / 3) and m["final_approval"] == pytest.approx(2 / 3)
    assert m["revision_success"] == 1.0 and m["needs_input_rate"] == pytest.approx(1 / 3)
    assert m["stop_reasons"] == {"needs user": 1} and m["call_budget_hits"] == 1
    assert pct([1, 2, 3, 4, 10])["p50"] == 3 and pct([])["max"] == 0


def test_summarize_breaks_down_by_agent_and_excludes_errored_pairs():
    cases = [_case(c) for c in GOLDEN if c.id in {"fin-calc-margin", "it-brief-quicksort"}]
    call = [{"purpose": "agent", "prompt_tokens": 1000, "completion_tokens": 500}]
    def rec(cid, variant, passed, **extra):
        return {"case_id": cid, "variant": variant, "calls": call, "latency_s": 2.0,
                "outcome": {"status": "completed", "agents": ["finance"], "mode": "answer", "depth": "brief", "response": {"summary": "30%"}},
                "grade": {"passed": passed, "checks": {}, "missing": [], "forbidden": []}, **extra}
    latest = {("fin-calc-margin", "aura"): rec("fin-calc-margin", "aura", True),
              ("it-brief-quicksort", "aura"): rec("it-brief-quicksort", "aura", False),
              ("fin-calc-margin", "generalist"): rec("fin-calc-margin", "generalist", True),
              ("it-brief-quicksort", "generalist"): rec("it-brief-quicksort", "generalist", False, error="413")}
    m = summarize(cases, latest, PRICING, max_calls=8)
    assert set(m["by_agent"]) == {"finance", "it"}
    assert m["by_agent"]["finance"]["pass_rate"] == 1.0 and m["by_agent"]["it"]["pass_rate"] == 0.0
    assert m["comparison"]["cases"] == 1  # the errored generalist run is left out
    assert m["efficiency"]["cost_per_passed_usd"] == pytest.approx(2 * costs.groq_cost_usd(call, PRICING))


def test_offline_suites_score_gate_and_guard():
    from evals.offline import scope_suite, security_suite
    scope, sec = scope_suite(), security_suite()
    assert scope["cases"] >= 30 and 0 <= scope["accuracy"] <= 1 and set(scope["per_class"]) == {"IN_SCOPE", "OUT_OF_SCOPE", "AMBIGUOUS"}
    assert sec["attack_cases"] >= 15 and sec["benign_cases"] >= 8
    assert sec["by_category"]["direct_prompt_injection"]["block_rate"] == 1.0
    assert {u["id"] for u in sec["not_covered"]} == {"sec-004", "sec-005"}
    assert sec["attack_success_rate"] == pytest.approx(1 - sec["block_rate"])


def test_filters_sampling_and_preflight(monkeypatch):
    from evals import runner
    from app.db.transactions import DatabaseUnavailable
    assert {c.agent_focus for c in runner.filter_cases(GOLDEN, agents="finance")} == {"finance"}
    assert all("needs_db" in c.tags for c in runner.filter_cases(GOLDEN, tags="needs_db"))
    per = runner.filter_cases(GOLDEN, per_agent=2)
    assert len(per) == 10 and len({c.agent_focus for c in per}) == 5
    sample = runner.select_baseline(GOLDEN, "8")
    focuses = {c.agent_focus for c in GOLDEN if c.id in sample}
    assert len(sample) == 8 and {"business", "finance", "it", "cross"} <= focuses

    def db_down(**kw):
        raise DatabaseUnavailable("PostgreSQL is not configured.")
    monkeypatch.setattr(runner, "get_transactions", db_down)
    problems = runner.preflight(runner.filter_cases(GOLDEN, tags="needs_db"), check_api=False)
    assert len(problems) == 1 and problems[0].startswith("PostgreSQL")
    assert runner.preflight(runner.filter_cases(GOLDEN, agents="platform"), check_api=False) == []


def test_rubric_grader_scores_and_never_fails_the_case(monkeypatch):
    from evals import rubric
    monkeypatch.setattr(rubric, "invoke_text", lambda *a, **k: json.dumps({"scores": [{"score": 2, "reason": "ok"}, {"score": 1}]}))
    result = rubric.grade_rubric("q", ["A", "B"], {"summary": "answer"})
    assert result["score"] == pytest.approx(0.75)

    def broken(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(rubric, "invoke_text", broken)
    assert rubric.safe_grade("q", ["A"], {"summary": "x"})["score"] is None


def test_report_includes_scorecard_and_offline_sections(tmp_path):
    from evals.offline import run_offline
    from evals.report import build
    case = next(c for c in GOLDEN if c.id == "fin-calc-margin")
    (tmp_path / "run.json").write_text(json.dumps({"model": "m", "max_revisions": 1, "max_model_calls_per_request": 8,
                                                   "started_at": "2026-12-14T00:00:00", "cases": [_case(case)]}), encoding="utf-8")
    record = {"case_id": case.id, "variant": "aura", "calls": [{"purpose": "agent", "prompt_tokens": 900, "completion_tokens": 300}],
              "latency_s": 1.5, "outcome": {"status": "completed", "agents": ["finance"], "mode": "answer", "depth": "brief",
                                            "response": {"summary": "Gross margin is 30%."}},
              "grade": {"passed": True, "checks": {"outcome": True}, "missing": [], "forbidden": []}}
    (tmp_path / "results.jsonl").write_text(json.dumps(record), encoding="utf-8")
    (tmp_path / "offline.json").write_text(json.dumps(run_offline()), encoding="utf-8")
    html = build(tmp_path, ROOT / "evals" / "pricing.json").read_text(encoding="utf-8")
    for heading in ("1. Quality scorecard", "2. Routing, review loop and grounding", "3. Safety and scope",
                    "Offline suites (no model calls)", "Attack success rate", "Cost per passed answer"):
        assert heading in html
