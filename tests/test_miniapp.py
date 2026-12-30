"""Tests for Telegram Mini App stats builders and HTTP surface.

Covers the unified ``build_day`` / ``GET /api/miniapp/day`` contract
(``date, timezone, total_seconds, productive_seconds, other_seconds,
by_app, by_domain, by_project, intervals``), the other miniapp builders,
and their interaction with manual domain -> project rules (domain rules
are loaded from the DB by default and never rewrite stored intervals).

Everything runs offline against in-memory/tmp SQLite only.
"""
import json
import time
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from devtracker import db, miniapp_stats as ms
from devtracker.activity import Interval
from devtracker.config_store import save_domain_project_rules
from devtracker.models import ActivitySession
from devtracker.stats import NO_PROJECT_LABEL

BERLIN = ZoneInfo("Europe/Berlin")
UNIFIED_DAY_KEYS = {
    "date", "timezone", "total_seconds", "productive_seconds", "other_seconds",
    "by_app", "by_domain", "by_project", "intervals",
}
UNIFIED_INTERVAL_KEYS = {
    "start", "end", "start_hm", "end_hm", "duration_seconds",
    "app", "domain", "project", "source", "productive",
}


def ts(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=BERLIN).timestamp()


def iv(start, end, kind="browser", **kw):
    return Interval(start=start, end=end, kind=kind, **kw)


# ---------------------------------------------------------------------------
# build_day: unified contract
# ---------------------------------------------------------------------------

def test_build_day_unified_contract_and_consistency():
    ivs = [
        iv(ts(2026, 1, 15, 9), ts(2026, 1, 15, 10), "vscode", app="Code", project="MyIDE", source="vscode"),
        iv(ts(2026, 1, 15, 10), ts(2026, 1, 15, 10, 30), app="Zen Browser", domain="github.com", source="github"),
        iv(ts(2026, 1, 15, 10, 30), ts(2026, 1, 15, 11), app="Zen Browser", domain="www.youtube.com"),
        iv(ts(2026, 1, 15, 11), ts(2026, 1, 15, 11, 30), "powershell", app="Windows PowerShell", source="powershell"),
        iv(ts(2026, 1, 15, 11, 30), ts(2026, 1, 15, 12), "other", app="Notepad"),
    ]
    day = ms.build_day(ivs, date_str="2026-01-15", rules=[])

    assert set(day.keys()) == UNIFIED_DAY_KEYS
    assert day["date"] == "2026-01-15"
    assert day["timezone"] == "Europe/Berlin"
    assert day["total_seconds"] == 3600.0 + 4 * 1800.0
    assert day["productive_seconds"] == 3600.0 + 2 * 1800.0  # VS Code 3600 + GitHub 1800 + PowerShell 1800
    assert day["other_seconds"] == 3600.0

    # Breakdown rows expose exactly the unified fields.
    for row in day["by_app"]:
        assert set(row.keys()) == {"app", "total_seconds"}
    for row in day["by_domain"]:
        assert set(row.keys()) == {"domain", "total_seconds"}
    for row in day["by_project"]:
        assert set(row.keys()) == {"project", "total_seconds"}

    assert {r["app"]: r["total_seconds"] for r in day["by_app"]} == {
        "Code": 3600.0, "Zen Browser": 3600.0, "Windows PowerShell": 1800.0, "Notepad": 1800.0,
    }
    assert {r["domain"]: r["total_seconds"] for r in day["by_domain"]} == {
        "github.com": 1800.0, "www.youtube.com": 1800.0,
    }
    assert {r["project"]: r["total_seconds"] for r in day["by_project"]} == {
        "MyIDE": 3600.0, NO_PROJECT_LABEL: 7200.0,
    }

    # Breakdowns and intervals are consistent with the totals.
    assert sum(r["total_seconds"] for r in day["by_app"]) == day["total_seconds"]
    assert sum(r["total_seconds"] for r in day["by_project"]) == day["total_seconds"]
    assert sum(r["total_seconds"] for r in day["by_domain"]) == 3600.0

    intervals = day["intervals"]
    assert len(intervals) == 5
    for item in intervals:
        assert set(item.keys()) == UNIFIED_INTERVAL_KEYS
        assert item["source"] in ("vscode", "powershell", "stepik", "github", None)
        assert item["productive"] is (item["source"] is not None)
        assert item["duration_seconds"] == item["end"] - item["start"]
    assert [i["start_hm"] for i in intervals] == ["09:00", "10:00", "10:30", "11:00", "11:30"]
    assert [i["end_hm"] for i in intervals] == ["10:00", "10:30", "11:00", "11:30", "12:00"]
    assert sum(i["duration_seconds"] for i in intervals if i["productive"]) == day["productive_seconds"]


