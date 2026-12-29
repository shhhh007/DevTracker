"""Aggregation helpers over validated activity intervals."""
from datetime import datetime, timedelta, timezone
from devtracker.activity import Interval

# Display group for productive intervals whose project could not be determined.
NO_PROJECT_LABEL = "Без проекта"

# Default timezone for calendar day/week boundaries in reports.
DEFAULT_TZ_NAME = "Europe/Berlin"


def extract_domain(app_name: str) -> str:
    """Extract a domain from an app name or URL."""
    name = (app_name or "").strip()
    if "://" in name:
        from urllib.parse import urlparse
        try:
            host = urlparse(name).hostname
            if host:
                return host.lower()
        except ValueError:
            pass
    base = name.split("://")[-1]
    host = base.split("/")[0].split(":")[0]
    return host.lower() or name.lower()


def _seconds(iv: Interval) -> float:
    return max(0.0, iv.end - iv.start)


def total_by_kind(intervals) -> dict:
    result = {"vscode": 0.0, "browser": 0.0, "other": 0.0}
    for iv in intervals or []:
        if iv.kind in result:
            result[iv.kind] += _seconds(iv)
    return result


def project_totals(intervals) -> dict:
    result = {}
    for iv in intervals or []:
        if iv.project:
            result[iv.project] = result.get(iv.project, 0.0) + _seconds(iv)
    return result


def domain_totals(intervals) -> dict:
    result = {}
    for iv in intervals or []:
        if iv.kind != "browser":
            continue
        d = extract_domain(iv.app)
        if not d:
            continue
        result[d] = result.get(d, 0.0) + _seconds(iv)
    return result


def split_by_day(intervals):
    """Split intervals at UTC midnight. Returns a list of (date, [Interval])."""
    buckets = {}
    for iv in intervals or []:
        cursor = iv.start
        end = iv.end
        while cursor < end:
            day_start = datetime.fromtimestamp(cursor, tz=timezone.utc).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            next_day = day_start + timedelta(days=1)
            seg_end = min(end, next_day.timestamp())
            seg = Interval(
                start=cursor, end=seg_end, kind=iv.kind, app=iv.app, project=iv.project
            )
            buckets.setdefault(day_start.date(), []).append(seg)
            cursor = seg_end
    return [(d, buckets[d]) for d in sorted(buckets)]


def daily_series(intervals) -> list:
    out = []
    for d, ivs in split_by_day(intervals):
        total = sum(_seconds(iv) for iv in ivs)
        vs = sum(_seconds(iv) for iv in ivs if iv.kind == "vscode")
        br = sum(_seconds(iv) for iv in ivs if iv.kind == "browser")
        out.append(
            {
                "date": d.isoformat(),
                "total_seconds": total,
                "vs_code_seconds": vs,
                "browser_seconds": br,
                "other_seconds": total - vs - br,
            }
        )
    return out


def weekly_series(intervals) -> list:
    weeks = {}
    for row in daily_series(intervals):
        d = datetime.strptime(row["date"], "%Y-%m-%d").date()
        week_start = d - timedelta(days=d.weekday())
        agg = weeks.setdefault(week_start, [0.0, 0.0, 0.0])
        agg[0] += row["total_seconds"]
        agg[1] += row["vs_code_seconds"]
        agg[2] += row["browser_seconds"]
    out = []
    for week_start in sorted(weeks):
        total, vs, br = weeks[week_start]
        out.append(
            {
                "week_start": week_start.isoformat(),
                "total_seconds": total,
                "vs_code_seconds": vs,
                "browser_seconds": br,
            }
        )
    return out


def summarize(intervals) -> dict:
    ivs = list(intervals or [])
    by_kind = total_by_kind(ivs)
    return {
        "total_seconds": sum(by_kind.values()),
        "by_kind": by_kind,
        "projects": project_totals(ivs),
        "domains": domain_totals(ivs),
    }


# ---------------------------------------------------------------------------
# Productive-source aggregation (Stepik, GitHub, VS Code, Windows PowerShell)
# ---------------------------------------------------------------------------

def interval_source(iv: Interval) -> str | None:
    """Resolve the productive source of an interval (or None if non-productive)."""
    from devtracker.activity import classify_source, normalize_domain

    src = getattr(iv, "source", None)
    if src in ("stepik", "github", "vscode", "powershell"):
        return src
    domain = normalize_domain(getattr(iv, "domain", "") or "")
    computed = classify_source(
        app=getattr(iv, "app", "") or "",
        domain=domain,
        process=getattr(iv, "process", "") or "",
    )
    if computed:
        return computed
    if src is None and getattr(iv, "kind", "") == "vscode" and not domain:
        return "vscode"
    return None


def is_productive_interval(iv: Interval) -> bool:
    return interval_source(iv) is not None


def filter_productive(intervals) -> list:
    """Return non-overlapping productive intervals only."""
    from devtracker.activity import normalize_intervals

    return [iv for iv in normalize_intervals(intervals) if is_productive_interval(iv)]


def productive_by_source(intervals) -> dict:
    result = {"stepik": 0.0, "github": 0.0, "vscode": 0.0, "powershell": 0.0}
    for iv in filter_productive(intervals):
        result[interval_source(iv)] += _seconds(iv)
    return result


def _interval_domain(iv: Interval) -> str:
    """Domain of a browser interval: iv.domain first, URL in iv.app only as legacy fallback.

    Never derives a fake domain from an app label like ``"Zen Browser"``.
    """
    from devtracker.activity import domain_from_url, normalize_domain

    d = normalize_domain(getattr(iv, "domain", "") or "")
    if d:
        return d
    app = getattr(iv, "app", "") or ""
    if "://" in app:
        return domain_from_url(app)
    return ""


