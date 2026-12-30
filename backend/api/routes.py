"""HTTP API routes for DevTracker."""
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select

from . import auth
from ai.provider import get_provider
from devtracker.config import get_config
from devtracker.config_store import (
    apply_domain_project_rules,
    delete_domain_project_rule,
    load_domain_project_rules,
    load_overrides,
    normalize_domain_project_rules,
    normalize_rule_domain,
    save_domain_project_rules,
    save_overrides,
    upsert_domain_project_rule,
)
from devtracker.db import session
from devtracker.engine import get_engine
from devtracker.miniapp_config import is_valid_miniapp_url, normalize_miniapp_url
from devtracker.models import AppConfig, TelegramConfig, Website, WebsiteCategory
from devtracker.reporting import (
    format_daily_report,
    format_weekly_report,
    previous_week_summary,
    project_totals_for_period,
    today_summary,
    week_summary,
)
from devtracker.stats import (
    browser_domain_stats,
    productive_daily_series,
    productive_domain_totals,
    productive_project_totals,
    productive_summary,
    productive_weekly_series,
)
from telegram.bot import TelegramBot

router = APIRouter()


def _forbidden(reason: str):
    return JSONResponse(status_code=403, content={"detail": reason})


def _require_local(request):
    if not auth.is_local_request(request):
        return _forbidden("forbidden: not local")
    return None


def _require_auth(request):
    err = _require_local(request)
    if err:
        return err
    if not auth.check_api_key(request):
        return _forbidden("forbidden: invalid api key")
    return None


def _resolved_intervals(ivs=None):
    """Copies of intervals with manual domain -> project rules applied.

    Explicit VS Code/extension projects keep priority; stored intervals and
    SQLite rows are never modified, so a rule change re-attributes old and
    new history on the very next stats request.
    """
    if ivs is None:
        ivs = get_engine().intervals()
    try:
        return apply_domain_project_rules(ivs)
    except Exception:
        return list(ivs or [])


def _rules_response():
    try:
        return load_domain_project_rules()
    except Exception:
        return []


@router.get("/api/health")
def health():
    return {"status": "ok"}


@router.get("/api/status")
def status(request: Request):
    err = _require_local(request)
    if err:
        return err
    e = get_engine()
    cur = e.current
    overrides = load_overrides()
    return {
        "tracking": bool(overrides.get("tracking_enabled", get_config().tracking_enabled)),
        "idle": e.is_idle(),
        "current": cur,
        "last_ts": e.last_ts,
    }


@router.get("/api/config")
def read_config():
    cfg = get_config()
    overrides = load_overrides()
    return {
        "host": cfg.host,
        "port": cfg.port,
        "tracking_enabled": bool(overrides.get("tracking_enabled", cfg.tracking_enabled)),
        "idle_timeout_seconds": int(overrides.get("idle_timeout_seconds", cfg.idle_timeout_seconds)),
        "daily_goal_hours": float(overrides.get("daily_goal_hours", cfg.daily_goal_hours)),
        "telegram_configured": bool(overrides.get("telegram_bot_token", cfg.telegram_bot_token) and overrides.get("telegram_chat_id", cfg.telegram_chat_id)),
        "nvidia_configured": bool(overrides.get("nvidia_api_key", cfg.nvidia_api_key)),
        "miniapp_url": str(overrides.get("miniapp_url", getattr(cfg, "miniapp_url", "")) or ""),
        "miniapp_configured": is_valid_miniapp_url(str(overrides.get("miniapp_url", getattr(cfg, "miniapp_url", "")) or "")),
        "domain_project_rules": _rules_response(),
    }


@router.post("/api/config")
async def write_config(request: Request):
    err = _require_local(request)
    if err:
        return err
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"detail": "invalid json"})
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"detail": "payload must be an object"})
    allowed = {"tracking_enabled", "idle_timeout_seconds", "daily_goal_hours", "telegram_bot_token", "telegram_chat_id", "nvidia_api_key", "miniapp_url"}
    data = {k: v for k, v in payload.items() if k in allowed}
    # basic validation
    if "miniapp_url" in data:
        mu = normalize_miniapp_url(data["miniapp_url"])
        if mu and not is_valid_miniapp_url(mu):
            return JSONResponse(status_code=400, content={"detail": "miniapp_url must be a valid https:// URL"})
        data["miniapp_url"] = mu
    if "idle_timeout_seconds" in data:
        data["idle_timeout_seconds"] = max(60, int(data["idle_timeout_seconds"]))
    if "daily_goal_hours" in data:
        data["daily_goal_hours"] = max(0.0, float(data["daily_goal_hours"]))
    if "tracking_enabled" in data:
        data["tracking_enabled"] = bool(data["tracking_enabled"])
    # Manual domain -> project rules (bare hostnames only; a submitted full
    # URL is reduced to its hostname and never stored or echoed back).
    rules_key = None
    if "domain_project_rules" in payload:
        rules_key = "domain_project_rules"
    elif "domain_rules" in payload:
        rules_key = "domain_rules"
    if rules_key is not None:
        try:
            normalized_rules = normalize_domain_project_rules(payload.get(rules_key), strict=True)
        except ValueError as exc:
            code = str(exc) if str(exc) in ("invalid_domain", "invalid_project") else "invalid_domain_project_rules"
            return JSONResponse(status_code=400, content={"detail": code})
        data["domain_project_rules"] = normalized_rules
    save_overrides(data)
    return {"ok": True, "saved": list(data.keys())}


