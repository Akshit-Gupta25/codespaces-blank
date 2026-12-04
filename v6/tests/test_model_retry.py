from types import SimpleNamespace

import pytest

from app.agents import common


class JsonValidationError(Exception):
    status_code = 400
    body = {"error": {"code": "json_validate_failed", "failed_generation": "{bad"}}


def _response(content, finish="stop"):
    choice = SimpleNamespace(finish_reason=finish, message=SimpleNamespace(content=content))
    return SimpleNamespace(choices=[choice], usage=None)


def _client(outcomes, calls):
    def create(**kwargs):
        calls.append(kwargs)
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def test_json_validation_failure_is_retried_once(monkeypatch):
    calls = []
    client = _client([JsonValidationError(), _response('{"ok": true}')], calls)
    monkeypatch.setattr(common, "_groq_client", lambda: client)
    assert common.invoke_text("s", "u", purpose="agent", effort="low", max_tokens=100) == '{"ok": true}'
    assert len(calls) == 2


def test_repeated_json_validation_failure_is_raised(monkeypatch):
    calls = []
    client = _client([JsonValidationError(), JsonValidationError()], calls)
    monkeypatch.setattr(common, "_groq_client", lambda: client)
    with pytest.raises(JsonValidationError):
        common.invoke_text("s", "u")
    assert len(calls) == 2


def test_other_bad_requests_are_not_retried(monkeypatch):
    class OtherBadRequest(Exception):
        status_code = 400
        body = {"error": {"code": "invalid_request"}}
    calls = []
    client = _client([OtherBadRequest()], calls)
    monkeypatch.setattr(common, "_groq_client", lambda: client)
    with pytest.raises(OtherBadRequest):
        common.invoke_text("s", "u")
    assert len(calls) == 1


def test_depth_effort_and_budget_reach_the_provider(monkeypatch):
    calls = []
    client = _client([_response("{}")], calls)
    monkeypatch.setattr(common, "_groq_client", lambda: client)
    common.invoke_text("s", "u", purpose="agent", effort="medium", max_tokens=6144)
    assert calls[0]["reasoning_effort"] == "medium"
    assert calls[0]["max_completion_tokens"] == 6144


class TpmOversizeError(Exception):
    status_code = 413
    body = {"error": {"message": "Request too large ... on tokens per minute (TPM): Limit 8000, Requested 8028", "code": "rate_limit_exceeded"}}


def test_tpm_oversize_413_becomes_a_capacity_error(monkeypatch):
    from app.model_capacity import ModelCapacityExceeded
    calls = []
    client = _client([TpmOversizeError()], calls)
    monkeypatch.setattr(common, "_groq_client", lambda: client)
    with pytest.raises(ModelCapacityExceeded) as exc:
        common.invoke_text("s", "u")
    assert exc.value.retry_after == 60


def test_json_retry_uses_lower_temperature(monkeypatch):
    calls = []
    client = _client([JsonValidationError(), _response("{}")], calls)
    monkeypatch.setattr(common, "_groq_client", lambda: client)
    common.invoke_text("s", "u", purpose="agent")
    assert calls[0]["temperature"] == 0.6 and calls[1]["temperature"] == 0.2


def test_usage_tracking_records_every_attempt(monkeypatch):
    calls = []
    usage = SimpleNamespace(prompt_tokens=100, completion_tokens=20, prompt_tokens_details=SimpleNamespace(cached_tokens=64),
                            completion_tokens_details=SimpleNamespace(reasoning_tokens=7))
    ok = _response("{}")
    ok.usage = usage
    client = _client([JsonValidationError(), ok], calls)
    monkeypatch.setattr(common, "_groq_client", lambda: client)
    with common.track_usage() as sink:
        common.invoke_text("s", "u", purpose="judge", effort="low", max_tokens=1536)
    assert [r["failure"] for r in sink] == ["JsonValidationError", ""]
    assert sink[1]["prompt_tokens"] == 100 and sink[1]["cached_prompt_tokens"] == 64 and sink[1]["reasoning_tokens"] == 7
    assert sink[1]["purpose"] == "judge" and sink[1]["max_completion_tokens"] == 1536
