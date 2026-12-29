from devtracker import db


def test_zen_client_only_allows_configured_domains(tmp_path, monkeypatch):
    monkeypatch.setenv("DEVTRACKER_DB", str(tmp_path / "t.db"))
    db.reset_engine()
    db.init_db()
    from devtracker.models import Website, WebsiteCategory
    with db.session() as session:
        cat = WebsiteCategory(name="Documentation")
        session.add(cat)
        session.flush()
        session.add(Website(domain="docs.python.org", category_id=cat.id))
    from extensions.zen_client import ZenClient
    client = ZenClient()
    assert client.configured_domains() == {"docs.python.org"}
    result = client.send_tab_event(
        {"ts": 1, "type": "focus", "domain": "example.com", "url": "https://example.com/"}
    )
    assert result == {"ok": False, "reason": "domain not allowed"}
