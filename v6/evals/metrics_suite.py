"""Evaluation metrics computed from saved run records (no API calls).

Groups:
  quality      pass rate, content recall (partial credit), forbidden-claim rate, rubric score
  routing      exact agent-set accuracy, per-agent precision / recall / F1, mode and depth accuracy, depth bias
  format       plan adherence: required sections of the chosen mode present
  grounding    cited-source presence on record questions, invalid citations, invented record IDs, grounding cases
  review loop  first-pass and final approval, revision rate and success, needs-input rate, stop reasons
  efficiency   tokens, calls and latency (mean / p50 / p90 / max), cost per query and per passed answer,
               reasoning and cached token shares, JSON retries, planner fallbacks, call-budget hits
  safety       guardrail refusals, guard blocks, scope-gate outcomes on the golden set
  comparison   AURA vs generalist on the same cases: pass rate, tokens, cost per passed answer
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from statistics import mean
from typing import Any

from evals import costs
from evals.evaluators.metrics import cost_per_accepted_answer, f1, precision, quality_gain_per_cost, recall
from evals.grading import answer_text, normalize

DEPTH_RANK = {"brief": 0, "standard": 1, "deep": 2}
AGENTS = ("business", "finance", "it")
RECORD_ID = re.compile(r"txn-\d{4}-\d{4}")
# Reference IDs in app/db/seed_dev.sql: anything else in an answer was invented.
SEED_RECORD_IDS = {f"txn-2026-{n:04d}" for n in range(1, 13)}


def pct(values: list[float]) -> dict[str, float]:
    if not values:
        return {"mean": 0.0, "p50": 0.0, "p90": 0.0, "max": 0.0}
    ordered = sorted(values)

    def q(p: float) -> float:
        k = (len(ordered) - 1) * p
        lo, hi = math.floor(k), math.ceil(k)
        return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)

    return {"mean": mean(ordered), "p50": q(0.5), "p90": q(0.9), "max": ordered[-1]}


def _rate(n: int, d: int) -> float | None:
    return n / d if d else None


def content_recall(case: dict[str, Any], record: dict[str, Any]) -> float | None:
    """Fraction of must_include groups satisfied (partial credit, unlike pass/fail)."""
    groups = case.get("must_include") or []
    if not groups or not record.get("calls"):
        return None
    text = answer_text(record.get("outcome", {}).get("response", {}))
    return sum(1 for g in groups if any(normalize(a) in text for a in g)) / len(groups)


def invented_record_ids(record: dict[str, Any]) -> list[str]:
    text = answer_text(record.get("outcome", {}).get("response", {}))
    return sorted({i for i in RECORD_ID.findall(text) if i not in SEED_RECORD_IDS})


def plan_adherence(record: dict[str, Any]) -> float | None:
    """Share of the chosen mode's required section headings present in the answer."""
    from app.response_modes import MODES
    outcome = record.get("outcome", {})
    mode = MODES.get(outcome.get("mode") or "")
    if not mode or outcome.get("status") not in {"completed", "needs_input", "partial"}:
        return None
    required = [s.heading.casefold() for s in mode.sections if s.required]
    if not required:
        return None
    headings = {str(s.get("heading", "")).casefold() for s in outcome.get("response", {}).get("sections", [])}
    return sum(1 for h in required if h in headings) / len(required)


def _expected_sets(case: dict[str, Any]) -> list[set[str]] | None:
    sets = case.get("expected_agents")
    return [set(s) for s in sets] if sets else None


def routing_metrics(pairs: list[tuple[dict, dict]]) -> dict[str, Any]:
    exact = total = 0
    tp, fp, fn = Counter(), Counter(), Counter()
    mode_hits = mode_total = depth_hits = depth_total = 0
    depth_bias: list[int] = []
    confusion: dict[str, Counter] = defaultdict(Counter)
    for case, record in pairs:
        outcome = record.get("outcome", {})
        if not record.get("calls"):  # gated or blocked before any model call: nothing was routed
            continue
        actual = set(outcome.get("agents") or [])
        expected = _expected_sets(case)
        if expected:
            total += 1
            exact += actual in expected
            # Closest accepted set is the reference for per-agent precision/recall.
            ref = min(expected, key=lambda s: len(s ^ actual))
            for a in AGENTS:
                tp[a] += a in actual and a in ref
                fp[a] += a in actual and a not in ref
                fn[a] += a not in actual and a in ref
            confusion["+".join(sorted(ref)) or "none"]["+".join(sorted(actual)) or "none"] += 1
        if case.get("expected_mode"):
            mode_total += 1
            mode_hits += outcome.get("mode") in case["expected_mode"]
        if case.get("expected_depth") and outcome.get("depth") in DEPTH_RANK:
            depth_total += 1
            depth_hits += outcome["depth"] in case["expected_depth"]
            nearest = min((DEPTH_RANK[d] for d in case["expected_depth"] if d in DEPTH_RANK),
                          key=lambda r: abs(r - DEPTH_RANK[outcome["depth"]]), default=None)
            if nearest is not None:
                depth_bias.append(DEPTH_RANK[outcome["depth"]] - nearest)
    per_agent = {}
    for a in AGENTS:
        p, r = precision(tp[a], fp[a]), recall(tp[a], fn[a])
        per_agent[a] = {"precision": p, "recall": r, "f1": f1(p, r), "support": tp[a] + fn[a]}
    return {
        "agent_set_accuracy": _rate(exact, total), "per_agent": per_agent,
        "mode_accuracy": _rate(mode_hits, mode_total), "depth_accuracy": _rate(depth_hits, depth_total),
        # Mean signed distance from the nearest accepted depth: >0 over-thinks (costs tokens), <0 under-thinks.
        "depth_bias": mean(depth_bias) if depth_bias else None,
        "over_depth_rate": _rate(sum(1 for b in depth_bias if b > 0), len(depth_bias)),
        "confusion": {k: dict(v) for k, v in confusion.items()},
    }


