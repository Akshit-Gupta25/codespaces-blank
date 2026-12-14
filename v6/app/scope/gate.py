"""Pre-orchestration scope gate, shared by the API and the evaluation runner so
both see exactly the same behaviour."""
from __future__ import annotations

from typing import Any

from app.scope.classifier import classify_scope, decision_dict

OUT_OF_SCOPE_SUMMARY = ("I can help with organizational and technical questions related to Business, Finance, and IT. "
                        "This request is outside AURA's supported scope.")
SUPPORTED_SCOPE = ["Business strategy, operations, dealers, customers and processes",
                   "Finance, budgets, transactions and cost analysis",
                   "IT, software, data, cybersecurity and system architecture"]


def scope_gate(message: str, history: list[dict[str, str]] | None = None) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Return (scope decision, response). The response is None when the request is
    in scope; otherwise it is the complete API result, produced without any model call."""
    scope = classify_scope(message, history or [])
    decision = decision_dict(scope)
    if scope.classification not in {"OUT_OF_SCOPE", "AMBIGUOUS"}:
        return decision, None
    outside = scope.classification == "OUT_OF_SCOPE"
    response = {
        "summary": OUT_OF_SCOPE_SUMMARY if outside else "Could you clarify how this request relates to Business, Finance, or IT?",
        # Sections use "items", the key the response renderer reads.
        "sections": [{"heading": "Supported scope", "style": "bullets", "items": SUPPORTED_SCOPE}] if outside else [],
        "confidence": "high" if outside else "low",
        "follow_up": "Please ask a question related to one of these areas." if outside else "Please add the organizational or technical context.",
        "sources": [],
    }
    return decision, {
        "agents": [], "mode": "answer", "depth": "brief", "routing_reason": scope.reason,
        "intent": message, "criteria": [], "status": "out_of_scope" if outside else "clarification_required",
        "scope": decision, "response": response,
        "review": {"approved": True, "issues": []}, "agent_reviews": {}, "revisions": {}, "model_calls": 0, "tokens_used": 0,
        "retrieved_documents": [], "web_research": {"enabled": False, "note": "", "results_fetched": 0},
    }