def test_build_day_clips_cross_midnight_and_filters_days():
    crossing = iv(ts(2026, 1, 15, 23, 30), ts(2026, 1, 16, 0, 30), "vscode", app="Code", project="Night", source="vscode")
    next_day = iv(ts(2026, 1, 16, 9), ts(2026, 1, 16, 10), "vscode", app="Code", project="Night", source="vscode")

    day15 = ms.build_day([crossing, next_day], date_str="2026-01-15", rules=[])
    assert day15["total_seconds"] == 1800.0  # only the part before Berlin midnight
    assert len(day15["intervals"]) == 1
    assert day15["intervals"][0]["start_hm"] == "23:30"
    assert day15["intervals"][0]["duration_seconds"] == 1800.0

    day16 = ms.build_day([crossing, next_day], date_str="2026-01-16", rules=[])
    assert day16["total_seconds"] == 1800.0 + 3600.0
    assert len(day16["intervals"]) == 2

    # A date object (not only strings) is accepted.
    assert ms.build_day([next_day], datetime(2026, 1, 16, 12, tzinfo=BERLIN).date(), rules=[])["date"] == "2026-01-16"


def test_build_day_productive_sources_matrix():
    ivs = [
        iv(ts(2026, 1, 15, 9), ts(2026, 1, 15, 9, 10), app="Zen Browser", domain="profile.stepik.org"),
        iv(ts(2026, 1, 15, 9, 10), ts(2026, 1, 15, 9, 20), app="Zen Browser", domain="api.github.com"),
        iv(ts(2026, 1, 15, 9, 20), ts(2026, 1, 15, 9, 30), app="Zen Browser", domain="notgithub.com"),
        iv(ts(2026, 1, 15, 9, 30), ts(2026, 1, 15, 9, 40), app="Zen Browser", domain="github.com.evil.com"),
        iv(ts(2026, 1, 15, 9, 40), ts(2026, 1, 15, 9, 50), app="Zen Browser", domain="chatgpt.com"),
        # Legacy VS Code row without stored source still counts as vscode.
        iv(ts(2026, 1, 15, 9, 50), ts(2026, 1, 15, 10), "vscode", app="Code"),
        iv(ts(2026, 1, 15, 10), ts(2026, 1, 15, 10, 10), "other", app="cmd.exe", process="cmd.exe"),
    ]
    day = ms.build_day(ivs, date_str="2026-01-15", rules=[])
    by_domain = {i["domain"]: i for i in day["intervals"] if i["domain"]}
    assert by_domain["profile.stepik.org"]["source"] == "stepik" and by_domain["profile.stepik.org"]["productive"] is True
    assert by_domain["api.github.com"]["source"] == "github" and by_domain["api.github.com"]["productive"] is True
    assert by_domain["notgithub.com"]["source"] is None and by_domain["notgithub.com"]["productive"] is False
    assert by_domain["github.com.evil.com"]["productive"] is False
    assert by_domain["chatgpt.com"]["productive"] is False

    code = [i for i in day["intervals"] if i["app"] == "Code"][0]
    assert code["source"] == "vscode" and code["productive"] is True
    cmd = [i for i in day["intervals"] if i["app"] == "cmd.exe"][0]
    assert cmd["source"] is None and cmd["productive"] is False

    assert day["productive_seconds"] == 3 * 600.0  # stepik + github + vscode legacy
    assert day["total_seconds"] == 7 * 600.0


