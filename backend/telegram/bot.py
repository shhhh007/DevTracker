"""Telegram bot integration (optional, long polling, allow-listed chat only)."""
from __future__ import annotations

import logging
import re
import threading
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from devtracker.config import effective_config
from devtracker.reporting import (
    format_daily_report,
    format_duration,
    format_weekly_report,
    previous_week_summary,
    project_totals_for_period,
    today_summary,
    week_summary,
)
from devtracker.stats import DEFAULT_TZ_NAME

logger = logging.getLogger(__name__)

BERLIN_TZ = ZoneInfo(DEFAULT_TZ_NAME)

# Process-wide registry preventing two polling threads on the same bot token.
# In-memory only; tokens are never logged or written to disk.
_REGISTRY_LOCK = threading.Lock()
_ACTIVE_POLLING: dict[str, threading.Thread] = {}

_URL_TOKEN_RE = re.compile(r"(https?://[^\s\"'<>]*/bot)[^/\s\"'<>]+", re.IGNORECASE)
_TG_TOKEN_RE = re.compile(r"\b\d{5,}:[A-Za-z0-9_-]{15,}\b")
_BARE_BOT_TOKEN_RE = re.compile(r"\bbot\d{5,}:[A-Za-z0-9_-]+", re.IGNORECASE)
_URL_RE = re.compile(r"https?://\S+")


