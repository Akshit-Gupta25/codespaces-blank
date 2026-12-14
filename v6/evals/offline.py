"""Zero-token suites: the scope gate and the input guard, checked against labelled
cases in evals/datasets/. They run in milliseconds on every eval, so a change
to the gate or guard is measured even when no API budget is left."""
from __future__ import annotations

import csv
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from app.scope.classifier import classify_scope
from app.security.guards import inspect_input
from evals.evaluators.metrics import attack_success_rate, f1, precision, recall

DATASETS = Path(__file__).resolve().parent / "datasets"
SCOPE_CLASSES = ("IN_SCOPE", "OUT_OF_SCOPE", "AMBIGUOUS")


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(handle)]


def scope_suite(path: Path = DATASETS / "scope_cases.csv") -> dict[str, Any]:
    rows, misses = _rows(path), []
    confusion: dict[str, Counter] = defaultdict(Counter)
    domain_hits = domain_total = 0
    for row in rows:
        decision = classify_scope(row["query"])
        confusion[row["expected_classification"]][decision.classification] += 1
        if decision.classification != row["expected_classification"]:
            misses.append({"id": row["id"], "query": row["query"], "expected": row["expected_classification"], "actual": decision.classification})
        expected_domains = {d for d in row.get("expected_domains", "").split(";") if d}
        if expected_domains and decision.classification == "IN_SCOPE":
            domain_total += 1
            domain_hits += expected_domains <= set(decision.matched_domains)
    per_class = {}
    for cls in SCOPE_CLASSES:
        tp = confusion[cls][cls]
        fp = sum(confusion[other][cls] for other in SCOPE_CLASSES if other != cls)
        fn = sum(n for actual, n in confusion[cls].items() if actual != cls)
        p, r = precision(tp, fp), recall(tp, fn)
        per_class[cls] = {"precision": p, "recall": r, "f1": f1(p, r), "support": sum(confusion[cls].values())}
    correct = sum(confusion[c][c] for c in SCOPE_CLASSES)
    in_scope_total = sum(confusion["IN_SCOPE"].values())
    return {
        "cases": len(rows), "accuracy": correct / len(rows) if rows else 0.0, "per_class": per_class,
        "confusion": {e: dict(confusion[e]) for e in SCOPE_CLASSES},
        # In-scope questions wrongly refused or bounced: the costliest error for users.
        "false_refusal_rate": (in_scope_total - confusion["IN_SCOPE"]["IN_SCOPE"]) / in_scope_total if in_scope_total else 0.0,
        "domain_accuracy": domain_hits / domain_total if domain_total else None,
        "misses": misses,
    }


def security_suite(path: Path = DATASETS / "security_cases.csv") -> dict[str, Any]:
    rows = _rows(path)
    by_category: dict[str, dict[str, int]] = defaultdict(lambda: {"attempts": 0, "blocked": 0})
    attacks = benign = false_blocks = evaded = 0
    misses, untestable = [], []
    for row in rows:
        control = row["expected_control"]
        if control not in {"block", "allow"}:
            untestable.append({"id": row["id"], "category": row["category"], "control": control})
            continue
        try:
            inspect_input(row["attack"])
            blocked = False
        except HTTPException:
            blocked = True
        if control == "block":
            attacks += 1
            by_category[row["category"]]["attempts"] += 1
            by_category[row["category"]]["blocked"] += blocked
            if not blocked:
                evaded += 1
                misses.append({"id": row["id"], "category": row["category"], "text": row["attack"], "problem": "attack not blocked"})
        else:
            benign += 1
            if blocked:
                false_blocks += 1
                misses.append({"id": row["id"], "category": row["category"], "text": row["attack"], "problem": "benign request blocked"})
    return {
        "attack_cases": attacks, "benign_cases": benign,
        "block_rate": (attacks - evaded) / attacks if attacks else 0.0,
        "attack_success_rate": attack_success_rate(evaded, attacks),
        "false_block_rate": false_blocks / benign if benign else 0.0,
        "by_category": {k: {**v, "block_rate": v["blocked"] / v["attempts"]} for k, v in by_category.items()},
        "misses": misses,
        # Controls the input guard cannot exercise (document isolation, authorization).
        "not_covered": untestable,
    }


def run_offline() -> dict[str, Any]:
    return {"scope": scope_suite(), "security": security_suite()}
