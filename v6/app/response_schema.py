import json
from typing import Any

def _normalize_recommendation(item: Any) -> dict[str, Any]:
    if isinstance(item, str):
        return {
            "title": item,
            "priority": "medium",
            "rationale": "",
            "action_steps": [],
            "expected_outcome": "",
            "owner": "",
            "success_metric": "",
            "timeline": "",
        }
    if not isinstance(item, dict):
        return {"title": str(item), "priority": "medium", "rationale": "", "action_steps": [], "expected_outcome": "", "owner": "", "success_metric": "", "timeline": ""}
    steps = item.get("action_steps", [])
    if isinstance(steps, str):
        steps = [steps]
    return {
        "title": str(item.get("title") or item.get("recommendation") or "Recommended action")[:300],
        "priority": str(item.get("priority", "medium")).lower() if str(item.get("priority", "medium")).lower() in {"low", "medium", "high", "critical"} else "medium",
        "rationale": str(item.get("rationale", "")),
        "action_steps": [str(x) for x in steps if x is not None][:8] if isinstance(steps, list) else [],
        "expected_outcome": str(item.get("expected_outcome", "")),
        "owner": str(item.get("owner", "")),
        "success_metric": str(item.get("success_metric", "")),
        "timeline": str(item.get("timeline", "")),
        "domain": str(item.get("domain", "")),
    }


def as_json_object(text: str) -> dict[str, Any]:
    """Parse the JSON object required by AURA's Groq JSON-mode calls."""
    cleaned = str(text or "").strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    decoder = json.JSONDecoder()
    for index, char in enumerate(cleaned):
        if char != "{":
            continue
        try:
            parsed, _ = decoder.raw_decode(cleaned[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            value = parsed
            break
    else:
        raise ValueError("The model did not return a valid JSON object. The response was not silently downgraded to a short summary.")
    value = normalize_response(value)
    if isinstance(value.get("corrected_response"), dict):
        value["corrected_response"] = normalize_response(value["corrected_response"])
    return value


def normalize_response(value: dict[str, Any]) -> dict[str, Any]:
    if "recommendations" in value:
        recommendations = value.get("recommendations")
        if not isinstance(recommendations, list):
            recommendations = [recommendations] if recommendations else []
        value["recommendations"] = [_normalize_recommendation(x) for x in recommendations]
    return value
