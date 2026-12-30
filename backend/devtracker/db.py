"""SQLite database access layer."""
import os
import re
import shutil
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, select, update
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from .activity import (
    Interval,
    classify_source,
    domain_from_url,
    domain_matches,
    normalize_domain,
    normalize_intervals,
    source_to_kind,
)
from .models import ActivitySession, Base, DomainProjectRule

_engine = None


def _resolve_db_url() -> str:
    db = os.getenv("DEVTRACKER_DB")
    if not db:
        from .config import get_config

        db = str(get_config().db_path)
    if db.startswith("sqlite"):
        url = db
        db_file = db.split("///", 1)[-1] if "///" in db else ""
    else:
        url = "sqlite:///" + str(db)
        db_file = str(db)
    if db_file and db_file != ":memory:":
        try:
            Path(db_file).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
    return url


def get_engine():
    global _engine
    if _engine is None:
        url = _resolve_db_url()
        kwargs = {}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
            if url.endswith(":memory:"):
                kwargs["poolclass"] = StaticPool
        _engine = create_engine(url, **kwargs)
        if url.startswith("sqlite"):
            @event.listens_for(_engine, "connect")
            def _fk_pragma(dbapi_connection, connection_record):
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()
    return _engine


def reset_engine():
    global _engine
    if _engine is not None:
        try:
            _engine.dispose()
        except Exception:
            pass
    _engine = None


def _migrate(engine):
    """Non-destructive schema migration: add missing nullable columns and indexes."""
    try:
        with engine.begin() as conn:
            cols = {c["name"] for c in inspect(conn).get_columns("activity_sessions")}
            if "domain" not in cols:
                conn.exec_driver_sql("ALTER TABLE activity_sessions ADD COLUMN domain VARCHAR(255)")
            if "source" not in cols:
                conn.exec_driver_sql("ALTER TABLE activity_sessions ADD COLUMN source VARCHAR(32)")
            conn.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_activity_sessions_started_at ON activity_sessions (started_at)"
            )
            # Domain -> project rules live in their own table so historical
            # activity_sessions rows are never rewritten by a rule change.
            # create_all() above already creates it on fresh/existing DBs; this
            # is a belt-and-braces migration for in-place SQLite files.
            conn.exec_driver_sql(
                "CREATE TABLE IF NOT EXISTS domain_project_rules ("
                "id INTEGER NOT NULL PRIMARY KEY, "
                "domain VARCHAR(255) NOT NULL UNIQUE, "
                "project VARCHAR(255) NOT NULL DEFAULT '', "
                "enabled BOOLEAN NOT NULL DEFAULT 1, "
                "created_at DATETIME DEFAULT CURRENT_TIMESTAMP, "
                "updated_at DATETIME DEFAULT CURRENT_TIMESTAMP)"
            )
            # Close orphaned active sessions left open by a crash/kill without
            # inventing idle/crash duration (ended_at = started_at).
            conn.execute(
                update(ActivitySession)
                .where(ActivitySession.is_active.is_(True))
                .values(ended_at=ActivitySession.started_at, is_active=False)
            )
    except Exception:
        # Never block application startup on a best-effort index/cleanup step;
        # column additions above run in one transaction and are atomic.
        raise


def init_db():
    engine = get_engine()
    Base.metadata.create_all(engine)
    _migrate(engine)


def _to_utc_naive(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None)


def _from_dt(dt: datetime) -> float:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


# ---------------------------------------------------------------------------
# Domain -> project rules (manual mapping, applied dynamically at stats time)
#
# A rule matches only the exact hostname or a real subdomain:
#   rule ``github.com`` matches ``github.com`` and ``api.github.com``
#   rule ``github.com`` does NOT match ``notgithub.com`` or
#   ``github.com.evil.com`` (those are different registrable domains).
# Only bare hostnames are ever stored/matched: scheme, path, query, fragment,
# port and userinfo are stripped during normalization, so a full URL (and any
# secret that might have been in its query string) is never persisted.
# ---------------------------------------------------------------------------

_DOMAIN_LABEL_RE = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


def normalize_rule_domain(domain) -> str:
    """Normalize a rule domain to a bare lowercase hostname, or ``""`` if invalid.

    Accepts ``github.com``, ``*.github.com``, ``https://GitHub.com:443/x?y=1``
    or ``github.com.`` — all become ``github.com``.  Entry point for user input;
    never returns anything containing a path, query or credentials.
    """
    if not isinstance(domain, str):
        return ""
    d = domain.strip().lower()
    if not d:
        return ""
    # Full URL (legacy/user paste): keep only the hostname.
    d = normalize_domain(d)
    # Wildcard / leading-dot spellings denote the same (subdomain-including) rule.
    while d.startswith("*."):
        d = d[2:]
    d = d.lstrip(".").rstrip(".")
    if not d or len(d) > 253:
        return ""
    if any(ch in d for ch in (" ", "\t", "\n", "/", "?", "#", "@", ":", "*", "_", ",", ";")):
        return ""
    labels = d.split(".")
    if any(not _DOMAIN_LABEL_RE.match(label) for label in labels):
        return ""
    return d


