"""Tests for project detection/enrichment, title fallback, DB upsert and domain stats.

All tests run offline and never touch the real user database or running server.
"""
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from devtracker import db
from devtracker.activity import (
    Interval,
    project_from_vscode_title,
    project_from_workspace_path,
)
from devtracker.engine import ActivityEngine
from devtracker.foreground_monitor import ForegroundMonitor
from devtracker.models import ActivitySession
from devtracker.stats import (
    NO_PROJECT_LABEL,
    browser_domain_stats,
    productive_domain_totals,
    productive_project_totals,
    productive_summary,
)


def fm_focus(ts, **extra):
    payload = {
        "ts": ts,
        "type": "focus",
        "app": "Code",
        "process": "code.exe",
        "user_input": False,
        "origin": "foreground_monitor",
    }
    payload.update(extra)
    return payload


def ext_focus(ts, project="", workspace="C:\\work\\" + "proj", language="python"):
    p = {
        "ts": ts,
        "type": "focus",
        "app": "Code",
        "process": "Code.exe",
        "project": project,
    }
    if workspace is not None:
        p["workspace"] = workspace
    if language is not None:
        p["language"] = language
    return p


# ---------------------------------------------------------------------------
# Title fallback parsing helpers
# ---------------------------------------------------------------------------

def test_title_fallback_parsing():
    assert project_from_vscode_title("main.py - DevTracker - Visual Studio Code") == "DevTracker"
    assert project_from_vscode_title("● main.py - DevTracker - Visual Studio Code [Admin]") == "DevTracker"
    assert project_from_vscode_title("Welcome - DevTracker - Visual Studio Code") == "DevTracker"
    assert project_from_vscode_title("main.py - DevTracker [WSL: Ubuntu] - Visual Studio Code") == "DevTracker"
    assert project_from_vscode_title("main.py - DevTracker - Python - Visual Studio Code") == "DevTracker"
    assert project_from_vscode_title("my - file.py - DevTracker - Visual Studio Code") == "DevTracker"
    assert project_from_vscode_title("DevTracker - Visual Studio Code") == "DevTracker"
    # Lone file names, untitled, welcome, non-VS Code are never treated as projects.
    assert project_from_vscode_title("script.py - Visual Studio Code") == ""
    assert project_from_vscode_title("Untitled-1 - Visual Studio Code") == ""
    assert project_from_vscode_title("Welcome - Visual Studio Code") == ""
    assert project_from_vscode_title("Settings - Visual Studio Code") == ""
    assert project_from_vscode_title("Untitled-1 - Visual Studio Code Insiders - Preview") == ""
    assert project_from_vscode_title("somefile.txt - Notepad") == ""
    assert project_from_vscode_title("") == ""
    assert project_from_vscode_title(None) == ""

    assert project_from_workspace_path("C:\\Users\\a\\MyProj\\") == "MyProj"
    assert project_from_workspace_path("/home/a/team.code-workspace") == "team"
    assert project_from_workspace_path("") == ""


# ---------------------------------------------------------------------------
# Engine: enrichment, priority, heartbeat, idle-resume, monotonic races
# ---------------------------------------------------------------------------

def test_engine_monitor_first_then_extension_enriches_without_split():
    e = ActivityEngine()
    e.handle(fm_focus(100.0))
    assert e.current["project"] == ""

    e.handle(ext_focus(101.5, "DevTracker", workspace="C:\\Users\\borde\\DevTracker", language="python"))
    assert e.current["project"] == "DevTracker"
    assert e.current["since"] == 100.0  # start time unchanged

    # Monitor polls without project must not wipe it or split.
    e.handle(fm_focus(102.0))
    e.handle(fm_focus(105.0))
    assert e.current["project"] == "DevTracker"
    assert e.current["since"] == 100.0

    e.finalize(110.0)
    ivs = e.intervals()
    assert len(ivs) == 1
    assert (ivs[0].start, ivs[0].end) == (100.0, 110.0)
    assert ivs[0].project == "DevTracker"
    assert ivs[0].workspace == "C:\\Users\\borde\\DevTracker"
    assert ivs[0].language == "python"


def test_engine_heartbeat_keeps_interval_and_project_switch_splits():
    e = ActivityEngine()
    e.handle(ext_focus(0, "P1"))
    e.handle(ext_focus(30, "P1"))  # heartbeat
    e.handle(fm_focus(35))         # monitor focus without project
    e.handle(ext_focus(59, "P1"))  # another heartbeat
    assert len(e.intervals()) == 0  # still single open interval
    assert e.current["since"] == 0

    e.handle(ext_focus(60, "P2"))
    e.handle(fm_focus(65))
    e.finalize(100)

    ivs = e.intervals()
    assert len(ivs) == 2
    assert (ivs[0].start, ivs[0].end, ivs[0].project) == (0, 60, "P1")
    assert (ivs[1].start, ivs[1].end, ivs[1].project) == (60, 100, "P2")
    assert sum(iv.end - iv.start for iv in ivs) == 100.0


def test_engine_late_extension_event_survives_monotonic_race():
    e = ActivityEngine()
    # Monitor handles its focus at 100.10 first; extension created its event at 100.05.
    e.handle(fm_focus(100.10))
    e.handle(ext_focus(100.05, "DevTracker"))
    assert e.last_ts == 100.10
    assert e.current["project"] == "DevTracker"
    assert e.current["since"] == 100.10

    # Extension switches to NewProj at 101.0, then an OLD delayed event for DevTracker (ts=100.5) arrives.
    e.handle(ext_focus(101.0, "NewProj"))
    e.handle(ext_focus(100.5, "DevTracker"))
    e.finalize(110.0)

    ivs = e.intervals()
    assert [(iv.start, iv.end, iv.project) for iv in ivs] == [
        (100.1, 101.0, "DevTracker"),
        (101.0, 110.0, "NewProj"),
    ]


def test_engine_extension_priority_over_title_fallback_and_ttl_expiry():
    e = ActivityEngine()
    # Fallback via window title while no extension has ever reported.
    e.handle(fm_focus(0, project="TitleProj", project_source="window_title"))
    assert e.current["project"] == "TitleProj"

    # Extension arrives -> overrides title fallback without losing start time.
    e.handle(ext_focus(10, "ExtProj"))
    assert e.current["project"] == "ExtProj"
    assert e.current["since"] == 0

    # Title fallback while extension is alive must NOT override extension data.
    e.handle(fm_focus(20, project="OtherTitle", project_source="window_title"))
    assert e.current["project"] == "ExtProj"

    # Explicit extension "" (folder closed) is also protected from title fallback.
    e.handle(ext_focus(30, "", workspace=None, language=None))
    assert e.current["project"] == ""
    e.handle(fm_focus(35, project="SingleFileGuess", project_source="window_title"))
    assert e.current["project"] == ""
    assert e.current["project_source"] == "extension"

    # Once extension stops reporting beyond TTL, title fallback may apply again.
    e.handle(fm_focus(200, project="FallbackAfterTimeout", project_source="window_title"))
    assert e.current["project"] == "FallbackAfterTimeout"
    assert e.current["project_source"] == "window_title"


