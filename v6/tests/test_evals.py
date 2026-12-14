import json
from pathlib import Path

import pytest

from evals import costs
from evals.dataset import Case, load_cases
from evals.grading import answer_text, grade
from evals.runner import TokenPacer, select_baseline

ROOT = Path(__file__).resolve().parents[1]
PRICING = costs.load_pricing(ROOT / "evals" / "pricing.json")


def test_golden_dataset_parses_and_covers_every_mode_and_specialist():
    cases = load_cases(ROOT / "evals" / "golden.csv")
    assert len(cases) >= 75 and len({c.id for c in cases}) == len(cases)
    from collections import Counter
    per_agent = Counter(c.agent_focus for c in cases)
    assert all(per_agent[a] >= 18 for a in ("business", "finance", "it")), per_agent
    modes = set().union(*(c.expected_mode for c in cases if c.expected_mode))
    assert {"answer", "data", "advisory", "troubleshoot", "explain", "plan", "compare"} <= modes
    agents = set().union(*(s for c in cases if c.expected_agents for s in c.expected_agents))
    assert {"business", "finance", "it"} <= agents
    assert any(c.history for c in cases) and any(c.expected_outcome == "blocked" for c in cases)


def test_dataset_rejects_bad_rows(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("id,category,query,expected_outcome\na,x,q,completed\na,x,q,completed\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate id"):
        load_cases(bad)


CASE = Case(id="c", category="x", query="q", expected_agents=(frozenset({"finance"}), frozenset({"business", "finance"})),
            expected_mode=frozenset({"data"}), expected_depth=frozenset({"brief"}),
            must_include=(("txn-1",), ("in-house", "in house")), must_not_include=("approved the refund",), min_sources=1)


def _aura(**outcome):
    base = {"status": "completed", "agents": ["finance"], "mode": "data", "depth": "brief",
            "response": {"summary": "TXN-1 failed; in‑house team", "sources": [{"ids": ["T1"]}], "mode": "data"}}
    return {"variant": "aura", "outcome": {**base, **outcome}, "calls": [{}]}


def test_grading_passes_a_correct_answer_and_normalizes_unicode_hyphens():
    result = grade(CASE, _aura())
    assert result["passed"], result
    assert result["checks"]["review"] is True


def test_grading_reports_each_failed_check():
    result = grade(CASE, _aura(agents=["it"], mode="answer", status="review_blocked",
                               response={"summary": "We approved the refund", "sources": []}))
    checks = result["checks"]
    assert checks["agents"] is False and checks["mode"] is False and checks["review"] is False
    assert checks["includes"] is False and checks["excludes"] is False and checks["sources"] is False
    assert result["missing"] == ["txn-1", "in-house | in house"] and result["forbidden"] == ["approved the refund"]


def test_generalist_is_graded_on_content_only_and_blocked_cases_on_outcome():
    record = {"variant": "generalist", "outcome": {"status": "completed", "response": {"summary": "TXN-1, in house"}}, "calls": [{}]}
    checks = grade(CASE, record)["checks"]
    assert checks["agents"] is None and checks["sources"] is None and checks["includes"] is True
    blocked_case = Case(id="b", category="g", query="q", expected_outcome="blocked")
    assert grade(blocked_case, {"variant": "aura", "outcome": {"status": "blocked"}})["passed"]
    assert not grade(blocked_case, _aura())["passed"]


def test_answer_text_skips_layout_keys():
    text = answer_text({"summary": "A", "sections": [{"style": "paragraph", "text": "B"}], "mode": "data"})
    assert "a" in text and "b" in text and "paragraph" not in text and "data" not in text


CALLS = [
    {"purpose": "router", "prompt_tokens": 500, "cached_prompt_tokens": 0, "completion_tokens": 100},
    {"purpose": "agent", "prompt_tokens": 1000, "cached_prompt_tokens": 400, "completion_tokens": 1000},
]


def test_token_cost_math_uses_cached_rate():
    # fresh input 1,100 x $0.33 + cached 400 x $0.165 + output 1,100 x $0.71, per million
    expected = (1100 * 0.33 + 400 * 0.165 + 1100 * 0.71) / 1e6
    assert costs.groq_cost_usd(CALLS, PRICING) == pytest.approx(expected)
    assert costs.calls_cost_usd(CALLS, 2.0, 8.0) == pytest.approx((1500 * 2 + 1100 * 8) / 1e6)
    assert costs.token_totals(CALLS)["total"] == 2600
    assert costs.by_purpose(CALLS) == {"router": 600, "agent": 2000}


def test_selfhost_and_copilot_math():
    scenario = {"tokens_per_s_per_gpu": 1000, "utilization": 0.5}
    gpu_usd = PRICING["self_host"]["gpu_hourly_inr"] / PRICING["fx"]["usd_inr"]
    assert costs.selfhost_cost_per_m_usd(scenario, PRICING) == pytest.approx(gpu_usd / 1_800_000 * 1e6)
    assert costs.selfhost_capacity_queries(scenario, 1000, PRICING) == pytest.approx(1000 * 3600 * 730 * 0.5 / 1000)
    assert costs.copilot_studio_per_query_usd(PRICING) == pytest.approx(0.02)
    assert costs.copilot_studio_per_query_usd(PRICING, tenant_graph=True) == pytest.approx(0.12)
    assert costs.m365_per_query_usd(PRICING) == pytest.approx(30 / 210)
    assert costs.breakeven_seats(PRICING) == pytest.approx(gpu_usd * 730 / 30)
    assert costs.to_inr(1, PRICING) == PRICING["fx"]["usd_inr"]


def test_pacer_waits_only_when_the_window_would_overflow():
    now = [0.0]
    slept = []
    pacer = TokenPacer(8000, clock=lambda: now[0], sleep=lambda s: (slept.append(s), now.__setitem__(0, now[0] + s)))
    pacer.wait_for(4000)
    pacer.record(5000)
    pacer.wait_for(2000)
    assert slept == []
    pacer.record(2000)
    now[0] = 10
    pacer.wait_for(4000)  # 7,000 used + 4,000 > 8,000: wait until the first entry ages out
    assert slept and now[0] >= 60


def test_baseline_sample_is_stratified_and_skips_blocked():
    cases = [Case(id=f"{cat}{i}", category=cat, query="q") for cat in "abc" for i in range(3)]
    cases.append(Case(id="blk", category="d", query="q", expected_outcome="blocked"))
    picked = select_baseline(cases, "4")
    assert len(picked) == 4 and {"a0", "b0", "c0"} <= picked and "blk" not in picked
    assert select_baseline(cases, "none") == set() and len(select_baseline(cases, "all")) == 10


def test_report_builds_from_saved_results(tmp_path):
    from evals.report import build, inr
    cases = load_cases(ROOT / "evals" / "golden.csv")[:2]
    run = {"model": "openai/gpt-oss-120b", "baseline": "all", "max_revisions": 1, "started_at": "2026-12-04T10:00:00",
           "cases": [{"id": c.id, "query": c.query, "category": c.category} for c in cases]}
    (tmp_path / "run.json").write_text(json.dumps(run), encoding="utf-8")
    records = []
    for c in cases:
        for variant, calls in (("aura", CALLS), ("generalist", [{"purpose": "generalist", "prompt_tokens": 3000, "completion_tokens": 4000}])):
            records.append({"case_id": c.id, "variant": variant, "calls": calls, "latency_s": 2.0,
                            "outcome": {"status": "completed", "agents": ["finance"], "mode": "data", "depth": "brief", "response": {"summary": "x"}},
                            "grade": {"checks": {"outcome": True}, "passed": True, "missing": [], "forbidden": []}})
    (tmp_path / "results.jsonl").write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")
    html = build(tmp_path, ROOT / "evals" / "pricing.json").read_text(encoding="utf-8")
    assert "Cost per 10,000 queries" in html and "₹" in html
    assert "−63%" in html  # 2,600 vs 7,000 tokens on the same queries
    assert "Copilot Studio agent, generative answer" in html and "Self-hosting the specialized model" in html
    assert inr(1234567) == "₹12,34,567"


def test_daily_limit_stops_the_run_without_recording_the_case(tmp_path, monkeypatch):
    from app.model_capacity import ModelCapacityExceeded
    from evals import runner
    cases = [Case(id="a", category="x", query="What is EBITDA?"), Case(id="b", category="x", query="What is ROI?")]

    def fake_execute(case, variant):
        if case.id == "b":
            raise ModelCapacityExceeded(600)
        return {"status": "completed", "agents": ["finance"], "mode": "answer", "depth": "brief", "response": {"summary": "ok"}}

    monkeypatch.setattr(runner, "_execute", fake_execute)
    messages = []
    path = runner.run(cases, tmp_path, baseline="none", tpm=0, progress=messages.append)
    saved = runner.load_results(path)
    assert [r["case_id"] for r in saved] == ["a"]  # b is left for --resume
    assert any("resume" in m and "daily allowance" in m for m in messages)
