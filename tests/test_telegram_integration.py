"""End-to-end tests for Telegram bot, reports, scheduler and FastAPI lifespan.

All Telegram HTTP traffic is mocked. Only fake tokens are used; real network is
never touched and real `.env` credentials are blanked in tests/conftest.py.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import devtracker.db as db
import devtracker.engine as engine_mod
from devtracker.activity import Interval
from devtracker.config import reset_config
from devtracker.config_store import load_overrides, save_overrides
from devtracker.engine import ActivityEngine
from devtracker.models import AppConfig
from devtracker.reporting import format_duration, today_summary, week_summary
from devtracker.scheduler import DAILY_STATE_KEY, WEEKLY_STATE_KEY, ReportScheduler
from devtracker.stats import NO_PROJECT_LABEL, productive_daily_series
from telegram.bot import BERLIN_TZ, TelegramBot

FAKE_TOKEN = "987654321:FAKE_TEST_TOKEN_abcdefghijklmnopqrstuv"
FAKE_TOKEN_2 = "555555555:ANOTHER_FAKE_TOKEN_zyxwvutsrqponmlkjihg"


# ---------------------------------------------------------------------------
# Helpers & fixtures
# ---------------------------------------------------------------------------


def berlin_ts(y: int, m: int, d: int, hh: int = 0, mm: int = 0) -> float:
    return datetime(y, m, d, hh, mm, tzinfo=BERLIN_TZ).timestamp()


def make_iv(start_dt: datetime, end_dt: datetime, source: str = "vscode", project: str = "Alpha", domain: str = "") -> Interval:
    kind = {"vscode": "vscode", "stepik": "browser", "github": "browser", "powershell": "other"}.get(source, "other")
    app = {"vscode": "Code", "stepik": "Zen Browser", "github": "Zen Browser", "powershell": "powershell.exe"}.get(source, "app")
    return Interval(
        start=start_dt.timestamp(),
        end=end_dt.timestamp(),
        kind=kind,
        app=app,
        project=project,
        domain=domain,
        source=source,
    )


class FakeEngine:
    def __init__(self, intervals=None):
        self._ivs = list(intervals or [])

    def intervals(self):
        return list(self._ivs)

    def add(self, ivs):
        self._ivs.extend(ivs)


class FakeResponse:
    def __init__(self, status_code: int = 200, payload=None, url: str = "https://api.telegram.org/botX/sendMessage", json_error: bool = False):
        self.status_code = status_code
        self._payload = payload
        self.url = url
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise ValueError("simulated invalid json")
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            req = httpx.Request("POST", self.url)
            real_resp = httpx.Response(self.status_code, json=self._payload if isinstance(self._payload, (dict, list)) else {}, request=req)
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code} error for url '{self.url}'",
                request=req,
                response=real_resp,
            )


@pytest.fixture
def http_mock(monkeypatch):
    """Patch httpx.post (used by bot.py) with a programmable fake transport."""
    state = {"calls": [], "handler": None}

    def fake_post(url, json=None, timeout=None, **kwargs):
        state["calls"].append({"url": url, "json": json, "timeout": timeout})

        def default_handler(u, payload):
            if u.endswith("/sendMessage"):
                return FakeResponse(200, {"ok": True, "result": {"message_id": 1}}, url=u)
            return FakeResponse(200, {"ok": True, "result": []}, url=u)

        handler = state["handler"] or default_handler
        result = handler(url, json)
        if isinstance(result, BaseException):
            raise result
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(httpx, "post", fake_post)
    return state


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DEVTRACKER_DB", str(tmp_path / "tg_test.db"))
    db.reset_engine()
    db.init_db()
    reset_config()
    yield tmp_path / "tg_test.db"
    db.reset_engine()
    reset_config()


@pytest.fixture(autouse=True)
def _clean_registry_and_config():
    from telegram import bot as bot_mod

    with bot_mod._REGISTRY_LOCK:
        bot_mod._ACTIVE_POLLING.clear()
    yield
    with bot_mod._REGISTRY_LOCK:
        bot_mod._ACTIVE_POLLING.clear()
    # Ensure no leftover polling threads from this module are still running.
    for t in threading.enumerate():
        if t.name == "devtracker-telegram" and t.is_alive():
            t.join(timeout=0.5)
    reset_config()


def tg_calls(state, method: str) -> list[dict]:
    return [c for c in state["calls"] if c["url"].endswith(f"/{method}")]


def command_update(chat_id, text, chat_type="private", from_id=None, update_id=None) -> dict:
    msg = {"chat": {"id": chat_id, "type": chat_type}, "text": text}
    if from_id is not None:
        msg["from"] = {"id": from_id}
    upd = {"message": msg}
    if update_id is not None:
        upd["update_id"] = update_id
    return upd


def db_marker(key: str):
    with db.session() as s:
        row = s.scalar(select(AppConfig).where(AppConfig.key == key))
        return row.value if row is not None else None


# ---------------------------------------------------------------------------
# 1. All 7 commands & formatting
# ---------------------------------------------------------------------------


def test_all_seven_commands_real_data(http_mock, monkeypatch):
    today = datetime.now(BERLIN_TZ).date()
    yest = today - timedelta(days=1)

    def span(d, hh, mm, secs, **kw):
        s = datetime(d.year, d.month, d.day, hh, mm, tzinfo=BERLIN_TZ)
        return make_iv(s, s + timedelta(seconds=secs), **kw)

    ivs = [
        span(today, 9, 0, 3600, source="vscode", project="Alpha"),                 # 1h VS Code Alpha
        span(today, 11, 0, 1800, source="stepik", project="", domain="stepik.org"),  # 30m Stepik (no project)
        span(today, 12, 0, 600, source="powershell", project=""),                    # 10m PowerShell
        span(today, 13, 0, 300, source="github", project="", domain="github.com"),    # 5m GitHub
        span(yest, 10, 0, 2100, source="vscode", project="Beta"),                     # 35m yesterday
        # Non-productive 5 hours today -> must be completely excluded:
        Interval(berlin_ts(today.year, today.month, today.day, 14, 0),
                 berlin_ts(today.year, today.month, today.day, 19, 0),
                 "browser", app="Zen Browser", domain="youtube.com", source=None),
    ]
    monkeypatch.setattr(engine_mod, "get_engine", lambda: FakeEngine(ivs))

    bot = TelegramBot(token=FAKE_TOKEN, chat_id="777")
    for cmd in ("/start", "/help", "/today", "/week", "/stats", "/projects", "/settings"):
        bot._handle_update(command_update(777, cmd))

    sent = tg_calls(http_mock, "sendMessage")
    assert len(sent) == 7
    texts = {cmd: sent[i]["json"]["text"] for i, cmd in enumerate(("/start", "/help", "/today", "/week", "/stats", "/projects", "/settings"))}
    for c in sent:
        assert c["json"]["chat_id"] == "777"
        assert FAKE_TOKEN not in c["json"]["text"]

    for cmd_name in ("/start", "/help", "/today", "/week", "/stats", "/projects", "/settings"):
        assert cmd_name in texts["/help"]
    assert "Привет" in texts["/start"] and "/today" in texts["/start"]

    t_today = texts["/today"]
    assert f"Дата: {today.isoformat()}" in t_today
    assert "Продуктивное время: 1 ч 45 мин" in t_today  # 3600+1800+600+300 = 6300s = 1h 45m
    assert "Stepik: 30 мин" in t_today
    assert "GitHub: 5 мин" in t_today
    assert "VS Code: 1 ч 0 мин" in t_today
    assert "PowerShell: 10 мин" in t_today
    # Delta vs yesterday: 6300 - 2100 = 4200s = 1h 10m
    assert "Сравнение со вчера: +1 ч 10 мин" in t_today
    assert "Самый активный проект: Alpha (1 ч 0 мин)" in t_today
    assert "youtube" not in t_today.lower() and "chatgpt" not in t_today.lower()

    t_week = texts["/week"]
    assert "Период:" in t_week and "Сравнение с прошлой неделей" in t_week
    assert "Stepik:" in t_week and "GitHub:" in t_week and "VS Code:" in t_week and "PowerShell:" in t_week
    assert "Alpha" in t_week

    # /stats is all-time: today (1h45m) + yesterday (35m) = 2h20m; VS Code = 1h + 35m = 1h35m.
    assert "общая статистика" in texts["/stats"]
    assert "Продуктивное время: 2 ч 20 мин" in texts["/stats"]
    assert "VS Code: 1 ч 35 мин" in texts["/stats"]

    t_projects = texts["/projects"]
    assert "Alpha: 1 ч 0 мин" in t_projects
    assert "Beta: 35 мин" in t_projects
    assert f"{NO_PROJECT_LABEL}: 45 мин" in t_projects  # 1800+600+300 = 2700s = 45m
    for pct in [int(x) for x in __import__("re").findall(r"\((\d+)%\)", t_projects)]:
        assert 0 <= pct <= 100

    t_set = texts["/settings"]
    assert "Telegram token: настроен" in t_set
    assert "Telegram chat ID: настроен" in t_set
    assert "Цель на день:" in t_set
    assert FAKE_TOKEN not in t_set
    assert "777" not in t_set  # chat_id itself is not exposed


def test_week_is_last_7_days_not_older(http_mock, monkeypatch):
    now = datetime(2026, 12, 29, 15, 0, tzinfo=BERLIN_TZ)  # Tuesday
    today = now.date()
    d_2 = today - timedelta(days=2)
    d_5 = today - timedelta(days=5)
    d_10 = today - timedelta(days=10)  # outside rolling 7-day window (today-6 .. today)

    def iv_on(d, secs):
        s = datetime(d.year, d.month, d.day, 12, 0, tzinfo=BERLIN_TZ)
        return make_iv(s, s + timedelta(seconds=secs), source="vscode", project="P")

    ivs = [iv_on(d_2, 3600), iv_on(d_5, 3600), iv_on(d_10, 72000)]
    monkeypatch.setattr(engine_mod, "get_engine", lambda: FakeEngine(ivs))
    bot = TelegramBot(token=FAKE_TOKEN, chat_id="1")
    # Inject the fixed clock: /week must be evaluated as of `now` above, not
    # as of the real calendar day the test suite happens to run on.
    bot._handle_update(command_update(1, "/week"), now=now)
    text = tg_calls(http_mock, "sendMessage")[0]["json"]["text"]
    expected_start = (today - timedelta(days=6)).isoformat()
    assert f"Период: {expected_start} — {today.isoformat()}" in text
    assert "Продуктивное время: 2 ч 0 мин" in text  # excludes 10-day-old 20h block
    assert "20 ч" not in text

    # Direct reporting API consistency
    ws = week_summary(ivs, now=now)
    assert ws["total_seconds"] == 7200.0 and ws["start"] == expected_start and ws["end"] == today.isoformat()


@pytest.mark.parametrize(
    "raw",
    [
        "/TODAY",
        "/today@DevTrackerBot",
        "/today extra arg1 arg2",
        "   /ToDay@MyBot   arg  ",
        "/today@OtherBot",
    ],
)
def test_command_case_mention_and_args(http_mock, monkeypatch, raw):
    monkeypatch.setattr(engine_mod, "get_engine", lambda: FakeEngine([]))
    bot = TelegramBot(token=FAKE_TOKEN, chat_id=123)
    bot._handle_update(command_update("123", raw, from_id=123))
    sent = tg_calls(http_mock, "sendMessage")
    assert len(sent) == 1
    assert "отчёт за день" in sent[0]["json"]["text"]


@pytest.mark.parametrize(
    "text",
    ["привет", "today", "//today", "", "   ", "/help\n/help"],  # multi-token second line still parses first token; see below
)
def test_non_command_text_ignored(http_mock, monkeypatch, text):
    monkeypatch.setattr(engine_mod, "get_engine", lambda: FakeEngine([]))
    bot = TelegramBot(token=FAKE_TOKEN, chat_id=1)
    if text == "/help\n/help":
        # First whitespace-delimited token is /help -> valid single command reply.
        bot._handle_update(command_update(1, text))
        assert len(tg_calls(http_mock, "sendMessage")) == 1
        return
    bot._handle_update(command_update(1, text))
    # Also non-text message and missing text
    bot._handle_update({"message": {"chat": {"id": 1, "type": "private"}}})
    bot._handle_update({"message": {"chat": {"id": 1, "type": "private"}, "text": 12345}})
    assert tg_calls(http_mock, "sendMessage") == []


@pytest.mark.parametrize(
    "bad",
    ["/unknown", "/delete", "/exec ls -la", "/__import__('os').system('calc')", "/today; rm -rf /", "/../../etc/passwd", "/today()", "/settings{}"],
)
def test_unknown_and_code_like_commands_safe(http_mock, monkeypatch, bad):
    monkeypatch.setattr(engine_mod, "get_engine", lambda: FakeEngine([]))
    bot = TelegramBot(token=FAKE_TOKEN, chat_id="42")
    bot._handle_update(command_update("42", bad))
    sent = tg_calls(http_mock, "sendMessage")
    assert len(sent) == 1
    assert sent[0]["json"]["text"] == "Неизвестная команда. Напиши /help."
    assert bad not in sent[0]["json"]["text"]


# ---------------------------------------------------------------------------
# 2. Authorization: chats, users, groups, string/int chat_id
# ---------------------------------------------------------------------------


def test_unauthorized_chats_users_and_groups_ignored(http_mock, monkeypatch):
    monkeypatch.setattr(engine_mod, "get_engine", lambda: FakeEngine([]))
    bot = TelegramBot(token=FAKE_TOKEN, chat_id="555")

    updates = [
        command_update(999, "/today", chat_type="private", from_id=555),       # chat.id differs even though from.id matches
        command_update("999", "/today", chat_type="private", from_id=555),     # string other chat
        command_update(555, "/today", chat_type="private", from_id=999),       # sender user differs from chat.id
        command_update(-10012345, "/today", chat_type="supergroup", from_id=555),
        command_update(-98765, "/today", chat_type="group", from_id=555),
        command_update(555, "/today", chat_type="channel", from_id=555),
        {"update_id": 1, "callback_query": {"data": "/today", "message": {"chat": {"id": 555, "type": "private"}, "text": "/today"}}},
        {"update_id": 2, "channel_post": {"chat": {"id": 555, "type": "channel"}, "text": "/today"}},
        {},
        {"message": None},
        {"message": "not-a-dict"},
    ]
    for u in updates:
        bot._handle_update(u)

    # Groups must be ignored even if someone misconfigured group id as TELEGRAM_CHAT_ID.
    group_bot = TelegramBot(token=FAKE_TOKEN, chat_id="-10012345")
    group_bot._handle_update(command_update(-10012345, "/today", chat_type="supergroup", from_id=555))

    assert tg_calls(http_mock, "sendMessage") == []

    # send_message cannot target arbitrary chats either.
    assert bot.send_message("test", chat_id="999") == {"ok": False, "error": "chat_not_allowed"}
    assert bot.send_message("test", chat_id="") == {"ok": False, "error": "chat_not_allowed"}
    assert bot.send_message("test", chat_id=None)["ok"] is True  # defaults to configured chat
    assert tg_calls(http_mock, "sendMessage")[-1]["json"]["chat_id"] == "555"


def test_chat_id_string_numeric_and_empty_matching():
    bot = TelegramBot(token=FAKE_TOKEN, chat_id=555)
    assert bot.chat_id == "555"
    assert bot.is_allowed_chat(555) is True
    assert bot.is_allowed_chat("555") is True
    assert bot.is_allowed_chat(None) is False
    assert bot.is_allowed_chat("5555") is False

    empty = TelegramBot(token=FAKE_TOKEN, chat_id="")
    assert not empty.enabled
    assert empty.is_allowed_chat("") is False
    assert empty.is_allowed_chat(None) is False


def test_bot_uses_effective_config_db_overrides(tmp_db, http_mock, monkeypatch):
    monkeypatch.setattr(engine_mod, "get_engine", lambda: FakeEngine([]))
    save_overrides({"telegram_bot_token": FAKE_TOKEN_2, "telegram_chat_id": "8888"})
    bot = TelegramBot()  # no explicit token/chat_id -> effective_config()
    assert bot.token == FAKE_TOKEN_2
    assert bot.chat_id == "8888"
    assert bot.enabled

    bot._handle_update(command_update("8888", "/help", from_id=8888))
    bot._handle_update(command_update(555, "/help", from_id=555))
    sent = tg_calls(http_mock, "sendMessage")
    assert len(sent) == 1
    assert sent[0]["json"]["chat_id"] == "8888"
    assert sent[0]["url"].endswith(f"/bot{FAKE_TOKEN_2}/sendMessage")


# ---------------------------------------------------------------------------
# 3. Empty configuration
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("token,chat_id", [("", ""), ("tok-only", ""), ("", "123"), (None, None)])
def test_empty_config_no_crash_no_polling(http_mock, monkeypatch, token, chat_id):
    cfg = SimpleNamespace(
        telegram_bot_token=token or "",
        telegram_chat_id=chat_id or "",
        daily_goal_hours=2.0,
        idle_timeout_seconds=600.0,
        tracking_enabled=True,
    )
    monkeypatch.setattr("telegram.bot.effective_config", lambda: cfg)
    bot = TelegramBot()
    assert bot.enabled is False
    assert bot.start_polling() is False
    assert bot._thread is None and bot.is_polling is False
    assert bot.get_updates() == {"ok": False, "error": "not_configured"}
    assert bot.send_message("hi") == {"ok": False, "error": "not_configured"}
    assert http_mock["calls"] == []  # zero network calls attempted
    bot.stop_polling()
    # Settings command works and shows "не настроен" without raising.
    assert "не настроен" in bot._settings_report()


# ---------------------------------------------------------------------------
# 4. Telegram API errors & zero token leakage
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 429, 500, 502, 503])
def test_http_error_statuses_no_token_leak(http_mock, status):
    def handler(url, payload):
        # Deliberately put token inside body/URL; must never surface in result.
        return FakeResponse(
            status,
            {"ok": False, "description": f"Fake error mentioning {FAKE_TOKEN}"},
            url=url,
        )

    http_mock["handler"] = handler
    bot = TelegramBot(token=FAKE_TOKEN, chat_id="1")
    r_send = bot.send_message("hello")
    r_get = bot.get_updates(offset=5, timeout=2)

    for r in (r_send, r_get):
        assert r["ok"] is False
        assert FAKE_TOKEN not in str(r)
        assert f"bot{FAKE_TOKEN}" not in str(r)
        assert "https://api.telegram.org/bot" not in str(r)
        assert f"http_{status}" in r["error"]


def test_ok_false_timeout_network_and_invalid_json_no_token_leak(http_mock):
    bot = TelegramBot(token=FAKE_TOKEN, chat_id="1")

    # 1) HTTP 200 with ok:false and token in description
    http_mock["handler"] = lambda u, p: FakeResponse(200, {"ok": False, "description": f"Forbidden for bot{FAKE_TOKEN}"}, url=u)
    r = bot.send_message("x")
    assert r["ok"] is False and FAKE_TOKEN not in str(r)

    # 2) Timeout carrying URL with token in its message
    http_mock["handler"] = lambda u, p: httpx.ReadTimeout(f"Timed out requesting {u}")
    r = bot.send_message("x")
    assert r == {"ok": False, "error": "timeout"}
    r = bot.get_updates()
    assert r == {"ok": False, "error": "timeout"} and FAKE_TOKEN not in str(r)

    # 3) Network connect error with token in message
    http_mock["handler"] = lambda u, p: httpx.ConnectError(f"Connect failed for {u}")
    r = bot.get_updates()
    assert r["ok"] is False and FAKE_TOKEN not in str(r) and "network_error" in r["error"]

    # 4) Invalid JSON body that raises with token in exception text
    http_mock["handler"] = lambda u, p: FakeResponse(200, None, url=u, json_error=True)
    r = bot.send_message("x")
    assert r == {"ok": False, "error": "invalid_response"} and FAKE_TOKEN not in str(r)

    # 5) Non-dict JSON payload
    http_mock["handler"] = lambda u, p: FakeResponse(200, [1, 2, 3], url=u)
    assert bot.send_message("x") == {"ok": False, "error": "invalid_response"}


def test_poll_loop_survives_errors_and_no_token_in_logs(http_mock, caplog, monkeypatch):
    monkeypatch.setattr(engine_mod, "get_engine", lambda: FakeEngine([]))
    bot = TelegramBot(token=FAKE_TOKEN, chat_id="42", error_backoff=0.01, poll_timeout=1)
    calls = {"n": 0}

    def flaky_get_updates(offset=None, timeout=0):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError(f"boom with {FAKE_TOKEN}")
        if calls["n"] == 2:
            return {"ok": False, "error": f"http_500 {FAKE_TOKEN}"}
        if calls["n"] == 3:
            return {"ok": True, "result": [command_update(42, "/today", from_id=42, update_id=50)]}
        bot._stop_event.set()
        return {"ok": True, "result": []}

    monkeypatch.setattr(bot, "get_updates", flaky_get_updates)
    with caplog.at_level("DEBUG"):
        bot._poll_loop()  # run loop directly until stop_event set

    sent = tg_calls(http_mock, "sendMessage")
    assert len(sent) == 1 and "отчёт за день" in sent[0]["json"]["text"]
    assert bot._offset == 51
    assert FAKE_TOKEN not in caplog.text


def test_conflict_409_backs_off_without_dying_or_leaking(monkeypatch, caplog):
    bot = TelegramBot(token=FAKE_TOKEN, chat_id="42", error_backoff=0.01)

    class OneShotStopEvent(threading.Event):
        def __init__(self):
            super().__init__()
            self.waits = []

        def wait(self, timeout=None):
            self.waits.append(timeout)
            self.set()
            return True

    ev = OneShotStopEvent()
    bot._stop_event = ev
    monkeypatch.setattr(
        bot,
        "get_updates",
        lambda offset=None, timeout=0: {"ok": False, "error": f"http_409: Conflict bot{FAKE_TOKEN}"},
    )
    with caplog.at_level("DEBUG"):
        bot._poll_loop()
    assert ev.waits and ev.waits[0] >= 10.0  # conflict backoff >= 10s, interruptible via Event.wait
    assert FAKE_TOKEN not in caplog.text


# ---------------------------------------------------------------------------
# 5. Polling lifecycle: offset, single thread, stop wake-up
# ---------------------------------------------------------------------------


def test_polling_offset_and_getupdates_long_poll(http_mock, monkeypatch):
    monkeypatch.setattr(engine_mod, "get_engine", lambda: FakeEngine([]))
    received_payloads = []

    def handler(url, payload):
        if not url.endswith("/getUpdates"):
            return FakeResponse(200, {"ok": True, "result": {"message_id": 1}}, url=url)
        received_payloads.append(dict(payload))
        n = len(received_payloads)
        if n == 1:
            # Out-of-order update_ids: offset must advance monotonically to max+1.
            return FakeResponse(200, {"ok": True, "result": [
                command_update("42", "/help", update_id=10),
                command_update("42", "/help", update_id=12),
                command_update("42", "/help", update_id=11),
            ]}, url=url)
        if n == 2:
            return FakeResponse(200, {"ok": True, "result": [command_update("42", "/stats", update_id=13)]}, url=url)
        bot._stop_event.set()
        return FakeResponse(200, {"ok": True, "result": []}, url=url)

    http_mock["handler"] = handler
    bot = TelegramBot(token=FAKE_TOKEN, chat_id="42", poll_timeout=7)
    assert bot.start_polling() is True
    t = bot._thread
    t.join(timeout=5.0)
    assert not t.is_alive()

    assert received_payloads[0]["timeout"] == 7
    assert "offset" not in received_payloads[0]
    assert received_payloads[1]["offset"] == 13  # max(10, 12, 11) + 1
    assert received_payloads[2]["offset"] == 14
    assert bot._offset == 14
    assert len(tg_calls(http_mock, "sendMessage")) == 3  # 2 /help + 1 /stats
    for c in tg_calls(http_mock, "getUpdates"):
        assert c["timeout"] >= bot.timeout + 7


def test_single_polling_thread_per_instance_and_across_instances():
    def quiet_updates(self, offset=None, timeout=0):
        self._stop_event.wait(0.05)
        return {"ok": True, "result": []}

    orig = TelegramBot.get_updates
    TelegramBot.get_updates = quiet_updates
    try:
        bot = TelegramBot(token=FAKE_TOKEN, chat_id="1", poll_timeout=1)
        assert bot.start_polling() is True
        t1 = bot._thread
        for _ in range(5):
            assert bot.start_polling() is True
        assert bot._thread is t1
        alive = [t for t in threading.enumerate() if t.name == "devtracker-telegram" and t.is_alive()]
        assert len(alive) == 1

        # Another TelegramBot instance with the same token must not start a second poller.
        bot2 = TelegramBot(token=FAKE_TOKEN, chat_id="1", poll_timeout=1)
        assert bot2.start_polling() is False
        assert bot2._thread is None
        assert len([t for t in threading.enumerate() if t.name == "devtracker-telegram" and t.is_alive()]) == 1

        bot.stop_polling(timeout=3.0)
        assert not t1.is_alive()
        assert not bot.is_polling

        # After the first stops, the second may start; restarting same instance keeps one thread.
        assert bot2.start_polling() is True
        t2 = bot2._thread
        bot2.start_polling()
        assert bot2._thread is t2
        bot2.stop_polling(timeout=3.0)
        assert not t2.is_alive()
    finally:
        TelegramBot.get_updates = orig


def test_stop_polling_wakes_long_backoff_quickly():
    seen = threading.Event()

    def failing_updates(self, offset=None, timeout=0):
        seen.set()
        return {"ok": False, "error": "http_500"}

    orig = TelegramBot.get_updates
    TelegramBot.get_updates = failing_updates
    try:
        bot = TelegramBot(token=FAKE_TOKEN, chat_id="1", error_backoff=60.0)
        bot.start_polling()
        assert seen.wait(timeout=2.0)
        t = bot._thread
        start = time.monotonic()
        bot.stop_polling(timeout=3.0)
        elapsed = time.monotonic() - start
        assert elapsed < 2.0
        assert not t.is_alive()
    finally:
        TelegramBot.get_updates = orig


# ---------------------------------------------------------------------------
# 6. Lifespan integration (FastAPI)
# ---------------------------------------------------------------------------


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DEVTRACKER_DB", str(tmp_path / "life.db"))
    monkeypatch.setenv("DEVTRACKER_MONITORS", "false")
    db.reset_engine()
    db.init_db()
    reset_config()
    fresh = ActivityEngine()
    monkeypatch.setattr(engine_mod, "engine", fresh)
    import api.auth as auth_mod

    monkeypatch.setattr(auth_mod, "check_api_key", lambda req: req.headers.get("X-API-Key") == "devtracker-local-token")
    yield fresh
    db.reset_engine()
    reset_config()


def test_lifespan_with_real_bot_and_scheduler_mocked_http(app_env, http_mock):
    from devtracker.main import app

    save_overrides({"telegram_bot_token": FAKE_TOKEN, "telegram_chat_id": "4242"})

    getupdates_calls = []

    def handler(url, payload):
        if url.endswith("/getUpdates"):
            getupdates_calls.append(payload)
            time.sleep(0.03)
            return FakeResponse(200, {"ok": True, "result": []}, url=url)
        return FakeResponse(200, {"ok": True, "result": {"message_id": 99}}, url=url)

    http_mock["handler"] = handler

    with TestClient(app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}
        bot = client.app.state.telegram_bot
        sched = client.app.state.scheduler
        assert bot.is_polling is True
        assert sched._thread is not None and sched._thread.is_alive()
        assert len([t for t in threading.enumerate() if t.name == "devtracker-telegram" and t.is_alive()]) == 1
        assert len([t for t in threading.enumerate() if t.name == "devtracker-report-scheduler" and t.is_alive()]) == 1
        poll_t = bot._thread
        sched_t = sched._thread
        time.sleep(0.1)
        assert len(getupdates_calls) >= 1

    # Lifespan exit stops both background threads promptly.
    assert not poll_t.is_alive()
    assert not sched_t.is_alive()
    assert bot.is_polling is False

    # API reports and telegram test endpoint still work and never leak token.
    with TestClient(app) as client2:
        r = client2.post("/api/telegram/test", headers={"X-API-Key": "devtracker-local-token"})
        assert r.status_code == 200 and r.json()["ok"] is True
        assert FAKE_TOKEN not in r.text
        rep = client2.get("/api/report/today")
        assert rep.status_code == 200
        assert rep.json()["today"]["date"] == datetime.now(BERLIN_TZ).date().isoformat()


def test_lifespan_empty_telegram_config_safe(app_env):
    from devtracker.main import app

    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.app.state.telegram_bot.is_polling is False
        r = client.post("/api/telegram/test", headers={"X-API-Key": "devtracker-local-token"})
        assert r.json() == {"ok": False, "error": "not_configured"}


def test_lifespan_calls_start_stop_exactly_once(app_env, monkeypatch):
    import devtracker.main as main_mod
    from devtracker.main import app

    events = []

    class SpyBot:
        def __init__(self):
            events.append("init_bot")

        def start_polling(self):
            events.append("start_bot")
            return True

        def stop_polling(self):
            events.append("stop_bot")

    class SpyScheduler:
        def __init__(self):
            events.append("init_sched")

        def start(self):
            events.append("start_sched")

        def stop(self):
            events.append("stop_sched")

    monkeypatch.setattr(main_mod, "TelegramBot", SpyBot)
    monkeypatch.setattr(main_mod, "ReportScheduler", SpyScheduler)

    with TestClient(app):
        assert events.count("start_bot") == 1 and events.count("start_sched") == 1
    assert events.count("stop_bot") == 1 and events.count("stop_sched") == 1
    assert events.index("start_bot") < events.index("stop_bot")
    assert events.index("start_sched") < events.index("stop_sched")


# ---------------------------------------------------------------------------
# 7. Scheduler: Europe/Berlin 21:00, Sunday, prev period comparison, dedup/restart
# ---------------------------------------------------------------------------


class FakeSchedulerBot:
    def __init__(self, behavior=None, enabled=True):
        self.enabled = enabled
        self.behavior = behavior or (lambda text: {"ok": True, "result": {"message_id": 1}})
        self.attempts = []

    def send_message(self, text, chat_id=None):
        self.attempts.append(text)
        res = self.behavior(text)
        if isinstance(res, Exception):
            raise res
        return res


@pytest.fixture
def sched_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DEVTRACKER_DB", str(tmp_path / "sched.db"))
    db.reset_engine()
    db.init_db()
    reset_config()
    fake_engine = FakeEngine([])
    monkeypatch.setattr(engine_mod, "engine", fake_engine)
    fake_bot = FakeSchedulerBot()
    monkeypatch.setattr("devtracker.scheduler.TelegramBot", lambda: fake_bot)
    yield {"engine": fake_engine, "bot": fake_bot}
    db.reset_engine()
    reset_config()


def test_scheduler_daily_21_berlin_prev_day_and_restart_persistence(sched_env):
    # 2026-12-29 is a Tuesday (not Sunday -> daily only).
    assert date(2026, 12, 29).weekday() == 1
    d_today = date(2026, 12, 29)
    d_yest = date(2026, 12, 28)

    def iv(d, hh, secs, source="vscode", project="Alpha", domain=""):
        s = datetime(d.year, d.month, d.day, hh, 0, tzinfo=BERLIN_TZ)
        return make_iv(s, s + timedelta(seconds=secs), source=source, project=project, domain=domain)

    sched_env["engine"].add([
        iv(d_today, 9, 3600, "vscode", "Alpha"),                    # 1h
        iv(d_today, 11, 1800, "stepik", "", "stepik.org"),          # 30m
        iv(d_today, 12, 600, "powershell", ""),                     # 10m
        iv(d_today, 13, 300, "github", "", "github.com"),           # 5m -> total 6300s = 1h45m
        iv(d_yest, 10, 2100, "vscode", "Alpha"),                    # yesterday 35m -> diff +70m = +1h10m
        make_iv(datetime(2026, 12, 29, 14, 0, tzinfo=BERLIN_TZ),
                datetime(2026, 12, 29, 18, 0, tzinfo=BERLIN_TZ), source=None, project="", domain="youtube.com"),
    ])
    # Fix non-productive source: make_iv with source=None defaults kind other and classify_source uses domain -> youtube non-productive anyway.
    sched_env["engine"]._ivs[-1].source = None
    sched_env["engine"]._ivs[-1].app = "Zen Browser"

    s1 = ReportScheduler(tz_name="Europe/Berlin", hour=21, minute=0)
    s1._tick(datetime(2026, 12, 29, 20, 59, 59, tzinfo=BERLIN_TZ))
    assert sched_env["bot"].attempts == []

    s1._tick(datetime(2026, 12, 29, 21, 0, 0, tzinfo=BERLIN_TZ))
    assert len(sched_env["bot"].attempts) == 1
    msg = sched_env["bot"].attempts[0]
    assert "Дата: 2026-12-29" in msg
    assert "Продуктивное время: 1 ч 45 мин" in msg
    assert "Stepik: 30 мин" in msg and "GitHub: 5 мин" in msg and "VS Code: 1 ч 0 мин" in msg and "PowerShell: 10 мин" in msg
    assert "Сравнение со вчера: +1 ч 10 мин" in msg
    assert "Самый активный проект: Alpha (1 ч 0 мин)" in msg
    assert "youtube" not in msg.lower()
    assert db_marker(DAILY_STATE_KEY) == "2026-12-29"
    assert db_marker(WEEKLY_STATE_KEY) is None

    # Repeat ticks in same minute and later same day -> no duplicates.
    s1._tick(datetime(2026, 12, 29, 21, 0, 30, tzinfo=BERLIN_TZ))
    s1._tick(datetime(2026, 12, 29, 22, 15, tzinfo=BERLIN_TZ))
    assert len(sched_env["bot"].attempts) == 1

    # Simulate full application restart (new instance, empty in-memory _last_daily).
    s2 = ReportScheduler(tz_name="Europe/Berlin", hour=21, minute=0)
    assert s2._last_daily is None
    s2._tick(datetime(2026, 12, 29, 21, 10, tzinfo=BERLIN_TZ))
    assert len(sched_env["bot"].attempts) == 1

    # Next day -> daily report sent again.
    s2._tick(datetime(2026, 12, 30, 21, 0, tzinfo=BERLIN_TZ))
    assert len(sched_env["bot"].attempts) == 2
    assert db_marker(DAILY_STATE_KEY) == "2026-12-30"

    # Scheduler markers never leak into public config overrides.
    assert DAILY_STATE_KEY not in load_overrides() and WEEKLY_STATE_KEY not in load_overrides()


def test_scheduler_weekly_sunday_prev_week_and_iso_week_dedup(sched_env):
    sunday = date(2026, 12, 28)
    sunday = sunday + timedelta(days=(6 - sunday.weekday()) % 7)  # 2027-01-03 (Sunday)
    assert sunday.weekday() == 6
    sat = sunday - timedelta(days=1)

    def iv_on(d, secs):
        s = datetime(d.year, d.month, d.day, 12, 0, tzinfo=BERLIN_TZ)
        return make_iv(s, s + timedelta(seconds=secs), source="vscode", project="Study")

    # Current 7-day window [sunday-6, sunday]: 4h + 2h = 6h.
    # Previous 7-day window [sunday-13, sunday-7]: 2h + 1h = 3h.
    # Outside both windows: sunday-14 (10h) -> ignored in totals/comparison.
    sched_env["engine"].add([
        iv_on(sunday - timedelta(days=2), 4 * 3600),
        iv_on(sunday, 2 * 3600),
        iv_on(sunday - timedelta(days=8), 2 * 3600),
        iv_on(sunday - timedelta(days=7), 1 * 3600),
        iv_on(sunday - timedelta(days=14), 10 * 3600),
    ])

    s = ReportScheduler()
    # Saturday 21:00 -> daily only, no weekly.
    s._tick(datetime(sat.year, sat.month, sat.day, 21, 0, tzinfo=BERLIN_TZ))
    assert len(sched_env["bot"].attempts) == 1
    assert "отчёт за день" in sched_env["bot"].attempts[0]

    # Sunday before 21:00 -> nothing new.
    s._tick(datetime(sunday.year, sunday.month, sunday.day, 20, 59, tzinfo=BERLIN_TZ))
    assert len(sched_env["bot"].attempts) == 1

    # Sunday at 21:00 -> daily + weekly.
    s._tick(datetime(sunday.year, sunday.month, sunday.day, 21, 0, tzinfo=BERLIN_TZ))
    assert len(sched_env["bot"].attempts) == 3
    daily_sun, weekly_sun = sched_env["bot"].attempts[1], sched_env["bot"].attempts[2]
    assert "отчёт за день" in daily_sun
    assert "недельный отчёт" in weekly_sun
    expected_start = (sunday - timedelta(days=6)).isoformat()
    assert f"Период: {expected_start} — {sunday.isoformat()}" in weekly_sun
    assert "Продуктивное время: 6 ч 0 мин" in weekly_sun
    assert "Сравнение с прошлой неделей: +3 ч 0 мин" in weekly_sun
    assert "Study" in weekly_sun

    # Persisted markers survive restart for both daily and weekly.
    iso = sunday.isocalendar()
    assert db_marker(DAILY_STATE_KEY) == sunday.isoformat()
    assert db_marker(WEEKLY_STATE_KEY) == f"{iso[0]}-W{iso[1]:02d}"

    s_restart = ReportScheduler()
    s_restart._tick(datetime(sunday.year, sunday.month, sunday.day, 21, 45, tzinfo=BERLIN_TZ))
    assert len(sched_env["bot"].attempts) == 3


def test_scheduler_uses_berlin_time_across_dst_and_utc_inputs(sched_env):
    # Winter: 20:00 UTC == 21:00 CET Berlin; 19:59 UTC == 20:59 CET Berlin.
    s = ReportScheduler(tz_name="Europe/Berlin", hour=21, minute=0)
    s._tick(datetime(2026, 12, 29, 19, 59, tzinfo=timezone.utc))
    assert sched_env["bot"].attempts == []
    s._tick(datetime(2026, 12, 29, 20, 0, tzinfo=timezone.utc))
    assert len(sched_env["bot"].attempts) == 1

    # Summer DST: 19:00 UTC == 21:00 CEST Berlin (UTC+2, not UTC+1).
    s2 = ReportScheduler(tz_name="Europe/Berlin", hour=21, minute=0)
    assert datetime(2026, 7, 14).weekday() != 6
    s2._tick(datetime(2026, 7, 14, 18, 59, tzinfo=timezone.utc))
    assert len(sched_env["bot"].attempts) == 1
    s2._tick(datetime(2026, 7, 14, 19, 0, tzinfo=timezone.utc))
    assert len(sched_env["bot"].attempts) == 2
    assert db_marker(DAILY_STATE_KEY) == "2026-07-14"


def test_scheduler_failed_send_not_marked_and_retried(sched_env):
    bot = sched_env["bot"]
    results = [
        {"ok": False, "error": "http_500"},
        httpx.ReadTimeout(f"timeout {FAKE_TOKEN}"),
        {"ok": True, "result": {}},
    ]

    def behavior(text):
        return results.pop(0)

    bot.behavior = behavior
    s1 = ReportScheduler()
    s1._tick(datetime(2026, 12, 29, 21, 0, tzinfo=BERLIN_TZ))  # fails with ok:False
    assert len(bot.attempts) == 1
    assert s1._last_daily is None
    assert db_marker(DAILY_STATE_KEY) is None

    s2 = ReportScheduler()
    s2._tick(datetime(2026, 12, 29, 21, 1, tzinfo=BERLIN_TZ))  # raises timeout -> caught, not marked
    assert len(bot.attempts) == 2
    assert s2._last_daily is None
    assert db_marker(DAILY_STATE_KEY) is None

    s3 = ReportScheduler()
    s3._tick(datetime(2026, 12, 29, 21, 2, tzinfo=BERLIN_TZ))  # succeeds
    assert len(bot.attempts) == 3
    assert db_marker(DAILY_STATE_KEY) == "2026-12-29"

    s3._tick(datetime(2026, 12, 29, 21, 3, tzinfo=BERLIN_TZ))
    assert len(bot.attempts) == 3


def test_scheduler_partial_sunday_failure_retries_only_failed_report(sched_env):
    bot = sched_env["bot"]
    state = {"weekly_ok": False}

    def behavior(text):
        if "недельный отчёт" in text:
            return {"ok": True} if state["weekly_ok"] else {"ok": False, "error": "network_error"}
        return {"ok": True}

    bot.behavior = behavior
    sun = date(2027, 1, 3)
    assert sun.weekday() == 6
    s = ReportScheduler()
    s._tick(datetime(2027, 1, 3, 21, 0, tzinfo=BERLIN_TZ))
    assert len(bot.attempts) == 2  # daily ok + weekly failed
    assert db_marker(DAILY_STATE_KEY) == "2027-01-03"
    assert db_marker(WEEKLY_STATE_KEY) is None

    state["weekly_ok"] = True
    s2 = ReportScheduler()
    s2._tick(datetime(2027, 1, 3, 21, 1, tzinfo=BERLIN_TZ))
    assert len(bot.attempts) == 3  # only weekly resent, daily not duplicated
    assert "недельный отчёт" in bot.attempts[-1]
    assert db_marker(WEEKLY_STATE_KEY) is not None


def test_scheduler_bot_disabled_sends_nothing(sched_env):
    sched_env["bot"].enabled = False
    s = ReportScheduler()
    s._tick(datetime(2026, 12, 29, 21, 0, tzinfo=BERLIN_TZ))
    assert sched_env["bot"].attempts == []
    assert db_marker(DAILY_STATE_KEY) is None


def test_scheduler_thread_lifecycle_and_stop_wakes_poll_sleep():
    ticks = []

    class FastScheduler(ReportScheduler):
        def _tick(self, now=None):
            ticks.append(1)

    s = FastScheduler(poll_seconds=30.0)  # long sleep -> must be woken immediately by stop()
    assert s.start() is True
    t1 = s._thread
    assert s.start() is True
    assert s._thread is t1  # no duplicate thread
    deadline = time.time() + 2.0
    while not ticks and time.time() < deadline:
        time.sleep(0.01)
    assert ticks

    start = time.monotonic()
    s.stop(timeout=3.0)
    assert time.monotonic() - start < 2.0
    assert not t1.is_alive()

    # Restartable after stop
    assert s.start() is True
    t2 = s._thread
    assert t2 is not t1 and t2.is_alive()
    s.stop(timeout=3.0)
    assert not t2.is_alive()


# ---------------------------------------------------------------------------
# 8. Reporting / Europe/Berlin / DST / non-negative values
# ---------------------------------------------------------------------------


def test_berlin_day_boundaries_and_utc_now_conversion():
    # Interval 23:30 -> 00:30 Berlin on May 9->10, 2026 (30 min on each local day).
    s = datetime(2026, 5, 9, 23, 30, tzinfo=BERLIN_TZ)
    e = datetime(2026, 5, 10, 0, 30, tzinfo=BERLIN_TZ)
    ivs = [make_iv(s, e, source="vscode")]

    t9 = today_summary(ivs, now=datetime(2026, 5, 9, 12, 0, tzinfo=BERLIN_TZ))
    t10 = today_summary(ivs, now=datetime(2026, 5, 10, 12, 0, tzinfo=BERLIN_TZ))
    assert t9["date"] == "2026-05-09" and t9["total_seconds"] == 1800.0
    assert t10["date"] == "2026-05-10" and t10["total_seconds"] == 1800.0
    assert t10["total_hm"] == "30 мин"

    # UTC now 2026-05-09 23:30 UTC is already 2026-05-10 01:30 in Berlin.
    t_from_utc = today_summary(ivs, now=datetime(2026, 5, 9, 23, 30, tzinfo=timezone.utc))
    assert t_from_utc["date"] == "2026-05-10" and t_from_utc["total_seconds"] == 1800.0

    series = productive_daily_series(ivs)
    assert [(r["date"], r["total_seconds"]) for r in series] == [("2026-05-09", 1800.0), ("2026-05-10", 1800.0)]


def test_dst_spring_forward_23h_and_autumn_back_25h_days():
    tz = ZoneInfo("Europe/Berlin")
    # Spring forward 2026-03-29: 01:00 CET -> 04:00 CEST is 2 real hours (23h day).
    sp_start = datetime(2026, 3, 29, 1, 0, tzinfo=tz)
    sp_end = datetime(2026, 3, 29, 4, 0, tzinfo=tz)
    assert (sp_end.timestamp() - sp_start.timestamp()) == 7200.0
    ivs_sp = [make_iv(sp_start, sp_end, source="powershell", project="")]
    day_sp = today_summary(ivs_sp, now=datetime(2026, 3, 29, 12, 0, tzinfo=tz))
    assert day_sp["total_seconds"] == 7200.0
    assert day_sp["powershell_seconds"] == 7200.0

    # Autumn fallback 2026-10-25: 01:00 CEST -> 04:00 CET is 4 real hours (25h day).
    au_start = datetime(2026, 10, 25, 1, 0, tzinfo=tz)
    au_end = datetime(2026, 10, 25, 4, 0, tzinfo=tz)
    assert (au_end.timestamp() - au_start.timestamp()) == 14400.0
    # Ambiguous local 02:30 fold=0 vs fold=1 differ by exactly 1 real hour.
    fold0 = datetime(2026, 10, 25, 2, 30, tzinfo=tz, fold=0).timestamp()
    fold1 = datetime(2026, 10, 25, 2, 30, tzinfo=tz, fold=1).timestamp()
    assert fold1 - fold0 == 3600.0

    ivs_au = [make_iv(au_start, au_end, source="vscode")]
    day_au = today_summary(ivs_au, now=datetime(2026, 10, 25, 12, 0, tzinfo=tz))
    assert day_au["total_seconds"] == 14400.0


def test_non_negative_durations_and_empty_project_label():
    assert format_duration(-12345) == "0 мин"
    assert TelegramBot._duration(-50) == "0 мин"
    bad_iv = Interval(1000.0, 500.0, "vscode", app="Code", source="vscode")
    summary = today_summary([bad_iv], now=datetime.fromtimestamp(900, BERLIN_TZ))
    assert summary["total_seconds"] == 0.0
    assert summary["total_seconds"] >= 0


def test_api_telegram_test_error_response_never_leaks_token(app_env, http_mock):
    from devtracker.main import app
    save_overrides({"telegram_bot_token": FAKE_TOKEN, "telegram_chat_id": "999"})

    def handler(url, payload):
        assert payload["chat_id"] == "999"
        return FakeResponse(401, {"ok": False, "description": f"Unauthorized {FAKE_TOKEN}"}, url=url)

    http_mock["handler"] = handler
    with TestClient(app) as client:
        r = client.post("/api/telegram/test", headers={"X-API-Key": "devtracker-local-token"})
        body = r.json()
        assert body["ok"] is False
        assert FAKE_TOKEN not in r.text and FAKE_TOKEN not in json.dumps(body)