def productive_domain_totals(intervals) -> dict:
    """Productive browser domains only (Stepik / GitHub). Used by productive reports."""
    result = {}
    for iv in filter_productive(intervals):
        src = interval_source(iv)
        if src not in ("stepik", "github"):
            continue
        d = _interval_domain(iv)
        if not d:
            continue
        result[d] = result.get(d, 0.0) + _seconds(iv)
    return result


def browser_domain_stats(intervals, productive_only: bool = False) -> list:
    """All observed browser domains with visit time and productivity status.

    - Reads the real hostname from ``iv.domain`` (never from ``iv.app`` label).
    - ``productive`` is True only for Stepik / GitHub (and their subdomains).
    - ChatGPT, YouTube and other sites are included with ``productive=False``
      for visibility, but are never added to productive reports.
    """
    from devtracker.activity import classify_domain_source, normalize_intervals

    totals = {}
    for iv in normalize_intervals(intervals):
        if iv.kind != "browser" and not (getattr(iv, "domain", "") or ""):
            continue
        d = _interval_domain(iv)
        if not d:
            continue
        totals[d] = totals.get(d, 0.0) + _seconds(iv)

    rows = []
    for d, secs in totals.items():
        is_prod = classify_domain_source(d) in ("stepik", "github")
        if productive_only and not is_prod:
            continue
        rows.append({"domain": d, "total_seconds": secs, "productive": is_prod})
    rows.sort(key=lambda r: (-r["total_seconds"], not r["productive"], r["domain"]))
    return rows


def productive_project_totals(intervals, include_no_project: bool = True) -> dict:
    """Productive time per project, with «Без проекта» for unknown-project intervals."""
    result = {}
    for iv in filter_productive(intervals):
        name = (getattr(iv, "project", "") or "").strip()
        if not name:
            if not include_no_project:
                continue
            name = NO_PROJECT_LABEL
        result[name] = result.get(name, 0.0) + _seconds(iv)
    return result


def productive_daily_series(intervals, tz_name: str | None = None) -> list:
    """Daily productive totals bucketed by local calendar day (default Europe/Berlin).

    Splits intervals at local midnight boundaries (DST-safe via zoneinfo) and
    never produces negative durations.
    """
    from zoneinfo import ZoneInfo
    from devtracker.activity import Interval as _Iv

    tz = ZoneInfo(tz_name or DEFAULT_TZ_NAME)
    buckets = {}
    for iv in filter_productive(intervals):
        src = interval_source(iv)
        cursor = float(iv.start)
        end = float(iv.end)
        while cursor < end:
            local_dt = datetime.fromtimestamp(cursor, tz=tz)
            day_date = local_dt.date()
            day_start_local = datetime(day_date.year, day_date.month, day_date.day, tzinfo=tz)
            next_date = day_date + timedelta(days=1)
            next_day_local = datetime(next_date.year, next_date.month, next_date.day, tzinfo=tz)
            seg_end = min(end, next_day_local.timestamp())
            if seg_end <= cursor:
                cursor = next_day_local.timestamp()
                continue
            seg = _Iv(
                start=cursor,
                end=seg_end,
                kind=iv.kind,
                app=iv.app,
                project=iv.project,
                domain=iv.domain,
                source=src,
                process=getattr(iv, "process", "") or "",
                language=getattr(iv, "language", "") or "",
                workspace=getattr(iv, "workspace", "") or "",
            )
            buckets.setdefault(day_date, []).append(seg)
            cursor = seg_end
    out = []
    for d in sorted(buckets):
        ivs = buckets[d]
        st = sum(_seconds(iv) for iv in ivs if interval_source(iv) == "stepik")
        gh = sum(_seconds(iv) for iv in ivs if interval_source(iv) == "github")
        vs = sum(_seconds(iv) for iv in ivs if interval_source(iv) == "vscode")
        ps = sum(_seconds(iv) for iv in ivs if interval_source(iv) == "powershell")
        total = st + gh + vs + ps
        out.append(
            {
                "date": d.isoformat(),
                "total_seconds": total,
                "vs_code_seconds": vs,
                "browser_seconds": st + gh,
                "other_seconds": 0.0,
                "stepik_seconds": st,
                "github_seconds": gh,
                "powershell_seconds": ps,
                "by_source": {"stepik": st, "github": gh, "vscode": vs, "powershell": ps},
            }
        )
    return out


def productive_weekly_series(intervals, tz_name: str | None = None) -> list:
    weeks = {}
    for row in productive_daily_series(intervals, tz_name=tz_name):
        d = datetime.strptime(row["date"], "%Y-%m-%d").date()
        week_start = d - timedelta(days=d.weekday())
        agg = weeks.setdefault(week_start, {"total_seconds": 0.0, "vs_code_seconds": 0.0, "browser_seconds": 0.0, "stepik_seconds": 0.0, "github_seconds": 0.0, "powershell_seconds": 0.0})
        for k in agg:
            agg[k] += row[k]
    return [{"week_start": ws.isoformat(), **weeks[ws]} for ws in sorted(weeks)]


def productive_summary(intervals) -> dict:
    by_src = productive_by_source(intervals)
    st, gh, vs, ps = by_src["stepik"], by_src["github"], by_src["vscode"], by_src["powershell"]
    return {
        "total_seconds": st + gh + vs + ps,
        "by_kind": {"vscode": vs, "browser": st + gh, "other": ps},
        "projects": productive_project_totals(intervals),
        "domains": productive_domain_totals(intervals),
        "sources": by_src,
        "by_source": dict(by_src),
        "stepik_seconds": st,
        "github_seconds": gh,
        "vscode_seconds": vs,
        "powershell_seconds": ps,
    }
