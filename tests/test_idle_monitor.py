import time

import devtracker.idle_monitor as idle_monitor_module
from devtracker.engine import ActivityEngine


def test_idle_monitor_lifecycle(monkeypatch):
    values = iter([0.0, 5.0, 0.0])

    def fake_idle():
        try:
            return next(values)
        except StopIteration:
            return 0.0

    monkeypatch.setattr(idle_monitor_module, "get_idle_seconds", fake_idle)
    engine = ActivityEngine()
    monitor = idle_monitor_module.IdleMonitor(engine, poll_interval=0.05, idle_timeout=1.0)
    monitor.start()
    deadline = time.time() + 3.0
    while not engine.is_idle() and time.time() < deadline:
        time.sleep(0.02)
    assert engine.is_idle(), "monitor did not report idle_start"
    deadline = time.time() + 3.0
    while engine.is_idle() and time.time() < deadline:
        time.sleep(0.02)
    assert not engine.is_idle(), "monitor did not report idle_end"
    monitor.stop()
