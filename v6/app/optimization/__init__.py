"""Per-component model settings from defaults.json.

Only `temperature` is applied at runtime. Reasoning effort and output budgets
scale with each request's planned depth (app/planning.py) and per-request
spend limits (app/config.py); the effort and token values in defaults.json are
starting points for the hyperparameter search in search_space.py.

Set AURA_COMPONENT_CONFIG to the path of another JSON file with the same shape
to evaluate a different configuration without editing this one.
"""
from __future__ import annotations

import json
import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger("aura.optimization")
DEFAULTS_PATH = Path(__file__).resolve().parent / "defaults.json"


@lru_cache(maxsize=1)
def component_config() -> dict[str, dict[str, Any]]:
    path = Path(os.environ.get("AURA_COMPONENT_CONFIG") or DEFAULTS_PATH)
    try:
        components = json.loads(path.read_text(encoding="utf-8")).get("components", {})
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Component config unreadable; using built-in temperatures", extra={"error_type": type(exc).__name__})
        return {}
    return components if isinstance(components, dict) else {}


def component_temperature(component: str, default: float) -> float:
    value = component_config().get(component, {}).get("temperature")
    if isinstance(value, (int, float)) and 0 <= value <= 2:
        return float(value)
    return default
