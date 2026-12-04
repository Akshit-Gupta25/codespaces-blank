import json

import pytest

from app.planning import depth_profile
from app.response_schema import as_json_object, normalize_answer, resolve_citations

REGISTRY = {
    "D1": {"id": "D1", "kind": "document", "title": "policy.txt", "document_id": "doc1", "text": "[D1] ..."},
    "D2": {"id": "D2", "kind": "document", "title": "policy.txt", "document_id": "doc1", "text": "[D2] ..."},
    "W1": {"id": "W1", "kind": "web", "title": "Report", "url": "https://example.com", "text": "[W1] ..."},
    "W2": {"id": "W2", "kind": "web", "title": "Unused", "url": "https://example.org", "text": "[W2] ..."},
    "T1": {"id": "T1", "kind": "record", "title": "Transaction TXN-1", "text": "[T1] ..."},
    "T2": {"id": "T2", "kind": "record", "title": "Transaction TXN-2", "text": "[T2] ..."},
}


def test_malformed_model_json_is_not_silently_returned_as_a_short_summary():
    with pytest.raises(ValueError):
        as_json_object("I cannot provide a valid JSON object")


def test_sections_are_coerced_and_limited_by_depth():
    raw = {
        "summary": "Answer",
        "sections": [
            {"heading": "Points", "style": "bullets", "items": [f"p{i}" for i in range(10)]},
            {"heading": "Why", "style": "paragraph", "text": "Because."},
            {"heading": "Fix", "style": "actions", "items": [{"title": "Do it", "priority": "URGENT", "rationale": "legacy key", "action_steps": ["a"]}]},
            {"heading": "Empty", "style": "bullets", "items": []},
            {"heading": "Odd", "style": "unknown", "items": ["kept as bullets"]},
        ],
        "confidence": "very high",
        "follow_up": "null",
    }
    brief = normalize_answer(raw, depth_profile("brief"))
    assert len(brief["sections"]) == 2  # brief allows two sections
    assert len(brief["sections"][0]["items"]) == 3  # and three items each
    assert brief["confidence"] == "medium"
    assert "follow_up" not in brief
    deep = normalize_answer(json.loads(json.dumps(raw)), depth_profile("deep"))
    fix = deep["sections"][2]["items"][0]
    assert fix == {"title": "Do it", "priority": "medium", "detail": "legacy key", "steps": ["a"], "owner": ""}
    assert [s["heading"] for s in deep["sections"]] == ["Points", "Why", "Fix", "Odd"]
    assert deep["sections"][3]["style"] == "bullets"


def test_data_items_keep_their_pointer():
    raw = {"summary": "s", "sections": [{"heading": "Data points", "style": "data", "items": [{"label": "Failed", "value": "3", "source": "T1"}]}]}
    answer = normalize_answer(raw, depth_profile("standard"))
    assert answer["sections"][0]["items"][0]["source"] == "[T1]"


def test_sources_are_only_what_the_answer_cited_in_citation_order():
    answer = {
        "summary": "Growth was 4% [W1] and the limit is 8% [D2] [D9].",
        "sections": [
            {"heading": "Data points", "style": "data", "items": [
                {"label": "Limit", "value": "8%", "source": "[D1]"},
                {"label": "Failed", "value": "TXN-1", "source": "[T1]"},
                {"label": "Failed", "value": "TXN-2", "source": "[T2]"},
                {"label": "Made up", "value": "1", "source": "[T9]"},
            ]},
        ],
    }
    result = resolve_citations(answer, REGISTRY)
    assert result["cited_ids"] == ["W1", "D2", "D1", "T1", "T2"]
    assert result["summary"] == "Growth was 4% [W1] and the limit is 8% [D2]."  # unknown IDs are stripped
    assert result["sections"][0]["items"][3]["source"] == ""
    assert [s["ids"] for s in result["sources"]] == [["W1"], ["D2", "D1"], ["T1", "T2"]]  # W2 never cited
    assert result["sources"][1]["title"] == "policy.txt"
    assert result["sources"][2]["title"] == "Transaction records: TXN-1, TXN-2"


def test_no_citations_means_no_sources():
    result = resolve_citations({"summary": "General knowledge answer.", "sections": []}, REGISTRY)
    assert result["sources"] == []


def test_malformed_top_level_json_is_not_replaced_by_a_nested_object():
    # Real Groq failure: an extra "]" after the sections array.
    bad = '{"summary":"s","sections":[{"heading":"Explanation","style":"paragraph","text":"t","items":[]}]],"confidence":"high"}'
    with pytest.raises(ValueError):
        as_json_object(bad)


def test_preamble_and_code_fences_are_tolerated():
    assert as_json_object('```json\n{"summary": "ok"}\n```') == {"summary": "ok"}
    assert as_json_object('Here it is: {"summary": "ok"}') == {"summary": "ok"}
