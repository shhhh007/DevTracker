"""SQLite database access layer."""
import os
import shutil
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, select, update
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from .activity import Interval, classify_source, domain_from_url, normalize_domain, source_to_kind
from .models import ActivitySession, Base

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


def save_interval_to_db(iv) -> bool:
    """Persist a closed (or checkpointed) interval to SQLite.

    Upserts by ``(started_at, app_name, domain)`` and only moves ``ended_at``
    forward. This makes periodic checkpoints of an open interval and its final
    close converge to a single DB row without duplicates or overlaps.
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


def load_intervals_from_db() -> list:
    """Load all completed activity intervals from SQLite as Interval objects."""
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