@router.post("/api/event")
async def post_event(request: Request):
    err = _require_auth(request)
    if err:
        return err
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"detail": "invalid json"})
    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"detail": "payload must be an object"})
    get_engine().handle(payload)
    return {"ok": True, "count": 1}


@router.get("/api/intervals")
def intervals(request: Request):
    err = _require_local(request)
    if err:
        return err
    # Raw stored intervals (explicit project only).  Domain-project rules are
    # applied dynamically by the stats endpoints below, never written back.
    return {"intervals": get_engine().intervals()}


@router.get("/api/stats/summary")
def stats_summary(request: Request):
    err = _require_local(request)
    if err:
        return err
    return productive_summary(_resolved_intervals())


@router.get("/api/stats/daily")
def stats_daily(request: Request):
    err = _require_local(request)
    if err:
        return err
    return {"days": productive_daily_series(_resolved_intervals())}


@router.get("/api/stats/weekly")
def stats_weekly(request: Request):
    err = _require_local(request)
    if err:
        return err
    return {"weeks": productive_weekly_series(_resolved_intervals())}


@router.get("/api/stats/projects")
def stats_projects(request: Request):
    err = _require_local(request)
    if err:
        return err
    totals = productive_project_totals(_resolved_intervals())
    rows = [{"name": k, "total_seconds": v} for k, v in sorted(totals.items(), key=lambda kv: -kv[1])]
    return {"projects": rows}


@router.get("/api/stats/domains")
def stats_domains(request: Request, scope: str = "all"):
    err = _require_local(request)
    if err:
        return err
    # By default return ALL observed browser domains (with `productive` flag).
    # Productive-only statistics remain available in /api/stats/summary and
    # explicitly via ?scope=productive.  A domain-project rule never changes
    # a domain's productive flag — only its project attribution in stats.
    rows = browser_domain_stats(_resolved_intervals(), productive_only=(scope == "productive"))
    return {"domains": rows}


# ---------------------------------------------------------------------------
# Manual domain -> project rules (local only).
# A rule matches the exact host and real subdomains only (``github.com``
# matches ``api.github.com`` but not ``notgithub.com`` /
# ``github.com.evil.com``).  Only bare hostnames are stored: submitted URLs
# are reduced to their hostname and error responses never echo user input.
# ---------------------------------------------------------------------------

@router.get("/api/domain-project-rules")
@router.get("/api/domain_project_rules")
@router.get("/api/project-domains")
def list_domain_project_rules(request: Request):
    err = _require_local(request)
    if err:
        return err
    return {"rules": _rules_response()}


def _extract_rules_list(payload):
    """Accept {"rules": [...]}, a bare list/mapping, or a single rule dict."""
    if isinstance(payload, dict) and "rules" in payload:
        return payload.get("rules")
    if isinstance(payload, dict) and ("domain" in payload or "host" in payload):
        return [payload]
    return payload


def _save_rules_replace(payload):
    try:
        normalized = normalize_domain_project_rules(_extract_rules_list(payload), strict=True)
    except ValueError as exc:
        code = str(exc) if str(exc) in ("invalid_domain", "invalid_project") else "invalid_domain_project_rules"
        return JSONResponse(status_code=400, content={"detail": code})
    saved = save_domain_project_rules(normalized)
    return {"ok": True, "rules": saved}


@router.post("/api/domain-project-rules")
@router.post("/api/domain_project_rules")
@router.post("/api/project-domains")
async def upsert_domain_project_rule_endpoint(request: Request):
    err = _require_local(request)
    if err:
        return err
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"detail": "invalid json"})
    if isinstance(payload, dict) and "rules" in payload:
        return _save_rules_replace(payload)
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
        code = str(exc) if str(exc) in ("invalid_domain", "invalid_project") else "invalid_domain_project_rules"
        return JSONResponse(status_code=400, content={"detail": code})
    return {"ok": True, "rule": rule, "rules": _rules_response()}


@router.put("/api/domain-project-rules")
@router.put("/api/domain_project_rules")
@router.put("/api/project-domains")
async def replace_domain_project_rules(request: Request):
    err = _require_local(request)
    if err:
        return err
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"detail": "invalid json"})
    return _save_rules_replace(payload)