def test_engine_idle_resume_preserves_project_with_monitor_noise():
    e = ActivityEngine()
    e.handle(ext_focus(10, "DevTracker"))
    e.handle({"ts": 100, "type": "idle_start"})
    assert e.is_idle()

    # Foreground monitor reports focus on Code during idle (no project, user_input=False).
    e.handle(fm_focus(150))
    assert e.is_idle()
    e.handle(fm_focus(300))

    e.handle({"ts": 700, "type": "idle_end"})
    assert not e.is_idle()
    e.handle({"ts": 800, "type": "stop"})

    ivs = e.intervals()
    assert [(iv.start, iv.end, iv.project) for iv in ivs] == [
        (10, 100, "DevTracker"),
        (700, 800, "DevTracker"),
    ]


def test_engine_workspace_only_derives_project_name():
    e = ActivityEngine()
    e.handle({"ts": 0, "type": "focus", "app": "Code", "process": "Code.exe", "workspace": "C:\\work\\my-repo"})
    assert e.current["project"] == "my-repo"
    assert e.current["workspace"] == "C:\\work\\my-repo"
    e.handle({"ts": 10, "type": "focus", "app": "Code", "process": "Code.exe", "workspace": "C:\\work\\team.code-workspace"})
    e.finalize(20)
    ivs = e.intervals()
    assert ivs[0].project == "my-repo"
    assert ivs[1].project == "team"


# ---------------------------------------------------------------------------
# ForegroundMonitor integration with title fallback + extension TTL
# ---------------------------------------------------------------------------

def test_foreground_monitor_fallback_suppressed_by_live_extension():
    windows = [("main.py - AlphaProj - Visual Studio Code", r"C:\Code\Code.exe")]
    e = ActivityEngine()
    mon = ForegroundMonitor(e, get_foreground=lambda: windows[0], enabled=True)

    mon.poll_once(100.0)
    assert e.current["project"] == "AlphaProj"

    # Title changes (different folder in title) while no extension -> fallback follows.
    windows[0] = ("b.py - BetaProj - Visual Studio Code", r"C:\Code\Code.exe")
    mon.poll_once(120.0)
    assert e.current["project"] == "BetaProj"

    # Transient title without a folder ("main.py - Visual Studio Code") must not wipe known project.
    windows[0] = ("main.py - Visual Studio Code", r"C:\Code\Code.exe")
    mon.poll_once(130.0)
    assert e.current["project"] == "BetaProj"

    # Extension reports authoritative project -> fallback suppressed while alive.
    e.handle(ext_focus(140.0, "ExtProj"))
    windows[0] = ("c.py - TitleOther - Visual Studio Code", r"C:\Code\Code.exe")
    mon.poll_once(150.0)
    assert e.current["project"] == "ExtProj"
    assert e.current["project_source"] == "extension"

    # Extension heartbeat keeps it alive; fallback still suppressed.
    e.handle(ext_focus(235.0, "ExtProj"))
    windows[0] = ("d.py - AnotherTitle - Visual Studio Code", r"C:\Code\Code.exe")
    mon.poll_once(240.0)
    assert e.current["project"] == "ExtProj"


# ---------------------------------------------------------------------------
# SQLite persistence: UPSERT project rules, language/workspace, restart
# ---------------------------------------------------------------------------

@pytest.fixture
def db_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DEVTRACKER_DB", str(tmp_path / "unit.db"))
    db.reset_engine()
    db.init_db()
    yield tmp_path / "unit.db"
    db.reset_engine()


def _rows():
    with db.session() as s:
        rows = s.scalars(select(ActivitySession).order_by(ActivitySession.started_at)).all()
        return [
            {
                "project": r.project or "",
                "language": r.language or "",
                "workspace": r.workspace or "",
                "started_at": r.started_at,
            }
            for r in rows
        ]


def test_db_upsert_never_overwrites_nonempty_project_with_empty(db_env):
    assert db.save_interval_to_db(Interval(1000, 1005, "vscode", app="Code", project="")) is True
    rows = _rows()
    assert len(rows) == 1 and rows[0]["project"] == ""

    # Later checkpoint enriches project, language, workspace.
    assert db.save_interval_to_db(
        Interval(1000, 1010, "vscode", app="Code", project="DevTracker", language="python", workspace="C:\\work\\DevTracker")
    ) is True
    rows = _rows()
    assert len(rows) == 1
    assert rows[0]["project"] == "DevTracker"
    assert rows[0]["language"] == "python"
    assert rows[0]["workspace"] == "C:\\work\\DevTracker"

    # Later empty values (monitor checkpoint / final close with lost context) never wipe it.
    db.save_interval_to_db(Interval(1000, 1020, "vscode", app="Code", project="", language="", workspace=""))
    rows = _rows()
    assert len(rows) == 1
    assert rows[0]["project"] == "DevTracker"
    assert rows[0]["language"] == "python"
    assert rows[0]["workspace"] == "C:\\work\\DevTracker"

    # Enrichment at the exact same ended_at timestamp (no forward movement) still applies.
    db.save_interval_to_db(Interval(1000, 1020, "vscode", app="Code", project="DevTrackerV2"))
    rows = _rows()
    assert len(rows) == 1 and rows[0]["project"] == "DevTrackerV2"
    first_started_at = rows[0]["started_at"]

    loaded = db.load_intervals_from_db()
    assert len(loaded) == 1
    assert loaded[0].project == "DevTrackerV2"
    assert loaded[0].language == "python"
    assert loaded[0].workspace == "C:\\work\\DevTracker"

    # Old history rows with project="" are never modified/backfilled retroactively.
    db.save_interval_to_db(Interval(500, 520, "vscode", app="Code", project=""))
    db.save_interval_to_db(Interval(500, 520, "vscode", app="Code", project=""))
    assert len(_rows()) == 2
    old = [r for r in _rows() if r["started_at"] != first_started_at][0]
    assert old["project"] == ""


# ---------------------------------------------------------------------------
# Stats aggregation rules
# ---------------------------------------------------------------------------