def normalize_project_name(project) -> str:
    """Normalize a rule's target project name (``""`` if empty/unusable)."""
    if not isinstance(project, str):
        project = "" if project is None else str(project)
    # Strip control characters; keep the human-readable name otherwise intact.
    p = "".join(ch for ch in project if ch >= " " and ch != "\x7f").strip()
    return p[:255].strip()


def _rule_parts(entry):
    """Extract (domain, project, enabled) from a dict/tuple/object rule entry."""
    enabled = True
    if isinstance(entry, dict):
        domain = entry.get("domain", entry.get("host", ""))
        project = entry.get("project", entry.get("name", ""))
        enabled = entry.get("enabled", True)
    elif isinstance(entry, (tuple, list)) and len(entry) >= 2:
        domain, project = entry[0], entry[1]
        enabled = entry[2] if len(entry) > 2 else True
    elif entry is not None and hasattr(entry, "domain"):
        domain = getattr(entry, "domain", "")
        project = getattr(entry, "project", "")
        enabled = getattr(entry, "enabled", True)
    else:
        return "", "", True
    return domain, project, bool(enabled)


def normalize_domain_project_rules(rules, *, strict: bool = False) -> list:
    """Normalize rules (list of dicts/tuples, a ``{domain: project}`` mapping, …).

    Returns ``[{"domain":…, "project":…, "enabled":bool}, …]`` sorted by domain
    with invalid entries dropped and later entries winning on duplicate domain.
    With ``strict=True`` any invalid domain/project raises
    ``ValueError("invalid_domain" | "invalid_project")`` instead — used by the
    HTTP API so a bad replace-all payload is rejected wholesale.  Error codes
    are deliberately generic: they never echo the submitted value.
    """
    raw_entries = []
    if rules is None:
        raw_entries = []
    elif isinstance(rules, dict):
        raw_entries = [(k, v) for k, v in rules.items()]
    elif isinstance(rules, (list, tuple)):
        raw_entries = list(rules)
    else:
        raw_entries = [rules]

    by_domain = {}
    for entry in raw_entries:
        domain_raw, project_raw, enabled = _rule_parts(entry)
        domain = normalize_rule_domain(domain_raw)
        project = normalize_project_name(project_raw)
        if not domain or not project:
            if strict:
                # Distinguish the cause without leaking the submitted value.
                raise ValueError("invalid_domain" if not domain else "invalid_project")
            continue
        by_domain[domain] = {"domain": domain, "project": project, "enabled": enabled}
    return [by_domain[k] for k in sorted(by_domain)]


def domain_rule_matches(observed_domain, rule_domain) -> bool:
    """True only for the exact domain or a real subdomain of the rule domain."""
    return domain_matches(observed_domain or "", normalize_rule_domain(rule_domain))


def project_for_domain(domain, rules=None) -> str:
    """Project mapped to ``domain`` by the most specific matching rule, or ``""``.

    Most specific = longest rule domain, so ``api.github.com`` beats
    ``github.com`` for host ``api.github.com``, while ``www.github.com`` still
    falls back to the ``github.com`` rule.  Lookalikes never match.
    """
    if rules is None:
        rules = []
    observed = normalize_domain(domain or "")
    if not observed:
        return ""
    best_project = ""
    best_len = -1
    for entry in normalize_domain_project_rules(rules):
        if not entry["enabled"]:
            continue
        rule_domain = entry["domain"]
        if len(rule_domain) > best_len and domain_matches(observed, rule_domain):
            best_len = len(rule_domain)
            best_project = entry["project"]
    return best_project


# Friendly aliases (the config-store layer re-exports these too).
match_domain_project_rule = project_for_domain
domain_project_for_domain = project_for_domain


def resolve_project(project, domain, rules=None) -> str:
    """Explicit project wins; otherwise the domain rule; otherwise ``""``.

    ``""`` is kept as-is here — stats layer renders it as «Без проекта».
    """
    explicit = (project or "").strip() if isinstance(project, str) else normalize_project_name(project)
    if explicit:
        return explicit[:255]
    return project_for_domain(domain, rules)


def interval_effective_domain(iv) -> str:
    """Hostname for an interval: ``iv.domain``, else hostname of a legacy URL app.

    Never derives a domain from a plain app label (``"Zen Browser"``) and
    never returns a full URL — only the lowercase hostname.
    """
    if iv is None:
        return ""
    d = normalize_domain(getattr(iv, "domain", "") or "")
    if d:
        return d
    app = getattr(iv, "app", "") or ""
    if isinstance(app, str) and app.startswith(("http://", "https://")):
        return domain_from_url(app)
    return ""


