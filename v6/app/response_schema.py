"""Parse, normalize and cite-check specialist answers.

Limits come from the depth profile and are enforced here in code, because a
prompt alone does not reliably bound output length.
"""
from __future__ import annotations

import json
import re
from typing import Any

from app.response_modes import STYLES

CITATION = re.compile(r"\[((?:D|W|T)\d{1,3})\]")
_BARE_ID = re.compile(r"^\[?((?:D|W|T)\d{1,3})\]?$")
PRIORITIES = {"low", "medium", "high", "critical"}
CONFIDENCE = {"high", "medium", "low"}


def as_json_object(text: str) -> dict[str, Any]:
    """Parse the JSON object required by AURA's Groq JSON-mode calls."""
    cleaned = str(text or "").strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    # Parse only the first top-level object. Scanning on to later "{" positions
    # would turn a malformed answer into one of its own nested sections.
    start = cleaned.find("{")
    if start != -1:
        try:
            parsed, _ = json.JSONDecoder().raw_decode(cleaned[start:])
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("The model did not return a valid JSON object. The response was not silently downgraded to a short summary.")


def _str(value: Any, limit: int = 4000) -> str:
    return str(value).strip()[:limit] if value is not None else ""


def _str_list(value: Any, limit: int) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [s for s in (_str(x, 1500) for x in value if not isinstance(x, (dict, list))) if s][:limit]


def _item(style: str, item: Any) -> Any:
    if style in {"bullets", "steps"}:
        if isinstance(item, dict):
            item = item.get("text") or item.get("title") or item.get("label") or ""
        return _str(item, 1500)
    if not isinstance(item, dict):
        item = {"title": item} if style == "actions" else {"name": item} if style == "options" else {"label": item}
    if style == "data":
        source = _str(item.get("source"), 40)
        bare = _BARE_ID.match(source)
        return {"label": _str(item.get("label"), 200), "value": _str(item.get("value"), 600),
                "source": f"[{bare.group(1)}]" if bare else source}
    if style == "actions":
        priority = _str(item.get("priority") or "medium").lower()
        return {"title": _str(item.get("title"), 300), "priority": priority if priority in PRIORITIES else "medium",
                "detail": _str(item.get("detail") or item.get("rationale"), 1500),
                "steps": _str_list(item.get("steps") or item.get("action_steps"), 6), "owner": _str(item.get("owner"), 120)}
    return {"name": _str(item.get("name"), 200), "pros": _str_list(item.get("pros"), 5),
            "cons": _str_list(item.get("cons"), 5), "verdict": _str(item.get("verdict"), 400)}


def normalize_answer(value: dict[str, Any], profile) -> dict[str, Any]:
    """Coerce a specialist answer to the section format and apply depth limits."""
    sections = []
    for raw in value.get("sections") or []:
        if not isinstance(raw, dict):
            continue
        style = raw.get("style") if raw.get("style") in STYLES else ("bullets" if raw.get("items") else "paragraph")
        section: dict[str, Any] = {"heading": _str(raw.get("heading") or "Details", 120), "style": style}
        if style in {"paragraph", "code"}:
            section["text"] = _str(raw.get("text") or "\n".join(_str_list(raw.get("items"), 20)), 12000)
            if style == "code":
                section["language"] = _str(raw.get("language"), 30)
            if not section["text"]:
                continue
        else:
            items = raw.get("items")
            if not isinstance(items, list):
                items = [items] if items else []
            section["items"] = [x for x in (_item(style, i) for i in items) if x][: profile.max_items]
            if not section["items"]:
                continue
        sections.append(section)
    confidence = _str(value.get("confidence") or "medium").lower()
    follow_up = _str(value.get("follow_up"), 500)
    return {
        "summary": _str(value.get("summary"), 3000) or "No summary was provided.",
        "sections": sections[: profile.max_sections],
        "confidence": confidence if confidence in CONFIDENCE else "medium",
        **({"follow_up": follow_up} if follow_up and follow_up.lower() not in {"none", "null"} else {}),
    }


def _walk_text(answer: dict[str, Any]):
    """Yield (container, key) pairs for every text field that may hold citations."""
    yield answer, "summary"
    for section in answer.get("sections", []):
        if "text" in section:
            yield section, "text"
        for item in section.get("items", []):
            if isinstance(item, dict):
                for key in ("value", "detail", "verdict", "source", "label", "title"):
                    if key in item:
                        yield item, key


def resolve_citations(answer: dict[str, Any], registry: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Strip citations to unknown IDs and build Sources from the cited ones only.

    Sources follow first-citation order, starting with the summary, and chunks
    of the same document collapse into one source.
    """
    cited: list[str] = []
    invalid: list[str] = []

    def keep(match: re.Match) -> str:
        item_id = match.group(1)
        if item_id not in registry:
            invalid.append(item_id)
            return ""
        if item_id not in cited:
            cited.append(item_id)
        return match.group(0)

    for container, key in _walk_text(answer):
        if isinstance(container.get(key), str):
            container[key] = re.sub(r"\s+([.,;:])", r"\1", CITATION.sub(keep, container[key])) if CITATION.search(container[key]) else container[key]
    sources: list[dict[str, Any]] = []
    by_key: dict[str, dict[str, Any]] = {}
    for item_id in cited:
        entry = registry[item_id]
        key = entry.get("document_id") or entry.get("url") or ("records" if entry["kind"] == "record" else item_id)
        if key in by_key:
            by_key[key]["ids"].append(item_id)
            if entry["kind"] == "record":
                by_key[key]["title"] += f", {entry['title'].removeprefix('Transaction ')}"
            continue
        source = {"ids": [item_id], "kind": entry["kind"], "title": entry.get("title")}
        if entry["kind"] == "record":
            source["title"] = f"Transaction records: {entry['title'].removeprefix('Transaction ')}"
        if entry.get("url"):
            source["url"] = entry["url"]
        if entry.get("published_date"):
            source["published_date"] = entry["published_date"]
        by_key[key] = source
        sources.append(source)
    answer["sources"] = sources
    answer["cited_ids"] = cited
    answer["invalid_citations"] = len(invalid)  # citations to evidence that was never supplied (stripped)
    return answer
