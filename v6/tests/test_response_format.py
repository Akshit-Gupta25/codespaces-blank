import json

from app.response_schema import as_json_object


def test_recommendation_strings_are_normalized_for_legacy_responses():
    result = as_json_object(json.dumps({"summary": "Test", "recommendations": ["Create a weekly review"]}))
    recommendation = result["recommendations"][0]
    assert recommendation["title"] == "Create a weekly review"
    assert recommendation["priority"] == "medium"
    assert recommendation["action_steps"] == []


def test_detailed_recommendation_schema_is_preserved():
    source = {
        "summary": "Test",
        "recommendations": [{
            "title": "Improve reporting",
            "priority": "high",
            "rationale": "**Visibility** is limited.",
            "action_steps": ["Define KPIs", "Publish a weekly report"],
            "expected_outcome": "Earlier issue detection",
            "owner": "Operations lead",
            "success_metric": "Report completion rate",
            "timeline": "Proposed first month",
            "domain": "FINANCE",
        }],
    }
    result = as_json_object(json.dumps(source))
    assert result["recommendations"][0]["action_steps"] == source["recommendations"][0]["action_steps"]
    assert result["recommendations"][0]["priority"] == "high"
    assert result["recommendations"][0]["domain"] == "FINANCE"


def test_malformed_model_json_is_not_silently_returned_as_a_short_summary():
    import pytest
    with pytest.raises(ValueError):
        as_json_object("I cannot provide a valid JSON object")
