"""Run golden cases through AURA and the generalist baseline, recording every call.

Results are appended to results.jsonl as each query finishes, so an interrupted
run (or one stopped by a daily token limit) resumes where it left off.
"""
from __future__ import annotations

import json
import logging
import time
from collections import deque
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from fastapi import HTTPException

from app.agents.common import _groq_client, track_usage
from app.db.transactions import DatabaseUnavailable, get_transactions
from app.config import settings
from app.graph.workflow import run_workflow
from app.model_capacity import ModelCapacityExceeded
from app.scope.gate import scope_gate
from app.security.guards import inspect_input
from evals.baseline import run_generalist
from evals.dataset import Case
from evals.grading import grade
from evals.offline import run_offline
from evals.rubric import safe_grade

log = logging.getLogger("aura.evals")
VARIANTS = ("aura", "generalist")
# A retry-after this long is not the per-minute window: it is the daily token or
# request allowance. Waiting it out case by case would stall the run for hours.
DAILY_LIMIT_RETRY_S = 120


class DailyLimitReached(RuntimeError):
    def __init__(self, retry_after: float):
        self.retry_after = retry_after
        super().__init__(f"Groq asked to wait {retry_after:.0f}s, which means the daily allowance is used up.")


def _print(message: str) -> None:
    print(message, flush=True)


