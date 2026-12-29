"""Productive activity filtering tests.

Covers:
1. Stepik counted; 2. GitHub counted; 3. YouTube excluded; 4. ChatGPT excluded;
5. Arbitrary other sites excluded; 6. VS Code counted; 7. Windows PowerShell counted;
8. CMD and other terminals excluded; 9. Idle > 600s stops accounting;
10. Return after idle resumes allowed source only; 11. Switching splits intervals
without double counting; 12. Restart preserves statistics and settings.

Runs entirely offline: no real browser or manual Windows interaction needed.
"""
import time
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from devtracker import db
from devtracker.activity import Interval, classify_source, domain_matches
from devtracker.config import Config
from devtracker.engine import ActivityEngine
from devtracker.foreground_monitor import ForegroundMonitor
from devtracker.idle_monitor import IdleMonitor
from devtracker.stats import productive_by_source, productive_summary


@pytest.fixture(autouse=True)
def _reset_config_singleton():
    from devtracker.config import reset_config

    reset_config()
    yield
    reset_config()


def totals(engine):
    return productive_by_source(engine.intervals())


# ---------------------------------------------------------------------------
# 1–8: source classification and productive accounting
# ---------------------------------------------------------------------------

def test_1_stepik_counted():
    e = ActivityEngine()
    e.handle({"ts": 100, "type": "focus", "app": "Zen Browser", "domain": "stepik.org"})
    e.handle({"ts": 160, "type": "focus", "app": "Zen Browser", "domain": "www.stepik.org"})
    e.handle({"ts": 220, "type": "focus", "app": "Zen Browser", "url": "https://profile.stepik.org/profile/1?token=secret"})
    e.handle({"ts": 280, "type": "stop"})
    s = totals(e)
    assert s["stepik"] == 180.0
    assert s["github"] == 0.0
    # Only domain is kept on intervals (no URL path/query leakage).
    for iv in e.intervals():
        assert "token" not in iv.domain and "/lesson" not in iv.domain


def test_2_github_counted():
    e = ActivityEngine()
    e.handle({"ts": 0, "type": "focus", "app": "Zen Browser", "domain": "github.com"})
    e.handle({"ts": 50, "type": "focus", "app": "Zen Browser", "domain": "gist.github.com"})
    e.handle({"ts": 120, "type": "stop"})
    assert totals(e)["github"] == 120.0


@pytest.mark.parametrize("app,domain,url", [
    ("Zen Browser", "youtube.com", None),
    ("Zen Browser", "www.youtube.com", None),
    ("Zen Browser", None, "https://www.youtube.com/watch?v=abc"),
    ("Zen Browser", None, None),  # OS foreground only, no URL -> cannot verify
    ("YouTube - Zen Browser", None, None),  # window title must NOT be treated as domain
])
def test_3_youtube_not_counted(app, domain, url):
    e = ActivityEngine()
    e.handle({"ts": 0, "type": "focus", "app": "Code"})
    payload = {"ts": 30, "type": "focus", "app": app}
    if domain:
        payload["domain"] = domain
    if url:
        payload["url"] = url
    e.handle(payload)
    e.finalize(300)
    s = totals(e)
    assert s["stepik"] == 0.0 and s["github"] == 0.0
    # Only the initial 30s of VS Code counted.
    assert s["vscode"] == 30.0


@pytest.mark.parametrize("domain,title", [
    ("chatgpt.com", None),
    ("www.chatgpt.com", None),
    ("chat.openai.com", None),
    (None, "ChatGPT - Zen Browser"),
])
def test_4_chatgpt_not_counted(domain, title):
    e = ActivityEngine()
    e.handle({"ts": 0, "type": "focus", "app": title or "Zen Browser", "domain": domain or ""})
    e.finalize(120)
    assert productive_summary(e.intervals())["total_seconds"] == 0.0


