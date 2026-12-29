from devtracker.engine import ActivityEngine


def test_focus_and_switch():
    e = ActivityEngine()
    e.handle({"ts": 0, "type": "focus", "app": "Code", "project": "P1"})
    e.handle({"ts": 100, "type": "focus", "app": "Zen Browser", "project": "P2"})
    e.finalize(200)
    ivs = e.intervals()
    assert len(ivs) == 2
    assert ivs[0].kind == "vscode"
    assert (ivs[0].start, ivs[0].end) == (0, 100)
    assert ivs[0].project == "P1"
    assert ivs[1].kind == "browser"
    assert (ivs[1].start, ivs[1].end) == (100, 200)
    assert ivs[1].project == "P2"


def test_duplicate_events_not_duplicated():
    e = ActivityEngine()
    e.handle({"ts": 0, "type": "focus", "app": "Code"})
    e.handle({"ts": 0, "type": "focus", "app": "Code"})
    e.handle({"ts": 10, "type": "stop"})
    ivs = e.intervals()
    assert len(ivs) == 1
    assert (ivs[0].start, ivs[0].end) == (0.0, 10.0)


def test_idle_not_counted():
    e = ActivityEngine()
    e.handle({"ts": 0, "type": "focus", "app": "Code"})
    e.handle({"ts": 50, "type": "idle_start"})
    e.handle({"ts": 100, "type": "idle_end"})
    e.handle({"ts": 100, "type": "focus", "app": "Zen Browser"})
    e.finalize(200)
    ivs = e.intervals()
    assert len(ivs) == 2
    assert ivs[0].kind == "vscode"
    assert (ivs[0].start, ivs[0].end) == (0, 50)
    assert ivs[1].kind == "browser"
    assert (ivs[1].start, ivs[1].end) == (100, 200)


def test_out_of_order_ignored():
    e = ActivityEngine()
    e.handle({"ts": 100, "type": "focus", "app": "Code"})
    e.handle({"ts": 50, "type": "focus", "app": "Zen Browser"})
    e.finalize(200)
    ivs = e.intervals()
    assert len(ivs) == 1
    assert ivs[0].kind == "vscode"


def test_idle_state():
    e = ActivityEngine()
    assert not e.is_idle()
    e.handle({"ts": 0, "type": "idle_start"})
    assert e.is_idle()
    e.handle({"ts": 10, "type": "idle_end"})
    assert not e.is_idle()


def test_bad_payload_ignored():
    e = ActivityEngine()
    e.handle({"type": "focus", "app": "Code"})
    e.handle({"ts": -5, "type": "focus", "app": "Code"})
    assert e.intervals() == []
