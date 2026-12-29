"""Simple thread-safe event bus."""

import threading


class EventBus:
    def __init__(self):
        self._subs = []
        self._lock = threading.Lock()

    def subscribe(self, fn):
        """Register a subscriber; return an unsubscribe callable."""
        with self._lock:
            self._subs.append(fn)

        def unsubscribe():
            with self._lock:
                if fn in self._subs:
                    self._subs.remove(fn)

        return unsubscribe

    def emit(self, event: dict) -> None:
        with self._lock:
            subs = list(self._subs)
        for fn in subs:
            fn(event)
