from extensions.vscode_client import VscodeClient


def test_post_event(monkeypatch):
    import extensions.vscode_client as mod

    class FakeResp:
        def raise_for_status(self):
            pass
        def json(self):
            return {"ok": True}

    captured = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        captured["headers"] = headers
        return FakeResp()

    monkeypatch.setattr(mod.httpx, "post", fake_post)
    client = VscodeClient()
    payload = {"ts": 1, "type": "focus", "app": "Code"}
    result = client.post_event(payload)
    assert result == {"ok": True}
    assert captured["url"] == "http://127.0.0.1:8765/api/event"
    assert captured["json"] == payload
    assert captured["headers"]["X-API-Key"] == "devtracker-local-token"