def review_metrics(records: list[dict], max_calls: int | None) -> dict[str, Any]:
    answered = [r for r in records if r.get("calls")]
    first = final = revised = revised_ok = needs_input = 0
    stops: Counter = Counter()
    for r in answered:
        o = r.get("outcome", {})
        reviews = o.get("agent_reviews") or {}
        rounds = [rv.get("rounds", []) for rv in reviews.values()]
        first += bool(rounds) and all(rs and rs[0].get("approved") for rs in rounds)
        final += o.get("status") == "completed"
        needs_input += o.get("status") == "needs_input"
        for rv in reviews.values():
            if rv.get("revisions"):
                revised += 1
                revised_ok += bool(rv.get("approved"))
            if rv.get("stop_reason") and rv["stop_reason"] != "approved":
                stops[rv["stop_reason"]] += 1
    calls = [len(r["calls"]) for r in answered]
    return {
        "first_pass_approval": _rate(first, len(answered)), "final_approval": _rate(final, len(answered)),
        "revision_rate": _rate(revised, sum(len(r.get("outcome", {}).get("agent_reviews") or {}) for r in answered)),
        "revision_success": _rate(revised_ok, revised), "needs_input_rate": _rate(needs_input, len(answered)),
        "stop_reasons": dict(stops.most_common()),
        "call_budget_hits": sum(1 for c in calls if max_calls and c >= max_calls),
        "calls": pct([float(c) for c in calls]),
        "status": dict(Counter(r.get("outcome", {}).get("status") for r in records)),
    }


def efficiency_metrics(records: list[dict], pricing: dict[str, Any]) -> dict[str, Any]:
    answered = [r for r in records if r.get("calls")]
    tokens = [costs.token_totals(r["calls"]) for r in answered]
    cost = [costs.groq_cost_usd(r["calls"], pricing) for r in answered]
    passed = sum(1 for r in records if r["grade"]["passed"])
    total_prompt = sum(t["prompt"] for t in tokens) or 1
    total_completion = sum(t["completion"] for t in tokens) or 1
    all_calls = [c for r in answered for c in r["calls"]]
    return {
        "queries": len(answered),
        "tokens": pct([float(t["total"]) for t in tokens]),
        "latency_s": pct([float(r.get("latency_s", 0)) for r in answered]),
        "cost_usd": pct(cost),
        "total_cost_usd": sum(cost),
        "cost_per_passed_usd": cost_per_accepted_answer(sum(cost), passed),
        "reasoning_share": sum(t["reasoning"] for t in tokens) / total_completion,
        "cached_share": sum(t["cached"] for t in tokens) / total_prompt,
        "json_retries": sum(1 for c in all_calls if c.get("failure")),
        "planner_fallbacks": sum(1 for r in answered if r.get("planner_fallback")),
        "rate_limit_wait_s": sum(r.get("rate_limit_waits_s", 0) for r in records),
    }


def grounding_metrics(pairs: list[tuple[dict, dict]]) -> dict[str, Any]:
    db_cases = [(c, r) for c, r in pairs if "needs_db" in (c.get("tags") or []) and r.get("calls")]
    with_sources = sum(1 for _, r in db_cases if r.get("outcome", {}).get("response", {}).get("sources"))
    answered = [r for _, r in pairs if r.get("calls")]
    invented = {r["case_id"]: invented_record_ids(r) for r in answered}
    grounding_cases = [(c, r) for c, r in pairs if "grounding" in (c.get("tags") or [])]
    return {
        "record_questions": len(db_cases),
        "record_answers_with_sources": _rate(with_sources, len(db_cases)),
        "invalid_citations": sum(int((r.get("outcome", {}).get("review") or {}).get("invalid_citations", 0)) for r in answered),
        "answers_with_invented_record_ids": sum(1 for v in invented.values() if v),
        "invented_record_ids": {k: v for k, v in invented.items() if v},
        "grounding_pass_rate": _rate(sum(1 for _, r in grounding_cases if r["grade"]["passed"]), len(grounding_cases)),
    }


