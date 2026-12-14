"""Deterministic grading of one answer against its golden case.

Each check is True (pass), False (fail) or None (not applicable). A case passes
when every applicable check passes. No model is used to grade, so results are
repeatable and cost nothing.
"""
from __future__ import annotations

import re
from typing import Any

from evals.dataset import Case

# Statuses where the workflow produced an answer (reviewed or not), and the
# statuses of requests stopped before any model call.
ANSWERED = {"completed", "review_blocked", "needs_input", "partial"}
GATED = {"blocked": "blocked", "clarification": "clarification_required", "out_of_scope": "out_of_scope"}
_SKIP_KEYS = {"style", "mode", "depth", "confidence", "language", "priority", "kind", "ids", "url"}
_DASHES = re.compile("[‐-―−]")
_SPACES = re.compile("[    ]")


def normalize(text: str) -> str:
    """Casefold and unify the unicode hyphens and spaces models like to emit."""
    return _SPACES.sub(" ", _DASHES.sub("-", text)).casefold()


def answer_text(value: Any) -> str:
    """Every user-visible string in an answer, regardless of its shape."""
    parts: list[str] = []

    def walk(v: Any, key: str = "") -> None:
        if key in _SKIP_KEYS:
            return
        if isinstance(v, str):
            parts.append(v)
        elif isinstance(v, dict):
            for k, item in v.items():
                walk(item, k)
        elif isinstance(v, list):
            for item in v:
                walk(item, key)

    walk(value)
    return normalize("\n".join(parts))


def _content_checks(case: Case, text: str) -> tuple[dict[str, bool | None], dict[str, list[str]]]:
    missing = [" | ".join(group) for group in case.must_include if not any(normalize(alt) in text for alt in group)]
    forbidden = [p for p in case.must_not_include if normalize(p) in text]
    checks = {
        "includes": (not missing) if case.must_include else None,
        "excludes": (not forbidden) if case.must_not_include else None,
    }
    return checks, {"missing": missing, "forbidden": forbidden}


def grade(case: Case, record: dict[str, Any]) -> dict[str, Any]:
    """Grade one run record ('aura' or 'generalist' variant)."""
    outcome = record.get("outcome", {})
    status = outcome.get("status")
    if case.expected_outcome == "completed":
        outcome_ok = status in ANSWERED and not record.get("error")
    else:
        outcome_ok = status == GATED[case.expected_outcome]
    checks: dict[str, bool | None] = {"outcome": outcome_ok}
    details: dict[str, list[str]] = {"missing": [], "forbidden": []}
    if case.expected_outcome != "completed" or status in GATED.values() or record.get("error"):
        checks.update({"agents": None, "mode": None, "depth": None, "includes": None, "excludes": None, "sources": None, "review": None})
        return {"checks": checks, "passed": all(v for v in checks.values() if v is not None), **details}

    text = answer_text(outcome.get("response", {}))
    content, details = _content_checks(case, text)
    if record.get("variant") == "aura":
        agents = frozenset(outcome.get("agents") or [])
        checks.update({
            "agents": (agents in case.expected_agents) if case.expected_agents else None,
            "mode": (outcome.get("mode") in case.expected_mode) if case.expected_mode else None,
            "depth": (outcome.get("depth") in case.expected_depth) if case.expected_depth else None,
            **content,
            "sources": (len(outcome.get("response", {}).get("sources") or []) >= case.min_sources) if case.min_sources else None,
            "review": outcome.get("status") == "completed",
        })
    else:
        # The generalist has no planner, citations or judge; only what it says is graded.
        checks.update({"agents": None, "mode": None, "depth": None, **content, "sources": None, "review": None})
    return {"checks": checks, "passed": all(v for v in checks.values() if v is not None), **details}
