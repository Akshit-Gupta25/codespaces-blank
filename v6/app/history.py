"""Plain-text sliding conversation window.

The system prompt stays constant; only this window slides. Messages are added
newest-first until the character budget is spent, then returned in order, so
long conversations cost the same per call as short ones.
"""
from __future__ import annotations

import json
from typing import Any

from app.security.guards import redact_secrets

PER_MESSAGE_CHARS = 1500


def response_to_text(value: Any) -> str:
    """Flatten a structured AURA answer (new or legacy shape) to plain text."""
    if not isinstance(value, dict):
        return str(value or "")
    lines = [str(value.get("summary") or "")]
    for section in value.get("sections") or []:
        if not isinstance(section, dict):
            continue
        lines.append(f"{section.get('heading', '')}:")
        if section.get("text"):
            lines.append(str(section["text"]))
        for item in section.get("items") or []:
            if isinstance(item, dict):
                head = item.get("title") or item.get("label") or item.get("name") or ""
                tail = item.get("value") or item.get("detail") or item.get("verdict") or ""
                lines.append(f"- {head}: {tail}" if tail else f"- {head}")
            else:
                lines.append(f"- {item}")
    for key in ("findings", "recommendations"):  # legacy v5 answers stored in browsers
        for item in value.get(key) or []:
            lines.append(f"- {item.get('title', '') if isinstance(item, dict) else item}")
    return "\n".join(x for x in lines if x)


def _plain(content: str) -> str:
    text = content.strip()
    if text.startswith("{"):
        try:
            return response_to_text(json.loads(text))
        except (json.JSONDecodeError, TypeError):
            pass
    return text


def build_history_window(messages: list[Any], char_budget: int, per_message_chars: int = PER_MESSAGE_CHARS) -> str:
    """Return the most recent messages that fit the budget, oldest first."""
    window: list[str] = []
    used = 0
    for message in reversed(messages):
        role = getattr(message, "role", None) or (message.get("role") if isinstance(message, dict) else "")
        content = getattr(message, "content", None) or (message.get("content") if isinstance(message, dict) else "")
        text = " ".join(_plain(str(content or "")).split())
        if not text:
            continue
        if len(text) > per_message_chars:
            text = text[: per_message_chars - 3] + "..."
        line = f"{'USER' if role == 'user' else 'AURA'}: {redact_secrets(text)}"
        if used + len(line) > char_budget:
            break
        window.append(line)
        used += len(line) + 1
    return "\n".join(reversed(window))
