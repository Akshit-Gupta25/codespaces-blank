"""Cost model. Pure functions over measured calls and pricing.json.

Token costs come from the tokens Groq reported for each call. The same token
counts are re-priced at Azure OpenAI rates to show what the architectures would
cost on Copilot-class models. Copilot itself is priced the way Microsoft bills
it: per credit (Copilot Studio) or per seat (Microsoft 365 Copilot).
"""
from __future__ import annotations

import json
from pathlib import Path
from statistics import mean
from typing import Any

PER_10K = 10_000


def load_pricing(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def to_inr(usd: float, pricing: dict[str, Any]) -> float:
    return usd * pricing["fx"]["usd_inr"]


def token_totals(calls: list[dict[str, Any]]) -> dict[str, int]:
    prompt = sum(c.get("prompt_tokens", 0) for c in calls)
    cached = sum(c.get("cached_prompt_tokens", 0) for c in calls)
    completion = sum(c.get("completion_tokens", 0) for c in calls)
    reasoning = sum(c.get("reasoning_tokens", 0) for c in calls)
    return {"prompt": prompt, "cached": cached, "completion": completion, "reasoning": reasoning, "total": prompt + completion}


def calls_cost_usd(calls: list[dict[str, Any]], input_per_m: float, output_per_m: float, cached_input_per_m: float | None = None) -> float:
    """Price calls at per-million-token rates; cached input uses its own rate when known."""
    cached_rate = input_per_m if cached_input_per_m is None else cached_input_per_m
    total = 0.0
    for c in calls:
        cached = c.get("cached_prompt_tokens", 0)
        fresh = c.get("prompt_tokens", 0) - cached
        total += fresh * input_per_m + cached * cached_rate + c.get("completion_tokens", 0) * output_per_m
    return total / 1_000_000


def groq_cost_usd(calls: list[dict[str, Any]], pricing: dict[str, Any]) -> float:
    g = pricing["groq"]
    return calls_cost_usd(calls, g["input_per_m"], g["output_per_m"], g.get("cached_input_per_m"))


def by_purpose(calls: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in calls:
        out[c.get("purpose", "other")] = out.get(c.get("purpose", "other"), 0) + c.get("prompt_tokens", 0) + c.get("completion_tokens", 0)
    return out


# --- self-hosting -----------------------------------------------------------

def gpu_hour_usd(pricing: dict[str, Any]) -> float:
    return pricing["self_host"]["gpu_hourly_inr"] / pricing["fx"]["usd_inr"]


def selfhost_cost_per_m_usd(scenario: dict[str, Any], pricing: dict[str, Any]) -> float:
    """Cost of one million tokens on a GPU billed by the hour, at the scenario's
    sustained throughput and utilization."""
    tokens_per_hour = scenario["tokens_per_s_per_gpu"] * 3600 * scenario["utilization"]
    return gpu_hour_usd(pricing) / tokens_per_hour * 1_000_000


def selfhost_monthly_usd(pricing: dict[str, Any]) -> float:
    s = pricing["self_host"]
    return gpu_hour_usd(pricing) * s["gpus"] * s["hours_per_month"] + s.get("monthly_ops_overhead_usd", 0)


def selfhost_capacity_queries(scenario: dict[str, Any], tokens_per_query: float, pricing: dict[str, Any]) -> float:
    s = pricing["self_host"]
    tokens = scenario["tokens_per_s_per_gpu"] * s["gpus"] * 3600 * s["hours_per_month"] * scenario["utilization"]
    return tokens / tokens_per_query if tokens_per_query else 0.0


# --- Microsoft Copilot --------------------------------------------------------

def copilot_studio_per_query_usd(pricing: dict[str, Any], tenant_graph: bool = False) -> float:
    cs = pricing["copilot_studio"]
    credits = cs["credits_generative_answer"] + (cs["credits_tenant_graph_grounding"] if tenant_graph else 0)
    return credits * cs["usd_per_credit"]


def m365_per_query_usd(pricing: dict[str, Any]) -> float:
    m = pricing["m365_copilot"]
    return m["usd_per_user_month"] / m["queries_per_user_month"]


def breakeven_seats(pricing: dict[str, Any]) -> float:
    """Microsoft 365 Copilot seats whose licence cost equals one always-on self-hosted deployment."""
    return selfhost_monthly_usd(pricing) / pricing["m365_copilot"]["usd_per_user_month"]


# --- aggregation ----------------------------------------------------------------

def latest_records(records: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    """Last record per (case, variant); a resumed run appends, so later wins."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for r in records:
        out[(r["case_id"], r["variant"])] = r
    return out


def variant_summary(records: list[dict[str, Any]], pricing: dict[str, Any]) -> dict[str, Any]:
    """Averages over model-executed queries (blocked queries make no model call)."""
    executed = [r for r in records if r.get("calls")]
    if not executed:
        return {"queries": 0}
    tokens = [token_totals(r["calls"]) for r in executed]
    costs = [groq_cost_usd(r["calls"], pricing) for r in executed]
    avg_prompt = mean(t["prompt"] for t in tokens)
    avg_completion = mean(t["completion"] for t in tokens)
    return {
        "queries": len(executed),
        "calls_per_query": mean(len(r["calls"]) for r in executed),
        "avg_prompt": avg_prompt,
        "avg_completion": avg_completion,
        "avg_reasoning": mean(t["reasoning"] for t in tokens),
        "avg_total": avg_prompt + avg_completion,
        "avg_cost_usd": mean(costs),
        "avg_latency_s": mean(r.get("latency_s", 0) for r in executed),
        "pass_rate": sum(1 for r in records if r["grade"]["passed"]) / len(records),
        "graded": len(records),
    }
