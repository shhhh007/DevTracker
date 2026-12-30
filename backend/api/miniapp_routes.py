"""HTTP endpoints for Telegram Mini App (initData-protected) and local setup."""
from __future__ import annotations

import logging
from contextlib import contextmanager
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from api import auth
from api.external_guard import is_external_or_proxied
from api.miniapp_auth import get_miniapp_context
from devtracker import miniapp_stats as ms
from devtracker.config import effective_config
from devtracker.config_store import (
    delete_domain_project_rule,
    load_domain_project_rules,
    normalize_domain_project_rules,
    normalize_rule_domain,
    save_domain_project_rules,
    upsert_domain_project_rule,
)
from devtracker.engine import get_engine
from devtracker.miniapp_config import is_valid_miniapp_url, normalize_miniapp_url
from telegram.bot import TelegramBot

logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(get_miniapp_context)])
local_router = APIRouter()


_SAFE_400_DETAILS = {
    "invalid_period",
    "invalid_group",
    "invalid_date",
    "invalid_date_range",
    "project_name_required",
    "invalid_domain",
    "invalid_project",
    "invalid_domain_project_rules",
}


@contextmanager
def _handle_errors():
    try:
        yield
    except HTTPException:
        raise
    except ValueError as exc:
        code = str(exc) if str(exc) in _SAFE_400_DETAILS else "invalid_request"
        raise HTTPException(status_code=400, detail=code) from None
    except Exception as exc:
        # Never log str(exc): it could contain user data or query details.
        logger.warning("Mini App request failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=500, detail="internal_error") from None


def _intervals():
    return get_engine().intervals()


def _live_snapshot():
    engine = get_engine()
    snap_fn = getattr(engine, "snapshot_current", None)
    if not callable(snap_fn):
        return None
    try:
        import time

        snap = snap_fn(time.time())
        if snap is not None and float(snap.end) > float(snap.start):
            return snap
    except Exception:
        return None
    return None


@router.get("/api/miniapp/auth")
def miniapp_auth_check(ctx: dict = Depends(get_miniapp_context)):
    with _handle_errors():
        return {
            "ok": True,
            "user": ms.format_user_profile(ctx.get("user")),
            "timezone": ms.BERLIN_TZ.key,
            "server_time": datetime.now(ms.BERLIN_TZ).isoformat(),
            "version": "1.0.0",
        }


@router.get("/api/miniapp/home")
def miniapp_home():
    with _handle_errors():
        return ms.build_home(_intervals(), live=_live_snapshot())


@router.get("/api/miniapp/day")
def miniapp_day(date: str | None = None, day: str | None = None):
    """One local day with ALL apps and sites (not only productive ones).

    Unified format: ``{date, timezone, total_seconds, productive_seconds,
    other_seconds, by_app, by_domain, by_project, intervals}``.
    ``productive_seconds`` keeps the strict rule (stepik.org, github.com,
    VS Code, PowerShell only); YouTube/ChatGPT/etc. appear in the
    breakdowns/``intervals`` with ``productive=False``.  Domain -> project
    rules are applied to labels dynamically (see miniapp_stats.build_day).
    """
    with _handle_errors():
        return ms.build_day(_intervals(), date_str=date or day, live=_live_snapshot())


@router.get("/api/miniapp/domain-project-rules")
def miniapp_domain_project_rules():
    with _handle_errors():
        try:
            rules = load_domain_project_rules()
        except Exception:
            rules = []
        return {"rules": rules}


@router.get("/api/miniapp/stats")
def miniapp_stats(period: str = "7d", group: str = "day"):
    with _handle_errors():
        return ms.build_stats(_intervals(), period=period, group=group)


@router.get("/api/miniapp/projects")
def miniapp_projects():
    with _handle_errors():
        return ms.build_projects(_intervals())


@router.get("/api/miniapp/project")
def miniapp_project_detail(name: str | None = None):
    with _handle_errors():
        if name is None or not str(name).strip():
            raise ValueError("project_name_required")
        return ms.build_project_detail(_intervals(), name)


@router.get("/api/miniapp/productivity")
def miniapp_productivity(period: str = "7d"):
    with _handle_errors():
        return ms.build_productivity(_intervals(), period=period)


@router.get("/api/miniapp/reports")
def miniapp_reports(date: str | None = None, week_end: str | None = None):
    with _handle_errors():
        return ms.build_reports(_intervals(), date_str=date, week_end_str=week_end)


@router.get("/api/miniapp/compare")
def miniapp_compare(
    start1: str | None = None,
    end1: str | None = None,
    start2: str | None = None,
    end2: str | None = None,
):
    with _handle_errors():
        if not (start1 and end1 and start2 and end2):
            raise ValueError("invalid_date")
        s1 = ms.parse_iso_date(start1)
        e1 = ms.parse_iso_date(end1)
        s2 = ms.parse_iso_date(start2)
        e2 = ms.parse_iso_date(end2)
        if (e1 - s1).days < 0 or (e2 - s2).days < 0:
            raise ValueError("invalid_date_range")
        if (e1 - s1).days > 366 or (e2 - s2).days > 366:
            raise ValueError("invalid_date_range")
        return ms.build_period_comparison(_intervals(), s1, e1, s2, e2)


@router.get("/api/miniapp/settings")
def miniapp_settings(request: Request, ctx: dict = Depends(get_miniapp_context)):
    with _handle_errors():
        return ms.build_settings_info(request, ctx)


# ---------------------------------------------------------------------------
# Local-only management endpoints (loopback only, never reachable from tunnel
# for remote callers because auth.is_local_request checks client host).
# ---------------------------------------------------------------------------

def _local_guard(request: Request):
    if not auth.is_local_request(request) or is_external_or_proxied(request):
        return JSONResponse(status_code=403, content={"detail": "forbidden: not local"})
    return None


@local_router.get("/api/miniapp-local/status")
def miniapp_local_status(request: Request):
    denied = _local_guard(request)
    if denied is not None:
        return denied
    cfg = effective_config()
    raw_url = normalize_miniapp_url(getattr(cfg, "miniapp_url", ""))
    valid = is_valid_miniapp_url(raw_url)
    token_cfg = bool(
        getattr(cfg, "telegram_bot_token", "") and getattr(cfg, "telegram_chat_id", "")
    )
    return {
        "miniapp_url": raw_url,
        "miniapp_url_valid": valid,
        "miniapp_configured": valid and token_cfg,
        "telegram_configured": token_cfg,
        "auth_ttl_seconds": int(getattr(cfg, "miniapp_auth_ttl_seconds", 86400) or 86400),
        "menu_button_text": "DevTracker",
        "url_source_note": "Set via MINIAPP_URL in .env or POST /api/config (miniapp_url)",
    }


@local_router.post("/api/miniapp-local/setup-menu")
async def miniapp_local_setup_menu(request: Request):
    denied = _local_guard(request)
    if denied is not None:
        return denied
    payload = {}
    try:
        raw = await request.body()
        if raw:
            import json

            parsed = json.loads(raw.decode("utf-8"))
            if isinstance(parsed, dict):
                payload = parsed
    except Exception:
        return JSONResponse(status_code=400, content={"detail": "invalid json"})

    try:
        bot = TelegramBot()
        if payload.get("clear") is True:
            return bot.clear_miniapp_menu()
        return bot.setup_miniapp_menu()
    except Exception as exc:
        logger.warning("Mini App menu setup error (%s)", type(exc).__name__)
        return {"ok": False, "error": "menu_setup_failed"}


# ---------------------------------------------------------------------------
# Local-only domain -> project rule management (mirrors /api/domain-project-
# rules in api/routes.py).  Rules are read by every stats calculation
# dynamically; managing them never rewrites activity_sessions rows.  Only
# bare hostnames are stored and error details never echo submitted values.
# ---------------------------------------------------------------------------

async def _local_rules_payload(request: Request):
    """Parse a JSON body; returns (payload, error_response)."""
    try:
        raw = await request.body()
        if not raw:
            return {}, None
        import json

        return json.loads(raw.decode("utf-8")), None
    except Exception:
        return None, JSONResponse(status_code=400, content={"detail": "invalid json"})


def _rules_error(exc: Exception):
    code = str(exc) if str(exc) in _SAFE_400_DETAILS else "invalid_domain_project_rules"
    return JSONResponse(status_code=400, content={"detail": code})


@local_router.get("/api/miniapp-local/domain-project-rules")
def miniapp_local_list_domain_rules(request: Request):
    denied = _local_guard(request)
    if denied is not None:
        return denied
    try:
        rules = load_domain_project_rules()
    except Exception:
        rules = []
    return {"rules": rules}


@local_router.post("/api/miniapp-local/domain-project-rules")
async def miniapp_local_upsert_domain_rule(request: Request):
    denied = _local_guard(request)
    if denied is not None:
        return denied
    payload, err = await _local_rules_payload(request)
    if err is not None:
        return err
    if isinstance(payload, dict) and "rules" in payload:
        # Replace-all form, same as PUT.
        try:
            normalized = normalize_domain_project_rules(payload.get("rules"), strict=True)
        except ValueError as exc:
            return _rules_error(exc)
        return {"ok": True, "rules": save_domain_project_rules(normalized)}
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"detail": "invalid_domain_project_rules"})
    domain = payload.get("domain", payload.get("host", ""))
    project = payload.get("project", payload.get("name", ""))
    enabled_raw = payload.get("enabled", True)
    if isinstance(enabled_raw, str):
        enabled = enabled_raw.strip().lower() not in ("0", "false", "no", "off")
    else:
        enabled = bool(enabled_raw)
    try:
        rule = upsert_domain_project_rule(domain, project, enabled=enabled)
    except ValueError as exc:
        return _rules_error(exc)
    try:
        rules = load_domain_project_rules()
    except Exception:
        rules = [rule]
    return {"ok": True, "rule": rule, "rules": rules}


@local_router.put("/api/miniapp-local/domain-project-rules")
async def miniapp_local_replace_domain_rules(request: Request):
    denied = _local_guard(request)
    if denied is not None:
        return denied
    payload, err = await _local_rules_payload(request)
    if err is not None:
        return err
    raw_rules = payload.get("rules") if isinstance(payload, dict) and "rules" in payload else payload
    if isinstance(payload, dict) and "rules" not in payload and ("domain" in payload or "host" in payload):
        raw_rules = [payload]
    try:
        normalized = normalize_domain_project_rules(raw_rules, strict=True)
    except ValueError as exc:
        return _rules_error(exc)
    return {"ok": True, "rules": save_domain_project_rules(normalized)}


@local_router.delete("/api/miniapp-local/domain-project-rules/{domain}")
def miniapp_local_delete_domain_rule(domain: str, request: Request):
    denied = _local_guard(request)
    if denied is not None:
        return denied
    deleted = delete_domain_project_rule(domain)
    return {"ok": True, "domain": normalize_rule_domain(domain), "deleted": bool(deleted)}
