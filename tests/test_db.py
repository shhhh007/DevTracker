from pathlib import Path

from sqlalchemy import select

from devtracker import db
from devtracker.models import Project, Website, WebsiteCategory


def test_db_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("DEVTRACKER_DB", str(tmp_path / "t.db"))
    db.reset_engine()
    db.init_db()
    with db.session() as session:
        cat = WebsiteCategory(name="Documentation")
        session.add(cat)
        session.flush()
        session.add(Project(name="DevTracker"))
        session.add(Website(domain="docs.python.org", category_id=cat.id))
    with db.session() as session:
        cats = session.scalars(select(WebsiteCategory)).all()
        assert [c.name for c in cats] == ["Documentation"]
        sites = session.scalars(select(Website)).all()
        assert sites[0].domain == "docs.python.org"
        assert sites[0].category_id == cats[0].id


def test_backup_database(tmp_path, monkeypatch):
    monkeypatch.setenv("DEVTRACKER_DB", str(tmp_path / "t.db"))
    db.reset_engine()
    db.init_db()
    path = Path(db.get_engine().url.database)
    assert path.exists()
    target = db.backup_database()
    assert Path(target).exists()
