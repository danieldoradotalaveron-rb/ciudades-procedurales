"""Circuit breaker per backend: 3 transport failures in 5 minutes open it for 60 s, then one trial call is allowed."""

from __future__ import annotations

import time
from typing import Callable


class CircuitBreaker:
    def __init__(self, threshold: int = 3, window_s: float = 300.0, open_s: float = 60.0,
                 clock: Callable[[], float] = time.monotonic):
        self.threshold, self.window_s, self.open_s, self._clock = threshold, window_s, open_s, clock
        self._failures: dict[str, list[float]] = {}
        self._open_until: dict[str, float] = {}
        self._trial: set[str] = set()

    def allow(self, key: str) -> bool:
        until = self._open_until.get(key)
        if until is None:
            return True
        if self._clock() < until:
            return False
        if key in self._trial:  # half-open: a single call decides
            return False
        self._trial.add(key)
        return True

    def retry_after(self, key: str) -> float:
        return max(0.0, self._open_until.get(key, 0.0) - self._clock())

    def record_failure(self, key: str) -> None:
        now = self._clock()
        recent = [t for t in self._failures.get(key, []) if now - t <= self.window_s] + [now]
        self._failures[key] = recent
        if key in self._trial or len(recent) >= self.threshold:
            self.trip(key)

    def trip(self, key: str) -> None:
        self._open_until[key] = self._clock() + self.open_s
        self._trial.discard(key)
        self._failures[key] = []

    def record_success(self, key: str) -> None:
        self._failures.pop(key, None)
        self._open_until.pop(key, None)
        self._trial.discard(key)

    def state(self, key: str) -> str:
        until = self._open_until.get(key)
        if until is None:
            return "closed"
        return "open" if self._clock() < until else "half-open"
