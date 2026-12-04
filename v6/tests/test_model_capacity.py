import time
import pytest

from app.model_capacity import ModelCallLimiter, ModelCapacityExceeded


def test_rolling_window_rejects_over_limit_without_crashing():
    limiter = ModelCallLimiter(max_concurrent=1, requests_per_minute=1, wait_seconds=0)
    with limiter.slot():
        pass
    with pytest.raises(ModelCapacityExceeded) as exc:
        with limiter.slot():
            pass
    assert exc.value.retry_after >= 1
    snapshot = limiter.snapshot()
    assert snapshot["calls_in_last_minute"] == 1
    assert snapshot["rejected_calls"] == 1


def test_concurrent_calls_are_bounded():
    limiter = ModelCallLimiter(max_concurrent=1, requests_per_minute=10, wait_seconds=0.02)
    with limiter.slot():
        with pytest.raises(ModelCapacityExceeded):
            with limiter.slot():
                pass
    assert limiter.snapshot()["active_calls"] == 0


def test_slot_is_released_after_exception():
    limiter = ModelCallLimiter(max_concurrent=1, requests_per_minute=10, wait_seconds=0)
    with pytest.raises(ValueError):
        with limiter.slot():
            raise ValueError("simulated model failure")
    assert limiter.snapshot()["active_calls"] == 0
    with limiter.slot():
        assert limiter.snapshot()["active_calls"] == 1
