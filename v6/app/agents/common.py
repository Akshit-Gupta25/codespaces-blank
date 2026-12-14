"""Centralized Groq invocation tuned for GPT-OSS reasoning models."""
from __future__ import annotations
from app.response_schema import as_json_object

import logging
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator
from app.config import settings
from app.model_capacity import ModelCallLimiter, ModelCapacityExceeded
from app.optimization import component_temperature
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

# Per-request usage collection. Every provider call, including billed retries,
# is appended to each active track_usage() sink. Sinks nest: the workflow keeps
# one per request to enforce its spend limits, and the evaluation harness wraps
# the same request in its own to measure cost.
_usage_sinks: ContextVar[tuple[list[dict[str, Any]], ...]] = ContextVar("aura_usage_sinks", default=())


@contextmanager
def track_usage() -> Iterator[list[dict[str, Any]]]:
    sink: list[dict[str, Any]] = []
    token = _usage_sinks.set(_usage_sinks.get() + (sink,))
    try:
        yield sink
    finally:
        _usage_sinks.reset(token)


def current_usage() -> list[dict[str, Any]]:
    """Calls recorded so far by the innermost active tracker (empty if none)."""
    sinks = _usage_sinks.get()
    return sinks[-1] if sinks else []


def _record_usage(purpose: str, effort: str, budget: int, started: float, response: Any = None, failure: str = "", component: str = "") -> None:
    sinks = _usage_sinks.get()
    if not sinks:
        return
    usage = getattr(response, "usage", None)
    details = getattr(usage, "prompt_tokens_details", None)
    completion_details = getattr(usage, "completion_tokens_details", None)
    choice = response.choices[0] if response is not None and getattr(response, "choices", None) else None
    record = {
        "purpose": purpose,
        "component": component or purpose,
        "model": settings.groq_model,
        "reasoning_effort": effort,
        "max_completion_tokens": budget,
        "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
        "cached_prompt_tokens": int(getattr(details, "cached_tokens", 0) or 0),
        "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
        "reasoning_tokens": int(getattr(completion_details, "reasoning_tokens", 0) or 0),
        "finish_reason": getattr(choice, "finish_reason", None),
        "latency_s": round(time.perf_counter() - started, 3),
        "failure": failure,
    }
    for sink in sinks:
        sink.append(dict(record))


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
    """Return default reasoning effort, output budget and temperature by call purpose.

    Agent and judge calls normally pass the depth-scaled effort and budget from
    app.planning; these defaults are the deep-tier ceiling.
    """
    if purpose == "router":
        return "low", settings.groq_router_max_completion_tokens, 0.5
    if purpose == "judge":
        return "medium", settings.groq_judge_max_completion_tokens, 0.5
    effort = settings.groq_reasoning_effort.lower()
    if effort not in {"low", "medium", "high"}:
        effort = "high"
    return effort, settings.groq_agent_max_completion_tokens, 0.6


def is_json_validation_error(exc: Exception) -> bool:
    if getattr(exc, "status_code", None) != 400:
        return False
    return "json_validate_failed" in f"{getattr(exc, 'body', '')} {exc}"


def is_tpm_oversize_error(exc: Exception) -> bool:
    if getattr(exc, "status_code", None) != 413:
        return False
    text = f"{getattr(exc, 'body', '')} {exc}"
    return "rate_limit_exceeded" in text or "tokens per minute" in text


def invoke_text(system: str, user: str, purpose: str = "agent", effort: str | None = None, max_tokens: int | None = None,
                component: str = "") -> str:
    """Invoke Groq with explicit GPT-OSS reasoning/output settings and JSON mode.

    All current AURA callers expect a JSON object. JSON mode prevents free-form
    preambles from breaking routing, specialist schemas and independent review.
    `component` (router, business, finance, it, judge) selects its temperature
    from app/optimization/defaults.json when one is configured.
    """
    default_effort, token_budget, temperature = _profile(purpose)
    temperature = component_temperature(component or purpose, temperature)
    effort = effort if effort in {"low", "medium", "high"} else default_effort
    token_budget = max_tokens or token_budget
    try:
        response = None
        length_retried = json_retried = False
        while True:
            started = time.perf_counter()
            try:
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
            except Exception as exc:
                # Groq validates JSON-mode output and returns 400 json_validate_failed
                # when the model emits malformed JSON. It is a sampling slip, so
                # one fresh attempt usually succeeds.
                _record_usage(purpose, effort, token_budget, started, failure=type(exc).__name__, component=component)
                if not json_retried and is_json_validation_error(exc):
                    # Retry once with less sampling randomness: the slip is most
                    # common on long answers full of code and quotes.
                    json_retried = True
                    temperature = min(temperature, 0.2)
                    logger.warning("Groq rejected malformed JSON output; retrying once", extra={"purpose": purpose})
                    continue
                raise
            _record_usage(purpose, effort, token_budget, started, response, component=component)
            first_choice = response.choices[0] if response.choices else None
            if first_choice is None or first_choice.finish_reason != "length":
                break
            if not length_retried and token_budget < 32768:
                length_retried = True
                logger.warning("Groq completion reached output budget; retrying once with a larger budget", extra={"purpose": purpose, "previous_budget": token_budget})
                token_budget = min(token_budget * 2, 32768)
                continue
            break
    except Exception as exc:
        status_code = getattr(exc, "status_code", None)
        if is_tpm_oversize_error(exc):
            # 413 "Request too large ... on tokens per minute": Groq sized this one
            # request above the per-minute token limit (free tier: 8,000). It is a
            # capacity problem, not a bad request; it may pass once the window clears.
            raise ModelCapacityExceeded(60.0) from exc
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
                "max_completion_tokens": token_budget,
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
