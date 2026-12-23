"""How often somebody may ask."""
from __future__ import annotations

from collections.abc import Callable
from threading import Lock


class Rate:
    """Count the requests of each name within the current minute."""

    def __init__(self, limit: int, clock: Callable[[], float]) -> None:
        self._limit = limit
        self._clock = clock
        self._lock = Lock()
        self._minute = 0
        self._counts: dict[str, int] = {}

    def wait(self, name: str) -> int:
        """Count one request. Return the seconds to wait, or 0 if it may go on."""
        now = self._clock()
        with self._lock:
            if int(now // 60) != self._minute:
                self._minute, self._counts = int(now // 60), {}
            count = self._counts[name] = self._counts.get(name, 0) + 1
        return 60 - int(now % 60) if count > self._limit else 0
