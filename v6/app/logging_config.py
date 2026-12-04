"""Centralized application and Uvicorn logging for AURA.

Writes human-readable logs to logs/aura.log and structured JSON Lines to
logs/aura.jsonl. Never log request bodies, prompts, credentials, or DB URLs.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parents[1]
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

_SECRET_PATTERNS = [
    (re.compile(r"(?i)(groq_api_key|api[_-]?key|access[_-]?token|password|secret)(\s*[=:]\s*)[^\s,;]+"), r"\1\2[REDACTED]"),
    (re.compile(r"gsk_[A-Za-z0-9_-]{12,}"), "[REDACTED_GROQ_KEY]"),
    (re.compile(r"(?i)(postgres(?:ql)?://[^:\s/]+:)[^@\s]+(@)"), r"\1[REDACTED]\2"),
]


def _safe(value: Any) -> str:
    text = str(value)
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class SafeTextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        safe_record = logging.makeLogRecord(record.__dict__.copy())
        safe_record.msg = _safe(record.getMessage())
        safe_record.args = ()
        if record.exc_info:
            safe_record.exc_text = _safe(self.formatException(record.exc_info))
            safe_record.exc_info = None
        return super().format(safe_record)


class JsonLineFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": _safe(record.getMessage()),
        }
        for key in (
            "request_id", "method", "path", "status_code", "duration_ms", "client_ip",
            "model", "purpose", "reasoning_effort", "max_completion_tokens", "finish_reason",
            "prompt_tokens", "completion_tokens", "total_tokens",
        ):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        if record.exc_info:
            payload["exception"] = _safe(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging() -> None:
    """Configure console, rotating text and JSONL logs once per process."""
    root = logging.getLogger()
    if getattr(root, "_aura_logging_configured", False):
        return

    root.setLevel(logging.INFO)
    console = logging.StreamHandler()
    console.setLevel(logging.INFO)
    console.setFormatter(SafeTextFormatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s"))

    text_file = RotatingFileHandler(LOG_DIR / "aura.log", maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8")
    text_file.setLevel(logging.INFO)
    text_file.setFormatter(SafeTextFormatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s"))

    json_file = RotatingFileHandler(LOG_DIR / "aura.jsonl", maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8")
    json_file.setLevel(logging.INFO)
    json_file.setFormatter(JsonLineFormatter())

    root.handlers.clear()
    root.addHandler(console)
    root.addHandler(text_file)
    root.addHandler(json_file)

    # Route Uvicorn's server and HTTP access events through the same handlers.
    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(logger_name)
        uv_logger.handlers.clear()
        uv_logger.propagate = True
        uv_logger.setLevel(logging.INFO)

    logging.captureWarnings(True)
    root._aura_logging_configured = True  # type: ignore[attr-defined]