@router.delete("/api/domain-project-rules/{domain}")
@router.delete("/api/domain_project_rules/{domain}")
@router.delete("/api/project-domains/{domain}")
def delete_domain_project_rule_route(domain: str, request: Request):
    err = _require_local(request)
    if err:
        return err
    deleted = delete_domain_project_rule(domain)
    return {"ok": True, "domain": normalize_rule_domain(domain), "deleted": bool(deleted)}


@router.get("/api/websites")
def list_websites(request: Request):
    err = _require_local(request)
    if err:
        return err
    with session() as db:
        cats = {c.id: c.name for c in db.scalars(select(WebsiteCategory)).all()}
        rows = db.scalars(select(Website)).all()
        return {
            "websites": [
                {"id": w.id, "domain": w.domain, "category": cats.get(w.category_id), "enabled": w.enabled}
                for w in rows
            ]
        }


@router.post("/api/websites")
async def add_website(request: Request):
    err = _require_local(request)
    if err:
        return err
    payload = await request.json()
    domain = (payload.get("domain") or "").strip().lower()
    category_name = (payload.get("category") or "Other").strip() or "Other"
    if not domain:
        return JSONResponse(status_code=400, content={"detail": "domain is required"})
    with session() as db:
        cat = db.scalar(select(WebsiteCategory).where(WebsiteCategory.name == category_name))
        if cat is None:
            cat = WebsiteCategory(name=category_name)
            db.add(cat)
            db.flush()
        existing = db.scalar(select(Website).where(Website.domain == domain))
        if existing is None:
            db.add(Website(domain=domain, category_id=cat.id, enabled=bool(payload.get("enabled", True))))
        else:
            existing.category_id = cat.id
            if "enabled" in payload:
                existing.enabled = bool(payload["enabled"])
    return {"ok": True, "domain": domain}


@router.delete("/api/websites/{domain}")
def delete_website(domain: str, request: Request):
    err = _require_local(request)
    if err:
        return err
    with session() as db:
        row = db.scalar(select(Website).where(Website.domain == domain.lower()))
        if row is not None:
            db.delete(row)
    return {"ok": True, "domain": domain.lower()}


@router.get("/api/report/today")
def report_today(request: Request):
    err = _require_local(request)
    if err:
        return err
    ivs = _resolved_intervals()
    now = datetime.now(ZoneInfo("Europe/Berlin"))
    today = today_summary(ivs, now=now)
    today_date = now.date()
    projects = project_totals_for_period(ivs, today_date, today_date, tz_name="Europe/Berlin")
    top = [{"name": k, "total_seconds": v} for k, v in sorted(projects.items(), key=lambda kv: (-kv[1], kv[0]))]
    yesterday = today_date - timedelta(days=1)
    prev_dt = datetime.combine(yesterday, time(12, 0), tzinfo=now.tzinfo)
    prev = today_summary(ivs, now=prev_dt)
    return {"today": today, "text": format_daily_report(today, prev=prev, projects=top)}


@router.get("/api/report/week")
def report_week(request: Request):
    err = _require_local(request)
    if err:
        return err
    ivs = _resolved_intervals()
    week = week_summary(ivs)
    prev = previous_week_summary(ivs)
    return {"week": week, "previous_week": prev, "text": format_weekly_report(week, prev_week=prev)}


@router.post("/api/telegram/test")
async def telegram_test(request: Request):
    err = _require_local(request)
    if err:
        return err
    bot = TelegramBot()
    if not bot.enabled:
        return {"ok": False, "error": "not_configured"}
    return bot.send_message("DevTracker: тестовое сообщение. Интеграция работает.")


@router.post("/api/ai/analyze")
async def ai_analyze(request: Request):
    err = _require_local(request)
    if err:
        return err
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    ivs = _resolved_intervals()
    stats = {
        "summary": productive_summary(ivs),
        "today": today_summary(ivs),
        "week": week_summary(ivs),
        "previous_week": previous_week_summary(ivs),
        "top_projects": [{"name": k, "total_seconds": v} for k, v in sorted(productive_project_totals(ivs).items(), key=lambda kv: -kv[1])[:10]],
        "top_domains": [{"domain": k, "total_seconds": v} for k, v in sorted(productive_domain_totals(ivs).items(), key=lambda kv: -kv[1])[:10]],
    }
    provider = get_provider(name=payload.get("provider"), api_key=payload.get("api_key"))
    result = provider.analyze(stats)
    return {"ok": result.ok, "provider": result.provider, "summary": result.summary, "recommendations": result.recommendations, "error": result.error}

@router.post("/api/data/clear")
async def clear_data(request: Request):
    err = _require_local(request)
    if err:
        return err
    # Clear in-memory engine state
    e = get_engine()
    e._intervals.clear()
    e.current = None
    e.idle_since = None
    e.last_ts = None
    # Clear DB tables
    from devtracker.models import ActivitySession, DailyStat, WeeklyStat, AIAnalysis
    with session() as db:
        for model in (ActivitySession, DailyStat, WeeklyStat, AIAnalysis):
            for row in db.scalars(select(model)).all():
                db.delete(row)
    return {"ok": True}


