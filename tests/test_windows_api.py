import devtracker.windows_api as wa


def test_non_windows(monkeypatch):
    monkeypatch.setattr(wa, "IS_WINDOWS", False)
    assert wa.get_idle_seconds() is None
    assert wa.get_foreground_app() is None
