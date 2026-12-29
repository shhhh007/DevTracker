from devtracker.activity import Interval
from devtracker.stats import daily_series, domain_totals, project_totals, summarize, total_by_kind


def test_extract_domain():
    from devtracker.stats import extract_domain
    assert extract_domain("https://docs.python.org/3/") == "docs.python.org"
    assert extract_domain("https://github.com/foo/bar") == "github.com"


def test_total_by_kind():
    ivs = [Interval(0, 10, "vscode"), Interval(10, 20, "browser")]
    assert total_by_kind(ivs) == {"vscode": 10.0, "browser": 10.0, "other": 0.0}


def test_project_totals_and_domain_totals():
    ivs = [Interval(0, 10, "browser", app="https://docs.python.org/x", project="P1")]
    assert project_totals(ivs) == {"P1": 10.0}
    assert domain_totals(ivs) == {"docs.python.org": 10.0}


def test_daily_series_splitting_day():
    ivs = [Interval(23 * 3600, 25 * 3600, "vscode")]
    series = daily_series(ivs)
    assert len(series) == 2
    assert series[0]["total_seconds"] == 3600.0
    assert series[1]["total_seconds"] == 3600.0
    assert series[0]["date"] == "1970-01-01"
    assert series[1]["date"] == "1970-01-02"


def test_summarize():
    ivs = [Interval(0, 10, "vscode", project="P1"), Interval(10, 20, "browser", app="https://x.com/a")]
    s = summarize(ivs)
    assert s["total_seconds"] == 20.0
    assert s["by_kind"]["vscode"] == 10.0
    assert s["projects"] == {"P1": 10.0}
    assert s["domains"] == {"x.com": 10.0}
