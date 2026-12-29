"""Report/summary helpers used by API, Telegram, and AI (productive time only).

Calendar days and periods are computed strictly in ``Europe/Berlin`` by default
(DST-aware via ``zoneinfo``), independent of the host's local timezone or UTC.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from devtracker.stats import (
    DEFAULT_TZ_NAME,
    NO_PROJECT_LABEL,
    productive_daily_series,
    productive_project_totals,
)

BERLIN_TZ = ZoneInfo(DEFAULT_TZ_NAME)


def _fmt_hm(seconds: float) -> str:
    try:
        seconds = max(0.0, float(seconds or 0))
    except (TypeError, ValueError):
        seconds = 0.0
    seconds = int(seconds)
    h = seconds // 3600
    m = (seconds % 3600) // 60
    if h > 0:
        return f"{h} ч {m} мин"
    return f"{m} мин"


# Public alias for reuse by Telegram bot / other formatters.
format_duration = _fmt_hm


def _resolve_tz(tz_name: str | ZoneInfo | None) -> ZoneInfo:
    if isinstance(tz_name, ZoneInfo):
        return tz_name
    return ZoneInfo(tz_name or DEFAULT_TZ_NAME)


def _local_now(now: datetime | None, tz: ZoneInfo) -> datetime:
    if now is None:
        return datetime.now(tz)
    if now.tzinfo is None:
        # Naive datetimes are interpreted as wall-clock time in the target tz.
        return now.replace(tzinfo=tz)
    return now.astimezone(tz)


def _date_at_noon(d: date, tz: ZoneInfo) -> datetime:
    # Noon local time avoids DST transition gaps/ambiguities.
    return datetime(d.year, d.month, d.day, 12, 0, 0, tzinfo=tz)


def _day_bounds_ts(d: date, tz: ZoneInfo) -> tuple[float, float]:
    start_dt = datetime(d.year, d.month, d.day, tzinfo=tz)
    nxt = d + timedelta(days=1)
    end_dt = datetime(nxt.year, nxt.month, nxt.day, tzinfo=tz)
    return start_dt.timestamp(), end_dt.timestamp()


def _intervals_in_period(intervals, start_date: date, end_date: date, tz: ZoneInfo) -> list:
    """Clip intervals to the half-open local-date range [start_date, end_date)."""
    from devtracker.activity import Interval, normalize_intervals

    if end_date <= start_date:
        return []
    start_ts = datetime(start_date.year, start_date.month, start_date.day, tzinfo=tz).timestamp()
    end_ts = datetime(end_date.year, end_date.month, end_date.day, tzinfo=tz).timestamp()
    out = []
    for iv in normalize_intervals(intervals or []):
        lo = max(float(iv.start), start_ts)
        hi = min(float(iv.end), end_ts)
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


def project_totals_for_period(intervals, start_date: date, end_date: date, tz_name: str | None = None) -> dict:
    """Productive project totals restricted to local dates ``[start_date, end_date]`` (inclusive)."""
    tz = _resolve_tz(tz_name)
    if end_date < start_date:
        return {}
    return productive_project_totals(_intervals_in_period(intervals, start_date, end_date + timedelta(days=1), tz))


def _empty_day(date_str: str) -> dict:
    return {
        "date": date_str,
        "total_seconds": 0.0,
        "vs_code_seconds": 0.0,
        "browser_seconds": 0.0,
        "other_seconds": 0.0,
        "stepik_seconds": 0.0,
        "github_seconds": 0.0,
        "powershell_seconds": 0.0,
        "by_source": {"stepik": 0.0, "github": 0.0, "vscode": 0.0, "powershell": 0.0},
    }


def _nonneg_day(row: dict) -> dict:
    out = dict(row)
    for key in ("total_seconds", "vs_code_seconds", "browser_seconds", "other_seconds", "stepik_seconds", "github_seconds", "powershell_seconds"):
        out[key] = max(0.0, float(out.get(key, 0.0) or 0.0))
    return out


def today_summary(intervals, now=None, tz_name: str | None = None):
    tz = _resolve_tz(tz_name)
    now_local = _local_now(now, tz)
    today = now_local.date().isoformat()
    series = productive_daily_series(intervals, tz_name=tz.key)
    row = next((r for r in series if r["date"] == today), None)
    row = _nonneg_day(row) if row else _empty_day(today)
    by_kind = {
        "vscode": row["vs_code_seconds"],
        "browser": row["browser_seconds"],
        "other": row["powershell_seconds"],
    }
    return {
        **row,
        "date": today,
        "by_kind": by_kind,
        "sources": dict(row["by_source"]),
        "total_hm": _fmt_hm(row["total_seconds"]),
    }


def week_summary(intervals, now=None, tz_name: str | None = None):
    """Last 7 local calendar days (today-6 .. today) in ``tz_name`` (default Europe/Berlin)."""
    tz = _resolve_tz(tz_name)
    now_local = _local_now(now, tz)
    end = now_local.date()
    start = end - timedelta(days=6)
    series = productive_daily_series(intervals, tz_name=tz.key)
    by_date = {r["date"]: r for r in series}
    days = []
    cur = start
    while cur <= end:
        key = cur.isoformat()
        row = by_date.get(key)
        days.append(_nonneg_day(row) if row else _empty_day(key))
        cur += timedelta(days=1)
    total = sum(d["total_seconds"] for d in days)
    active_days = [d for d in days if d["total_seconds"] > 0]
    avg = (total / len(active_days)) if active_days else 0.0
    best = max(days, key=lambda d: d["total_seconds"]) if days else None
    projects = project_totals_for_period(intervals, start, end, tz_name=tz.key)
    top_projects = sorted(projects.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    st = sum(d["stepik_seconds"] for d in days)
    gh = sum(d["github_seconds"] for d in days)
    vs = sum(d["vs_code_seconds"] for d in days)
    ps = sum(d["powershell_seconds"] for d in days)
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "days": days,
        "total_seconds": total,
        "total_hm": _fmt_hm(total),
        "avg_daily_seconds": avg,
        "avg_daily_hm": _fmt_hm(avg),
        "best_day": best["date"] if best and best["total_seconds"] > 0 else None,
        "best_day_seconds": best["total_seconds"] if best else 0.0,
        "best_day_hm": _fmt_hm(best["total_seconds"]) if best else "0 мин",
        "top_projects": [
            {
                "name": k or NO_PROJECT_LABEL,
                "total_seconds": v,
                "total_hm": _fmt_hm(v),
            }
            for k, v in top_projects
        ],
        "stepik_seconds": st,
        "github_seconds": gh,
        "vs_code_seconds": vs,
        "powershell_seconds": ps,
        "sources": {"stepik": st, "github": gh, "vscode": vs, "powershell": ps},
    }


def previous_week_summary(intervals, now=None, tz_name: str | None = None):
    """The 7-day window immediately preceding ``week_summary`` (today-13 .. today-7)."""
    tz = _resolve_tz(tz_name)
    now_local = _local_now(now, tz)
    end = now_local.date() - timedelta(days=7)
    start = end - timedelta(days=6)
    series = productive_daily_series(intervals, tz_name=tz.key)
    by_date = {r["date"]: r for r in series}
    totals = {"stepik": 0.0, "github": 0.0, "vscode": 0.0, "powershell": 0.0}
    total = 0.0
    cur = start
    while cur <= end:
        row = by_date.get(cur.isoformat())
        if row:
            total += max(0.0, row["total_seconds"])
            src = row.get("by_source") or {}
            for k in totals:
                totals[k] += max(0.0, float(src.get(k, 0.0) or 0.0))
        cur += timedelta(days=1)
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "total_seconds": total,
        "total_hm": _fmt_hm(total),
        "sources": totals,
        "stepik_seconds": totals["stepik"],
        "github_seconds": totals["github"],
        "vs_code_seconds": totals["vscode"],
        "powershell_seconds": totals["powershell"],
    }


def format_daily_report(today: dict, prev: dict | None = None, projects: list | None = None) -> str:
    lines = [
        "📊 DevTracker — отчёт за день",
        f"Дата: {today.get('date', '—')}",
        f"Продуктивное время: {today.get('total_hm') or _fmt_hm(today.get('total_seconds', 0))}",
        f"Stepik: {_fmt_hm(today.get('stepik_seconds', 0))}",
        f"GitHub: {_fmt_hm(today.get('github_seconds', 0))}",
        f"VS Code: {_fmt_hm(today.get('vs_code_seconds', 0))}",
        f"PowerShell: {_fmt_hm(today.get('powershell_seconds', 0))}",
    ]
    active_projects = [p for p in (projects or []) if (p.get("total_seconds") or 0) > 0]
    if active_projects:
        top = active_projects[0]
        name = (top.get("name") or "").strip() or NO_PROJECT_LABEL
        lines.append(f"Самый активный проект: {name} ({_fmt_hm(top['total_seconds'])})")
    if prev is not None:
        delta = (today.get("total_seconds") or 0) - (prev.get("total_seconds") or 0)
        sign = "+" if delta >= 0 else "-"
        lines.append(f"Сравнение со вчера: {sign}{_fmt_hm(abs(delta))}")
    return "\n".join(lines)


def format_weekly_report(week: dict, prev_week: dict | None = None) -> str:
    lines = [
        "📅 DevTracker — недельный отчёт",
        f"Период: {week.get('start', '—')} — {week.get('end', '—')}",
        f"Продуктивное время: {week.get('total_hm') or _fmt_hm(week.get('total_seconds', 0))}",
    ]
    sources = week.get("sources") or week.get("by_source") or {}
    if sources or "stepik_seconds" in week:
        st = sources.get("stepik", week.get("stepik_seconds", 0))
        gh = sources.get("github", week.get("github_seconds", 0))
        vs = sources.get("vscode", week.get("vs_code_seconds", 0))
        ps = sources.get("powershell", week.get("powershell_seconds", 0))
        lines.extend(
            [
                f"Stepik: {_fmt_hm(st)}",
                f"GitHub: {_fmt_hm(gh)}",
                f"VS Code: {_fmt_hm(vs)}",
                f"PowerShell: {_fmt_hm(ps)}",
            ]
        )
    lines.extend(
        [
            f"Среднее в день: {week.get('avg_daily_hm') or _fmt_hm(week.get('avg_daily_seconds', 0))}",
            f"Самый продуктивный день: {week.get('best_day') or '—'} ({week.get('best_day_hm', '0 мин')})",
        ]
    )
    if prev_week is not None:
        delta = (week.get("total_seconds") or 0) - (prev_week.get("total_seconds") or 0)
        sign = "+" if delta >= 0 else "-"
        lines.append(f"Сравнение с прошлой неделей: {sign}{_fmt_hm(abs(delta))}")
    if week.get("top_projects"):
        lines.append("Проекты:")
        for p in week["top_projects"][:5]:
            name = (p.get("name") or "").strip() or NO_PROJECT_LABEL
            lines.append(f"  • {name}: {p.get('total_hm') or _fmt_hm(p.get('total_seconds', 0))}")
    return "\n".join(lines)