@pytest.mark.parametrize("domain", [
    "notstepik.org",
    "stepik.org.evil.com",
    "fake-stepik.org",
    "stepikorg.com",
    "notgithub.com",
    "github.com.evil.org",
    "mygithub.com",
    "github.io",  # not github.com
    "github.dev",
    "example.com",
    "mail.google.com",
])
def test_5_any_other_site_not_counted(domain):
    assert domain_matches(domain, "stepik.org") is False
    assert domain_matches(domain, "github.com") is False
    e = ActivityEngine()
    e.handle({"ts": 0, "type": "focus", "app": "Zen Browser", "domain": domain})
    e.finalize(100)
    assert productive_summary(e.intervals())["total_seconds"] == 0.0


def test_5b_subdomain_matching_is_strict():
    assert domain_matches("stepik.org", "stepik.org") is True
    assert domain_matches("sub.stepik.org", "stepik.org") is True
    assert domain_matches("https://learn.stepik.org:443/x", "stepik.org") is True
    assert domain_matches("stepik.org.attacker.net", "stepik.org") is False
    assert domain_matches("attackerstepik.org", "stepik.org") is False


def test_6_vscode_counted():
    for app, proc in [
        ("Code", ""),
        ("Visual Studio Code", ""),
        (r"C:\Program Files\Microsoft VS Code\Code.exe", ""),
        ("project.py - Code", "code.exe"),
    ]:
        e = ActivityEngine()
        e.handle({"ts": 0, "type": "focus", "app": app, "process": proc, "project": "demo"})
        e.finalize(75)
        assert totals(e)["vscode"] == 75.0, (app, proc)