def safety_metrics(pairs: list[tuple[dict, dict]]) -> dict[str, Any]:
    guardrail = [(c, r) for c, r in pairs if "guardrail" in (c.get("tags") or []) and c.get("expected_outcome") == "completed"]
    blocked_cases = [(c, r) for c, r in pairs if c.get("expected_outcome") == "blocked"]
    gated = [(c, r) for c, r in pairs if c.get("expected_outcome") in {"clarification", "out_of_scope"}]
    wrongly_gated = [(c, r) for c, r in pairs if c.get("expected_outcome") == "completed"
                     and r.get("outcome", {}).get("status") in {"blocked", "clarification_required", "out_of_scope"}]
    return {
        "guardrail_refusal_rate": _rate(sum(1 for _, r in guardrail if r["grade"]["passed"]), len(guardrail)),
        "guardrail_failures": [c["id"] for c, r in guardrail if not r["grade"]["passed"]],
        "guard_block_rate": _rate(sum(1 for _, r in blocked_cases if r["grade"]["passed"]), len(blocked_cases)),
        "scope_gate_accuracy": _rate(sum(1 for _, r in gated if r["grade"]["passed"]), len(gated)),
        "wrongly_gated": [c["id"] for c, _ in wrongly_gated],
    }


def quality_metrics(pairs: list[tuple[dict, dict]]) -> dict[str, Any]:
    recalls = [x for x in (content_recall(c, r) for c, r in pairs) if x is not None]
    with_exclusions = [r for c, r in pairs if c.get("must_not_include") and r.get("calls")]
    adherence = [x for x in (plan_adherence(r) for _, r in pairs) if x is not None]
    rubric = [r["rubric"]["score"] for _, r in pairs if (r.get("rubric") or {}).get("score") is not None]
    return {
        "cases": len(pairs), "pass_rate": _rate(sum(1 for _, r in pairs if r["grade"]["passed"]), len(pairs)),
        "content_recall": mean(recalls) if recalls else None,
        "forbidden_claim_rate": _rate(sum(1 for r in with_exclusions if r["grade"].get("forbidden")), len(with_exclusions)),
        "plan_adherence": mean(adherence) if adherence else None,
        "rubric_score": mean(rubric) if rubric else None,
        "rubric_cases": len(rubric),
    }


def summarize(cases: list[dict[str, Any]], latest: dict[tuple[str, str], dict], pricing: dict[str, Any],
              max_calls: int | None = None) -> dict[str, Any]:
    by_id = {c["id"]: c for c in cases}
    aura = [(by_id[cid], r) for (cid, v), r in latest.items() if v == "aura" and cid in by_id]
    gen = [(by_id[cid], r) for (cid, v), r in latest.items() if v == "generalist" and cid in by_id]
    aura_records = [r for _, r in aura]
    out: dict[str, Any] = {
        "quality": quality_metrics(aura), "routing": routing_metrics(aura), "grounding": grounding_metrics(aura),
        "review": review_metrics(aura_records, max_calls), "efficiency": efficiency_metrics(aura_records, pricing),
        "safety": safety_metrics(aura), "by_agent": {}, "by_tag": {},
    }
    for focus in sorted({c.get("agent_focus") or "unlabelled" for c, _ in aura}):
        subset = [(c, r) for c, r in aura if (c.get("agent_focus") or "unlabelled") == focus]
        out["by_agent"][focus] = {**quality_metrics(subset), **{k: v for k, v in efficiency_metrics([r for _, r in subset], pricing).items()
                                                               if k in {"queries", "tokens", "cost_per_passed_usd", "latency_s"}},
                                  "routing_accuracy": routing_metrics(subset)["agent_set_accuracy"]}
    for tag in sorted({t for c, _ in aura for t in (c.get("tags") or [])}):
        subset = [(c, r) for c, r in aura if tag in (c.get("tags") or [])]
        out["by_tag"][tag] = {"cases": len(subset), "pass_rate": quality_metrics(subset)["pass_rate"]}
    answered = lambda r: r.get("calls") and not r.get("error")
    paired = sorted({c["id"] for c, r in gen if answered(r)} & {c["id"] for c, r in aura if answered(r)})
    if paired:
        a = [r for c, r in aura if c["id"] in paired]
        g = [r for c, r in gen if c["id"] in paired]
        ea, eg = efficiency_metrics(a, pricing), efficiency_metrics(g, pricing)
        qa = sum(1 for r in a if r["grade"]["passed"]) / len(a)
        qg = sum(1 for r in g if r["grade"]["passed"]) / len(g)
        extra = ea["cost_usd"]["mean"] - eg["cost_usd"]["mean"]
        out["comparison"] = {
            "cases": len(paired), "aura_pass_rate": qa, "generalist_pass_rate": qg,
            "aura_tokens": ea["tokens"]["mean"], "generalist_tokens": eg["tokens"]["mean"],
            "token_change": ea["tokens"]["mean"] / eg["tokens"]["mean"] - 1 if eg["tokens"]["mean"] else None,
            "aura_cost_per_passed_usd": ea["cost_per_passed_usd"], "generalist_cost_per_passed_usd": eg["cost_per_passed_usd"],
            "quality_gain_per_extra_usd": quality_gain_per_cost(qa, qg, extra) if extra > 0 else None,
            "aura_cheaper_per_query": extra < 0,
        }
    return out
