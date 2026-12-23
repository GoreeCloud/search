"""Remember a few things for a short time, in memory only."""
from __future__ import annotations

from collections.abc import Callable, Hashable
from threading import Lock


class Recent[Value]:
    """Forget the oldest entry when full, and every entry after ``seconds``."""

    def __init__(self, seconds: float, places: int, clock: Callable[[], float]) -> None:
        self._seconds = seconds
        self._places = places
        self._clock = clock
        self._lock = Lock()
        self._entries: dict[Hashable, tuple[float, Value]] = {}

    def _expire(self) -> None:
        # Entries are in the order of their time, so the oldest come first.
        too_old = self._clock() - self._seconds
        for key, (since, _) in list(self._entries.items()):
            if since > too_old:
                break
            del self._entries[key]

    def put(self, key: Hashable, value: Value) -> None:
        with self._lock:
            self._entries.pop(key, None)
            self._entries[key] = (self._clock(), value)
            while len(self._entries) > self._places:
                del self._entries[next(iter(self._entries))]

    def get(self, key: Hashable) -> Value | None:
        with self._lock:
            self._expire()
            entry = self._entries.get(key)
        return None if entry is None else entry[1]

    def expire(self) -> None:
        """Forget what is too old even if nobody asks. Call this regularly."""
        with self._lock:
            self._expire()

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