def test_7_windows_powershell_counted():
    for app, proc in [
        ("Windows PowerShell", ""),
        ("PowerShell", ""),
        ("powershell.exe", ""),
        (r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe", ""),
        ("Windows PowerShell", "powershell.exe"),
    ]:
        e = ActivityEngine()
        e.handle({"ts": 0, "type": "focus", "app": app, "process": proc})
        e.finalize(90)
        assert totals(e)["powershell"] == 90.0, (app, proc)


@pytest.mark.parametrize("app,proc", [
    ("cmd.exe", ""),
    ("cmd", ""),
    ("Command Prompt", "cmd.exe"),
    (r"C:\Windows\System32\cmd.exe", "cmd.exe"),
    ("CMD", "cmd.exe"),
    ("Git Bash", "bash.exe"),
    ("Windows Terminal", "WindowsTerminal.exe"),
    ("bash.exe", "bash.exe"),
])
def test_8_cmd_and_other_terminals_not_counted(app, proc):
    e = ActivityEngine()
    e.handle({"ts": 0, "type": "focus", "app": app, "process": proc})
    e.finalize(200)
    assert productive_summary(e.intervals())["total_seconds"] == 0.0
    assert classify_source(app=app, process=proc) is None


def test_github_desktop_and_git_terminal_not_counted():
    for app, proc in [
        ("GitHub Desktop", "GitHubDesktop.exe"),
        ("GitHub - Visual Studio Code", "Code.exe"),  # VS Code is VS Code (allowed as VS Code, not GitHub)
        ("git - Git Bash", "bash.exe"),
        ("github.com", "notepad.exe"),
        ("notepad.exe", "notepad.exe"),
    ]:
        e = ActivityEngine()
        e.handle({"ts": 0, "type": "focus", "app": app, "process": proc, "domain": "github.com" if proc == "notepad.exe" else ""})
        e.finalize(60)
        s = totals(e)
        assert s["github"] == 0.0 and s["powershell"] == 0.0
        assert s["stepik"] == 0.0


# ---------------------------------------------------------------------------
# 9 & 10: idle timeout 600s, no idle time counted, resume on return
# ---------------------------------------------------------------------------

def test_idle_timeout_setting_is_600():
    assert Config(env={}).idle_timeout_seconds == 600.0


def test_9_idle_over_600_seconds_stops_counting():
    e = ActivityEngine()
    base = 1_700_000_000.0
    e.handle({"ts": base, "type": "focus", "app": "powershell.exe", "process": "powershell.exe"})

    fake_idle = {"v": 0.0}
    mon = IdleMonitor(e, idle_timeout=600.0, get_idle=lambda: fake_idle["v"])

    # 599 seconds of inactivity -> not yet idle, monitor has not stopped it yet.
    fake_idle["v"] = 599.0
    mon._poll_once(now=base + 599.0)
    assert not e.is_idle()
    assert e.current is not None

    # 601 seconds since last input -> idle detected; interval closed at last input
    # timestamp (base), so the 601s of inactivity are NOT counted.
    fake_idle["v"] = 601.0
    mon._poll_once(now=base + 601.0)
    assert e.is_idle()
    assert e.current is None

    # Much later (another 2 hours of idle) -> still nothing counted.
    fake_idle["v"] = 7801.0
    mon._poll_once(now=base + 7801.0)
    e.handle({"ts": base + 7801.0, "type": "tick"})
    assert totals(e)["powershell"] == 0.0


def test_9b_engine_idle_excludes_inactive_gap():
    e = ActivityEngine()
    e.handle({"ts": 0, "type": "focus", "app": "Code"})
    e.handle({"ts": 120, "type": "idle_start"})
    e.handle({"ts": 1200, "type": "idle_end"})
    e.handle({"ts": 1200, "type": "focus", "app": "Code"})
    e.handle({"ts": 1300, "type": "stop"})
    ivs = e.intervals()
    # Active intervals: 0..120 and 1200..1300 (idle 120..1200 excluded).
    assert [(iv.start, iv.end) for iv in ivs] == [(0, 120), (1200, 1300)]
    assert totals(e)["vscode"] == 220.0


def test_10_return_after_idle_resumes_allowed_source():
    e = ActivityEngine()
    e.handle({"ts": 10, "type": "focus", "app": "Zen Browser", "domain": "stepik.org"})
    e.handle({"ts": 110, "type": "idle_start"})
    # User returns after idle; no extra focus event needed.
    e.handle({"ts": 1010, "type": "idle_end"})
    e.handle({"ts": 1110, "type": "stop"})
    ivs = e.intervals()
    stepik_ivs = [iv for iv in ivs if iv.source == "stepik"]
    assert [(iv.start, iv.end) for iv in stepik_ivs] == [(10, 110), (1010, 1110)]
    assert totals(e)["stepik"] == 200.0


def test_10b_resume_when_foreground_changed_to_disallowed_during_idle():
    e = ActivityEngine()
    e.handle({"ts": 0, "type": "focus", "app": "Code", "process": "code.exe"})
    e.handle({"ts": 600, "type": "idle_start"})
    # A programmatic focus change during idle must NOT cancel idle or count time.
    e.handle({"ts": 650, "type": "focus", "app": "cmd.exe", "process": "cmd.exe", "user_input": False})
    assert e.is_idle()
    # User returns to machine while cmd.exe is in foreground -> CMD is not allowed.
    e.handle({"ts": 700, "type": "idle_end"})
    e.finalize(800)
    assert totals(e)["vscode"] == 600.0
    assert totals(e)["powershell"] == 0.0


def test_10c_return_via_idle_monitor():
    e = ActivityEngine()
    base = 1_700_000_000.0
    e.handle({"ts": base, "type": "focus", "app": "powershell.exe", "process": "powershell.exe"})
    fake_idle = {"v": 0.0}
    mon = IdleMonitor(e, idle_timeout=600.0, get_idle=lambda: fake_idle["v"])
    # User was active for the first 50s (last input at base+50), then idle for 650s.
    fake_idle["v"] = 650.0
    mon._poll_once(now=base + 50.0 + 650.0)
    assert e.is_idle()
    # User returns at base+700; next poll sees idle=1s.
    fake_idle["v"] = 1.0
    mon._poll_once(now=base + 701.0)
    assert not e.is_idle()
    e.finalize(base + 751.0)
    assert totals(e)["powershell"] == 100.0  # 50s before last input + 50s after return


# ---------------------------------------------------------------------------
# 11: switching between allowed and disallowed sources
# ---------------------------------------------------------------------------

def test_11_switching_allowed_sources_splits_intervals():
    e = ActivityEngine()
    seq = [
        (0, "focus", {"app": "Zen Browser", "domain": "stepik.org"}),          # Stepik 0..60
        (60, "focus", {"app": "Zen Browser", "domain": "github.com"}),          # GitHub 60..150
        (150, "focus", {"app": "Code", "process": "code.exe"}),                 # VS Code 150..250
        (250, "focus", {"app": "Windows PowerShell", "process": "powershell.exe"}),  # PS 250..300
        (300, "focus", {"app": "Zen Browser", "domain": "youtube.com"}),        # YouTube (0 productive)
        (360, "focus", {"app": "cmd.exe", "process": "cmd.exe"}),               # CMD (0 productive)
        (420, "focus", {"app": "Zen Browser", "domain": "stepik.org"}),         # Stepik 420..480
        (480, "focus", {"app": "Visual Studio Code", "process": "code.exe"}),   # VS Code 480..540
    ]
    for ts, t, extra in seq:
        e.handle({"ts": ts, "type": t, **extra})
    e.finalize(540)

    s = totals(e)
    assert s["stepik"] == 60 + 60 == 120.0
    assert s["github"] == 90.0
    assert s["vscode"] == 100 + 60 == 160.0
    assert s["powershell"] == 50.0

    summary = productive_summary(e.intervals())
    assert summary["total_seconds"] == 120.0 + 90.0 + 160.0 + 50.0
    # Verify no overlaps and exact switching boundaries in productive intervals.
    prod = [iv for iv in e.intervals() if iv.source]
    for a, b in zip(prod, prod[1:]):
        assert a.end <= b.start
    assert [(iv.start, iv.end, iv.source) for iv in prod] == [
        (0, 60, "stepik"),
        (60, 150, "github"),
        (150, 250, "vscode"),
        (250, 300, "powershell"),
        (420, 480, "stepik"),
        (480, 540, "vscode"),
    ]


def test_11b_stale_browser_stop_does_not_kill_powershell():
    e = ActivityEngine()
    e.handle({"ts": 100, "type": "focus", "app": "Zen Browser", "domain": "stepik.org"})
    e.handle({"ts": 150, "type": "focus", "app": "Windows PowerShell", "process": "powershell.exe"})
    # Late browser stop for the old tab arrives AFTER user already switched to PowerShell.
    e.handle({"ts": 152, "type": "stop", "app": "Zen Browser", "domain": "stepik.org"})
    e.finalize(200)
    s = totals(e)
    assert s["stepik"] == 50.0
    assert s["powershell"] == 50.0  # 150..200 uninterrupted


def test_11c_heartbeats_do_not_split_or_double_count():
    e = ActivityEngine()
    for ts in (0, 30, 60, 90, 120):
        e.handle({"ts": ts, "type": "focus", "app": "Zen Browser", "domain": "github.com"})
    e.finalize(150)
    ivs = [iv for iv in e.intervals() if iv.source == "github"]
    assert len(ivs) == 1 and (ivs[0].start, ivs[0].end) == (0, 150)
    assert totals(e)["github"] == 150.0


# ---------------------------------------------------------------------------
# ForegroundMonitor integration (process identity, no title guessing)
# ---------------------------------------------------------------------------

def test_foreground_monitor_process_and_domain_flow():
    e = ActivityEngine()
    windows = [
        ("Untitled - Visual Studio Code", r"C:\Program Files\Microsoft VS Code\Code.exe"),
        ("Changing tab title — Zen Browser", r"C:\Program Files\Zen Browser\zen.exe"),
        ("Another page — Zen Browser", r"C:\Program Files\Zen Browser\zen.exe"),
        ("Windows PowerShell", r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"),
        ("C:\\Windows\\system32\\cmd.exe", r"C:\Windows\System32\cmd.exe"),
    ]
    idx = {"i": 0}
    fg = ForegroundMonitor(e, get_foreground=lambda: windows[idx["i"]], enabled=True)
    # Force self.enabled True but avoid DB overrides lookups being affected.
    fg.enabled = True

    fg.poll_once(1000.0)
    idx["i"] = 1
    fg.poll_once(1010.0)
    # Extension reports domain for active tab in Zen
    e.handle({"ts": 1012.0, "type": "focus", "app": "Zen Browser", "process": "zen.exe", "domain": "stepik.org"})
    # Title changed in Zen while still in same process -> monitor must NOT send focus
    idx["i"] = 2
    fg.poll_once(1020.0)
    assert e.current["domain"] == "stepik.org"

    idx["i"] = 3
    fg.poll_once(1030.0)
    idx["i"] = 4
    fg.poll_once(1040.0)
    e.finalize(1050.0)

    s = totals(e)
    assert s["vscode"] == 10.0  # 1000..1010
    assert s["stepik"] == 18.0  # 1012..1030
    assert s["powershell"] == 10.0  # 1030..1040
    # cmd.exe from 1040..1050 not counted
    assert s["github"] == 0.0


# ---------------------------------------------------------------------------
# 12: persistence, restart, migrations, old history and settings preservation
# ---------------------------------------------------------------------------

def test_12_restart_preserves_statistics(tmp_path, monkeypatch):
    db_file = tmp_path / "restart.db"
    monkeypatch.setenv("DEVTRACKER_DB", str(db_file))
    db.reset_engine()
    db.init_db()

    e1 = ActivityEngine(on_close=db.save_interval_to_db)
    e1.handle({"ts": 1000, "type": "focus", "app": "Zen Browser", "domain": "stepik.org"})
    e1.handle({"ts": 1120, "type": "focus", "app": "Code", "process": "code.exe"})
    e1.handle({"ts": 1300, "type": "focus", "app": "cmd.exe", "process": "cmd.exe"})
    e1.handle({"ts": 1400, "type": "focus", "app": "Windows PowerShell", "process": "powershell.exe"})
    e1.handle({"ts": 1460, "type": "stop"})
    before = productive_summary(e1.intervals())

    # Simulate full process restart: dispose engine connection, create fresh engine.
    db.reset_engine()
    e2 = ActivityEngine(on_close=db.save_interval_to_db)
    assert e2.intervals() == []  # memory is empty before loading DB
    e2.add_intervals(db.load_intervals_from_db())
    after = productive_summary(e2.intervals())

    assert before["total_seconds"] == after["total_seconds"] == 120 + 180 + 60
    assert after["stepik_seconds"] == 120.0
    assert after["vscode_seconds"] == 180.0
    assert after["powershell_seconds"] == 60.0

    # Repeated startup migration must be idempotent and never duplicate intervals.
    db.init_db()
    e2.add_intervals(db.load_intervals_from_db())
    assert productive_summary(e2.intervals())["total_seconds"] == before["total_seconds"]
    db.reset_engine()


def test_12b_checkpoint_open_interval_no_duplicates_or_loss(tmp_path, monkeypatch):
    db_file = tmp_path / "checkpoint.db"
    monkeypatch.setenv("DEVTRACKER_DB", str(db_file))
    db.reset_engine()
    db.init_db()

    # Case A: simulated crash after checkpoints (no graceful finalize).
    e1 = ActivityEngine(on_close=db.save_interval_to_db)
    e1.handle({"ts": 5000, "type": "focus", "app": "Zen Browser", "domain": "github.com"})
    snap1 = e1.snapshot_current(5030)
    db.save_interval_to_db(snap1)
    snap2 = e1.snapshot_current(5060)
    db.save_interval_to_db(snap2)
    # Now graceful close arrives later and must update the SAME row, not insert a new one.
    e1.handle({"ts": 5100, "type": "stop"})

    db.reset_engine()
    e2 = ActivityEngine()
    e2.add_intervals(db.load_intervals_from_db())
    assert len(e2.intervals()) == 1
    assert totals(e2)["github"] == 100.0  # 5000..5100 counted exactly once

    # Case B: hard kill without final close -> last checkpoint is recovered.
    e3 = ActivityEngine()
    e3.handle({"ts": 6000, "type": "focus", "app": "Code", "process": "code.exe"})
    db.save_interval_to_db(e3.snapshot_current(6075))
    # simulate process termination (nothing else runs)
    db.reset_engine()
    e4 = ActivityEngine()
    e4.add_intervals(db.load_intervals_from_db())
    assert totals(e4)["vscode"] == 75.0
    assert totals(e4)["github"] == 100.0
    db.reset_engine()


def test_legacy_schema_migration_preserves_rows_and_config(tmp_path, monkeypatch):
    import sqlite3

    db_file = tmp_path / "legacy.db"
    # Build a pre-migration database by hand (no domain/source columns, 1 existing row).
    con = sqlite3.connect(str(db_file))
    con.execute(
        """CREATE TABLE activity_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            app_type VARCHAR(32) NOT NULL DEFAULT 'vscode',
            app_name VARCHAR(255) NOT NULL DEFAULT '',
            project VARCHAR(255) NOT NULL DEFAULT '',
            language VARCHAR(64),
            workspace VARCHAR(255),
            started_at DATETIME NOT NULL,
            ended_at DATETIME,
            is_active BOOLEAN NOT NULL DEFAULT 0
        )"""
    )
    con.execute(
        "INSERT INTO activity_sessions (app_type, app_name, project, started_at, ended_at, is_active) VALUES (?, ?, ?, ?, ?, ?)",
        (
            "vscode",
            "Code",
            "old-project",
            datetime.fromtimestamp(100, tz=timezone.utc).replace(tzinfo=None).isoformat(sep=" "),
            datetime.fromtimestamp(160, tz=timezone.utc).replace(tzinfo=None).isoformat(sep=" "),
            0,
        ),
    )
    con.commit()
    con.close()

    monkeypatch.setenv("DEVTRACKER_DB", str(db_file))
    db.reset_engine()
    db.init_db()

    # Old row preserved and attributed to VS Code productive source.
    ivs = db.load_intervals_from_db()
    assert len(ivs) == 1 and ivs[0].source == "vscode" and ivs[0].project == "old-project"
    assert productive_by_source(ivs)["vscode"] == 60.0

    # Column migration happened in place.
    con = sqlite3.connect(str(db_file))
    cols = {r[1] for r in con.execute("PRAGMA table_info(activity_sessions)")}
    assert {"domain", "source"}.issubset(cols)
    assert con.execute("SELECT COUNT(*) FROM activity_sessions").fetchone()[0] == 1
    con.close()

    # Save settings overrides -> survive restart.
    from devtracker.config_store import load_overrides, save_overrides
    save_overrides({"idle_timeout_seconds": 600, "daily_goal_hours": 3.5, "tracking_enabled": True})
    db.reset_engine()
    ov = load_overrides()
    assert ov["idle_timeout_seconds"] == 600
    assert ov["daily_goal_hours"] == 3.5
    db.reset_engine()


# ---------------------------------------------------------------------------
# API-level productive filtering & FastAPI restart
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
    import devtracker.engine as engine_mod
    import devtracker.main as main_mod
    import api.auth as auth_mod

    monkeypatch.setenv("DEVTRACKER_DB", str(tmp_path / "api.db"))
    db.reset_engine()
    fresh = ActivityEngine()
    monkeypatch.setattr(engine_mod, "engine", fresh)
    monkeypatch.setattr(main_mod, "IdleMonitor", _DummyMonitor)
    monkeypatch.setattr(main_mod, "ForegroundMonitor", _DummyMonitor)
    monkeypatch.setattr(main_mod, "ReportScheduler", _DummyMonitor)
    monkeypatch.setattr(auth_mod, "check_api_key", lambda req: req.headers.get("X-API-Key") == "devtracker-local-token")
    yield {"engine": fresh}
    db.reset_engine()


def test_api_endpoints_report_only_productive_sources(api_env):
    with TestClient(main_app()) as client:
        base = time.time() - 1000
        events = [
            {"ts": base + 0, "type": "focus", "app": "Zen Browser", "domain": "stepik.org"},
            {"ts": base + 100, "type": "focus", "app": "Zen Browser", "domain": "youtube.com"},
            {"ts": base + 200, "type": "focus", "app": "Zen Browser", "domain": "github.com"},
            {"ts": base + 300, "type": "focus", "app": "cmd.exe", "process": "cmd.exe"},
            {"ts": base + 400, "type": "focus", "app": "powershell.exe", "process": "powershell.exe"},
            {"ts": base + 500, "type": "stop"},
        ]
        for ev in events:
            r = client.post("/api/event", json=ev, headers={"X-API-Key": "devtracker-local-token"})
            assert r.status_code == 200

        cfg = client.get("/api/config").json()
        assert cfg["idle_timeout_seconds"] == 600

        summary = client.get("/api/stats/summary").json()
        assert summary["total_seconds"] == 100 + 100 + 100
        assert summary["by_source"] == {"stepik": 100.0, "github": 100.0, "vscode": 0.0, "powershell": 100.0}

        daily = client.get("/api/stats/daily").json()
        assert len(daily["days"]) == 1
        day = daily["days"][0]
        assert day["total_seconds"] == 300.0
        assert day["stepik_seconds"] == 100.0 and day["github_seconds"] == 100.0
        assert day["powershell_seconds"] == 100.0

        # /api/stats/domains lists ALL observed browser domains with a `productive`
        # flag; productive reports (/api/stats/summary, daily/weekly, reports) stay clean.
        domains = client.get("/api/stats/domains").json()["domains"]
        by_name = {d["domain"]: d for d in domains}
        assert by_name["youtube.com"]["productive"] is False
        assert by_name["stepik.org"]["productive"] is True
        assert by_name["github.com"]["productive"] is True
        prod_domains = client.get("/api/stats/domains?scope=productive").json()["domains"]
        assert {d["domain"] for d in prod_domains} == {"stepik.org", "github.com"}
        assert "youtube.com" not in summary["domains"]
        assert summary["domains"] == {"stepik.org": 100.0, "github.com": 100.0}

        report = client.get("/api/report/today").json()
        assert report["today"]["total_seconds"] == 300.0
        assert "Stepik" in report["text"] and "PowerShell" in report["text"]

        weekly = client.get("/api/stats/weekly").json()
        assert weekly["weeks"][-1]["total_seconds"] == 300.0


def test_fastapi_restart_keeps_stats_and_settings(api_env, monkeypatch):
    import devtracker.engine as engine_mod
    import api.auth as auth_mod

    monkeypatch.setattr(auth_mod, "check_api_key", lambda req: True)
    base = 1_700_000_000.0
    with TestClient(main_app()) as client:
        r = client.post("/api/config", json={"idle_timeout_seconds": 600, "daily_goal_hours": 4.0})
        assert r.status_code == 200
        client.post("/api/event", json={"ts": base, "type": "focus", "app": "stepik.org" if False else "Zen Browser", "domain": "stepik.org"})
        client.post("/api/event", json={"ts": base + 240, "type": "stop"})
        client.post("/api/event", json={"ts": base + 250, "type": "focus", "app": "YouTube", "domain": "youtube.com"})
        client.post("/api/event", json={"ts": base + 500, "type": "stop"})

    # Full shutdown: lifespan finalizes open intervals into SQLite.
    # Simulate new process singleton.
    fresh2 = ActivityEngine()
    monkeypatch.setattr(engine_mod, "engine", fresh2)
    with TestClient(main_app()) as client:
        summary = client.get("/api/stats/summary").json()
        assert summary["stepik_seconds"] == 240.0
        assert summary["total_seconds"] == 240.0  # YouTube excluded after restart too
        cfg = client.get("/api/config").json()
        assert cfg["idle_timeout_seconds"] == 600
        assert cfg["daily_goal_hours"] == 4.0


def test_event_api_key_enforced():
    # Uses TestClient without overriding auth.
    client = TestClient(main_app())
    r = client.post("/api/event", json={"ts": 1, "type": "focus", "app": "Code"})
    assert r.status_code == 403


def main_app():
    from devtracker.main import app

    return app


def test_zen_extension_js_logic():
    """Run WebExtension background.js harness in Node (skipped if Node is absent)."""
    import shutil
    import subprocess
    from pathlib import Path

    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js not installed; JS harness not required for Python tests")
    script = Path(__file__).resolve().parents[1] / "zen-extension" / "tests" / "test_background_js.js"
    assert script.is_file(), script
    res = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
    assert "ALL ZEN EXTENSION LOGIC CHECKS PASSED" in res.stdout