class TelegramBot:
    def __init__(
        self,
        token: str | None = None,
        chat_id: str | int | None = None,
        timeout: float = 15.0,
        poll_timeout: int = 10,
        error_backoff: float = 3.0,
    ):
        cfg = effective_config()
        raw_token = token if token is not None else cfg.telegram_bot_token
        raw_chat_id = chat_id if chat_id is not None else cfg.telegram_chat_id
        self.token = str(raw_token or "").strip()
        self.chat_id = str(raw_chat_id if raw_chat_id is not None else "").strip()
        self.timeout = float(timeout)
        self.poll_timeout = max(0, int(poll_timeout))
        self.error_backoff = max(0.05, float(error_backoff))
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._thread_lock = threading.Lock()
        self._offset: int | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.chat_id and self.chat_id.lower() != "none")

    @property
    def is_polling(self) -> bool:
        return bool(self._thread is not None and self._thread.is_alive())

    def reload_config(self) -> None:
        """Re-read token/chat_id from effective_config() (DB overrides + env)."""
        cfg = effective_config()
        self.token = str(cfg.telegram_bot_token or "").strip()
        self.chat_id = str(cfg.telegram_chat_id or "").strip()

    def _url(self, method: str) -> str:
        return f"https://api.telegram.org/bot{self.token}/{method}"

    def _sanitize(self, value: Any) -> str:
        """Remove bot token and token-bearing URLs from any string."""
        s = "" if value is None else str(value)
        if self.token:
            s = s.replace(f"bot{self.token}", "bot***")
            s = s.replace(self.token, "***")
        s = _URL_TOKEN_RE.sub(r"\1***", s)
        s = _BARE_BOT_TOKEN_RE.sub("bot***", s)
        s = _TG_TOKEN_RE.sub("***", s)
        # Strip query strings / URLs in generic error messages.
        s = _URL_RE.sub("<url>", s)
        return s

    def _error_from_response(self, resp: Any) -> str:
        status = getattr(resp, "status_code", None)
        desc = None
        try:
            data = resp.json()
            if isinstance(data, dict):
                desc = data.get("description")
        except Exception:
            desc = None
        code = f"http_{status}" if status is not None else "http_error"
        if desc:
            return self._sanitize(f"{code}: {desc}")
        return code

    def _exception_error(self, exc: Exception) -> str:
        if isinstance(exc, httpx.TimeoutException):
            return "timeout"
        if isinstance(exc, httpx.HTTPStatusError):
            return self._error_from_response(exc.response)
        if isinstance(exc, httpx.RequestError):
            return f"network_error: {type(exc).__name__}"
        return self._sanitize(f"{type(exc).__name__}: {exc}")

    def _post(self, method: str, payload: dict, timeout: float) -> dict:
        try:
            resp = httpx.post(self._url(method), json=payload, timeout=timeout)
        except Exception as exc:
            return {"ok": False, "error": self._exception_error(exc)}

        status = getattr(resp, "status_code", None)
        if isinstance(status, int) and status >= 400:
            return {"ok": False, "error": self._error_from_response(resp)}
        if hasattr(resp, "raise_for_status"):
            try:
                resp.raise_for_status()
            except Exception as exc:
                return {"ok": False, "error": self._exception_error(exc)}
        try:
            data = resp.json()
        except Exception:
            return {"ok": False, "error": "invalid_response"}
        if not isinstance(data, dict):
            return {"ok": False, "error": "invalid_response"}
        if data.get("ok") is False:
            desc = self._sanitize(data.get("description") or "telegram_error")
            return {"ok": False, "error": desc}
        return data

    def is_allowed_chat(self, chat_id: str | int | None) -> bool:
        if not self.chat_id or chat_id is None:
            return False
        s = str(chat_id).strip()
        if not s or s.lower() == "none":
            return False
        return s == self.chat_id

    def send_message(self, text: str, chat_id: str | None = None, reply_markup: dict | None = None) -> dict:
        if not self.token or not self.chat_id:
            return {"ok": False, "error": "not_configured"}

        target = str(chat_id if chat_id is not None else self.chat_id).strip()
        if not self.is_allowed_chat(target):
            return {"ok": False, "error": "chat_not_allowed"}

        body = "" if text is None else str(text)
        if len(body) > 4000:
            body = body[:3990] + "\n…"

        payload: dict[str, Any] = {"chat_id": target, "text": body}
        if isinstance(reply_markup, dict):
            payload["reply_markup"] = reply_markup

        return self._post(
            "sendMessage",
            payload,
            timeout=self.timeout,
        )

    def _miniapp_url(self) -> str:
        """Configured Mini App HTTPS URL (empty when unset or invalid)."""
        try:
            from devtracker.miniapp_config import is_valid_miniapp_url

            cfg = effective_config()
            raw = str(getattr(cfg, "miniapp_url", "") or "").strip()
            return raw if is_valid_miniapp_url(raw) else ""
        except Exception:
            return ""

    def _start_reply_markup(self) -> dict | None:
        url = self._miniapp_url()
        if not url:
            return None
        return {
            "inline_keyboard": [
                [{"text": "📱 Открыть DevTracker", "web_app": {"url": url}}]
            ]
        }

    def setup_miniapp_menu(self, url: str | None = None) -> dict:
        """Configure Telegram Menu Button to open the Mini App via setChatMenuButton.

        Only valid HTTPS URLs are accepted; otherwise returns ok=False without
        making any Telegram API call. Tokens are never exposed in errors.
        """
        from devtracker.miniapp_config import is_valid_miniapp_url, normalize_miniapp_url

        candidate = normalize_miniapp_url(url) if url is not None else self._miniapp_url()
        if not is_valid_miniapp_url(candidate):
            return {"ok": False, "error": "miniapp_url_not_configured"}
        if not self.token:
            return {"ok": False, "error": "not_configured"}

        payload: dict[str, Any] = {
            "menu_button": {
                "type": "web_app",
                "text": "DevTracker",
                "web_app": {"url": candidate},
            }
        }
        if self.chat_id and self.is_allowed_chat(self.chat_id):
            payload["chat_id"] = self.chat_id

        return self._post("setChatMenuButton", payload, timeout=self.timeout)

    def clear_miniapp_menu(self) -> dict:
        """Reset chat menu button to standard commands button."""
        if not self.token:
            return {"ok": False, "error": "not_configured"}
        payload: dict[str, Any] = {"menu_button": {"type": "commands"}}
        if self.chat_id and self.is_allowed_chat(self.chat_id):
            payload["chat_id"] = self.chat_id
        return self._post("setChatMenuButton", payload, timeout=self.timeout)

    def get_updates(self, offset: int | None = None, timeout: int | None = None) -> dict:
        if not self.enabled:
            return {"ok": False, "error": "not_configured"}

        poll_t = self.poll_timeout if timeout is None else max(0, int(timeout))
        payload: dict[str, Any] = {"timeout": poll_t}
        if offset is not None:
            payload["offset"] = int(offset)

        return self._post(
            "getUpdates",
            payload,
            timeout=self.timeout + poll_t,
        )

    # ------------------------------------------------------------------
    # Polling lifecycle
    # ------------------------------------------------------------------
    def start_polling(self) -> bool:
        if not self.enabled:
            return False

        with self._thread_lock:
            if self._thread is not None and self._thread.is_alive():
                return True

            with _REGISTRY_LOCK:
                stale = [k for k, t in _ACTIVE_POLLING.items() if not t.is_alive()]
                for k in stale:
                    _ACTIVE_POLLING.pop(k, None)
                existing = _ACTIVE_POLLING.get(self.token)
                if existing is not None and existing.is_alive():
                    logger.warning("Telegram polling already running for this token in another instance")
                    return False

                self._stop_event.clear()
                t = threading.Thread(
                    target=self._poll_loop,
                    name="devtracker-telegram",
                    daemon=True,
                )
                self._thread = t
                _ACTIVE_POLLING[self.token] = t
                t.start()
            return True

    def stop_polling(self, timeout: float = 15.0) -> None:
        self._stop_event.set()
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=timeout)

    # Aliases for lifecycle symmetry with scheduler/monitors.
    def start(self) -> bool:
        return self.start_polling()

    def stop(self) -> None:
        self.stop_polling()

    def _poll_loop(self) -> None:
        try:
            while not self._stop_event.is_set():
                try:
                    response = self.get_updates(offset=self._offset, timeout=self.poll_timeout)
                except Exception as exc:
                    response = {"ok": False, "error": self._exception_error(exc)}

                if self._stop_event.is_set():
                    break

                if not isinstance(response, dict) or not response.get("ok"):
                    err = str(response.get("error", "")) if isinstance(response, dict) else ""
                    backoff = self.error_backoff
                    if "409" in err or "conflict" in err.lower():
                        # Another getUpdates consumer or active webhook: back off harder.
                        backoff = max(backoff, 10.0)
                    logger.debug("Telegram getUpdates failed (%s); backing off %.1fs", self._sanitize(err), backoff)
                    self._stop_event.wait(backoff)
                    continue

                results = response.get("result") or []
                if isinstance(results, list):
                    for update in results:
                        if self._stop_event.is_set():
                            break
                        if not isinstance(update, dict):
                            continue
                        uid = update.get("update_id")
                        try:
                            uid_int = int(uid)
                        except (TypeError, ValueError):
                            uid_int = None
                        if uid_int is not None:
                            if self._offset is not None and uid_int < self._offset:
                                continue  # already acknowledged / replayed update
                            if self._offset is None or uid_int >= self._offset:
                                self._offset = uid_int + 1
                        try:
                            self._handle_update(update)
                        except Exception as exc:
                            logger.warning("Telegram update handler error: %s", self._sanitize(exc))
        finally:
            with _REGISTRY_LOCK:
                if _ACTIVE_POLLING.get(self.token) is threading.current_thread():
                    _ACTIVE_POLLING.pop(self.token, None)

    # ------------------------------------------------------------------
    # Update & command handling
    # ------------------------------------------------------------------
    def _is_authorized_message(self, message: dict) -> bool:
        chat = message.get("chat")
        if not isinstance(chat, dict):
            return False
        chat_type = chat.get("type")
        if chat_type is not None and str(chat_type) != "private":
            return False
        chat_id = chat.get("id")
        if not self.is_allowed_chat(chat_id):
            return False
        sender = message.get("from")
        if isinstance(sender, dict) and sender.get("id") is not None:
            if str(sender["id"]).strip() != str(chat_id).strip():
                return False
        return True

    def _handle_update(self, update: dict, now: datetime | None = None) -> None:
        # ``now`` is an injectable clock for the date-sensitive reports
        # (/today, /week): production polling leaves it None (real now),
        # tests pass a fixed instant so weekly windows are deterministic
        # regardless of the calendar day the suite happens to run on.
        if not isinstance(update, dict):
            return
        message = update.get("message") or update.get("edited_message")
        if not isinstance(message, dict):
            return
        if not self._is_authorized_message(message):
            return

        text = message.get("text")
        if not isinstance(text, str):
            return
        text = text.strip()
        if not text.startswith("/") or text.startswith("//"):
            return

        raw_cmd = text.split()[0]
        name_part = raw_cmd[1:]
        if "@" in name_part:
            name_part = name_part.split("@", 1)[0]
        command = "/" + name_part.lower()

        handlers = {
            "/start": self._start_report,
            "/help": build_help,
            "/today": self._today_report,
            "/week": self._week_report,
            "/stats": self._stats_report,
            "/projects": self._projects_report,
            "/settings": self._settings_report,
        }
        handler = handlers.get(command)
        if handler is not None:
            reply = handler(now) if command in ("/today", "/week") else handler()
        else:
            reply = "Неизвестная команда. Напиши /help."

        chat_id = (message.get("chat") or {}).get("id")
        markup = self._start_reply_markup() if (handler is not None and command == "/start") else None
        self.send_message(reply, chat_id=str(chat_id), reply_markup=markup)

    @staticmethod
    def _duration(seconds: float) -> str:
        return format_duration(seconds)

    def _intervals(self):
        from devtracker.engine import get_engine

        return get_engine().intervals()

    def _start_report(self) -> str:
        base = (
            "👋 Привет! Я бот DevTracker — слежу за продуктивным временем "
            "(Stepik, GitHub, VS Code, PowerShell) и присылаю отчёты."
        )
        if self._miniapp_url():
            app_note = (
                "\n\n📱 Нажми кнопку «Открыть DevTracker» под этим сообщением "
                "(или меню слева от поля ввода), чтобы открыть Mini App со статистикой, "
                "графиками и проектами прямо в Telegram."
            )
        else:
            app_note = (
                "\n\n📱 Mini App пока не настроен: кнопка «Открыть DevTracker» появится "
                "после указания HTTPS-адреса (MINIAPP_URL в .env или miniapp_url через "
                "/api/config) и перезапуска сервера. Все команды ниже уже доступны."
            )
        return f"{base}{app_note}\n\n" + build_help()

    def _today_report(self, now: datetime | None = None) -> str:
        intervals = self._intervals()
        today = today_summary(intervals, now=now, tz_name=BERLIN_TZ)
        today_date = date.fromisoformat(today["date"])
        yesterday = today_date - timedelta(days=1)
        prev_dt = datetime(yesterday.year, yesterday.month, yesterday.day, 12, 0, tzinfo=BERLIN_TZ)
        prev = today_summary(intervals, now=prev_dt, tz_name=BERLIN_TZ)
        projects_map = project_totals_for_period(intervals, today_date, today_date, tz_name=BERLIN_TZ.key)
        top = [{"name": k, "total_seconds": v} for k, v in sorted(projects_map.items(), key=lambda kv: (-kv[1], kv[0]))]
        return format_daily_report(today, prev=prev, projects=top)

    def _week_report(self, now: datetime | None = None) -> str:
        intervals = self._intervals()
        week = week_summary(intervals, now=now, tz_name=BERLIN_TZ)
        previous = previous_week_summary(intervals, now=now, tz_name=BERLIN_TZ)
        return format_weekly_report(week, prev_week=previous)

    def _stats_report(self) -> str:
        from devtracker.stats import productive_summary

        data = productive_summary(self._intervals())
        sources = data.get("sources") or data.get("by_source") or {}
        return (
            "📊 DevTracker — общая статистика\n\n"
            f"Продуктивное время: {self._duration(data.get('total_seconds', 0))}\n"
            f"Stepik: {self._duration(sources.get('stepik', 0))}\n"
            f"GitHub: {self._duration(sources.get('github', 0))}\n"
            f"VS Code: {self._duration(sources.get('vscode', 0))}\n"
            f"PowerShell: {self._duration(sources.get('powershell', 0))}"
        )

    def _projects_report(self) -> str:
        from devtracker.stats import NO_PROJECT_LABEL, productive_project_totals

        raw = productive_project_totals(self._intervals())
        projects = {str(k or NO_PROJECT_LABEL): max(0.0, float(v or 0)) for k, v in raw.items() if (v or 0) > 0}
        if not projects:
            return "📁 DevTracker — проекты\n\nПока нет данных о проектах."

        ordered = sorted(projects.items(), key=lambda item: (-item[1], item[0]))
        total = sum(projects.values())
        lines = ["📁 DevTracker — проекты", ""]

        for index, (name, seconds) in enumerate(ordered[:15], 1):
            share = max(0.0, min(100.0, (seconds / total) * 100.0)) if total > 0 else 0.0
            lines.append(f"{index}. {name}: {self._duration(seconds)} ({share:.0f}%)")

        if len(ordered) > 15:
            lines.append(f"\nИ ещё проектов: {len(ordered) - 15}")

        return "\n".join(lines)

    def _settings_report(self) -> str:
        cfg = effective_config()
        token_status = "настроен" if self.token else "не настроен"
        chat_status = "настроен" if self.chat_id else "не настроен"
        polling_status = "активен" if self.is_polling else "остановлен"
        tracking_status = "включён" if cfg.tracking_enabled else "выключен"

        return (
            "⚙️ DevTracker — настройки\n\n"
            f"Telegram token: {token_status}\n"
            f"Telegram chat ID: {chat_status}\n"
            f"Polling: {polling_status}\n"
            f"Трекинг активности: {tracking_status}\n"
            f"Цель на день: {cfg.daily_goal_hours:g} ч\n"
            f"Таймаут бездействия: {cfg.idle_timeout_seconds:g} сек\n"
            "Ежедневный отчёт: 21:00 (Europe/Berlin)\n"
            "Еженедельный отчёт: воскресенье 21:00 (Europe/Berlin)"
        )


def build_help() -> str:
    return (
        "🤖 DevTracker — команды:\n\n"
        "/start — приветствие и кнопка Mini App\n"
        "/help — список команд\n"
        "/today — статистика за сегодня\n"
        "/week — статистика за последние 7 дней\n"
        "/stats — общая статистика\n"
        "/projects — продуктивность по проектам\n"
        "/settings — настройки\n\n"
        "📱 Mini App (интерфейс внутри Telegram):\n"
        "Главная, статистика, проекты, продуктивность, отчёты и настройки — через кнопку "
        "«Открыть DevTracker» (появляется в /start и меню бота, когда задан HTTPS MINIAPP_URL)."
    )
