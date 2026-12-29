from devtracker.activity import Interval, classify_app, merge_intervals, normalize_intervals, total_seconds


def test_classify_app_vscode():
    assert classify_app("Code") == "vscode"
    assert classify_app("c:\\Program Files\\Microsoft VS Code\\Code.exe") == "vscode"
    assert classify_app("Visual Studio Code") == "vscode"


def test_classify_app_browser():
    assert classify_app("Zen Browser") == "browser"
    assert classify_app("firefox.exe") == "browser"


def test_classify_app_other():
    assert classify_app("notepad.exe") == "other"
    assert classify_app("") == "other"


def test_normalize_drops_overlaps():
    ivs = [Interval(0, 10, "vscode"), Interval(5, 15, "vscode")]
    out = normalize_intervals(ivs)
    assert len(out) == 1
    assert out[0].start == 0 and out[0].end == 10


def test_normalize_drops_empty_intervals():
    ivs = [Interval(5, 5, "vscode"), Interval(0, 3, "vscode")]
    out = normalize_intervals(ivs)
    assert len(out) == 1
    assert out[0].start == 0 and out[0].end == 3


def test_merge_same_kind_touching():
    ivs = [Interval(0, 5, "vscode"), Interval(5, 10, "vscode")]
    out = merge_intervals(ivs)
    assert len(out) == 1
    assert out[0].start == 0 and out[0].end == 10


def test_merge_different_kind_not_merged():
    ivs = [Interval(0, 5, "vscode"), Interval(5, 10, "browser")]
    out = merge_intervals(ivs)
    assert len(out) == 2


def test_total_seconds():
    ivs = [Interval(0, 5, "vscode"), Interval(5, 8, "browser")]
    assert total_seconds(ivs) == 8.0