def resolve_interval_project(iv, rules=None) -> str:
    """Resolved (explicit-or-rule) project for one interval, ``""`` if unknown."""
    if iv is None:
        return ""
    explicit = normalize_project_name(getattr(iv, "project", "") or "")
    if explicit:
        return explicit
    return project_for_domain(interval_effective_domain(iv), rules)


def apply_domain_project_rules(intervals, rules=None) -> list:
    """Return copies of ``intervals`` with domain-rule projects filled in.

    Priority: an explicit project already on the interval (VS Code /
    extension) always wins; if it is empty, the manual domain rule for the
    interval's hostname applies; if no rule matches, the project stays empty
    (rendered as «Без проекта» by stats).  Inputs are never mutated and
    nothing is written to SQLite — call this at stats-calculation time so
    both old and new history follow current rules.  When ``rules`` is None
    the persisted rules are loaded (fail-safe to ``[]`` when unavailable).
    """
    if rules is None:
        try:
            rules = load_domain_project_rules()
        except Exception:
            rules = []
    normalized = normalize_domain_project_rules(rules)
    out = []
    for item in intervals or []:
        iv = item if isinstance(item, Interval) else None
        if iv is None:
            # Tolerate tuple intervals like activity._coerce does.
            try:
                iv = normalize_intervals([item])[0] if item is not None else None
            except Exception:
                iv = None
            if iv is None:
                continue
        domain = interval_effective_domain(iv)
        explicit = normalize_project_name(getattr(iv, "project", "") or "")
        project = explicit or project_for_domain(domain, normalized)
        out.append(
            Interval(
                start=iv.start,
                end=iv.end,
                kind=iv.kind,
                app=getattr(iv, "app", "") or "",
                project=project,
                domain=domain or (getattr(iv, "domain", "") or ""),
                source=getattr(iv, "source", None),
                process=getattr(iv, "process", "") or "",
                language=getattr(iv, "language", "") or "",
                workspace=getattr(iv, "workspace", "") or "",
            )
        )
    return out


# Friendly alias.
apply_domain_rules_to_intervals = apply_domain_project_rules
with_domain_project_rules = apply_domain_project_rules


def load_domain_project_rules(include_disabled: bool = False) -> list:
    """Persisted rules as ``[{domain, project, enabled}]`` sorted by domain.

    Fail-safe: returns ``[]`` when the DB/table is unavailable (e.g. pure
    in-memory stats calls before ``init_db()``) so stats never break.
    Deliberately does not call ``init_db()`` itself: the app lifespan (and
    every write helper below) initializes the schema, and this reader runs
    on the stats hot path.
    """
    try:
        with session() as db:
            rows = db.scalars(
                select(DomainProjectRule).order_by(DomainProjectRule.domain.asc())
            ).all()
            out = []
            for r in rows:
                rule = {
                    "domain": normalize_rule_domain(r.domain or ""),
                    "project": normalize_project_name(r.project or ""),
                    "enabled": bool(r.enabled),
                }
                if not rule["domain"] or not rule["project"]:
                    continue
                if rule["enabled"] or include_disabled:
                    out.append(rule)
            return out
    except Exception:
        return []


def save_domain_project_rules(rules) -> list:
    """Replace all persisted rules (normalized). Returns the saved list."""
    normalized = normalize_domain_project_rules(rules)
    init_db()
    with session() as db:
        for row in db.scalars(select(DomainProjectRule)).all():
            db.delete(row)
        db.flush()
        for rule in normalized:
            db.add(
                DomainProjectRule(
                    domain=rule["domain"],
                    project=rule["project"],
                    enabled=rule["enabled"],
                )
            )
    return normalized


def upsert_domain_project_rule(domain, project, enabled: bool = True) -> dict:
    """Create/update one rule. Raises ValueError(invalid_domain/invalid_project)."""
    nd = normalize_rule_domain(domain)
    if not nd:
        raise ValueError("invalid_domain")
    np_ = normalize_project_name(project)
    if not np_:
        raise ValueError("invalid_project")
    init_db()
    with session() as db:
        row = db.scalar(select(DomainProjectRule).where(DomainProjectRule.domain == nd))
        if row is None:
            row = DomainProjectRule(domain=nd, project=np_, enabled=bool(enabled))
            db.add(row)
        else:
            row.project = np_
            row.enabled = bool(enabled)
        db.flush()
        return {"domain": row.domain, "project": row.project, "enabled": bool(row.enabled)}


