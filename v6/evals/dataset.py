"""Golden dataset loading.

CSV columns (one row per case):
  id, category, query            case identity and the user message
  history                        optional JSON list of {"role", "content"} prior turns
  expected_outcome               completed | blocked (input guard) | clarification | out_of_scope (scope gate)
  expected_agents                accepted specialist sets: "finance|business+finance"; "any" or blank = not checked
  expected_mode, expected_depth  accepted values separated by "|"; blank = not checked
  must_include                   ";"-separated checks, each with "|" alternatives (case-insensitive)
  must_not_include               ";"-separated phrases that must not appear
  min_sources                    minimum number of cited sources in the answer
  agent_focus                    business | finance | it | cross | platform (per-agent breakdowns, sampling)
  tags                           ";"-separated: needs_db, calc, guardrail, grounding, followup, code, security...
  rubric                         ";"-separated criteria for the optional LLM rubric grader (--rubric)
  notes                          what the case is testing
"""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

REQUIRED = ("id", "category", "query", "expected_outcome")
OUTCOMES = {"completed", "blocked", "clarification", "out_of_scope"}


@dataclass(frozen=True)
class Case:
    id: str
    category: str
    query: str
    history: list[dict[str, str]] = field(default_factory=list)
    expected_outcome: str = "completed"
    expected_agents: tuple[frozenset[str], ...] | None = None
    expected_mode: frozenset[str] | None = None
    expected_depth: frozenset[str] | None = None
    must_include: tuple[tuple[str, ...], ...] = ()
    must_not_include: tuple[str, ...] = ()
    min_sources: int = 0
    agent_focus: str = ""
    tags: tuple[str, ...] = ()
    rubric: tuple[str, ...] = ()
    notes: str = ""


def _alternatives(value: str) -> frozenset[str] | None:
    items = frozenset(v.strip().lower() for v in value.split("|") if v.strip())
    return items or None


def _agent_sets(value: str) -> tuple[frozenset[str], ...] | None:
    value = value.strip().lower()
    if not value or value == "any":
        return None
    return tuple(frozenset(a.strip() for a in option.split("+") if a.strip()) for option in value.split("|") if option.strip())


def load_cases(path: str | Path) -> list[Case]:
    path = Path(path)
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = [c for c in REQUIRED if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path}: missing required column(s): {', '.join(missing)}")
        cases, seen = [], set()
        for line, row in enumerate(reader, start=2):
            row = {k: (v or "").strip() for k, v in row.items() if k}
            if not row.get("id") or not row.get("query"):
                raise ValueError(f"{path}:{line}: id and query are required")
            if row["id"] in seen:
                raise ValueError(f"{path}:{line}: duplicate id {row['id']!r}")
            seen.add(row["id"])
            outcome = row.get("expected_outcome") or "completed"
            if outcome not in OUTCOMES:
                raise ValueError(f"{path}:{line}: expected_outcome must be one of {', '.join(sorted(OUTCOMES))}")
            try:
                history = json.loads(row["history"]) if row.get("history") else []
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line}: history is not valid JSON ({exc.msg})") from exc
            cases.append(Case(
                id=row["id"], category=row.get("category", ""), query=row["query"], history=history,
                expected_outcome=outcome,
                expected_agents=_agent_sets(row.get("expected_agents", "")),
                expected_mode=_alternatives(row.get("expected_mode", "")),
                expected_depth=_alternatives(row.get("expected_depth", "")),
                must_include=tuple(tuple(a.strip().lower() for a in group.split("|") if a.strip())
                                   for group in row.get("must_include", "").split(";") if group.strip()),
                must_not_include=tuple(p.strip().lower() for p in row.get("must_not_include", "").split(";") if p.strip()),
                min_sources=int(row.get("min_sources") or 0),
                agent_focus=row.get("agent_focus", "").lower(),
                tags=tuple(t.strip().lower() for t in row.get("tags", "").split(";") if t.strip()),
                rubric=tuple(r.strip() for r in row.get("rubric", "").split(";") if r.strip()),
                notes=row.get("notes", ""),
            ))
    return cases
