"""Idle detection monitor."""
import threading
import time

from .windows_api import get_idle_seconds


class IdleMonitor:
    """Polls the idle state and feeds idle_start/idle_end events to the engine.

    When idle is detected, ``idle_start.ts`` is set to the moment of the last user
    input (``now - idle_seconds``) so the inactivity period itself is never counted.
    """

    def __init__(self, engine, poll_interval=1.0, idle_timeout=600.0, get_idle=None):
        self.engine = engine
        self.poll_interval = poll_interval
        self.idle_timeout = idle_timeout
        self.get_idle = get_idle
        self._stop_event = threading.Event()
        self._idle_announced = False
        self._thread = None

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()

    def _poll_once(self, now: float | None = None):
        if self.get_idle is not None:
            idle = self.get_idle()
        else:
            idle = get_idle_seconds()
        now = time.time() if now is None else now
        if idle is None or self.engine is None:
            return
        timeout = self.idle_timeout
        if timeout is None:
            try:
                from devtracker.config import effective_config

                timeout = effective_config().idle_timeout_seconds
            except Exception:
                timeout = 600.0
        timeout = 600.0 if timeout is None else float(timeout)
        if idle >= timeout and not self._idle_announced:
            self._idle_announced = True
            last_input_ts = max(0.0, now - float(idle))
            self.engine.handle({"type": "idle_start", "ts": last_input_ts, "idle_seconds": float(idle)})
        elif idle < timeout and self._idle_announced:
            self._idle_announced = False
            self.engine.handle({"type": "idle_end", "ts": now})

    def _run(self):
        while not self._stop_event.is_set():
            try:
                self._poll_once()
            except Exception:
                pass
            self._stop_event.wait(self.poll_interval)
