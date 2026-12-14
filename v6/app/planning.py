"""Request planning: which specialists, which response mode, and how deep.

Depth is the amount of work the user appears to expect. It drives reasoning
effort, output-token budgets, how much evidence is gathered and how many items a
response may contain, so a one-line question no longer pays for a deep answer.
This module has no model or framework dependencies so it can be unit-tested.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.config import settings
from app.response_modes import MODES
from app.routing import VALID_AGENTS, fallback_routes

DEPTHS = ("brief", "standard", "deep")


@dataclass(frozen=True)
class DepthProfile:
    name: str
    agent_effort: str
    agent_tokens: int
    judge_effort: str
    judge_tokens: int
    summary_sentences: str
    max_sections: int
    max_items: int
    doc_chunks: int
    web_results: int
    record_limit: int
    evidence_chars: int


def _deep_effort() -> str:
    effort = settings.groq_reasoning_effort.lower()
    return effort if effort in {"low", "medium", "high"} else "high"


def depth_profile(depth: str) -> DepthProfile:
    if depth == "brief":
        return DepthProfile("brief", "low", settings.groq_agent_tokens_brief, "low", settings.groq_judge_tokens_brief,
                            "1-2 sentences", 2, 3, 3, 3, 10, 6000)
    if depth == "deep":
        return DepthProfile("deep", _deep_effort(), settings.groq_agent_max_completion_tokens, "medium",
                            settings.groq_judge_max_completion_tokens, "3-5 sentences", 6, 8, 8, 6, 30, 20000)
    return DepthProfile("standard", "medium", settings.groq_agent_tokens_standard, "low", settings.groq_judge_tokens_standard,
                        "2-3 sentences", 4, 5, 5, 5, 20, 12000)


_BRIEF_CUES = re.compile(r"\b(briefly|brief|quick(ly)?|short answer|in short|tl;?dr|one line|one sentence|in a sentence|just tell me|yes or no)\b")
_DEEP_CUES = re.compile(r"\b(in detail|detailed|in depth|in-depth|deep dive|thorough(ly)?|comprehensive|exhaustive|step by step|step-by-step|end to end|end-to-end|full plan|complete plan|walk me through)\b")


def explicit_depth(text: str) -> str | None:
    """Depth the user asked for in words. It overrides the model's estimate."""
    q = text.casefold()
    if _DEEP_CUES.search(q):
        return "deep"
    if _BRIEF_CUES.search(q):
        return "brief"
    return None


def fallback_depth(text: str) -> str:
    cue = explicit_depth(text)
    if cue:
        return cue
    looks_like_code = "```" in text or "Traceback" in text or text.count("\n") > 15
    if len(text) > 1500 or looks_like_code:
        return "deep" if len(text) > 4000 else "standard"
    words = len(text.split())
    questions = text.count("?")
    if words <= 10 and questions <= 1:
        return "brief"
    return "standard"


_MODE_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("troubleshoot", ("traceback", "stack trace", "exception", "error", "bug", "not working", "failing", "fails", "broken", "crash", "debug", "outage", "incident")),
    ("compare", (" vs ", " vs.", "versus", "compare", "comparison", "which is better", "pros and cons", "trade-off", "tradeoff", "options for")),
    ("data", ("transaction", "records", "how many", "total", "list all", "show me", "retrieve", "what does the data", "in the document", "according to", "figures", "breakdown")),
    ("plan", ("plan", "roadmap", "budget for", "design a", "architecture for", "strategy for", "rollout", "implementation plan", "prepare a")),
    ("advisory", ("improve", "should we", "should i", "recommend", "advice", "advise", "how can we", "how do we", "how to fix", "problem", "issue", "reduce", "increase")),
    ("explain", ("explain", "what is", "what are", "how does", "how do", "why does", "why is", "difference between", "teach", "understand")),
)


def fallback_mode(text: str) -> str:
    q = f" {text.casefold()} "
    for mode, terms in _MODE_RULES:
        if any(term in q for term in terms):
            return mode
    return "answer"


def finalize_plan(raw: dict | None, query: str) -> dict:
    """Validate a router result, filling any missing or invalid field locally."""
    raw = raw if isinstance(raw, dict) else {}
    agents = raw.get("agents", [])
    if isinstance(agents, str):
        agents = [agents]
    agents = list(dict.fromkeys(a for a in agents if isinstance(a, str) and a in VALID_AGENTS))
    if not agents:
        agents = fallback_routes(query)
    mode = raw.get("mode") if raw.get("mode") in MODES else fallback_mode(query)
    depth = raw.get("depth") if raw.get("depth") in DEPTHS else fallback_depth(query)
    depth = explicit_depth(query) or depth
    reason = str(raw.get("reason") or "Planned from the current request and conversation context.")[:300]
    # Intent and criteria ground the run: the specialist aims at them and the
    # judge checks the answer against them.
    intent = str(raw.get("intent") or "").strip()[:300] or query.strip()[:300]
    criteria = raw.get("criteria") or []
    if isinstance(criteria, str):
        criteria = [criteria]
    criteria = [str(c).strip()[:200] for c in criteria if isinstance(c, (str, int, float)) and str(c).strip()][:3]
    return {"agents": agents, "mode": mode, "depth": depth, "reason": reason, "intent": intent, "criteria": criteria}
