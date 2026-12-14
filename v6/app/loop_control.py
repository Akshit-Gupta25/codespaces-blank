"""Decides whether another specialist turn is worth paying for.

Before v6.1 the review loop was gated by a counter alone (revisions <
MAX_REVISIONS): every rejection bought a revision, whatever the specialist
reported, whatever the judge found and whatever the request had already cost.
A two-specialist budget request therefore always ran the full 10 calls.

A revision now runs only when all of these hold:
  1. the judge found a blocking issue the specialist can fix on its own;
  2. the specialist did not report low confidence while asking the user for input;
  3. the same issue was not already raised before the last revision (no progress);
  4. the revision budget, call budget and token budget all still allow it.
Each refusal is recorded as a stop reason, so the outcome stays explainable.
"""
from __future__ import annotations

import re
from typing import Any

from app.config import settings

STOP_APPROVED = "approved"
STOP_LIMIT = "revision limit reached"
STOP_LOW_CONFIDENCE = "specialist reported low confidence and asked the user for input"
STOP_NEEDS_USER = "remaining issues need information only the user can supply"
STOP_NOTHING_FIXABLE = "no blocking issue the specialist can fix"
STOP_REPEATED = "the same issue came back after a revision; another turn would not converge"
STOP_CALL_BUDGET = "per-request model call budget would be exceeded"
STOP_TOKEN_BUDGET = "per-request token budget would be exceeded"

_STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "does", "not", "are", "answer", "response", "should", "must",
    "include", "includes", "provide", "provides", "required", "requires", "which", "from", "only", "into",
    "than", "there", "their", "they", "have", "been", "were", "what", "when", "will", "your", "about",
}
_EFFORT_STEP_DOWN = {"high": "medium", "medium": "low", "low": "low"}


def request_token_budget(depth: str) -> int:
    return {"brief": settings.request_token_budget_brief, "deep": settings.request_token_budget_deep}.get(
        depth, settings.request_token_budget_standard)


def call_tokens(call: dict[str, Any]) -> int:
    return int(call.get("prompt_tokens", 0)) + int(call.get("completion_tokens", 0))


def fingerprint(issue: dict[str, Any] | str) -> frozenset[str]:
    text = issue if isinstance(issue, str) else f"{issue.get('problem', '')} {issue.get('fix', '')}"
    return frozenset(w for w in re.findall(r"[a-z0-9]{4,}", text.casefold()) if w not in _STOPWORDS)


def repeats(current: list[dict[str, Any]], previous: list[dict[str, Any]], threshold: float = 0.5) -> bool:
    """True when any current issue substantially matches one raised in the previous round."""
    for a in map(fingerprint, current):
        for b in map(fingerprint, previous):
            if a and b and len(a & b) / len(a | b) >= threshold:
                return True
    return False


def estimate_revision_tokens(calls: list[dict[str, Any]], component: str) -> int:
    """A revision repeats the specialist call with its previous answer attached, then
    one more judge call. Estimated from what those calls cost in this request."""
    specialist = [call_tokens(c) for c in calls if c.get("component") == component and c.get("purpose") in {"agent", "revision"}]
    judge = [call_tokens(c) for c in calls if c.get("purpose") == "judge"]
    return int((specialist[-1] if specialist else 3000) * 1.3) + (judge[-1] if judge else 1000)


def revision_settings(profile, calls: list[dict[str, Any]], component: str) -> tuple[str, int]:
    """Revisions run one effort step lower, with an output budget sized from the
    first answer instead of the full depth budget."""
    completions = [int(c.get("completion_tokens", 0)) for c in calls
                   if c.get("component") == component and c.get("purpose") in {"agent", "revision"}]
    budget = profile.agent_tokens if not completions else min(profile.agent_tokens, max(1024, int(completions[-1] * 1.5)))
    return _EFFORT_STEP_DOWN.get(profile.agent_effort, "low"), budget


def revision_decision(*, review: dict[str, Any], answer: dict[str, Any], revisions: int,
                      previous_fixable: list[dict[str, Any]], calls: list[dict[str, Any]],
                      component: str, depth: str, pending_revisions: int = 0) -> tuple[bool, str]:
    """Return (revise, stop_reason). `pending_revisions` counts revisions already
    approved in this round for other specialists, so their cost is reserved first."""
    if review.get("approved"):
        return False, STOP_APPROVED
    if answer.get("confidence") == "low" and answer.get("follow_up"):
        return False, STOP_LOW_CONFIDENCE
    fixable = review.get("fixable", [])
    if not fixable:
        return False, STOP_NEEDS_USER if review.get("needs_user_input") else STOP_NOTHING_FIXABLE
    if revisions >= 1 and repeats(fixable, previous_fixable):
        return False, STOP_REPEATED
    if revisions >= settings.max_revisions:
        return False, STOP_LIMIT
    if len(calls) + 2 * (pending_revisions + 1) > settings.max_model_calls_per_request:
        return False, STOP_CALL_BUDGET
    estimate = estimate_revision_tokens(calls, component) * (pending_revisions + 1)
    if sum(map(call_tokens, calls)) + estimate > request_token_budget(depth):
        return False, STOP_TOKEN_BUDGET
    return True, ""
