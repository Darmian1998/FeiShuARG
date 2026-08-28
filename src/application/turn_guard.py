from __future__ import annotations

from threading import Lock


class InFlightTurnGuard:
    """Process-local guard that allows one asynchronous turn per player."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._active: set[str] = set()

    def try_begin(self, open_id: str) -> bool:
        with self._lock:
            if open_id in self._active:
                return False
            self._active.add(open_id)
            return True

    def finish(self, open_id: str) -> None:
        with self._lock:
            self._active.discard(open_id)

    def is_active(self, open_id: str) -> bool:
        with self._lock:
            return open_id in self._active
