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
