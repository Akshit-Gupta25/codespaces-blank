"""Centralized Groq invocation tuned for GPT-OSS reasoning models."""
from __future__ import annotations
from app.response_schema import as_json_object

import logging
import threading
from typing import Any
from app.config import settings
from app.model_capacity import ModelCallLimiter, ModelCapacityExceeded
from app.security.guards import redact_secrets
from app.tls import _enabled as _truststore_enabled  # initialize OS trust store before HTTP clients

logger = logging.getLogger(__name__)

class AgentUnavailable(RuntimeError):
    pass

class ModelOutputTruncated(RuntimeError):
    """The provider stopped because the completion-token budget was exhausted."""

model_limiter = ModelCallLimiter(
    max_concurrent=settings.model_max_concurrent,
    requests_per_minute=settings.model_requests_per_minute,
    wait_seconds=settings.model_queue_wait_seconds,
)
_client = None
_client_lock = threading.Lock()


def _groq_client() -> Any:
    global _client
    if not settings.groq_api_key:
        raise AgentUnavailable("GROQ_API_KEY is not configured. Add it to .env.")
    if _client is None:
        with _client_lock:
            if _client is None:
                from groq import Groq  # imported lazily so offline/unit-test imports work
                _client = Groq(
                    api_key=settings.groq_api_key,
                    timeout=settings.groq_timeout_seconds,
                    max_retries=2,
                )
    return _client


def _profile(purpose: str) -> tuple[str, int, float]:
    """Return reasoning effort, output budget and temperature by call purpose."""
    if purpose == "router":
        return "low", settings.groq_router_max_completion_tokens, 0.5
    if purpose == "judge":
        return "medium", settings.groq_judge_max_completion_tokens, 0.5
    effort = settings.groq_reasoning_effort.lower()
    if effort not in {"low", "medium", "high"}:
        effort = "high"
    return effort, settings.groq_agent_max_completion_tokens, 0.6


def invoke_text(system: str, user: str, purpose: str = "agent") -> str:
    """Invoke Groq with explicit GPT-OSS reasoning/output settings and JSON mode.

    All current AURA callers expect a JSON object. JSON mode prevents free-form
    preambles from breaking routing, specialist schemas and independent review.
    """
    effort, token_budget, temperature = _profile(purpose)
    try:
        response = None
        for attempt in range(2):
            with model_limiter.slot():
                response = _groq_client().chat.completions.create(
                    model=settings.groq_model,
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    temperature=temperature,
                    top_p=0.95,
                    reasoning_effort=effort,
                    max_completion_tokens=token_budget,
                    include_reasoning=False,
                    response_format={"type": "json_object"},
                    stream=False,
                )
            first_choice = response.choices[0] if response.choices else None
            if first_choice is None or first_choice.finish_reason != "length":
                break
            if attempt == 0 and token_budget < 32768:
                logger.warning("Groq completion reached output budget; retrying once with a larger budget", extra={"purpose": purpose, "previous_budget": token_budget})
                token_budget = min(token_budget * 2, 32768)
                continue
            break
    except Exception as exc:
        status_code = getattr(exc, "status_code", None)
        if status_code == 429 or "ratelimit" in type(exc).__name__.lower():
            retry_after = 5.0
            response_obj = getattr(exc, "response", None)
            headers = getattr(response_obj, "headers", {}) or {}
            try:
                retry_after = float(headers.get("retry-after", retry_after))
            except (TypeError, ValueError):
                pass
            raise ModelCapacityExceeded(retry_after) from exc
        raise

    choice = response.choices[0] if response and response.choices else None
    if choice is None or not choice.message or not choice.message.content:
        raise RuntimeError("Groq returned an empty assistant content field. Check model response metadata and reasoning settings.")

    usage = getattr(response, "usage", None)
    if usage:
        logger.info(
            "Groq model call completed",
            extra={
                "model": settings.groq_model,
                "purpose": purpose,
                "reasoning_effort": effort,
                "finish_reason": choice.finish_reason,
                "prompt_tokens": getattr(usage, "prompt_tokens", None),
                "completion_tokens": getattr(usage, "completion_tokens", None),
                "total_tokens": getattr(usage, "total_tokens", None),
            },
        )
    if choice.finish_reason == "length":
        raise ModelOutputTruncated(
            f"Groq reached the {token_budget}-token completion limit during a {purpose} call. "
            "Increase the configured output budget or simplify the supplied context."
        )

    content = choice.message.content
    if isinstance(content, list):
        content = "\n".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in content)
    return redact_secrets(str(content))