def test_stats_projects_exact_and_domains_exact():
    ivs = [
        Interval(0, 100, "vscode", app="Code", project="DevTracker", source="vscode"),
        Interval(100, 160, "vscode", app="Code", project="", source="vscode"),
        Interval(160, 220, "powershell", app="Windows PowerShell", project="", source="powershell"),
        Interval(220, 320, "browser", app="Zen Browser", domain="chatgpt.com", source=None),
        Interval(320, 420, "browser", app="Zen Browser", domain="www.youtube.com", source=None),
        Interval(420, 520, "browser", app="Zen Browser", domain="stepik.org", source="stepik"),
        Interval(520, 580, "browser", app="Zen Browser", domain="github.com", source="github"),
        Interval(580, 640, "browser", app="Zen Browser", domain="chatgpt.com", project="ChatProj", source=None),
        Interval(640, 700, "browser", app="https://docs.python.org/3/", domain="", source=None),
        Interval(700, 760, "browser", app="Zen Browser", domain="", source=None),
    ]
    proj = productive_project_totals(ivs)
    # Productive intervals without a project: VS Code "" (60) + PowerShell (60) + Stepik (100) + GitHub (60) = 280.
    assert proj == {"DevTracker": 100.0, NO_PROJECT_LABEL: 280.0}
    assert sum(proj.values()) == productive_summary(ivs)["total_seconds"]

    summary = productive_summary(ivs)
    assert summary["total_seconds"] == 380.0
    assert summary["domains"] == {"stepik.org": 100.0, "github.com": 60.0}
    assert summary["stepik_seconds"] == 100.0 and summary["github_seconds"] == 60.0
    assert summary["by_source"] == {
        "stepik": 100.0,
        "github": 60.0,
        "vscode": 160.0,
        "powershell": 60.0,
    }

    rows = browser_domain_stats(ivs)
    by_dom = {r["domain"]: r for r in rows}
    assert "zen browser" not in by_dom
    assert by_dom["chatgpt.com"] == {"domain": "chatgpt.com", "total_seconds": 160.0, "productive": False}
    assert by_dom["www.youtube.com"] == {"domain": "www.youtube.com", "total_seconds": 100.0, "productive": False}
    assert by_dom["docs.python.org"] == {"domain": "docs.python.org", "total_seconds": 60.0, "productive": False}
    assert by_dom["stepik.org"]["productive"] is True and by_dom["stepik.org"]["total_seconds"] == 100.0
    assert by_dom["github.com"]["productive"] is True and by_dom["github.com"]["total_seconds"] == 60.0

    # Sum of productive rows in browser_domain_stats matches productive_domain_totals exactly.
    prod_from_rows = {r["domain"]: r["total_seconds"] for r in rows if r["productive"]}
    assert prod_from_rows == productive_domain_totals(ivs)

    # Subdomains of Stepik/GitHub are marked productive; lookalikes are not.
    sub = browser_domain_stats([
        Interval(0, 10, "browser", app="Zen Browser", domain="profile.stepik.org"),
        Interval(10, 20, "browser", app="Zen Browser", domain="notgithub.com"),
        Interval(20, 30, "browser", app="Zen Browser", domain="github.com.evil.org"),
    ])
    flags = {r["domain"]: r["productive"] for r in sub}
    assert flags == {"profile.stepik.org": True, "notgithub.com": False, "github.com.evil.org": False}


# ---------------------------------------------------------------------------
# Full API integration: enrichment -> SQLite checkpoints/upserts -> restart
# ---------------------------------------------------------------------------

class _DummyMonitor:
    def __init__(self, *args, **kwargs):
        pass

    def start(self):
        pass

    def stop(self):
        pass


@pytest.fixture
def api_env(tmp_path, monkeypatch):
    import api.auth as auth_mod
    import devtracker.engine as engine_mod
    import devtracker.main as main_mod

    monkeypatch.setenv("DEVTRACKER_DB", str(tmp_path / "api.db"))
    db.reset_engine()
    fresh = ActivityEngine()
    monkeypatch.setattr(engine_mod, "engine", fresh)
    monkeypatch.setattr(main_mod, "IdleMonitor", _DummyMonitor)
    monkeypatch.setattr(main_mod, "ForegroundMonitor", _DummyMonitor)
    monkeypatch.setattr(main_mod, "ReportScheduler", _DummyMonitor)
    monkeypatch.setattr(main_mod, "ReportScheduler", _DummyMonitor)
    monkeypatch.setattr(auth_mod, "check_api_key", lambda req: req.headers.get("X-API-Key") == "devtracker-local-token")
    yield {"engine": fresh, "db_path": tmp_path / "api.db"}
    db.reset_engine()


def _post(client, payload):
    r = client.post("/api/event", json=payload, headers={"X-API-Key": "devtracker-local-token"})
    assert r.status_code == 200 and r.json()["ok"] is True