def test_build_day_domain_rules_priority_and_privacy():
    rules = [
        {"domain": "github.com", "project": "DevTracker"},
        {"domain": "stepik.org", "project": "Python на Stepik"},
    ]
    ivs = [
        iv(ts(2026, 1, 15, 9), ts(2026, 1, 15, 10), app="Zen Browser", domain="github.com", project=""),
        iv(ts(2026, 1, 15, 10), ts(2026, 1, 15, 11), app="Zen Browser", domain="github.com", project="ExplicitWeb"),
        iv(ts(2026, 1, 15, 11), ts(2026, 1, 15, 12), app="https://stepik.org/lesson?token=TOPSECRET", domain=""),
        iv(ts(2026, 1, 15, 12), ts(2026, 1, 15, 13), app="Zen Browser", domain="youtube.com", project=""),
    ]
    day = ms.build_day(ivs, date_str="2026-01-15", rules=rules)
    projects = [i["project"] for i in day["intervals"]]
    assert projects == ["DevTracker", "ExplicitWeb", "Python на Stepik", ""]
    assert {r["project"]: r["total_seconds"] for r in day["by_project"]} == {
        "DevTracker": 3600.0, "ExplicitWeb": 3600.0, "Python на Stepik": 3600.0, NO_PROJECT_LABEL: 3600.0,
    }
    # URL app reduced to hostname; secret never reaches the payload.
    blob = json.dumps(day, ensure_ascii=False)
    assert "TOPSECRET" not in blob and "token=" not in blob and "/lesson" not in blob
    assert day["intervals"][2]["app"] == "stepik.org"
    assert day["intervals"][2]["domain"] == "stepik.org"
    # Originals untouched (rules apply on copies only).
    assert [i.project for i in ivs] == ["", "ExplicitWeb", "", ""]


def test_build_day_live_empty_and_invalid():
    empty = ms.build_day([], date_str="2026-01-15", rules=[])
    assert set(empty.keys()) == UNIFIED_DAY_KEYS
    assert empty["total_seconds"] == 0.0 and empty["productive_seconds"] == 0.0 and empty["other_seconds"] == 0.0
    assert empty["by_app"] == [] and empty["by_domain"] == [] and empty["by_project"] == [] and empty["intervals"] == []

    with pytest.raises(ValueError, match="invalid_date"):
        ms.build_day([], date_str="2026-13-01", rules=[])
    with pytest.raises(ValueError, match="invalid_date"):
        ms.build_day([], date_str="not-a-date", rules=[])

    now = datetime(2026, 1, 15, 12, 0, tzinfo=BERLIN)
    live = iv(ts(2026, 1, 15, 11), ts(2026, 1, 15, 11, 30), "vscode", app="Code", project="LiveProj", source="vscode")
    today = ms.build_day([], now=now, live=live, rules=[])
    assert today["date"] == "2026-01-15"
    assert today["total_seconds"] == 3600.0  # live snapshot extended to `now`
    assert today["intervals"][0]["project"] == "LiveProj"
    assert today["intervals"][0]["productive"] is True


# ---------------------------------------------------------------------------
# Other miniapp builders (smoke + consistency)
# ---------------------------------------------------------------------------

def _sample_ivs():
    return [
        iv(ts(2026, 1, 15, 9), ts(2026, 1, 15, 11), "vscode", app="Code", project="DevTracker", source="vscode"),
        iv(ts(2026, 1, 15, 11), ts(2026, 1, 15, 12), app="Zen Browser", domain="github.com", source="github"),
        iv(ts(2026, 1, 15, 12), ts(2026, 1, 15, 13), app="Zen Browser", domain="youtube.com"),
        iv(ts(2026, 1, 14, 9), ts(2026, 1, 14, 10), "vscode", app="Code", project="DevTracker", source="vscode"),
    ]


