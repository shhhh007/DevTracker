"""Real-data aggregations for the Telegram Mini App (Europe/Berlin, DST-safe).

Reuses the existing stats/reporting functions so numbers always match the bot
and dashboard. Productive sources are strictly Stepik, GitHub, VS Code and
PowerShell (YouTube/ChatGPT are never included in productive metrics).

Field naming convention:
- ``tracked_seconds``: all tracked non-overlapping activity time;
- ``productive_seconds``: productive time only (4 sources);
- ``by_source``: {"stepik", "github", "vscode", "powershell"}.

Manual domain -> project rules are resolved dynamically at the entry of
every ``build_*`` function (explicit VS Code/extension project wins, then
the domain rule, then «Без проекта») on copies of the intervals — stored
``activity_sessions`` rows are never rewritten.  ``build_day`` additionally
lists every app and site of the day while keeping the productive rules
above unchanged.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from devtracker.activity import Interval, classify_domain_source, normalize_intervals
from devtracker.config_store import (
    apply_domain_project_rules,
    interval_effective_domain,
    load_domain_project_rules,
    normalize_domain_project_rules,
)
from devtracker.reporting import (
    _fmt_hm,
    format_daily_report,
    format_weekly_report,
    previous_week_summary,
    project_totals_for_period,
    today_summary,
    week_summary,
)
from devtracker.stats import (
    DEFAULT_TZ_NAME,
    NO_PROJECT_LABEL,
    filter_productive,
    interval_source,
    is_productive_interval,
    productive_by_source,
    productive_daily_series,
    productive_project_totals,
)

BERLIN_TZ = ZoneInfo(DEFAULT_TZ_NAME)
SOURCE_LABELS = {
    "stepik": "Stepik",
    "github": "GitHub",
    "vscode": "VS Code",
    "powershell": "PowerShell",
}
SOURCE_ORDER = ("stepik", "github", "vscode", "powershell")

VALID_PERIODS = ("today", "7d", "30d", "all")
_PERIOD_DAYS = {"today": 1, "7d": 7, "30d": 30, "all": None}
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MIN_DATE_YEAR = 2000
MAX_DATE_YEAR = 2100


def _local_now(now: datetime | None, tz: ZoneInfo = BERLIN_TZ) -> datetime:
    if now is None:
        return datetime.now(tz)
    if now.tzinfo is None:
        return now.replace(tzinfo=tz)
    return now.astimezone(tz)


def _day_bounds_ts(d: date, tz: ZoneInfo = BERLIN_TZ) -> tuple[float, float]:
    start_dt = datetime(d.year, d.month, d.day, tzinfo=tz)
    nxt = d + timedelta(days=1)
    end_dt = datetime(nxt.year, nxt.month, nxt.day, tzinfo=tz)
    return start_dt.timestamp(), end_dt.timestamp()


def parse_iso_date(value, field_name: str = "date") -> date:
    """Strict YYYY-MM-DD date parser raising ValueError('invalid_date') on bad input."""
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        raise ValueError("invalid_date")
    s = value.strip()
    try:
        d = date.fromisoformat(s)
    except ValueError:
        raise ValueError("invalid_date") from None
    if not (MIN_DATE_YEAR <= d.year <= MAX_DATE_YEAR):
        raise ValueError("invalid_date")
    return d


def _signed_hm(seconds: float) -> str:
    s = float(seconds or 0.0)
    sign = "+" if s >= 0 else "-"
    return f"{sign}{_fmt_hm(abs(s))}"


def _safe_pct(part: float, total: float, digits: int = 1) -> float:
    if total <= 0:
        return 0.0
    val = (float(part) / float(total)) * 100.0
    val = max(0.0, min(100.0, val))
    return round(val, digits)


def _safe_delta_pct(cur: float, prev: float):
    if prev <= 0:
        return None
    return round(((float(cur) - float(prev)) / float(prev)) * 100.0, 1)


def _clip_ts(intervals, start_ts: float, end_ts: float) -> list:
    """Clip non-overlapping intervals to [start_ts, end_ts) preserving metadata."""
    out = []
    for iv in normalize_intervals(intervals or []):
        lo = max(float(iv.start), float(start_ts))
        hi = min(float(iv.end), float(end_ts))
        if hi <= lo:
            continue
        out.append(
            Interval(
                start=lo,
                end=hi,
                kind=iv.kind,
                app=iv.app,
                project=iv.project,
                domain=iv.domain,
                source=iv.source,
                process=getattr(iv, "process", "") or "",
                language=getattr(iv, "language", "") or "",
                workspace=getattr(iv, "workspace", "") or "",
            )
        )
    return out


def _clip_dates(intervals, start_d: date, end_d_excl: date, tz: ZoneInfo = BERLIN_TZ) -> list:
    start_ts = datetime(start_d.year, start_d.month, start_d.day, tzinfo=tz).timestamp()
    end_ts = datetime(end_d_excl.year, end_d_excl.month, end_d_excl.day, tzinfo=tz).timestamp()
    return _clip_ts(intervals, start_ts, end_ts)


def _bucket_by_local_day(intervals, tz: ZoneInfo = BERLIN_TZ) -> dict[date, list]:
    """Split intervals across local midnight boundaries (DST-safe via zoneinfo)."""
    buckets: dict[date, list] = {}
    for iv in normalize_intervals(intervals or []):
        cursor = float(iv.start)
        end = float(iv.end)
        guard = 0
        while cursor < end and guard < 100000:
            guard += 1
            local_dt = datetime.fromtimestamp(cursor, tz=tz)
            day_d = local_dt.date()
            nxt = day_d + timedelta(days=1)
            day_end_ts = datetime(nxt.year, nxt.month, nxt.day, tzinfo=tz).timestamp()
            seg_end = min(end, day_end_ts)
            if seg_end <= cursor:
                cursor = day_end_ts
                continue
            seg = Interval(
                start=cursor,
                end=seg_end,
                kind=iv.kind,
                app=iv.app,
                project=iv.project,
                domain=iv.domain,
                source=iv.source,
                process=getattr(iv, "process", "") or "",
                language=getattr(iv, "language", "") or "",
                workspace=getattr(iv, "workspace", "") or "",
            )
            buckets.setdefault(day_d, []).append(seg)
            cursor = seg_end
    return buckets


def _sum_tracked(ivs) -> float:
    return max(0.0, sum(max(0.0, float(iv.end) - float(iv.start)) for iv in normalize_intervals(ivs or [])))


def _metrics(ivs) -> dict:
    ivs = normalize_intervals(ivs or [])
    sources = productive_by_source(ivs)
    prod = sum(sources.values())
    tracked = max(_sum_tracked(ivs), prod)
    other = max(0.0, tracked - prod)
    return {
        "tracked_seconds": tracked,
        "productive_seconds": prod,
        "other_seconds": other,
        "tracked_hm": _fmt_hm(tracked),
        "productive_hm": _fmt_hm(prod),
        "by_source": sources,
    }


def _resolve_intervals(intervals, rules=None):
    """Apply domain -> project rules on copies of ``intervals``.

    ``rules=None`` loads the persisted manual rules (fail-safe to ``[]``);
    an explicit ``rules`` value (including ``[]``) is used as-is.  Returns
    ``(resolved_intervals, normalized_rules)`` so nested builders can reuse
    the same rules without re-reading the DB.  Inputs and SQLite rows are
    never mutated: an explicit VS Code/extension project stays authoritative,
    an empty project falls back to the domain rule, otherwise it stays empty
    (rendered as «Без проекта» by ``_project_label``).
    """
    if rules is None:
        try:
            rules = load_domain_project_rules()
        except Exception:
            rules = []
    normalized = normalize_domain_project_rules(rules)
    try:
        resolved = apply_domain_project_rules(intervals or [], normalized)
    except Exception:
        return list(intervals or []), normalized
    return resolved, normalized


def _with_domain_rules(intervals, rules=None) -> list:
    return _resolve_intervals(intervals, rules)[0]


def _display_app(iv, domain: str = "") -> str:
    """App label safe to show: a legacy URL app becomes its bare hostname.

    Full URLs (path/query — possibly containing secrets) are never exposed.
    """
    app = str(getattr(iv, "app", "") or "")
    if app.startswith(("http://", "https://")):
        return domain or interval_effective_domain(iv) or "Браузер"
    return app


def _project_label(iv) -> str:
    return (getattr(iv, "project", "") or "").strip() or NO_PROJECT_LABEL


def _format_event(iv, tz: ZoneInfo = BERLIN_TZ, live: bool = False, now_ts: float | None = None) -> dict:
    start = float(iv.start)
    end = float(iv.end) if iv.end is not None else start
    if now_ts is not None:
        end = float(now_ts)
    duration = max(0.0, end - start)
    start_local = datetime.fromtimestamp(start, tz=tz)
    end_local = datetime.fromtimestamp(end, tz=tz)
    src = interval_source(iv)
    # ``project`` is already domain-rule-resolved by the build_* entry points;
    # ``domain``/``app`` are reduced to a bare hostname for display so legacy
    # URL-valued app labels never leak a path or query string.
    proj = (getattr(iv, "project", "") or "").strip()
    domain = interval_effective_domain(iv)
    return {
        "start": start,
        "end": end,
        "date": start_local.date().isoformat(),
        "start_hm": start_local.strftime("%H:%M"),
        "end_hm": end_local.strftime("%H:%M"),
        "duration_seconds": duration,
        "duration_hm": _fmt_hm(duration),
        "app": _display_app(iv, domain),
        "domain": domain,
        "project": proj,
        "source": src if src in SOURCE_LABELS else None,
        "productive": is_productive_interval(iv),
        "live": bool(live),
    }


def _period_start_date(period: str, intervals, today: date, tz: ZoneInfo = BERLIN_TZ) -> date:
    if period not in VALID_PERIODS:
        raise ValueError("invalid_period")
    fixed = _PERIOD_DAYS[period]
    if fixed is not None:
        return today - timedelta(days=fixed - 1)
    ivs = normalize_intervals(intervals or [])
    if not ivs:
        return today
    earliest_ts = min(float(iv.start) for iv in ivs)
    return datetime.fromtimestamp(earliest_ts, tz=tz).date()


# ---------------------------------------------------------------------------
# Home / Главная
# ---------------------------------------------------------------------------

def build_home(intervals, now: datetime | None = None, live: Interval | None = None, rules=None) -> dict:
    intervals, rules = _resolve_intervals(intervals, rules)
    if live is not None:
        _live = _with_domain_rules([live], rules)
        live = _live[0] if _live else live
    tz = BERLIN_TZ
    now_local = _local_now(now, tz)
    today = now_local.date()
    yesterday = today - timedelta(days=1)

    today_ivs = _clip_dates(intervals, today, today + timedelta(days=1), tz)
    yest_ivs = _clip_dates(intervals, yesterday, today, tz)
    tm = _metrics(today_ivs)
    ym = _metrics(yest_ivs)

    proj_today = productive_project_totals(today_ivs)
    active_projects_list = [
        {"name": k, "total_seconds": v, "total_hm": _fmt_hm(v)}
        for k, v in sorted(proj_today.items(), key=lambda kv: (-kv[1], kv[0]))
        if v > 0
    ]

    # 24 buckets between local midnight and next local midnight (DST-safe,
    # non-overlapping, exact sum == day total even on 23h/25h transition days).
    day_start_ts, day_end_ts = _day_bounds_ts(today, tz)
    step = (day_end_ts - day_start_ts) / 24.0
    hourly_tracked = [0.0] * 24
    hourly_prod = [0.0] * 24
    prod_today = filter_productive(today_ivs)
    for h in range(24):
        hs = day_start_ts + h * step
        he = day_start_ts + (h + 1) * step
        for iv in today_ivs:
            lo, hi = max(iv.start, hs), min(iv.end, he)
            if hi > lo:
                hourly_tracked[h] += hi - lo
        for iv in prod_today:
            lo, hi = max(iv.start, hs), min(iv.end, he)
            if hi > lo:
                hourly_prod[h] += hi - lo

    hourly = [
        {
            "hour": h,
            "label": f"{h:02d}",
            "tracked_seconds": hourly_tracked[h],
            "productive_seconds": hourly_prod[h],
        }
        for h in range(24)
    ]

    now_ts = now_local.timestamp()
    live_event = None
    events = []
    if live is not None and float(live.end) > float(live.start):
        live_event = _format_event(live, tz, live=True, now_ts=now_ts)
        events.append(live_event)
    for iv in sorted(normalize_intervals(intervals or []), key=lambda x: (-float(x.start), -float(x.end)))[:30]:
        events.append(_format_event(iv, tz))
        if len(events) >= 20:
            break

    delta_prod = tm["productive_seconds"] - ym["productive_seconds"]
    delta_tracked = tm["tracked_seconds"] - ym["tracked_seconds"]
    prod_share = _safe_pct(tm["productive_seconds"], tm["tracked_seconds"], 1)

    return {
        "date": today.isoformat(),
        "timezone": tz.key,
        "tracked_seconds": tm["tracked_seconds"],
        "productive_seconds": tm["productive_seconds"],
        "other_seconds": tm["other_seconds"],
        "tracked_hm": tm["tracked_hm"],
        "productive_hm": tm["productive_hm"],
        "productive_share_percent": prod_share,
        "by_source": tm["by_source"],
        "yesterday_tracked_seconds": ym["tracked_seconds"],
        "yesterday_productive_seconds": ym["productive_seconds"],
        "delta_seconds": delta_prod,
        "delta_hm": _signed_hm(delta_prod),
        "delta_percent": _safe_delta_pct(tm["productive_seconds"], ym["productive_seconds"]),
        "tracked_delta_seconds": delta_tracked,
        "tracked_delta_hm": _signed_hm(delta_tracked),
        "tracked_delta_percent": _safe_delta_pct(tm["tracked_seconds"], ym["tracked_seconds"]),
        "active_projects_count": len(active_projects_list),
        "top_projects": active_projects_list[:5],
        "hourly": hourly,
        "current_activity": live_event,
        "recent_events": events,
        "has_data": tm["tracked_seconds"] > 0 or ym["tracked_seconds"] > 0 or bool(events),
    }


# ---------------------------------------------------------------------------
# Day / День (full activity — every app and site, not only productive ones)
# ---------------------------------------------------------------------------

def build_day(
    intervals,
    date_str=None,
    now: datetime | None = None,
    live: Interval | None = None,
    rules=None,
    *,
    day=None,
    date_value=None,
) -> dict:
    """Full activity for one local (Europe/Berlin) day.

    Unlike the productive-only views this lists *all* tracked apps and sites
    (YouTube, ChatGPT, editors, shells, …) in ``apps``/``domains``/``events``,
    while ``productive_seconds``/``by_source`` keep the strict rule: only
    stepik.org, github.com (and their real subdomains), VS Code and
    PowerShell count.  Domain -> project rules are applied dynamically to
    event/project labels; intervals and SQLite rows are never mutated.
    ``date_str`` may be a ``YYYY-MM-DD`` string, a ``date``/``datetime``, or
    omitted (today in Berlin); ``day``/``date_value`` are accepted aliases.
    """
    if date_str is None:
        date_str = day if day is not None else date_value
    tz = BERLIN_TZ
    now_local = _local_now(now, tz)
    if date_str is None:
        target = now_local.date()
    elif isinstance(date_str, datetime):
        target = _local_now(date_str, tz).date()
    elif isinstance(date_str, date):
        target = date_str
    else:
        target = parse_iso_date(str(date_str))

    intervals, rules = _resolve_intervals(intervals, rules)
    now_ts = now_local.timestamp()

    live_resolved = None
    live_end_ts = None
    all_intervals = list(intervals or [])
    if live is not None:
        resolved_live = _with_domain_rules([live], rules)
        if resolved_live:
            candidate = resolved_live[0]
            live_end_ts = float(now_ts) if now is not None else float(candidate.end)
            if live_end_ts > float(candidate.start):
                live_resolved = Interval(
                    start=float(candidate.start),
                    end=live_end_ts,
                    kind=candidate.kind,
                    app=candidate.app,
                    project=candidate.project,
                    domain=candidate.domain,
                    source=candidate.source,
                    process=getattr(candidate, "process", "") or "",
                    language=getattr(candidate, "language", "") or "",
                    workspace=getattr(candidate, "workspace", "") or "",
                )
                all_intervals.append(live_resolved)

    day_ivs = _clip_dates(all_intervals, target, target + timedelta(days=1), tz)
    m = _metrics(day_ivs)

    # --- all apps (grouped by displayed app + bare hostname) ----------------
    apps_map: dict[tuple, dict] = {}
    for iv in day_ivs:
        domain = interval_effective_domain(iv)
        app_label = _display_app(iv, domain)
        secs = max(0.0, float(iv.end) - float(iv.start))
        if secs <= 0:
            continue
        row = apps_map.setdefault(
            (app_label, domain),
            {
                "app": app_label,
                "domain": domain,
                "total_seconds": 0.0,
                "productive_seconds": 0.0,
                "sessions": 0,
            },
        )
        row["total_seconds"] += secs
        row["sessions"] += 1
        if is_productive_interval(iv):
            row["productive_seconds"] += secs
    apps = []
    for row in apps_map.values():
        apps.append(
            {
                "app": row["app"],
                "domain": row["domain"],
                "total_seconds": row["total_seconds"],
                "total_hm": _fmt_hm(row["total_seconds"]),
                "productive_seconds": row["productive_seconds"],
                "productive_hm": _fmt_hm(row["productive_seconds"]),
                "productive": row["productive_seconds"] > 0,
                "sessions": row["sessions"],
            }
        )
    apps.sort(key=lambda r: (-r["total_seconds"], r["app"], r["domain"]))

    # --- all sites (grouped by bare hostname) --------------------------------
    domains_map: dict[str, dict] = {}
    for iv in day_ivs:
        domain = interval_effective_domain(iv)
        if not domain:
            continue
        secs = max(0.0, float(iv.end) - float(iv.start))
        if secs <= 0:
            continue
        row = domains_map.setdefault(
            domain,
            {
                "domain": domain,
                "total_seconds": 0.0,
                "productive_seconds": 0.0,
                "sessions": 0,
                "_projects": {},
            },
        )
        row["total_seconds"] += secs
        row["sessions"] += 1
        if is_productive_interval(iv):
            row["productive_seconds"] += secs
        proj = (getattr(iv, "project", "") or "").strip()
        if proj:
            row["_projects"][proj] = row["_projects"].get(proj, 0.0) + secs
    domains = []
    for row in domains_map.values():
        proj_map = row.pop("_projects")
        best_project = ""
        if proj_map:
            best_project = sorted(proj_map.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        domains.append(
            {
                "domain": row["domain"],
                "total_seconds": row["total_seconds"],
                "total_hm": _fmt_hm(row["total_seconds"]),
                "productive_seconds": row["productive_seconds"],
                "productive": classify_domain_source(row["domain"]) in ("stepik", "github"),
                "project": best_project,
                "sessions": row["sessions"],
            }
        )
    domains.sort(key=lambda r: (-r["total_seconds"], r["domain"]))

    # --- events (chronological, domain-rule-resolved projects) ---------------
    events = []
    for iv in sorted(day_ivs, key=lambda x: (float(x.start), float(x.end))):
        is_live = bool(
            live_resolved is not None
            and live_end_ts is not None
            and float(iv.end) > float(live_resolved.start)
            and float(iv.start) < float(live_end_ts)
        )
        # Clipped live segment already ends at live_end_ts (or day end), so
        # no now_ts override is needed here.
        events.append(_format_event(iv, tz, live=is_live))

    current_activity = None
    if live_resolved is not None:
        for ev in events:
            if ev["live"]:
                current_activity = ev
                break

    proj_totals = productive_project_totals(day_ivs)
    projects = [
        {"name": k, "total_seconds": v, "total_hm": _fmt_hm(v)}
        for k, v in sorted(proj_totals.items(), key=lambda kv: (-kv[1], kv[0]))
        if v > 0
    ]

    return {
        "date": target.isoformat(),
        "timezone": tz.key,
        "tracked_seconds": m["tracked_seconds"],
        "productive_seconds": m["productive_seconds"],
        "other_seconds": m["other_seconds"],
        "tracked_hm": m["tracked_hm"],
        "productive_hm": m["productive_hm"],
        "other_hm": _fmt_hm(m["other_seconds"]),
        "by_source": m["by_source"],
        "apps": apps,
        "domains": domains,
        "projects": projects,
        "events": events,
        "current_activity": current_activity,
        "sessions": len(day_ivs),
        "has_data": m["tracked_seconds"] > 0,
    }


# Alias for callers that naturally look for a "daily detail" builder.
build_day_detail = build_day


# ---------------------------------------------------------------------------
# Statistics / Статистика
# ---------------------------------------------------------------------------

def build_stats(
    intervals,
    period: str = "7d",
    group: str = "day",
    now: datetime | None = None,
    rules=None,
) -> dict:
    if period not in VALID_PERIODS:
        raise ValueError("invalid_period")
    if group not in ("day", "week"):
        raise ValueError("invalid_group")

    intervals, _rules = _resolve_intervals(intervals, rules)
    tz = BERLIN_TZ
    now_local = _local_now(now, tz)
    today = now_local.date()
    start_d = _period_start_date(period, intervals, today, tz)
    days_count = (today - start_d).days + 1

    range_ivs = _clip_dates(intervals, start_d, today + timedelta(days=1), tz)
    m = _metrics(range_ivs)
    buckets = _bucket_by_local_day(range_ivs, tz)

    daily = []
    cur = start_d
    while cur <= today:
        day_m = _metrics(buckets.get(cur, []))
        daily.append({"date": cur.isoformat(), **day_m})
        cur += timedelta(days=1)

    weeks_map: dict[date, list] = {}
    for row in daily:
        d = date.fromisoformat(row["date"])
        ws = d - timedelta(days=d.weekday())
        weeks_map.setdefault(ws, []).append(row)
    weekly = []
    for ws in sorted(weeks_map):
        rows = weeks_map[ws]
        src_totals = {k: sum(r["by_source"][k] for r in rows) for k in SOURCE_ORDER}
        tracked = sum(r["tracked_seconds"] for r in rows)
        prod = sum(r["productive_seconds"] for r in rows)
        weekly.append({
            "week_start": ws.isoformat(),
            "tracked_seconds": tracked,
            "productive_seconds": prod,
            "tracked_hm": _fmt_hm(tracked),
            "productive_hm": _fmt_hm(prod),
            "by_source": src_totals,
        })

    active_days = sum(1 for r in daily if r["productive_seconds"] > 0)
    active_projects = productive_project_totals(range_ivs)

    prev_block = None
    if period != "all":
        prev_end = start_d - timedelta(days=1)
        prev_start = prev_end - timedelta(days=days_count - 1)
        prev_ivs = _clip_dates(intervals, prev_start, prev_end + timedelta(days=1), tz)
        pm = _metrics(prev_ivs)
        delta = m["productive_seconds"] - pm["productive_seconds"]
        prev_block = {
            "start": prev_start.isoformat(),
            "end": prev_end.isoformat(),
            "productive_seconds": pm["productive_seconds"],
            "tracked_seconds": pm["tracked_seconds"],
            "productive_hm": pm["productive_hm"],
            "by_source": pm["by_source"],
            "delta_seconds": delta,
            "delta_hm": _signed_hm(delta),
            "delta_percent": _safe_delta_pct(m["productive_seconds"], pm["productive_seconds"]),
        }

    domains_map = {}
    for iv in range_ivs:
        if interval_source(iv) in ("stepik", "github"):
            dom = (iv.domain or "").strip().lower()
            if dom:
                domains_map[dom] = domains_map.get(dom, 0.0) + max(0.0, iv.end - iv.start)
    domains = [
        {"domain": k, "total_seconds": v, "total_hm": _fmt_hm(v)}
        for k, v in sorted(domains_map.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    return {
        "period": period,
        "group": group,
        "start": start_d.isoformat(),
        "end": today.isoformat(),
        "days_count": days_count,
        "active_days": active_days,
        "tracked_seconds": m["tracked_seconds"],
        "productive_seconds": m["productive_seconds"],
        "other_seconds": m["other_seconds"],
        "tracked_hm": m["tracked_hm"],
        "productive_hm": m["productive_hm"],
        "avg_active_day_seconds": (m["productive_seconds"] / active_days) if active_days else 0.0,
        "avg_active_day_hm": _fmt_hm((m["productive_seconds"] / active_days) if active_days else 0.0),
        "active_projects_count": len(active_projects),
        "by_source": m["by_source"],
        "distribution": _distribution(m["by_source"], m["productive_seconds"]),
        "daily": daily,
        "weekly": weekly,
        "previous": prev_block,
        "domains": domains,
        "has_data": m["tracked_seconds"] > 0 or m["productive_seconds"] > 0,
    }


def _distribution(by_source: dict, total: float) -> list:
    return [
        {
            "source": k,
            "label": SOURCE_LABELS[k],
            "seconds": max(0.0, float(by_source.get(k, 0.0) or 0.0)),
            "total_hm": _fmt_hm(by_source.get(k, 0.0)),
            "percent": _safe_pct(by_source.get(k, 0.0), total, 1),
        }
        for k in SOURCE_ORDER
    ]


# ---------------------------------------------------------------------------
# Projects / Проекты
# ---------------------------------------------------------------------------

def build_projects(intervals, now: datetime | None = None, rules=None) -> dict:
    intervals, _rules = _resolve_intervals(intervals, rules)
    tz = BERLIN_TZ
    now_local = _local_now(now, tz)
    today = now_local.date()
    week_start = today - timedelta(days=6)

    prod_ivs = filter_productive(intervals)
    totals_all = productive_project_totals(prod_ivs)
    totals_today = project_totals_for_period(intervals, today, today, tz_name=tz.key)
    totals_week = project_totals_for_period(intervals, week_start, today, tz_name=tz.key)

    meta: dict[str, dict] = {}
    for iv in prod_ivs:
        name = _project_label(iv)
        d = meta.setdefault(name, {"sessions": 0, "last_active_at": 0.0})
        d["sessions"] += 1
        if float(iv.end) > d["last_active_at"]:
            d["last_active_at"] = float(iv.end)

    grand_total = sum(max(0.0, v) for v in totals_all.values())
    rows = []
    for name, secs in totals_all.items():
        secs = max(0.0, float(secs or 0.0))
        last_ts = meta.get(name, {}).get("last_active_at", 0.0)
        last_date = datetime.fromtimestamp(last_ts, tz=tz).date().isoformat() if last_ts else None
        t_secs = max(0.0, float(totals_today.get(name, 0.0) or 0.0))
        w_secs = max(0.0, float(totals_week.get(name, 0.0) or 0.0))
        rows.append({
            "name": name,
            "total_seconds": secs,
            "total_hm": _fmt_hm(secs),
            "today_seconds": t_secs,
            "week_seconds": w_secs,
            "share_percent": _safe_pct(secs, grand_total, 1),
            "sessions": meta.get(name, {}).get("sessions", 0),
            "last_active_at": last_ts,
            "last_active_date": last_date,
        })
    rows.sort(key=lambda r: (-r["total_seconds"], r["name"]))

    return {
        "timezone": tz.key,
        "total_projects": len(rows),
        "total_seconds": grand_total,
        "total_hm": _fmt_hm(grand_total),
        "projects": rows,
        "has_data": bool(rows) and grand_total > 0,
    }


def build_project_detail(intervals, name: str, now: datetime | None = None, rules=None) -> dict:
    label = (name or "").strip()[:255]
    if not label:
        raise ValueError("project_name_required")

    intervals, _rules = _resolve_intervals(intervals, rules)
    tz = BERLIN_TZ
    now_local = _local_now(now, tz)
    today = now_local.date()
    week_start = today - timedelta(days=6)
    start_30 = today - timedelta(days=29)

    prod_ivs = [
        iv for iv in filter_productive(intervals)
        if _project_label(iv) == label
    ]
    total_seconds = sum(max(0.0, iv.end - iv.start) for iv in prod_ivs)
    by_source = productive_by_source(prod_ivs)

    buckets = _bucket_by_local_day(prod_ivs, tz)
    daily_30 = []
    cur = start_30
    while cur <= today:
        secs = sum(max(0.0, iv.end - iv.start) for iv in buckets.get(cur, []))
        daily_30.append({
            "date": cur.isoformat(),
            "total_seconds": secs,
            "total_hm": _fmt_hm(secs),
        })
        cur += timedelta(days=1)

    day_totals = [
        (d, sum(max(0.0, iv.end - iv.start) for iv in ivs_day))
        for d, ivs_day in buckets.items()
    ]
    active_days_list = [d for d, s in day_totals if s > 0]
    active_days = len(active_days_list)
    best_pair = max((p for p in day_totals if p[1] > 0), key=lambda p: (p[1], p[0]), default=None)

    week_seconds = project_totals_for_period(intervals, week_start, today, tz_name=tz.key).get(label, 0.0)
    prev_week_seconds = project_totals_for_period(
        intervals, week_start - timedelta(days=7), week_start - timedelta(days=1), tz_name=tz.key
    ).get(label, 0.0)
    today_seconds = project_totals_for_period(intervals, today, today, tz_name=tz.key).get(label, 0.0)
    all_time_project_sum = sum(productive_project_totals(intervals).values())

    history = [
        _format_event(iv, tz)
        for iv in sorted(prod_ivs, key=lambda x: (-float(x.start), -float(x.end)))[:50]
    ]

    delta_week = week_seconds - prev_week_seconds
    return {
        "name": label,
        "found": bool(prod_ivs),
        "timezone": tz.key,
        "total_seconds": total_seconds,
        "total_hm": _fmt_hm(total_seconds),
        "today_seconds": max(0.0, float(today_seconds or 0.0)),
        "week_seconds": max(0.0, float(week_seconds or 0.0)),
        "week_hm": _fmt_hm(week_seconds),
        "prev_week_seconds": max(0.0, float(prev_week_seconds or 0.0)),
        "delta_seconds": delta_week,
        "delta_hm": _signed_hm(delta_week),
        "share_percent": _safe_pct(total_seconds, all_time_project_sum, 1),
        "active_days": active_days,
        "avg_active_day_seconds": (total_seconds / active_days) if active_days else 0.0,
        "avg_active_day_hm": _fmt_hm((total_seconds / active_days) if active_days else 0.0),
        "sessions": len(prod_ivs),
        "best_day": best_pair[0].isoformat() if best_pair else None,
        "best_day_seconds": best_pair[1] if best_pair else 0.0,
        "best_day_hm": _fmt_hm(best_pair[1]) if best_pair else "0 мин",
        "by_source": by_source,
        "distribution": _distribution(by_source, total_seconds),
        "daily": daily_30,
        "history": history,
    }


# ---------------------------------------------------------------------------
# Productivity / Продуктивность
# ---------------------------------------------------------------------------

def build_productivity(intervals, period: str = "7d", now: datetime | None = None, rules=None) -> dict:
    if period not in VALID_PERIODS:
        raise ValueError("invalid_period")

    intervals, _rules = _resolve_intervals(intervals, rules)
    tz = BERLIN_TZ
    now_local = _local_now(now, tz)
    today = now_local.date()
    start_d = _period_start_date(period, intervals, today, tz)

    period_ivs = _clip_dates(intervals, start_d, today + timedelta(days=1), tz)
    by_source = productive_by_source(period_ivs)
    total = sum(by_source.values())

    buckets = _bucket_by_local_day(filter_productive(period_ivs), tz)
    daily = []
    cur = start_d
    while cur <= today:
        dm = _metrics(buckets.get(cur, []))
        daily.append({
            "date": cur.isoformat(),
            "total_seconds": dm["productive_seconds"],
            "by_source": dm["by_source"],
        })
        cur += timedelta(days=1)

    weeks_map: dict[date, list] = {}
    for row in daily:
        d = date.fromisoformat(row["date"])
        ws = d - timedelta(days=d.weekday())
        weeks_map.setdefault(ws, []).append(row)
    weekly = []
    for ws in sorted(weeks_map):
        rows = weeks_map[ws]
        src_totals = {k: sum(r["by_source"][k] for r in rows) for k in SOURCE_ORDER}
        weekly.append({
            "week_start": ws.isoformat(),
            "total_seconds": sum(src_totals.values()),
            "by_source": src_totals,
        })

    today_sources = dict(today_summary(intervals, now=now_local)["sources"])
    week_sources = dict(week_summary(intervals, now=now_local)["sources"])
    all_sources = dict(productive_by_source(intervals))
    all_total = sum(all_sources.values())

    dom_map = {}
    for iv in period_ivs:
        src = interval_source(iv)
        if src in ("stepik", "github") and (iv.domain or "").strip():
            d = (iv.domain or "").strip().lower()
            dom_map[d] = dom_map.get(d, 0.0) + max(0.0, iv.end - iv.start)
    domains = [
        {"domain": k, "total_seconds": v, "total_hm": _fmt_hm(v)}
        for k, v in sorted(dom_map.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    source_cards = []
    for k in SOURCE_ORDER:
        source_cards.append({
            "source": k,
            "label": SOURCE_LABELS[k],
            "period_seconds": by_source[k],
            "period_hm": _fmt_hm(by_source[k]),
            "today_seconds": today_sources[k],
            "week_seconds": week_sources[k],
            "all_time_seconds": all_sources[k],
            "all_time_hm": _fmt_hm(all_sources[k]),
            "percent": _safe_pct(by_source[k], total, 1),
        })

    return {
        "period": period,
        "start": start_d.isoformat(),
        "end": today.isoformat(),
        "timezone": tz.key,
        "total_seconds": total,
        "total_hm": _fmt_hm(total),
        "by_source": by_source,
        "distribution": _distribution(by_source, total),
        "sources": source_cards,
        "all_time": {
            "total_seconds": all_total,
            "total_hm": _fmt_hm(all_total),
            "by_source": all_sources,
            "distribution": _distribution(all_sources, all_total),
        },
        "daily": daily,
        "weekly": weekly,
        "domains": domains,
        "period_has_data": total > 0,
        "has_data": all_total > 0,
        "note": "В продуктивное время входят только Stepik, GitHub, VS Code и PowerShell. ChatGPT, YouTube и другие сайты не учитываются.",
    }


# ---------------------------------------------------------------------------
# Reports / Отчёты
# ---------------------------------------------------------------------------

def _top_projects_rows(proj_map: dict, limit: int = 10) -> list:
    total = sum(max(0.0, float(v or 0.0)) for v in (proj_map or {}).values())
    items = sorted(((str(k or NO_PROJECT_LABEL), max(0.0, float(v or 0.0))) for k, v in (proj_map or {}).items()), key=lambda kv: (-kv[1], kv[0]))
    rows = []
    for name, secs in items[:limit]:
        if secs <= 0:
            continue
        rows.append({
            "name": name,
            "total_seconds": secs,
            "total_hm": _fmt_hm(secs),
            "share_percent": _safe_pct(secs, total, 1),
        })
    return rows


def build_period_comparison(intervals, start1: date, end1: date, start2: date, end2: date, rules=None) -> dict:
    """Compare two inclusive local date ranges (start..end)."""
    if end1 < start1 or end2 < start2:
        raise ValueError("invalid_date_range")
    intervals, _rules = _resolve_intervals(intervals, rules)
    tz = BERLIN_TZ

    def _one(s_d: date, e_d: date) -> dict:
        ivs = _clip_dates(intervals, s_d, e_d + timedelta(days=1), tz)
        m = _metrics(ivs)
        pmap = productive_project_totals(ivs)
        return {
            "start": s_d.isoformat(),
            "end": e_d.isoformat(),
            "days_count": (e_d - s_d).days + 1,
            "tracked_seconds": m["tracked_seconds"],
            "productive_seconds": m["productive_seconds"],
            "tracked_hm": m["tracked_hm"],
            "productive_hm": m["productive_hm"],
            "by_source": m["by_source"],
            "top_projects": _top_projects_rows(pmap, 5),
        }

    p1 = _one(start1, end1)
    p2 = _one(start2, end2)
    delta = p1["productive_seconds"] - p2["productive_seconds"]
    src_delta = {
        k: p1["by_source"][k] - p2["by_source"][k]
        for k in SOURCE_ORDER
    }
    return {
        "period1": p1,
        "period2": p2,
        "delta_seconds": delta,
        "delta_hm": _signed_hm(delta),
        "delta_percent": _safe_delta_pct(p1["productive_seconds"], p2["productive_seconds"]),
        "by_source_delta": [
            {
                "source": k,
                "label": SOURCE_LABELS[k],
                "period1_seconds": p1["by_source"][k],
                "period2_seconds": p2["by_source"][k],
                "delta_seconds": src_delta[k],
                "delta_hm": _signed_hm(src_delta[k]),
            }
            for k in SOURCE_ORDER
        ],
    }


def _build_daily_report_block(intervals, d: date, rules=None) -> dict:
    intervals, _rules = _resolve_intervals(intervals, rules)
    tz = BERLIN_TZ
    noon = datetime(d.year, d.month, d.day, 12, 0, tzinfo=tz)
    day_sum = today_summary(intervals, now=noon, tz_name=tz)
    y = d - timedelta(days=1)
    prev_noon = datetime(y.year, y.month, y.day, 12, 0, tzinfo=tz)
    prev_sum = today_summary(intervals, now=prev_noon, tz_name=tz)

    pmap = project_totals_for_period(intervals, d, d, tz_name=tz.key)
    top_simple = [
        {"name": k, "total_seconds": v}
        for k, v in sorted(pmap.items(), key=lambda kv: (-kv[1], kv[0]))
        if v > 0
    ]
    day_ivs = _clip_dates(intervals, d, d + timedelta(days=1), tz)
    tracked = _sum_tracked(day_ivs)
    prod = day_sum["total_seconds"]
    delta = prod - prev_sum["total_seconds"]

    return {
        "date": d.isoformat(),
        "tracked_seconds": tracked,
        "tracked_hm": _fmt_hm(tracked),
        "productive_seconds": prod,
        "productive_hm": _fmt_hm(prod),
        "prev_productive_seconds": prev_sum["total_seconds"],
        "prev_productive_hm": _fmt_hm(prev_sum["total_seconds"]),
        "delta_seconds": delta,
        "delta_hm": _signed_hm(delta),
        "delta_percent": _safe_delta_pct(prod, prev_sum["total_seconds"]),
        "by_source": dict(day_sum["by_source"]),
        "distribution": _distribution(day_sum["by_source"], prod),
        "top_projects": _top_projects_rows(pmap, 10),
        "text": format_daily_report(day_sum, prev=prev_sum, projects=top_simple),
    }


def _build_weekly_report_block(intervals, week_end: date, rules=None) -> dict:
    intervals, _rules = _resolve_intervals(intervals, rules)
    tz = BERLIN_TZ
    noon = datetime(week_end.year, week_end.month, week_end.day, 12, 0, tzinfo=tz)
    week = week_summary(intervals, now=noon, tz_name=tz)
    prev = previous_week_summary(intervals, now=noon, tz_name=tz)

    w_start = date.fromisoformat(week["start"])
    w_end = date.fromisoformat(week["end"])
    p_start = date.fromisoformat(prev["start"])
    p_end = date.fromisoformat(prev["end"])
    tracked = _sum_tracked(_clip_dates(intervals, w_start, w_end + timedelta(days=1), tz))
    prev_tracked = _sum_tracked(_clip_dates(intervals, p_start, p_end + timedelta(days=1), tz))
    delta = week["total_seconds"] - prev["total_seconds"]

    return {
        "start": week["start"],
        "end": week["end"],
        "tracked_seconds": tracked,
        "tracked_hm": _fmt_hm(tracked),
        "productive_seconds": week["total_seconds"],
        "productive_hm": week["total_hm"],
        "avg_daily_seconds": week["avg_daily_seconds"],
        "avg_daily_hm": week["avg_daily_hm"],
        "best_day": week["best_day"],
        "best_day_seconds": week["best_day_seconds"],
        "best_day_hm": week["best_day_hm"],
        "by_source": dict(week["sources"]),
        "distribution": _distribution(week["sources"], week["total_seconds"]),
        "days": [
            {
                "date": r["date"],
                "total_seconds": r["total_seconds"],
                "productive_hm": _fmt_hm(r["total_seconds"]),
                "by_source": r["by_source"],
            }
            for r in week["days"]
        ],
        "top_projects": week["top_projects"],
        "previous": {
            "start": prev["start"],
            "end": prev["end"],
            "tracked_seconds": prev_tracked,
            "productive_seconds": prev["total_seconds"],
            "productive_hm": prev["total_hm"],
            "by_source": prev["sources"],
        },
        "delta_seconds": delta,
        "delta_hm": _signed_hm(delta),
        "delta_percent": _safe_delta_pct(week["total_seconds"], prev["total_seconds"]),
        "text": format_weekly_report(week, prev_week=prev),
    }


def build_reports(
    intervals,
    date_str: str | None = None,
    week_end_str: str | None = None,
    now: datetime | None = None,
    rules=None,
) -> dict:
    intervals, rules = _resolve_intervals(intervals, rules)
    tz = BERLIN_TZ
    now_local = _local_now(now, tz)
    today = now_local.date()

    d = parse_iso_date(date_str) if date_str else today
    we = parse_iso_date(week_end_str) if week_end_str else today

    daily = _build_daily_report_block(intervals, d, rules=rules)
    weekly = _build_weekly_report_block(intervals, we, rules=rules)

    # Preset comparisons (always anchored to real today).
    c_today = build_period_comparison(
        intervals, today, today, today - timedelta(days=1), today - timedelta(days=1), rules=rules
    )
    c_today["title"] = "Сегодня и вчера"
    c_week = build_period_comparison(
        intervals,
        today - timedelta(days=6),
        today,
        today - timedelta(days=13),
        today - timedelta(days=7),
        rules=rules,
    )
    c_week["title"] = "Эти 7 дней и предыдущие 7 дней"
    c_30 = build_period_comparison(
        intervals,
        today - timedelta(days=29),
        today,
        today - timedelta(days=59),
        today - timedelta(days=30),
        rules=rules,
    )
    c_30["title"] = "Эти 30 дней и предыдущие 30 дней"

    daily_series = productive_daily_series(intervals, tz_name=tz.key)
    best = sorted(
        [r for r in daily_series if r.get("total_seconds", 0) > 0],
        key=lambda r: (-float(r["total_seconds"]), r["date"]),
    )[:5]
    best_days = [
        {
            "date": r["date"],
            "total_seconds": r["total_seconds"],
            "total_hm": _fmt_hm(r["total_seconds"]),
            "by_source": r.get("by_source") or {},
        }
        for r in best
    ]

    all_proj = productive_project_totals(intervals)
    top_projects = _top_projects_rows(all_proj, 5)

    return {
        "date": d.isoformat(),
        "week_end": we.isoformat(),
        "today": today.isoformat(),
        "daily": daily,
        "weekly": weekly,
        "presets": [c_today, c_week, c_30],
        "best_days": best_days,
        "top_projects": top_projects,
        "timezone": tz.key,
    }


# ---------------------------------------------------------------------------
# Settings / Настройки (never exposes bot token or numeric chat_id)
# ---------------------------------------------------------------------------

def format_user_profile(user_obj: dict | None) -> dict:
    u = user_obj if isinstance(user_obj, dict) else {}
    return {
        "first_name": str(u.get("first_name") or "")[:64],
        "last_name": str(u.get("last_name") or "")[:64],
        "username": str(u.get("username") or "")[:64],
        "language_code": str(u.get("language_code") or "")[:16],
    }


def build_settings_info(request, ctx: dict, now: datetime | None = None) -> dict:
    from devtracker.config import effective_config
    from devtracker.miniapp_config import is_valid_miniapp_url

    cfg = effective_config()
    app_obj = getattr(request, "app", None)
    app_state = getattr(app_obj, "state", None)
    tg_bot = getattr(app_state, "telegram_bot", None) if app_state is not None else None
    polling_active = bool(getattr(tg_bot, "is_polling", False)) if tg_bot is not None else False

    miniapp_url = str(getattr(cfg, "miniapp_url", "") or "")
    token_cfg = bool(getattr(cfg, "telegram_bot_token", "") and getattr(cfg, "telegram_chat_id", ""))
    now_local = _local_now(now, BERLIN_TZ)
    try:
        domain_rules = load_domain_project_rules()
    except Exception:
        domain_rules = []

    return {
        "domain_project_rules": domain_rules,
        "domain_project_rules_count": len(domain_rules),
        "user": format_user_profile(ctx.get("user")),
        "telegram": {
            "bot_configured": token_cfg,
            "polling_active": polling_active,
            "timezone": BERLIN_TZ.key,
            "daily_report_time": "21:00",
            "weekly_report_day": "воскресенье",
            "weekly_report_time": "21:00",
        },
        "miniapp": {
            "url_configured": is_valid_miniapp_url(miniapp_url),
            "auth_ttl_seconds": int(getattr(cfg, "miniapp_auth_ttl_seconds", 86400) or 86400),
            "version": "1.0.0",
        },
        "connection": {
            "server_time": now_local.isoformat(),
            "timezone": BERLIN_TZ.key,
            "tracking_enabled": bool(cfg.tracking_enabled),
            "idle_timeout_seconds": float(cfg.idle_timeout_seconds),
            "daily_goal_hours": float(cfg.daily_goal_hours),
            "daily_goal_seconds": float(cfg.daily_goal_hours) * 3600.0,
        },
    }