def test_api_end_to_end_projects_domains_and_restart(api_env, monkeypatch):
    import devtracker.engine as engine_mod
    from devtracker.main import app

    e = api_env["engine"]
    base = time.time() - 3600.0

    with TestClient(app) as client:
        _post(client, fm_focus(base))
        # First 5-second checkpoint persists project="".
        assert db.save_interval_to_db(e.snapshot_current(base + 5)) is True

        # Extension arrives slightly late -> enriches open interval without split.
        _post(client, ext_focus(base + 5.2, "DevTracker", workspace=str(api_env["db_path"].parent / "DevTracker")))
        # Second checkpoint must update the SAME DB row's project via upsert.
        assert db.save_interval_to_db(e.snapshot_current(base + 10)) is True
        # Empty monitor event after that must not wipe project in memory.
        _post(client, fm_focus(base + 11))

        # Switch project inside VS Code at base+20 -> split.
        _post(client, ext_focus(base + 20, "OtherProj"))
        # Leave VS Code to ChatGPT -> close OtherProj.
        _post(client, {"ts": base + 30, "type": "focus", "app": "Zen Browser", "domain": "chatgpt.com"})
        _post(client, {"ts": base + 50, "type": "focus", "app": "Zen Browser", "domain": "youtube.com"})
        _post(client, {"ts": base + 60, "type": "focus", "app": "Zen Browser", "domain": "github.com"})
        _post(client, {"ts": base + 70, "type": "stop"})

        # Projects: DevTracker 20s, OtherProj 10s, "Без проекта" 10s (GitHub has no project).
        projects_resp = client.get("/api/stats/projects").json()
        assert set(projects_resp.keys()) == {"projects"}
        proj_map = {p["name"]: p["total_seconds"] for p in projects_resp["projects"]}
        assert proj_map == {"DevTracker": 20.0, "OtherProj": 10.0, NO_PROJECT_LABEL: 10.0}

        summary = client.get("/api/stats/summary").json()
        assert summary["total_seconds"] == 40.0  # 30s VS Code + 10s GitHub; ChatGPT/YouTube excluded
        assert summary["by_source"] == {"stepik": 0.0, "github": 10.0, "vscode": 30.0, "powershell": 0.0}
        assert summary["domains"] == {"github.com": 10.0}
        assert sum(proj_map.values()) == summary["total_seconds"]

        # Default /api/stats/domains returns ALL domains with `productive` flag.
        domains = client.get("/api/stats/domains").json()["domains"]
        dmap = {d["domain"]: d for d in domains}
        assert dmap["chatgpt.com"] == {"domain": "chatgpt.com", "total_seconds": 20.0, "productive": False}
        assert dmap["youtube.com"] == {"domain": "youtube.com", "total_seconds": 10.0, "productive": False}
        assert dmap["github.com"] == {"domain": "github.com", "total_seconds": 10.0, "productive": True}
        assert "zen browser" not in dmap

        # Productive-only scope never includes ChatGPT/YouTube.
        prod_only = client.get("/api/stats/domains?scope=productive").json()["domains"]
        assert {d["domain"] for d in prod_only} == {"github.com"}

        today = client.get("/api/report/today").json()
        assert today["today"]["total_seconds"] == 40.0
        assert "chatgpt" not in today["text"].lower() and "youtube" not in today["text"].lower()

        daily = client.get("/api/stats/daily").json()["days"]
        assert sum(d["total_seconds"] for d in daily) == 40.0

        # Check DB row directly: first checkpoint row was enriched, not duplicated.
        with db.session() as s:
            code_rows = s.scalars(
                select(ActivitySession).where(ActivitySession.project.in_(["DevTracker"]))
            ).all()
            assert len(code_rows) == 1
            assert code_rows[0].project == "DevTracker"
            assert code_rows[0].language == "python"
            assert code_rows[0].workspace

    # Simulate process restart: brand-new engine instance loads SQLite in lifespan.
    fresh2 = ActivityEngine()
    monkeypatch.setattr(engine_mod, "engine", fresh2)
    with TestClient(app) as client2:
        summary2 = client2.get("/api/stats/summary").json()
        assert summary2["total_seconds"] == 40.0
        assert summary2["domains"] == {"github.com": 10.0}
        proj2 = {p["name"]: p["total_seconds"] for p in client2.get("/api/stats/projects").json()["projects"]}
        assert proj2 == {"DevTracker": 20.0, "OtherProj": 10.0, NO_PROJECT_LABEL: 10.0}
        dmap2 = {d["domain"]: d for d in client2.get("/api/stats/domains").json()["domains"]}
        assert dmap2["chatgpt.com"]["total_seconds"] == 20.0 and dmap2["chatgpt.com"]["productive"] is False


def test_db_rows_preserved_without_inventing_old_projects(api_env):
    db.init_db()
    e = api_env["engine"]
    # Old historical row without project must remain "" in SQLite after lifespan cycles.
    assert db.save_interval_to_db(Interval(1_600_000_000, 1_600_000_100, "vscode", app="Code", project=""))
    with TestClient(app_main()) as client:
        proj = client.get("/api/stats/projects").json()["projects"]
        assert {p["name"] for p in proj} == {NO_PROJECT_LABEL}
        assert proj[0]["total_seconds"] == 100.0
    assert e is not None
    with db.session() as s:
        rows = s.scalars(select(ActivitySession)).all()
        assert len(rows) == 1 and rows[0].project == ""


def app_main():
    from devtracker.main import app

    return app


# ---------------------------------------------------------------------------
# JS tests: VS Code extension logic + HTTP transport, and dashboard rendering
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[1]


