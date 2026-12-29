from devtracker.events import EventBus


def test_subscribe_emit_unsubscribe():
    bus = EventBus()
    got = []
    unsub = bus.subscribe(lambda e: got.append(e))
    bus.emit({"type": "x"})
    assert got == [{"type": "x"}]
    unsub()
    bus.emit({"type": "y"})
    assert got == [{"type": "x"}]