def test_build_home_stats_productivity_consistency():
    ivs = _sample_ivs()
    now = datetime(2026, 1, 15, 14, 0, tzinfo=BERLIN)

    home = ms.build_home(ivs, now=now, rules=[])
    assert home["date"] == "2026-01-15" and home["timezone"] == "Europe/Berlin"
    # Today: VS Code 7200 + GitHub 3600 + YouTube 3600 tracked; YouTube not productive.
    assert home["tracked_seconds"] == 7200.0 + 3600.0 + 3600.0
    assert home["productive_seconds"] == 7200.0 + 3600.0
    assert len(home["hourly"]) == 24
    assert sum(h["tracked_seconds"] for h in home["hourly"]) == home["tracked_seconds"]

    stats = ms.build_stats(ivs, period="7d", group="day", now=now, rules=[])
    assert stats["productive_seconds"] == home["productive_seconds"] + 3600.0  # + yesterday VS Code
    assert sum(d["tracked_seconds"] for d in stats["daily"]) >= stats["tracked_seconds"]

    prod = ms.build_productivity(ivs, period="7d", now=now, rules=[])
    assert prod["total_seconds"] == stats["productive_seconds"]
    assert prod["by_source"]["vscode"] == 7200.0 + 3600.0

    reports = ms.build_reports(ivs, date_str="2026-01-15", now=now, rules=[])
    assert [p["title"] for p in reports["presets"]]  # preset comparisons present
    assert reports["daily"]["productive_seconds"] == home["productive_seconds"]


def test_build_projects_detail_and_compare():
    ivs = _sample_ivs()
    now = datetime(2026, 1, 15, 14, 0, tzinfo=BERLIN)
    rules = [{"domain": "github.com", "project": "DevTracker"}]

    projects = ms.build_projects(ivs, now=now, rules=rules)
    by_name = {p["name"]: p for p in projects["projects"]}
    # VS Code explicit today/yesterday + mapped GitHub today, all DevTracker.
    assert by_name["DevTracker"]["total_seconds"] == 7200.0 + 3600.0 + 3600.0
    assert "Без проекта" not in by_name  # youtube is not productive

    detail = ms.build_project_detail(ivs, "DevTracker", now=now, rules=rules)
    assert detail["found"] is True and detail["total_seconds"] == by_name["DevTracker"]["total_seconds"]
    missing = ms.build_project_detail(ivs, "NoSuchProject", now=now, rules=rules)
    assert missing["found"] is False and missing["total_seconds"] == 0.0

    cmp = ms.build_period_comparison(
        ivs,
        datetime(2026, 1, 15).date(), datetime(2026, 1, 15).date(),
        datetime(2026, 1, 14).date(), datetime(2026, 1, 14).date(),
        rules=rules,
    )
    assert cmp["period1"]["productive_seconds"] == 7200.0 + 3600.0
    assert cmp["period2"]["productive_seconds"] == 3600.0
    assert cmp["delta_seconds"] == 7200.0


def test_settings_info_hides_secrets():
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    ctx = {"user": {"first_name": "A" * 100, "username": "owner", "language_code": "ru"}}
    info = ms.build_settings_info(request, ctx, now=datetime(2026, 1, 15, 12, tzinfo=BERLIN))
    assert info["user"]["first_name"] == "A" * 64  # truncated
    assert info["user"]["username"] == "owner"
    assert info["domain_project_rules_count"] == len(info["domain_project_rules"])
    blob = json.dumps(info, ensure_ascii=False)
    assert "telegram_bot_token" not in blob and "chat_id" not in blob


# ---------------------------------------------------------------------------
# HTTP surface: GET /api/miniapp/day (unified) + DB-loaded domain rules
# ---------------------------------------------------------------------------

class _DummyMonitor:
    def __init__(self, *args, **kwargs):
        pass

    def start(self):
        pass

    def stop(self):
        pass


