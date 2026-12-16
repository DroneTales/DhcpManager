"""In-memory login throttling for the single-process deployment."""

from __future__ import annotations

import threading
import time


class LoginThrottle:
    def __init__(self, max_attempts: int = 5, window_seconds: int = 60) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._attempts: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def is_limited(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            attempts = [
                stamp
                for stamp in self._attempts.get(key, [])
                if now - stamp < self.window_seconds
            ]
            self._attempts[key] = attempts
            return len(attempts) >= self.max_attempts

    def fail(self, key: str) -> None:
        with self._lock:
            self._attempts.setdefault(key, []).append(time.monotonic())

    def reset(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)

