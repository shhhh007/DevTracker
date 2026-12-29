import time

from fastapi.testclient import TestClient

from devtracker.engine import get_engine
from devtracker.main import app


def test_health():
    client = TestClient(app)
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_event_requires_auth():
    client = TestClient(app)
    r = client.post("/api/event", json={"ts": 1, "type": "focus", "app": "Code"})
    assert r.status_code == 403


def test_event_ok(monkeypatch):
    monkeypatch.setattr("api.auth.is_local_request", lambda request: True)
    monkeypatch.setattr("api.auth.check_api_key", lambda request: True)
    engine = get_engine()
    engine.finalize(time.time())
    client = TestClient(app)
    r = client.post("/api/event", json={"ts": 1, "type": "focus", "app": "Code"})
    assert r.status_code == 200
    assert r.json()["ok"] is True
    engine.handle({"ts": 5, "type": "stop"})
    ivs = engine.intervals()
    assert any(iv.kind == "vscode" for iv in ivs)


def test_intervals_endpoint():
    client = TestClient(app)
    r = client.get("/api/intervals")
    assert r.status_code == 200
    data = r.json()
    assert isinstance(data["intervals"], list)