def delete_domain_project_rule(domain) -> bool:
    """Delete one rule by (normalized) domain. Returns True if a row existed."""
    nd = normalize_rule_domain(domain)
    if not nd:
        return False
    init_db()
    with session() as db:
        row = db.scalar(select(DomainProjectRule).where(DomainProjectRule.domain == nd))
        if row is None:
            return False
        db.delete(row)
        return True


def save_interval_to_db(iv) -> bool:
    """Persist a closed (or checkpointed) interval to SQLite.

    Upserts by ``(started_at, app_name, domain)`` and only moves ``ended_at``
    forward. This makes periodic checkpoints of an open interval and its final
    close converge to a single DB row without duplicates or overlaps.

    Only the interval's explicit ``project`` is persisted.  Domain-project
    rules are never baked into ``activity_sessions.project`` here — they are
    applied dynamically when statistics are calculated, so changing a rule
    re-attributes old and new history without rewriting any rows.
    """
    start = float(iv.start)
    end = float(iv.end)
    if end <= start:
        return False
    app_name = (iv.app or "")[:255]
    domain = normalize_domain(getattr(iv, "domain", "") or "") or None
    source = getattr(iv, "source", None)
    kind = iv.kind or source_to_kind(source, app_name, domain or "")
    if source is None:
        source = classify_source(app=app_name, domain=domain or "")
    project = (getattr(iv, "project", "") or "").strip()[:255]
    language = (getattr(iv, "language", "") or "").strip()[:64]
    workspace = (getattr(iv, "workspace", "") or "").strip()[:255]
    started_at = _to_utc_naive(start)
    ended_at = _to_utc_naive(end)
    with session() as db:
        existing = db.scalar(
            select(ActivitySession)
            .where(
                ActivitySession.started_at == started_at,
                ActivitySession.app_name == app_name,
                ActivitySession.domain == domain,
            )
            .limit(1)
        )
        if existing is not None:
            changed = False
            if existing.ended_at is None or ended_at > existing.ended_at:
                existing.ended_at = ended_at
                existing.app_type = kind[:32]
                existing.source = source
                existing.is_active = False
                changed = True
            # Metadata enrichment on checkpoints/final close: a non-empty value
            # is never overwritten by an empty one (and a later non-empty value
            # from the extension replaces an earlier fallback/empty one).
            if project and project != (existing.project or ""):
                existing.project = project
                changed = True
            if language and language != (existing.language or ""):
                existing.language = language
                changed = True
            if workspace and workspace != (existing.workspace or ""):
                existing.workspace = workspace
                changed = True
            return changed
        db.add(
            ActivitySession(
                app_type=kind[:32],
                app_name=app_name,
                project=project,
                language=language or None,
                workspace=workspace or None,
                started_at=started_at,
                ended_at=ended_at,
                is_active=False,
                domain=domain,
                source=source,
            )
        )
    return True


def load_intervals_from_db(apply_domain_rules: bool = False, rules=None) -> list:
    """Load all completed activity intervals from SQLite as Interval objects.

    By default intervals are returned exactly as stored: ``project`` is the
    explicit project recorded at capture time and historical rows are never
    rewritten.  Domain -> project rules are a stats-time concern (see
    ``apply_domain_project_rules``); pass ``apply_domain_rules=True`` to get
    in-memory copies with rule projects filled in — still without touching
    SQLite.  Keeping the default raw is what lets a later rule change take
    effect immediately, including for sessions loaded at startup.
    """
    init_db()
    out = []
    with session() as db:
        rows = db.scalars(
            select(ActivitySession)
            .where(ActivitySession.ended_at.isnot(None))
            .order_by(ActivitySession.started_at.asc())
        ).all()
        for r in rows:
            if r.ended_at is None or r.started_at is None:
                continue
            start = _from_dt(r.started_at)
            end = _from_dt(r.ended_at)
            if end <= start:
                continue
            domain = normalize_domain(r.domain or "") or ""
            app_name = r.app_name or ""
            if not domain and app_name.startswith(("http://", "https://")):
                domain = domain_from_url(app_name)
            source = r.source or classify_source(app=app_name, domain=domain)
            kind = r.app_type or source_to_kind(source, app_name, domain)
            out.append(
                Interval(
                    start=start,
                    end=end,
                    kind=kind,
                    app=app_name,
                    project=r.project or "",
                    domain=domain,
                    source=source,
                    language=r.language or "",
                    workspace=r.workspace or "",
                )
            )
    if apply_domain_rules:
        return apply_domain_project_rules(out, rules)
    return out


def backup_database():
    engine = get_engine()
    url = engine.url
    path = Path(url.database) if url.database else Path("devtracker.db")
    if not path.exists():
        raise FileNotFoundError(str(path))
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = path.with_name(path.stem + "-backup-" + stamp + path.suffix)
    shutil.copy2(path, target)
    return str(target)


@contextmanager
def session():
    db = Session(get_engine())
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
