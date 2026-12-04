"""Process-local admission control for outbound model requests.

Limits concurrent model calls and total calls in a rolling time window. This is
an overload-protection mechanism, not a substitute for the provider's account
quota. Each application worker has its own limiter instance.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from contextlib import contextmanager


class ModelCapacityExceeded(RuntimeError):
    def __init__(self, retry_after: float):
        self.retry_after = max(1, int(retry_after + 0.999))
        super().__init__("AURA is handling high model traffic. Please retry shortly.")


class ModelCallLimiter:
    def __init__(self, max_concurrent: int, requests_per_minute: int, wait_seconds: float):
        self.max_concurrent = max(1, max_concurrent)
        self.requests_per_minute = max(1, requests_per_minute)
        self.wait_seconds = max(0.0, wait_seconds)
        self._condition = threading.Condition()
        self._recent_calls: deque[float] = deque()
        self._active = 0
        self._accepted = 0
        self._rejected = 0

    @contextmanager
    def slot(self):
        deadline = time.monotonic() + self.wait_seconds
        acquired = False
        with self._condition:
            while True:
                now = time.monotonic()
                while self._recent_calls and now - self._recent_calls[0] >= 60:
                    self._recent_calls.popleft()
                concurrency_available = self._active < self.max_concurrent
                rate_available = len(self._recent_calls) < self.requests_per_minute
                if concurrency_available and rate_available:
                    self._active += 1
                    self._recent_calls.append(now)
                    self._accepted += 1
                    acquired = True
                    break
                retry_after = 1.0
                if not rate_available and self._recent_calls:
                    retry_after = max(1.0, 60 - (now - self._recent_calls[0]))
                remaining = deadline - now
                if remaining <= 0:
                    self._rejected += 1
                    raise ModelCapacityExceeded(retry_after)
                self._condition.wait(timeout=min(remaining, retry_after))
        try:
            yield
        finally:
            if acquired:
                with self._condition:
                    self._active = max(0, self._active - 1)
                    self._condition.notify_all()

    def snapshot(self) -> dict:
        with self._condition:
            now = time.monotonic()
            while self._recent_calls and now - self._recent_calls[0] >= 60:
                self._recent_calls.popleft()
            return {
                "max_concurrent": self.max_concurrent,
                "requests_per_minute": self.requests_per_minute,
                "active_calls": self._active,
                "calls_in_last_minute": len(self._recent_calls),
                "accepted_calls": self._accepted,
                "rejected_calls": self._rejected,
                "wait_seconds": self.wait_seconds,
            }