@pytest.fixture
def miniapp_env(tmp_path, monkeypatch):
    import api.auth as auth_mod
    import devtracker.engine as engine_mod
    import devtracker.main as main_mod
    from devtracker.engine import ActivityEngine

    monkeypatch.setenv("DEVTRACKER_DB", str(tmp_path / "miniapp.db"))
    db.reset_engine()
    fresh = ActivityEngine()
    monkeypatch.setattr(engine_mod, "engine", fresh)
    monkeypatch.setattr(main_mod, "IdleMonitor", _DummyMonitor)
    monkeypatch.setattr(main_mod, "ForegroundMonitor", _DummyMonitor)
    monkeypatch.setattr(main_mod, "ReportScheduler", _DummyMonitor)
    monkeypatch.setattr(
        auth_mod, "check_api_key",
        lambda req: req.headers.get("X-API-Key") == "devtracker-local-token",
    )
    yield fresh
    db.reset_engine()


def test_miniapp_day_http_unified_format_and_db_rules(miniapp_env):
    from api.miniapp_auth import get_miniapp_context
    from devtracker.main import app

    today = datetime.now(BERLIN).date()
    start = datetime(today.year, today.month, today.day, 10, 0, tzinfo=BERLIN).timestamp()

    with TestClient(app) as client:
        # Without verified Telegram initData the day view is never served.
        unauth = client.get("/api/miniapp/day", params={"date": today.isoformat()})
        assert unauth.status_code in (401, 403, 503)

        def fake_ctx():
            return {"user_id": 1, "user": {"id": 1, "first_name": "T"}, "auth_date": 0, "params": {}}

        app.dependency_overrides[get_miniapp_context] = fake_ctx
        try:
            def post(payload):
                r = client.post("/api/event", json=payload, headers={"X-API-Key": "devtracker-local-token"})
                assert r.status_code == 200

            post({"ts": start + 0, "type": "focus", "app": "Zen Browser", "domain": "github.com"})
            post({"ts": start + 100, "type": "focus", "app": "Zen Browser", "domain": "youtube.com"})
            post({"ts": start + 160, "type": "focus", "app": "Code", "process": "Code.exe", "project": "IDEProj", "workspace": "C:\\work\\IDEProj"})
            post({"ts": start + 220, "type": "stop"})

            # Rules persisted in DB are picked up dynamically by build_day.
            save_domain_project_rules([{"domain": "github.com", "project": "DevTracker"}])
            # Stored row itself keeps the empty explicit project.
            with db.session() as s:
                row = s.scalar(select(ActivitySession).where(ActivitySession.domain == "github.com"))
                assert (row.project or "") == ""

            r = client.get("/api/miniapp/day", params={"date": today.isoformat()})
            assert r.status_code == 200, r.text
            day = r.json()
            assert set(day.keys()) == UNIFIED_DAY_KEYS
            assert day["date"] == today.isoformat()
            assert day["timezone"] == "Europe/Berlin"
            assert day["total_seconds"] == 220.0
            assert day["productive_seconds"] == 160.0  # GitHub 100 + VS Code 60
            assert day["other_seconds"] == 60.0
            assert {x["app"]: x["total_seconds"] for x in day["by_app"]} == {"Zen Browser": 160.0, "Code": 60.0}
            assert {x["domain"]: x["total_seconds"] for x in day["by_domain"]} == {"github.com": 100.0, "youtube.com": 60.0}
            assert {x["project"]: x["total_seconds"] for x in day["by_project"]} == {
                "DevTracker": 100.0, "IDEProj": 60.0, NO_PROJECT_LABEL: 60.0,
            }
            assert len(day["intervals"]) == 3
            for item in day["intervals"]:
                assert set(item.keys()) == UNIFIED_INTERVAL_KEYS

            # Invalid date is a safe machine-readable 400.
            bad = client.get("/api/miniapp/day", params={"date": "not-a-date"})
            assert bad.status_code == 400 and bad.json()["detail"] == "invalid_date"

            # Other miniapp endpoints still work behind the same auth.
            home = client.get("/api/miniapp/home").json()
            assert home["productive_seconds"] == 160.0
            assert {p["name"] for p in home["top_projects"]} == {"DevTracker", "IDEProj"}
        finally:
            app.dependency_overrides.pop(get_miniapp_context, None)