def test_vscode_extension_ts_and_js_tests():
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js not installed")
    ext_dir = ROOT / "vscode-extension"
    tsc = ext_dir / "node_modules" / "typescript" / "bin" / "tsc"
    if tsc.is_file():
        comp = subprocess.run([node, str(tsc), "-p", "."], cwd=ext_dir, capture_output=True, text=True, timeout=60)
        assert comp.returncode == 0, f"tsc failed:\n{comp.stdout}\n{comp.stderr}"
    res = subprocess.run(
        [node, "--test", "tests/logic.test.js", "tests/transport.test.js"],
        cwd=ext_dir,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert res.returncode == 0, f"node --test failed:\n{res.stdout}\n{res.stderr}"


def test_dashboard_browser_and_projects_js():
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js not installed")
    script = ROOT / "dashboard" / "tests" / "test_dashboard_js.js"
    res = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
    assert "ALL DASHBOARD JS CHECKS PASSED" in res.stdout


# ---------------------------------------------------------------------------
# Session 2: manual domain -> project rules (dynamic, no SQLite rewrite)
#             + GET /api/miniapp/day (full activity of the day)
# ---------------------------------------------------------------------------

import json as _json
from datetime import datetime as _datetime
from datetime import timedelta as _timedelta
from zoneinfo import ZoneInfo as _ZoneInfo

from devtracker import miniapp_stats as _ms
from devtracker.config_store import (
    apply_domain_project_rules as _apply_rules,
    delete_domain_project_rule as _delete_rule,
    interval_project_label as _interval_project_label,
    load_domain_project_rules as _load_rules,
    normalize_domain_project_rules as _normalize_rules,
    normalize_rule_domain as _normalize_rule_domain,
    project_for_domain as _project_for_domain,
    resolve_project as _resolve_project,
    save_domain_project_rules as _save_rules,
    upsert_domain_project_rule as _upsert_rule,
)
from devtracker.models import DomainProjectRule as _DomainProjectRule

_BERLIN = _ZoneInfo("Europe/Berlin")
_EXAMPLE_RULES = [
    {"domain": "github.com", "project": "DevTracker"},
    {"domain": "stepik.org", "project": "Python на Stepik"},
]


def _berlin_ts(year, month, day, hour, minute=0):
    return _datetime(year, month, day, hour, minute, tzinfo=_BERLIN).timestamp()


def test_rule_domain_normalization_strips_url_parts_and_rejects_junk():
    assert _normalize_rule_domain("github.com") == "github.com"
    assert _normalize_rule_domain("*.github.com") == "github.com"
    assert _normalize_rule_domain("*.GitHub.COM.") == "github.com"
    assert _normalize_rule_domain("  STEPik.ORG. ") == "stepik.org"
    assert _normalize_rule_domain("github.com:443") == "github.com"
    # A pasted full URL is reduced to the bare hostname — path/query (which
    # may contain secrets) must never survive normalization.
    cleaned = _normalize_rule_domain("https://GitHub.com/some/repo?token=TOPSECRET")
    assert cleaned == "github.com"
    assert "TOPSECRET" not in cleaned and "/" not in cleaned and "?" not in cleaned
    # Junk is invalid (empty after normalization).
    for bad in ("", "   ", "not a domain", "git_hub.com", "github..com", "-github.com", "github.com-", None, 123):
        assert _normalize_rule_domain(bad) == "", bad

    # Mapping form and strict validation used by the HTTP API.
    assert _normalize_rules({"*.GitHub.com": "DevTracker"}) == [
        {"domain": "github.com", "project": "DevTracker", "enabled": True}
    ]
    with pytest.raises(ValueError, match="invalid_domain"):
        _normalize_rules([{"domain": "bad domain", "project": "X"}], strict=True)
    with pytest.raises(ValueError, match="invalid_project"):
        _normalize_rules([{"domain": "github.com", "project": "  "}], strict=True)
    # Non-strict normalization (internal callers) simply drops bad entries.
    assert _normalize_rules([{"domain": "bad domain", "project": "X"}, {"domain": "github.com", "project": "DevTracker"}]) == [
        {"domain": "github.com", "project": "DevTracker", "enabled": True}
    ]


def test_domain_rule_matching_exact_subdomain_not_lookalike():
    cases = {
        "github.com": "DevTracker",
        "api.github.com": "DevTracker",
        "a.b.github.com": "DevTracker",
        "profile.stepik.org": "Python на Stepik",
        "stepik.org": "Python на Stepik",
        "API.GITHUB.COM.": "DevTracker",
        "github.com:443": "DevTracker",
        # Lookalikes must NOT match: different registrable domains.
        "notgithub.com": "",
        "evilgithub.com": "",
        "github.com.evil.com": "",
        "github.com.evil.org": "",
        "notstepik.org": "",
        "stepik.org.evil.com": "",
        "youtube.com": "",
        "": "",
    }
    for domain, expected in cases.items():
        assert _project_for_domain(domain, _EXAMPLE_RULES) == expected, domain

    # Most specific (longest) rule wins for deep subdomains.
    rules = _EXAMPLE_RULES + [{"domain": "api.github.com", "project": "GitHub API"}]
    assert _project_for_domain("api.github.com", rules) == "GitHub API"
    assert _project_for_domain("www.github.com", rules) == "DevTracker"

    # Mapping form works too, and disabled rules never apply.
    assert _project_for_domain("github.com", {"github.com": "DevTracker"}) == "DevTracker"
    disabled = [{"domain": "github.com", "project": "DevTracker", "enabled": False}]
    assert _project_for_domain("github.com", disabled) == ""


def test_resolve_priority_explicit_project_beats_domain_rule():
    assert _resolve_project("ExplicitProj", "github.com", _EXAMPLE_RULES) == "ExplicitProj"
    assert _resolve_project("", "github.com", _EXAMPLE_RULES) == "DevTracker"
    assert _resolve_project("  ", "profile.stepik.org", _EXAMPLE_RULES) == "Python на Stepik"
    assert _resolve_project("", "youtube.com", _EXAMPLE_RULES) == ""
    assert _resolve_project("", "notgithub.com", _EXAMPLE_RULES) == ""

    gh = Interval(0, 10, "browser", app="Zen Browser", domain="github.com", source="github")
    yt = Interval(10, 20, "browser", app="Zen Browser", domain="youtube.com")
    assert _interval_project_label(gh, _EXAMPLE_RULES) == "DevTracker"
    assert _interval_project_label(yt, _EXAMPLE_RULES) == NO_PROJECT_LABEL


def test_apply_rules_copies_without_mutating_and_uses_hostname_only():
    ivs = [
        Interval(0, 100, "browser", app="Zen Browser", domain="github.com", project="", source="github"),
        Interval(100, 160, "browser", app="Zen Browser", domain="api.github.com", project="ExplicitWeb", source="github"),
        Interval(160, 220, "browser", app="https://profile.stepik.org/lesson?token=TOPSECRET", domain="", project="", source="stepik"),
        Interval(220, 280, "browser", app="Zen Browser", domain="notgithub.com", project="", source=None),
    ]
    out = _apply_rules(ivs, _EXAMPLE_RULES)
    assert [iv.project for iv in out] == ["DevTracker", "ExplicitWeb", "Python на Stepik", ""]
    # Hostname extracted from the legacy URL app; originals untouched.
    assert out[2].domain == "profile.stepik.org"
    assert [iv.project for iv in ivs] == ["", "ExplicitWeb", "", ""]
    assert ivs[2].domain == ""
    assert all(copy is not original for copy, original in zip(out, ivs))


def test_domain_rules_persist_in_db_survive_restart_and_upsert(db_env):
    db.init_db()
    _save_rules(_EXAMPLE_RULES)
    loaded = _load_rules()
    assert loaded == [
        {"domain": "github.com", "project": "DevTracker", "enabled": True},
        {"domain": "stepik.org", "project": "Python на Stepik", "enabled": True},
    ]

    # Upsert by normalized domain updates in place (no duplicates).
    rule = _upsert_rule("*.GitHub.com.", "DevTracker Renamed")
    assert rule == {"domain": "github.com", "project": "DevTracker Renamed", "enabled": True}
    with db.session() as s:
        assert s.scalar(select(_DomainProjectRule)).domain == "github.com"
        assert len(s.scalars(select(_DomainProjectRule)).all()) == 2

    # Survives a simulated process restart (fresh engine, same file DB).
    db.reset_engine()
    assert {r["domain"]: r["project"] for r in _load_rules()} == {
        "github.com": "DevTracker Renamed",
        "stepik.org": "Python на Stepik",
    }

    assert _delete_rule("STEPik.org") is True
    assert _delete_rule("stepik.org") is False
    assert [r["domain"] for r in _load_rules()] == ["github.com"]

    with pytest.raises(ValueError, match="invalid_domain"):
        _upsert_rule("bad domain", "X")
    with pytest.raises(ValueError, match="invalid_project"):
        _upsert_rule("github.com", "  ")


def test_stats_apply_rules_dynamically_without_rewriting_sqlite(db_env):
    db.init_db()
    # "Old" history captured before any rule existed: projects are "" in SQLite.
    assert db.save_interval_to_db(Interval(1_600_000_000, 1_600_000_100, "browser", app="Zen Browser", domain="github.com", project="", source="github"))
    assert db.save_interval_to_db(Interval(1_600_000_100, 1_600_000_160, "browser", app="Zen Browser", domain="profile.stepik.org", project="", source="stepik"))
    assert db.save_interval_to_db(Interval(1_600_000_160, 1_600_000_220, "vscode", app="Code", project="ExplicitProj", source="vscode"))
    assert db.save_interval_to_db(Interval(1_600_000_220, 1_600_000_280, "browser", app="Zen Browser", domain="youtube.com", project="", source=None))
    _save_rules(_EXAMPLE_RULES)

    # Raw load stays faithful to SQLite...
    raw = db.load_intervals_from_db()
    assert [iv.project for iv in raw] == ["", "", "ExplicitProj", ""]
    # ...while stats-time application attributes github/stepik to projects.
    resolved = _apply_rules(raw)  # rules=None -> loaded from DB
    totals = productive_project_totals(resolved)
    assert totals == {"DevTracker": 100.0, "Python на Stepik": 60.0, "ExplicitProj": 60.0}
    assert sum(totals.values()) == productive_summary(resolved)["total_seconds"] == 220.0

    # Optional mapped load also never writes back.
    mapped = db.load_intervals_from_db(apply_domain_rules=True)
    assert [iv.project for iv in mapped] == ["DevTracker", "Python на Stepik", "ExplicitProj", ""]

    # Changing a rule immediately re-attributes the same stored history.
    _upsert_rule("github.com", "Renamed")
    remapped = _apply_rules(db.load_intervals_from_db())
    assert productive_project_totals(remapped)["Renamed"] == 100.0
    assert "DevTracker" not in productive_project_totals(remapped)

    # SQLite rows were never rewritten by any of the above.
    with db.session() as s:
        rows = s.scalars(select(ActivitySession).order_by(ActivitySession.started_at)).all()
        assert [r.project or "" for r in rows] == ["", "", "ExplicitProj", ""]


def _day_intervals():
    return [
        Interval(_berlin_ts(2026, 1, 15, 9), _berlin_ts(2026, 1, 15, 10), "vscode", app="Code", project="MyIDE", source="vscode"),
        Interval(_berlin_ts(2026, 1, 15, 10), _berlin_ts(2026, 1, 15, 10, 30), "browser", app="Zen Browser", domain="github.com", project="", source="github"),
        Interval(_berlin_ts(2026, 1, 15, 10, 30), _berlin_ts(2026, 1, 15, 11), "browser", app="https://profile.stepik.org/course?token=TOPSECRET", domain="", project="", source="stepik"),
        Interval(_berlin_ts(2026, 1, 15, 11), _berlin_ts(2026, 1, 15, 11, 30), "browser", app="Zen Browser", domain="www.youtube.com", project="", source=None),
        Interval(_berlin_ts(2026, 1, 15, 11, 30), _berlin_ts(2026, 1, 15, 12), "browser", app="Zen Browser", domain="chatgpt.com", project="", source=None),
        Interval(_berlin_ts(2026, 1, 15, 12), _berlin_ts(2026, 1, 15, 12, 30), "powershell", app="Windows PowerShell", project="", source="powershell"),
        Interval(_berlin_ts(2026, 1, 15, 12, 30), _berlin_ts(2026, 1, 15, 13), "other", app="Notepad", project="", source=None),
        Interval(_berlin_ts(2026, 1, 15, 13), _berlin_ts(2026, 1, 15, 13, 30), "browser", app="Zen Browser", domain="notgithub.com", project="", source=None),
        # Next local day — must be excluded from the 2026-01-15 view.
        Interval(_berlin_ts(2026, 1, 16, 9), _berlin_ts(2026, 1, 16, 10), "vscode", app="Code", project="MyIDE", source="vscode"),
    ]


_DAY_RULES = _EXAMPLE_RULES + [{"domain": "youtube.com", "project": "Видео"}]


def test_build_day_shows_all_apps_and_sites_productive_unchanged():
    ivs = _day_intervals()
    day = _ms.build_day(ivs, date_str="2026-01-15", rules=_DAY_RULES)

    # Unified contract (merged Session 1 format): exact top-level keys.
    assert set(day.keys()) == {
        "date", "timezone", "total_seconds", "productive_seconds", "other_seconds",
        "by_app", "by_domain", "by_project", "intervals",
    }
    assert day["date"] == "2026-01-15"
    assert day["timezone"] == "Europe/Berlin"
    # Total = everything (incl. YouTube/ChatGPT/Notepad/lookalike) that day.
    assert day["total_seconds"] == 3600.0 + 7 * 1800.0
    # Productive = ONLY stepik + github + VS Code + PowerShell (unchanged rules).
    assert day["productive_seconds"] == 3600.0 + 3 * 1800.0
    assert day["other_seconds"] == day["total_seconds"] - day["productive_seconds"]

    # by_app aggregates every app (browser aggregated across its domains;
    # the legacy URL interval is displayed by its bare hostname).
    assert all(set(r.keys()) == {"app", "total_seconds"} for r in day["by_app"])
    by_app = {r["app"]: r["total_seconds"] for r in day["by_app"]}
    assert by_app == {
        "Code": 3600.0,
        "Zen Browser": 4 * 1800.0,  # github + youtube + chatgpt + notgithub
        "profile.stepik.org": 1800.0,
        "Windows PowerShell": 1800.0,
        "Notepad": 1800.0,
    }
    assert sum(by_app.values()) == day["total_seconds"]

    # by_domain lists every site by bare hostname.
    assert all(set(r.keys()) == {"domain", "total_seconds"} for r in day["by_domain"])
    by_domain = {r["domain"]: r["total_seconds"] for r in day["by_domain"]}
    assert by_domain == {
        "github.com": 1800.0,
        "profile.stepik.org": 1800.0,
        "www.youtube.com": 1800.0,
        "chatgpt.com": 1800.0,
        "notgithub.com": 1800.0,
    }

    # by_project covers the whole day with domain-rule-resolved labels:
    # explicit VS Code project, mapped github/stepik/youtube, and
    # «Без проекта» for the rest (chatgpt + PowerShell + Notepad + lookalike).
    # Mapping YouTube labels it but never makes it productive (see intervals).
    assert all(set(r.keys()) == {"project", "total_seconds"} for r in day["by_project"])
    by_project = {r["project"]: r["total_seconds"] for r in day["by_project"]}
    assert by_project == {
        "MyIDE": 3600.0,
        "DevTracker": 1800.0,
        "Python на Stepik": 1800.0,
        "Видео": 1800.0,
        NO_PROJECT_LABEL: 4 * 1800.0,
    }
    assert sum(by_project.values()) == day["total_seconds"]

    # Intervals: exact unified item shape, chronological, rule-resolved,
    # free of full URLs/secrets; next-day interval excluded.
    intervals = day["intervals"]
    assert len(intervals) == 8
    for item in intervals:
        assert set(item.keys()) == {
            "start", "end", "start_hm", "end_hm", "duration_seconds",
            "app", "domain", "project", "source", "productive",
        }
        assert item["source"] in ("vscode", "powershell", "stepik", "github", None)
        assert item["duration_seconds"] == item["end"] - item["start"] > 0
    assert [e["start_hm"] for e in intervals] == ["09:00", "10:00", "10:30", "11:00", "11:30", "12:00", "12:30", "13:00"]
    assert sum(e["duration_seconds"] for e in intervals) == day["total_seconds"]
    assert sum(e["duration_seconds"] for e in intervals if e["productive"]) == day["productive_seconds"]

    by_dom = {e["domain"]: e for e in intervals if e["domain"]}
    assert by_dom["github.com"]["project"] == "DevTracker"
    assert by_dom["github.com"]["source"] == "github" and by_dom["github.com"]["productive"] is True
    assert by_dom["www.youtube.com"]["project"] == "Видео"
    assert by_dom["www.youtube.com"]["productive"] is False
    assert by_dom["www.youtube.com"]["source"] is None
    assert by_dom["profile.stepik.org"]["app"] == "profile.stepik.org"
    assert by_dom["profile.stepik.org"]["project"] == "Python на Stepik"
    assert by_dom["notgithub.com"]["project"] == ""  # lookalike: no rule match
    blob = _json.dumps(day, ensure_ascii=False)
    assert "TOPSECRET" not in blob and "token=" not in blob and "/course" not in blob

    # Inputs were not mutated.
    assert ivs[1].project == "" and ivs[2].project == "" and ivs[2].domain == ""


def test_build_day_empty_invalid_and_default_today():
    empty = _ms.build_day([], date_str="2026-01-15", rules=[])
    assert set(empty.keys()) == {
        "date", "timezone", "total_seconds", "productive_seconds", "other_seconds",
        "by_app", "by_domain", "by_project", "intervals",
    }
    assert empty["total_seconds"] == 0.0
    assert empty["productive_seconds"] == 0.0 and empty["other_seconds"] == 0.0
    assert empty["by_app"] == [] and empty["by_domain"] == [] and empty["by_project"] == []
    assert empty["intervals"] == []
    with pytest.raises(ValueError, match="invalid_date"):
        _ms.build_day([], date_str="15.01.2026", rules=[])
    with pytest.raises(ValueError, match="invalid_date"):
        _ms.build_day([], date_str="2026-02-30", rules=[])
    # No date -> today in Europe/Berlin; `day=`/`date=` aliases accepted too.
    now = _datetime(2026, 1, 15, 18, 0, tzinfo=_BERLIN)
    assert _ms.build_day([], now=now, rules=[])["date"] == "2026-01-15"
    assert _ms.build_day([], day="2026-01-15", rules=[])["date"] == "2026-01-15"
    assert _ms.build_day([], date="2026-01-15", rules=[])["date"] == "2026-01-15"


def test_miniapp_projects_home_and_detail_use_domain_rules():
    ivs = _day_intervals()
    now = _datetime(2026, 1, 15, 14, 0, tzinfo=_BERLIN)

    projects = _ms.build_projects(ivs, now=now, rules=_DAY_RULES)
    names = {p["name"]: p["total_seconds"] for p in projects["projects"]}
    assert names["DevTracker"] == 1800.0
    assert names["Python на Stepik"] == 1800.0
    assert names[NO_PROJECT_LABEL] == 1800.0  # PowerShell without a project
    assert "Видео" not in names  # YouTube is not productive even when mapped

    detail = _ms.build_project_detail(ivs, "Python на Stepik", now=now, rules=_DAY_RULES)
    assert detail["found"] is True and detail["total_seconds"] == 1800.0
    # Non-productive mapped domains do not turn into productive projects.
    video = _ms.build_project_detail(ivs, "Видео", now=now, rules=_DAY_RULES)
    assert video["found"] is False and video["total_seconds"] == 0.0

    # Productive totals are identical with/without rules — only attribution moves.
    with_rules = _ms.build_home(ivs, now=now, rules=_DAY_RULES)
    without = _ms.build_home(ivs, now=now, rules=[])
    assert with_rules["productive_seconds"] == without["productive_seconds"] == 9000.0
    assert with_rules["tracked_seconds"] == without["tracked_seconds"]
    assert {p["name"] for p in with_rules["top_projects"]} == {"MyIDE", "DevTracker", "Python на Stepik", NO_PROJECT_LABEL}
    assert {p["name"] for p in without["top_projects"]} == {"MyIDE", NO_PROJECT_LABEL}


def test_api_domain_rules_crud_and_dynamic_stats(api_env):
    with TestClient(app_main()) as client:
        base = time.time() - 3600.0

        def post(payload):
            r = client.post("/api/event", json=payload, headers={"X-API-Key": "devtracker-local-token"})
            assert r.status_code == 200 and r.json()["ok"] is True

        post({"ts": base + 0, "type": "focus", "app": "Zen Browser", "domain": "github.com"})
        post({"ts": base + 100, "type": "focus", "app": "Zen Browser", "domain": "profile.stepik.org"})
        post({"ts": base + 160, "type": "focus", "app": "Code", "process": "Code.exe", "project": "IDEProj", "workspace": "C:\\work\\IDEProj"})
        post({"ts": base + 220, "type": "focus", "app": "Zen Browser", "domain": "youtube.com"})
        post({"ts": base + 280, "type": "focus", "app": "powershell.exe", "process": "powershell.exe"})
        post({"ts": base + 340, "type": "focus", "app": "Zen Browser", "domain": "github.com", "project": "ExplicitWeb"})
        post({"ts": base + 400, "type": "stop"})

        def proj_map():
            rows = client.get("/api/stats/projects").json()["projects"]
            return {p["name"]: p["total_seconds"] for p in rows}

        # No rules yet: everything without an explicit project is «Без проекта».
        # Productive: github 100 + stepik 60 + VS Code 60 + PowerShell 60 + ExplicitWeb 60.
        assert proj_map() == {NO_PROJECT_LABEL: 220.0, "IDEProj": 60.0, "ExplicitWeb": 60.0}

        # Create rules (wildcard/case-insensitive domain, subdomain matches).
        r = client.post("/api/domain-project-rules", json={"domain": "*.GitHub.COM", "project": "DevTracker"})
        assert r.status_code == 200 and r.json()["rule"]["domain"] == "github.com"
        r = client.post("/api/domain-project-rules", json={"domain": "stepik.org", "project": "Python на Stepik"})
        assert r.status_code == 200
        rules = client.get("/api/domain-project-rules").json()["rules"]
        assert [x["domain"] for x in rules] == ["github.com", "stepik.org"]

        # Explicit VS Code AND explicit browser projects beat the github rule.
        assert proj_map() == {
            "DevTracker": 100.0, "Python на Stepik": 60.0, "IDEProj": 60.0,
            "ExplicitWeb": 60.0, NO_PROJECT_LABEL: 60.0,
        }
        summary = client.get("/api/stats/summary").json()
        assert summary["total_seconds"] == 340.0
        assert summary["projects"]["DevTracker"] == 100.0
        # Domain totals group by hostname (both github intervals: 100 + 60).
        assert summary["domains"] == {"github.com": 160.0, "profile.stepik.org": 60.0}

        # Domain listing keeps its exact row shape; productive flags unchanged.
        all_domains = {d["domain"]: d for d in client.get("/api/stats/domains").json()["domains"]}
        assert all_domains["youtube.com"] == {"domain": "youtube.com", "total_seconds": 60.0, "productive": False}
        assert all_domains["profile.stepik.org"]["productive"] is True
        prod_only = client.get("/api/stats/domains?scope=productive").json()["domains"]
        assert {d["domain"] for d in prod_only} == {"github.com", "profile.stepik.org"}

        # SQLite rows still hold only explicit projects (no rewrite happened).
        with db.session() as s:
            gh_rows = s.scalars(
                select(ActivitySession).where(ActivitySession.domain == "github.com").order_by(ActivitySession.started_at)
            ).all()
            assert [row.project or "" for row in gh_rows] == ["", "ExplicitWeb"]

        # Replace-all + delete are effective immediately, without a restart.
        r = client.put("/api/domain-project-rules", json={"rules": [{"domain": "github.com", "project": "Renamed"}]})
        assert r.status_code == 200
        assert proj_map() == {"Renamed": 100.0, "IDEProj": 60.0, "ExplicitWeb": 60.0, NO_PROJECT_LABEL: 120.0}
        r = client.delete("/api/domain-project-rules/github.com")
        assert r.json()["deleted"] is True
        assert proj_map() == {"IDEProj": 60.0, "ExplicitWeb": 60.0, NO_PROJECT_LABEL: 220.0}

        # Full URLs are reduced to hostnames; secrets are never echoed/stored.
        r = client.post(
            "/api/domain-project-rules",
            json={"domain": "https://github.com/x?token=TOPSECRET", "project": "DevTracker"},
        )
        assert r.status_code == 200 and r.json()["rule"]["domain"] == "github.com"
        assert "TOPSECRET" not in r.text and "/x" not in r.text
        assert "TOPSECRET" not in client.get("/api/domain-project-rules").text
        assert proj_map()["DevTracker"] == 100.0

        # Invalid rules are rejected wholesale with a generic code.
        r = client.post("/api/domain-project-rules", json={"domain": "bad domain", "project": "X"})
        assert r.status_code == 400 and r.json()["detail"] == "invalid_domain"
        r = client.post("/api/domain-project-rules", json={"domain": "https://github.com/x?token=TOPSECRET", "project": ""})
        assert r.status_code == 400 and r.json()["detail"] == "invalid_project"
        assert "TOPSECRET" not in r.text
        assert [x["domain"] for x in client.get("/api/domain-project-rules").json()["rules"]] == ["github.com"]

        # The same rules can be managed through POST/GET /api/config.
        r = client.post("/api/config", json={"domain_project_rules": [{"domain": "stepik.org", "project": "Python на Stepik"}]})
        assert r.status_code == 200
        cfg = client.get("/api/config").json()
        assert cfg["domain_project_rules"] == [
            {"domain": "stepik.org", "project": "Python на Stepik", "enabled": True}
        ]
        assert proj_map() == {
            "Python на Stepik": 60.0, "IDEProj": 60.0, "ExplicitWeb": 60.0, NO_PROJECT_LABEL: 160.0,
        }


def test_api_miniapp_day_http_shows_all_and_applies_rules(api_env):
    from api.miniapp_auth import get_miniapp_context

    app = app_main()
    today = _datetime.now(_BERLIN).date()
    start = _datetime(today.year, today.month, today.day, 10, 0, tzinfo=_BERLIN).timestamp()

    with TestClient(app) as client:
        # Unauthenticated Mini App requests are never served.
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
            post({"ts": start + 220, "type": "focus", "app": "Zen Browser", "domain": "chatgpt.com"})
            post({"ts": start + 280, "type": "stop"})

            r = client.post("/api/domain-project-rules", json={"domain": "github.com", "project": "DevTracker"})
            assert r.status_code == 200

            r = client.get("/api/miniapp/day", params={"date": today.isoformat()})
            assert r.status_code == 200, r.text
            day = r.json()
            # Unified contract (merged Session 1 format): exact keys only.
            assert set(day.keys()) == {
                "date", "timezone", "total_seconds", "productive_seconds", "other_seconds",
                "by_app", "by_domain", "by_project", "intervals",
            }
            assert day["date"] == today.isoformat()
            assert day["timezone"] == "Europe/Berlin"
            assert day["total_seconds"] == 280.0  # everything tracked that day
            assert day["productive_seconds"] == 160.0  # GitHub 100 + VS Code 60 only
            assert day["other_seconds"] == 120.0

            assert {r["domain"]: r["total_seconds"] for r in day["by_domain"]} == {
                "github.com": 100.0, "youtube.com": 60.0, "chatgpt.com": 60.0,
            }
            assert {r["app"]: r["total_seconds"] for r in day["by_app"]} == {
                "Zen Browser": 220.0, "Code": 60.0,
            }
            # Whole-day projects: mapped GitHub + explicit IDE; the rest is
            # «Без проекта» (YouTube/ChatGPT are tracked but not productive).
            assert {r["project"]: r["total_seconds"] for r in day["by_project"]} == {
                "DevTracker": 100.0, "IDEProj": 60.0, NO_PROJECT_LABEL: 120.0,
            }
            assert len(day["intervals"]) == 4
            gh = [iv for iv in day["intervals"] if iv["domain"] == "github.com"][0]
            assert gh["project"] == "DevTracker" and gh["source"] == "github" and gh["productive"] is True
            yt = [iv for iv in day["intervals"] if iv["domain"] == "youtube.com"][0]
            assert yt["productive"] is False and yt["source"] is None

            # Bad date -> safe 400 code; `day=` alias works as well.
            bad = client.get("/api/miniapp/day", params={"date": "2026-02-30"})
            assert bad.status_code == 400 and bad.json()["detail"] == "invalid_date"
            alias = client.get("/api/miniapp/day", params={"day": today.isoformat()})
            assert alias.status_code == 200 and alias.json()["date"] == today.isoformat()

            # Other Mini App views use the same dynamic attribution.
            projects = client.get("/api/miniapp/projects").json()
            assert {p["name"] for p in projects["projects"]} == {"DevTracker", "IDEProj"}
            stats = client.get("/api/miniapp/stats", params={"period": "7d", "group": "day"}).json()
            assert stats["productive_seconds"] == 160.0
            detail = client.get("/api/miniapp/project", params={"name": "DevTracker"}).json()
            assert detail["found"] is True and detail["total_seconds"] == 100.0
            rules = client.get("/api/miniapp/domain-project-rules").json()["rules"]
            assert rules == [{"domain": "github.com", "project": "DevTracker", "enabled": True}]
        finally:
            app.dependency_overrides.pop(get_miniapp_context, None)