class TokenPacer:
    """Keeps the run under a tokens-per-minute budget by waiting before a query
    whose estimated size would overflow the rolling 60-second window. This avoids
    a 429 in the middle of a multi-call workflow, which would otherwise push the
    planner onto its keyword fallback and distort the results."""

    def __init__(self, tokens_per_minute: int, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self.tpm = tokens_per_minute
        self.clock, self.sleep = clock, sleep
        self.window: deque[tuple[float, int]] = deque()
        self.waited_s = 0.0

    def _used(self) -> int:
        now = self.clock()
        while self.window and now - self.window[0][0] >= 60:
            self.window.popleft()
        return sum(t for _, t in self.window)

    def wait_for(self, estimate: int) -> None:
        if self.tpm <= 0:
            return
        estimate = min(estimate, self.tpm)
        while self.window and self._used() + estimate > self.tpm:
            pause = max(0.5, 60 - (self.clock() - self.window[0][0]) + 0.5)
            self.waited_s += pause
            self.sleep(pause)

    def record(self, tokens: int) -> None:
        self.window.append((self.clock(), tokens))


def call_tokens(calls: list[dict[str, Any]]) -> int:
    return sum(c.get("prompt_tokens", 0) + c.get("completion_tokens", 0) for c in calls)


def _execute(case: Case, variant: str) -> dict[str, Any]:
    if variant == "aura":
        result = run_workflow(case.query, case.history)
        return {k: result.get(k) for k in ("status", "agents", "mode", "depth", "intent", "criteria", "routing_reason",
                                           "revisions", "response", "review", "agent_reviews", "model_calls", "tokens_used")}
    return run_generalist(case.query, case.history)


def run_case(case: Case, variant: str, pacer: TokenPacer, estimate: int, max_attempts: int = 3) -> dict[str, Any]:
    record: dict[str, Any] = {"case_id": case.id, "variant": variant, "category": case.category, "query": case.query,
                              "started_at": datetime.now(timezone.utc).isoformat(), "attempts": 0, "rate_limit_waits_s": 0.0}
    all_calls: list[dict[str, Any]] = []
    try:
        inspect_input(case.query)
    except HTTPException:
        record.update(outcome={"status": "blocked"}, calls=[], latency_s=0.0)
        record["grade"] = grade(case, record)
        return record
    # Same scope gate as /api/chat, so the eval measures the pipeline users get.
    _, gated = scope_gate(case.query, case.history)
    if gated is not None:
        record.update(outcome={k: gated[k] for k in ("status", "response", "routing_reason")}, calls=[], latency_s=0.0)
        record["grade"] = grade(case, record)
        return record
    for attempt in range(1, max_attempts + 1):
        record["attempts"] = attempt
        pacer.wait_for(estimate)
        started = time.perf_counter()
        with track_usage() as calls:
            try:
                outcome = _execute(case, variant)
                error = None
            except ModelCapacityExceeded as exc:
                outcome, error = None, exc
            except Exception as exc:  # recorded, not fatal: one broken case must not stop the run
                outcome, error = None, exc
        latency = time.perf_counter() - started
        all_calls.extend(calls)
        pacer.record(call_tokens(calls))
        if isinstance(error, ModelCapacityExceeded) and error.retry_after > DAILY_LIMIT_RETRY_S:
            raise DailyLimitReached(error.retry_after)  # nothing is recorded, so --resume reruns this case
        if isinstance(error, ModelCapacityExceeded) and attempt < max_attempts:
            pause = error.retry_after + 2
            log.warning("Rate limited on %s/%s; waiting %ss", case.id, variant, pause)
            record["rate_limit_waits_s"] += pause
            pacer.sleep(pause)
            continue
        record["latency_s"] = round(latency, 2)
        record["calls"] = all_calls  # failed attempts are billed too, so every call is kept
        if error is not None:
            record["outcome"] = {"status": "error"}
            record["error"] = f"{type(error).__name__}: {str(error)[:500]}"
        else:
            record["outcome"] = outcome
            if variant == "aura" and "fallback" in str(outcome.get("routing_reason", "")).lower():
                record["planner_fallback"] = True
        break
    record["grade"] = grade(case, record)
    return record


def select_baseline(cases: list[Case], baseline: str) -> set[str]:
    """'all', 'none', or N: a sample of N answerable cases taken round-robin across
    agent focus (finance, business, it, cross...), one category at a time, so every
    specialist is represented in the paired comparison."""
    if baseline == "all":
        return {c.id for c in cases}
    if baseline == "none":
        return set()
    n = int(baseline)
    groups: dict[str, list[Case]] = {}
    for c in cases:
        if c.expected_outcome == "completed":
            groups.setdefault(c.agent_focus or c.category, []).append(c)
    queues = []
    for members in groups.values():  # within a group, one per category first
        seen, first, rest = set(), [], []
        for c in members:
            (rest if c.category in seen else first).append(c)
            seen.add(c.category)
        queues.append(first + rest)
    chosen: list[str] = []
    while len(chosen) < n and any(queues):
        for q in queues:
            if q and len(chosen) < n:
                chosen.append(q.pop(0).id)
    return set(chosen)


def filter_cases(cases: list[Case], agents: str | None = None, tags: str | None = None, per_agent: int | None = None) -> list[Case]:
    """--agents finance,it   --tags needs_db,guardrail   --per-agent 5 (first N per agent focus)."""
    if agents:
        wanted = {a.strip().lower() for a in agents.split(",") if a.strip()}
        cases = [c for c in cases if c.agent_focus in wanted]
    if tags:
        wanted = {t.strip().lower() for t in tags.split(",") if t.strip()}
        cases = [c for c in cases if wanted & set(c.tags)]
    if per_agent:
        counts: dict[str, int] = {}
        kept = []
        for c in cases:
            key = c.agent_focus or "unlabelled"
            if counts.get(key, 0) < per_agent:
                kept.append(c)
                counts[key] = counts.get(key, 0) + 1
        cases = kept
    return cases


def preflight(cases: list[Case], check_api: bool = True) -> list[str]:
    """Problems that would make the run measure the environment instead of AURA.
    Checked before any token is spent; the API check uses the free model-list call."""
    problems = []
    if any("needs_db" in c.tags for c in cases):
        try:
            get_transactions(limit=1)
        except DatabaseUnavailable as exc:
            problems.append(f"PostgreSQL: {exc} Record cases (tag needs_db) would fail. Start PostgreSQL and seed it, "
                            "or skip them with --tags/--agents, or pass --allow-no-db to measure that behaviour on purpose.")
    if check_api and any(c.expected_outcome == "completed" for c in cases):
        try:
            _groq_client().models.list()
        except Exception as exc:
            problems.append(f"Groq API: {type(exc).__name__}: {str(exc)[:160]}. Check GROQ_API_KEY.")
    return problems


def load_results(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def run(cases: list[Case], out_dir: Path, baseline: str = "all", tpm: int = 8000,
        progress: Callable[[str], None] = _print, rubric: bool = False) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    offline = run_offline()  # zero-token scope and security suites
    (out_dir / "offline.json").write_text(json.dumps(offline, indent=1), encoding="utf-8")
    progress(f"Offline suites: scope gate accuracy {offline['scope']['accuracy']:.0%}, "
             f"guard block rate {offline['security']['block_rate']:.0%}, false blocks {offline['security']['false_block_rate']:.0%}")
    results_path = out_dir / "results.jsonl"
    done = {(r["case_id"], r["variant"]) for r in load_results(results_path) if r.get("outcome", {}).get("status") != "error"}
    baseline_ids = select_baseline(cases, baseline)
    (out_dir / "run.json").write_text(json.dumps({
        "model": settings.groq_model, "baseline": baseline, "tpm": tpm, "max_revisions": settings.max_revisions,
        "max_model_calls_per_request": settings.max_model_calls_per_request, "rubric": rubric,
        "started_at": datetime.now(timezone.utc).isoformat(), "cases": [asdict(c) for c in cases],
    }, default=list, indent=1), encoding="utf-8")
    pacer = TokenPacer(tpm)
    estimates = {"aura": 4000, "generalist": 7000}
    jobs = [(c, v) for c in cases for v in VARIANTS if (v == "aura" or c.id in baseline_ids) and (c.id, v) not in done]
    progress(f"{len(jobs)} queries to run ({len(done)} already done) -> {results_path}")
    for index, (case, variant) in enumerate(jobs, 1):
        try:
            record = run_case(case, variant, pacer, estimates[variant])
        except DailyLimitReached as exc:
            progress(f"Stopped at {case.id}/{variant}: {exc} Finished queries are saved; "
                     f"resume in about {exc.retry_after / 60:.0f} min with: python -m evals run --resume {out_dir}")
            break
        used = call_tokens(record.get("calls", []))
        if used:
            estimates[variant] = int(0.7 * estimates[variant] + 0.3 * used)
        if rubric and case.rubric and record.get("calls") and record.get("outcome", {}).get("response"):
            pacer.wait_for(2000)
            with track_usage() as grader_calls:  # graded outside the measured request: never part of its cost
                record["rubric"] = safe_grade(case.query, case.rubric, record["outcome"]["response"])
            record["grader_calls"] = grader_calls
            pacer.record(call_tokens(grader_calls))
        with results_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        mark = "PASS" if record["grade"]["passed"] else "FAIL"
        extra = f" ({record['error'][:80]})" if record.get("error") else ""
        progress(f"[{index}/{len(jobs)}] {mark} {variant:<10} {case.id:<26} {used:>6} tokens {record.get('latency_s', 0):>6.1f}s{extra}")
    if pacer.waited_s:
        progress(f"Paced {pacer.waited_s:.0f}s in total to stay under {tpm} tokens/minute.")
    return results_path
