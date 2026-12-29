"""Scheduler for daily/weekly Telegram reports (strictly Europe/Berlin, DST-aware)."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from devtracker.db import session
from devtracker.engine import get_engine
from devtracker.models import AppConfig
from devtracker.reporting import (
    format_daily_report,
    format_weekly_report,
    previous_week_summary,
    project_totals_for_period,
    today_summary,
    week_summary,
)
from telegram.bot import TelegramBot

logger = logging.getLogger(__name__)

# Stored directly in app_config (not part of config_store.KEYS, so never exposed
# via load_overrides() or /api/config). Values are non-secret period identifiers.
DAILY_STATE_KEY = "scheduler_last_daily"
WEEKLY_STATE_KEY = "scheduler_last_weekly"


def _read_marker(key: str) -> str | None:
    with session() as db:
        row = db.scalar(select(AppConfig).where(AppConfig.key == key))
        return row.value if row is not None else None


def _write_marker(key: str, value: str) -> None:
    with session() as db:
        row = db.scalar(select(AppConfig).where(AppConfig.key == key))
        if row is None:
            db.add(AppConfig(key=key, value=value))
        else:
            row.value = value


def _iso_week_key(d) -> str:
    iso = d.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


class ReportScheduler:
    def __init__(
        self,
        tz_name: str = "Europe/Berlin",
        hour: int = 21,
        minute: int = 0,
        poll_seconds: float = 30.0,
    ):
        self.tz = ZoneInfo(tz_name)
        self.hour = int(hour)
        self.minute = int(minute)
        self.poll_seconds = float(poll_seconds)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._start_lock = threading.Lock()
        self._last_daily: str | None = None
        self._last_weekly: str | None = None

    def start(self) -> bool:
        with self._start_lock:
            if self._thread is not None and self._thread.is_alive():
                return True
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run,
                name="devtracker-report-scheduler",
                daemon=True,
            )
            self._thread.start()
            return True

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=timeout)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._tick()
            except Exception as exc:
                logger.warning("Scheduler tick failed (%s)", type(exc).__name__)
            self._stop.wait(self.poll_seconds)

    def _effective_marker(self, db_key: str, mem_value: str | None) -> str | None:
        try:
            val = _read_marker(db_key)
            if val is not None:
                return val
        except Exception:
            pass
        return mem_value

    def _persist_marker(self, db_key: str, value: str) -> None:
        try:
            _write_marker(db_key, value)
        except Exception as exc:
            logger.warning("Could not persist scheduler marker (%s)", type(exc).__name__)

    @staticmethod
    def _send_ok(bot: TelegramBot, text: str) -> bool:
        try:
            res = bot.send_message(text)
        except Exception as exc:
            sanitize = getattr(bot, "_sanitize", None)
            detail = sanitize(exc) if callable(sanitize) else type(exc).__name__
            logger.warning("Scheduler Telegram send failed: %s", detail)
            return False
        return res is True or (isinstance(res, dict) and res.get("ok") is True)

    def _send_daily(self, bot: TelegramBot, now_local: datetime) -> None:
        ivs = get_engine().intervals()
        d = now_local.date()
        today = today_summary(ivs, now=now_local, tz_name=self.tz.key)
        y = d - timedelta(days=1)
        prev_now = datetime(y.year, y.month, y.day, 12, 0, tzinfo=self.tz)
        prev = today_summary(ivs, now=prev_now, tz_name=self.tz.key)
        projects = project_totals_for_period(ivs, d, d, tz_name=self.tz.key)
        top = [{"name": k, "total_seconds": v} for k, v in sorted(projects.items(), key=lambda kv: (-kv[1], kv[0]))]
        text = format_daily_report(today, prev=prev, projects=top)
        if self._send_ok(bot, text):
            day_key = d.isoformat()
            self._last_daily = day_key
            self._persist_marker(DAILY_STATE_KEY, day_key)

    def _send_weekly(self, bot: TelegramBot, now_local: datetime) -> None:
        ivs = get_engine().intervals()
        week = week_summary(ivs, now=now_local, tz_name=self.tz.key)
        prev_week = previous_week_summary(ivs, now=now_local, tz_name=self.tz.key)
        text = format_weekly_report(week, prev_week=prev_week)
        if self._send_ok(bot, text):
            week_key = _iso_week_key(now_local.date())
            self._last_weekly = week_key
            self._persist_marker(WEEKLY_STATE_KEY, week_key)

    def _tick(self, now: datetime | None = None) -> None:
        if now is None:
            now_local = datetime.now(self.tz)
        elif now.tzinfo is None:
            now_local = now.replace(tzinfo=self.tz)
        else:
            now_local = now.astimezone(self.tz)

        # Fire at or after 21:00 local Berlin time (covers delayed ticks / wake from sleep).
        if (now_local.hour, now_local.minute) < (self.hour, self.minute):
            return

        bot = TelegramBot()
        if not getattr(bot, "enabled", False):
            return

        last_daily = self._effective_marker(DAILY_STATE_KEY, self._last_daily)
        daily_key = now_local.date().isoformat()
        if last_daily != daily_key:
            try:
                self._send_daily(bot, now_local)
            except Exception as exc:
                logger.warning("Daily report build/send error (%s)", type(exc).__name__)

        if now_local.weekday() == 6:  # Sunday
            last_weekly = self._effective_marker(WEEKLY_STATE_KEY, self._last_weekly)
            week_key = _iso_week_key(now_local.date())
            if last_weekly != week_key:
                try:
                    self._send_weekly(bot, now_local)
                except Exception as exc:
                    logger.warning("Weekly report build/send error (%s)", type(exc).__name__)
