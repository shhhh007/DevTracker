"""Security tests for the public HTTPS tunnel / reverse-proxy guard.

The backend runs on loopback but may be published through cloudflared/ngrok/
Tailscale so that the Telegram Mini App can reach it.  When traffic arrives
through such a tunnel, the TCP peer is 127.0.0.1, so socket-level
``auth.is_local_request()`` alone would expose the local Dashboard and local
API.  ``api.external_guard`` must therefore allow ONLY:
  - ``/miniapp`` and ``/miniapp/*`` (static Mini App shell, no data),
  - ``/api/miniapp/*`` (verified Telegram initData HMAC + allowed owner),
  - ``/api/health`` (static liveness probe),
and return 403 ``external_access_forbidden`` for everything else.

Everything runs offline with an ephemeral SQLite DB and a synthetic bot token.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from api import external_guard as guard
from devtracker import config as config_mod
from devtracker import db

TEST_BOT_TOKEN = "123456:TEST_ONLY_NOT_A_REAL_BOT_TOKEN"
OWNER_TG_ID = 424242
OTHER_TG_ID = 999999

PROXY_HEADERS = {
    "X-Forwarded-Proto": "https",
    "X-Forwarded-Host": "devtracker.example.trycloudflare.com",
    "CF-Connecting-IP": "203.0.113.7",
}


def _make_init_data(user_id: int, auth_date: int | None = None, token: str = TEST_BOT_TOKEN) -> str:
    """Build a valid Telegram initData string signed with ``token``."""
    params = {
        "auth_date": str(int(auth_date if auth_date is not None else time.time())),
        "user": json.dumps({"id": user_id, "first_name": "Owner"}, separators=(",", ":")),
    }
    check_string = "\n".join(f"{k}={params[k]}" for k in sorted(params))
    secret = hmac.new(b"WebAppData", token.encode("utf-8"), hashlib.sha256).digest()
    params["hash"] = hmac.new(secret, check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    return urlencode(params)


class _DummyMonitor:
    def __init__(self, *args, **kwargs):
        pass

    def start(self):
        pass

    def stop(self):
        pass


@pytest.fixture
def tunnel_client(tmp_path, monkeypatch):
    """TestClient with a synthetic bot/owner and monitors disabled."""
    import devtracker.engine as engine_mod
    import devtracker.main as main_mod

    monkeypatch.setenv("DEVTRACKER_DB", str(tmp_path / "guard.db"))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TEST_BOT_TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", str(OWNER_TG_ID))
    monkeypatch.delenv("MINIAPP_ALLOWED_USER_IDS", raising=False)
    config_mod.reset_config()
    db.reset_engine()
    fresh = engine_mod.ActivityEngine()
    monkeypatch.setattr(engine_mod, "engine", fresh)
    monkeypatch.setattr(main_mod, "IdleMonitor", _DummyMonitor)
    monkeypatch.setattr(main_mod, "ForegroundMonitor", _DummyMonitor)
    monkeypatch.setattr(main_mod, "ReportScheduler", _DummyMonitor)

    from devtracker.main import app

    with TestClient(app) as client:
        yield client

    app.dependency_overrides.clear()
    db.reset_engine()
    config_mod.reset_config()


# ---------------------------------------------------------------------------
# Classification helpers
# ---------------------------------------------------------------------------

def _req(headers=None, client_host="testclient"):
    # Starlette Headers are case-insensitive (lowercased keys on iteration/lookup).
    lower_headers = {str(k).lower(): v for k, v in (headers or {}).items()}
    return SimpleNamespace(
        headers=lower_headers,
        client=SimpleNamespace(host=client_host),
        url=SimpleNamespace(path="/api/config"),
    )


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Forwarded-For": "203.0.113.7"},
        {"X-Forwarded-Host": "dev.example.com"},
        {"X-Forwarded-Proto": "https"},
        {"X-Real-IP": "203.0.113.7"},
        {"Forwarded": "for=203.0.113.7;proto=https"},
        {"CF-Connecting-IP": "203.0.113.7"},
        {"CF-Ray": "abc123"},
        {"Ngrok-Skip-Browser-Warning": "1"},
        {"Tailscale-User-Login": "alice@example.com"},
    ],
)
def test_proxy_headers_mark_request_external(headers):
    assert guard.has_proxy_headers(_req(headers)) is True
    assert guard.is_external_or_proxied(_req(headers)) is True
    resp = guard.external_guard_response(_req(headers))
    assert resp is not None and resp.status_code == 403
    assert json.loads(resp.body) == {"detail": "external_access_forbidden"}
    assert resp.headers["cache-control"] == "no-store"


def test_non_loopback_host_or_peer_marks_request_external():
    assert guard.is_external_or_proxied(_req({"Host": "dev.example.com"})) is True
    assert guard.is_external_or_proxied(_req({"Host": "dev.example.com:443"})) is True
    assert guard.is_external_or_proxied(_req(client_host="203.0.113.7")) is True
    assert guard.is_external_or_proxied(_req(client_host="192.168.1.20")) is True


@pytest.mark.parametrize("headers,client_host", [
    ({}, "127.0.0.1"),
    ({"Host": "127.0.0.1:8765"}, "127.0.0.1"),
    ({"Host": "localhost:8765"}, "localhost"),
    ({"Host": "[::1]:8765"}, "::1"),
    ({}, None),
    ({"Host": "testserver"}, "testclient"),
])
def test_loopback_without_proxy_headers_is_not_blocked(headers, client_host):
    assert guard.has_proxy_headers(_req(headers, client_host)) is False
    assert guard.is_external_or_proxied(_req(headers, client_host)) is False
    assert guard.external_guard_response(_req(headers, client_host)) is None


@pytest.mark.parametrize("path,allowed", [
    ("/miniapp", True),
    ("/miniapp/", True),
    ("/miniapp/index.html", True),
    ("/miniapp/assets/app.js", True),
    ("/api/miniapp", True),
    ("/api/miniapp/day", True),
    ("/api/miniapp/home", True),
    ("/api/miniapp/auth", True),
    ("/api/miniapp/domain-project-rules", True),
    ("/api/miniapp-local/status", False),
    ("/api/miniapp-local/domain-project-rules", False),
    ("/api/health", True),
    ("/api/health/", False),
    ("/api/config", False),
    ("/api/intervals", False),
    ("/api/data/clear", False),
    ("/api/domain-project-rules", False),
    ("/", False),
    ("/docs", False),
    ("/openapi.json", False),
    ("/miniapp-evil", False),
    ("/api/miniapp-evil/day", False),
])
def test_public_path_classification_exact_prefixes(path, allowed):
    assert guard.is_public_miniapp_path(path) is allowed


# ---------------------------------------------------------------------------
# End-to-end HTTP guard through the FastAPI app
# ---------------------------------------------------------------------------

BLOCKED_CASES = [
    ("GET", "/"),
    ("GET", "/api/config"),
    ("POST", "/api/config"),
    ("GET", "/api/status"),
    ("GET", "/api/intervals"),
    ("POST", "/api/event"),
    ("POST", "/api/data/clear"),
    ("GET", "/api/domain-project-rules"),
    ("POST", "/api/domain-project-rules"),
    ("PUT", "/api/domain-project-rules"),
    ("DELETE", "/api/domain-project-rules/github.com"),
    ("GET", "/api/domain_project_rules"),
    ("POST", "/api/domain_project_rules"),
    ("GET", "/api/project-domains"),
    ("PUT", "/api/project-domains"),
    ("GET", "/api/stats/summary"),
    ("GET", "/api/stats/daily"),
    ("GET", "/api/stats/weekly"),
    ("GET", "/api/stats/projects"),
    ("GET", "/api/stats/domains"),
    ("GET", "/api/websites"),
    ("POST", "/api/websites"),
    ("GET", "/api/report/today"),
    ("GET", "/api/report/week"),
    ("POST", "/api/telegram/test"),
    ("POST", "/api/ai/analyze"),
    ("GET", "/api/miniapp-local/status"),
    ("POST", "/api/miniapp-local/setup-menu"),
    ("GET", "/api/miniapp-local/domain-project-rules"),
    ("POST", "/api/miniapp-local/domain-project-rules"),
    ("PUT", "/api/miniapp-local/domain-project-rules"),
    ("DELETE", "/api/miniapp-local/domain-project-rules/github.com"),
    ("GET", "/docs"),
    ("GET", "/redoc"),
    ("GET", "/openapi.json"),
]


@pytest.mark.parametrize("method,path", BLOCKED_CASES)
def test_tunnel_blocks_dashboard_and_all_local_api(tunnel_client, method, path):
    resp = tunnel_client.request(method, path, headers=PROXY_HEADERS)
    assert resp.status_code == 403, f"{method} {path} leaked through tunnel: {resp.status_code}"
    assert resp.json() == {"detail": "external_access_forbidden"}
    assert resp.headers.get("cache-control") == "no-store"


@pytest.mark.parametrize("headers", [
    {"Host": "dev.example.trycloudflare.com"},
    {"X-Forwarded-For": "203.0.113.7"},
    {"CF-Connecting-IP": "203.0.113.7"},
    {"Ngrok-Skip-Browser-Warning": "1"},
    {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "abc.ngrok-free.app"},
])
def test_various_tunnel_header_shapes_trigger_403(tunnel_client, headers):
    resp = tunnel_client.get("/api/config", headers=headers)
    assert resp.status_code == 403
    assert resp.json() == {"detail": "external_access_forbidden"}


@pytest.mark.parametrize("path", [
    "/api/miniapp/../../api/config",
    "//api/config",
    "/api/miniapp/../intervals",
    "/api/%2e%2e/config",
])
def test_path_traversal_does_not_reach_local_api(tunnel_client, path):
    resp = tunnel_client.get(path, headers=PROXY_HEADERS)
    assert resp.status_code in (403, 404)
    assert resp.status_code == 403 or "tracking_enabled" not in resp.text


def test_tunnel_allows_health_and_static_miniapp_only(tunnel_client):
    health = tunnel_client.get("/api/health", headers=PROXY_HEADERS)
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    for path in ("/miniapp", "/miniapp/"):
        resp = tunnel_client.get(path, headers=PROXY_HEADERS)
        assert resp.status_code != 403
        assert resp.headers.get("x-content-type-options") == "nosniff"


MINIAPP_PATHS = [
    "/api/miniapp/auth",
    "/api/miniapp/day",
    "/api/miniapp/home",
    "/api/miniapp/stats",
    "/api/miniapp/projects",
    "/api/miniapp/productivity",
    "/api/miniapp/reports",
    "/api/miniapp/settings",
    "/api/miniapp/domain-project-rules",
    "/api/miniapp/project?name=DevTracker",
]


@pytest.mark.parametrize("path", MINIAPP_PATHS)
def test_miniapp_endpoints_require_signed_init_data_over_tunnel(tunnel_client, path):
    no_auth = tunnel_client.get(path, headers=PROXY_HEADERS)
    assert no_auth.status_code == 401
    assert no_auth.json()["detail"] == "missing_init_data"

    forged = tunnel_client.get(
        path,
        headers={**PROXY_HEADERS, "Authorization": "tma " + _make_init_data(OWNER_TG_ID, token="wrong:token")},
    )
    assert forged.status_code == 401
    assert forged.json()["detail"] == "invalid_signature"


@pytest.mark.parametrize("path", MINIAPP_PATHS)
def test_miniapp_endpoints_require_owner_over_tunnel(tunnel_client, path):
    non_owner = tunnel_client.get(
        path,
        headers={**PROXY_HEADERS, "Authorization": "tma " + _make_init_data(OTHER_TG_ID)},
    )
    assert non_owner.status_code == 403
    assert non_owner.json()["detail"] == "user_not_allowed"


def test_owner_init_data_grants_only_miniapp_and_never_local_api(tunnel_client):
    auth_header = {"Authorization": "tma " + _make_init_data(OWNER_TG_ID), **PROXY_HEADERS}

    ok = tunnel_client.get("/api/miniapp/day", params={"date": "2026-01-15"}, headers=auth_header)
    assert ok.status_code == 200
    assert ok.json() == {
        "date": "2026-01-15",
        "timezone": "Europe/Berlin",
        "total_seconds": 0.0,
        "productive_seconds": 0.0,
        "other_seconds": 0.0,
        "by_app": [],
        "by_domain": [],
        "by_project": [],
        "intervals": [],
    }
    assert ok.headers.get("cache-control") == "no-store"
    assert ok.headers.get("vary") == "Authorization"

    # Verified owner identity is ignored for identity-spoofing query params.
    spoofed = tunnel_client.get(
        "/api/miniapp/auth",
        params={"user_id": OWNER_TG_ID},
        headers={**PROXY_HEADERS, "Authorization": "tma " + _make_init_data(OTHER_TG_ID)},
    )
    assert spoofed.status_code == 403 and spoofed.json()["detail"] == "user_not_allowed"

    # Even with valid owner initData, local endpoints stay blocked.
    for path in ("/api/config", "/api/intervals", "/api/data/clear", "/api/domain-project-rules", "/"):
        resp = tunnel_client.get(path, headers=auth_header)
        assert resp.status_code == 403, path
        assert resp.json() == {"detail": "external_access_forbidden"}


def test_expired_init_data_and_alternate_header(tunnel_client):
    expired = _make_init_data(OWNER_TG_ID, auth_date=int(time.time()) - 90000)
    resp = tunnel_client.get("/api/miniapp/day", headers={**PROXY_HEADERS, "Authorization": "tma " + expired})
    assert resp.status_code == 401
    assert resp.json()["detail"] == "expired_auth_date"

    # X-Telegram-Init-Data fallback is accepted with the same verification.
    good = _make_init_data(OWNER_TG_ID)
    ok = tunnel_client.get("/api/miniapp/auth", headers={**PROXY_HEADERS, "X-Telegram-Init-Data": good})
    assert ok.status_code == 200
    assert ok.json()["ok"] is True

    wrong = tunnel_client.get(
        "/api/miniapp/auth",
        headers={**PROXY_HEADERS, "X-Telegram-Init-Data": _make_init_data(OTHER_TG_ID)},
    )
    assert wrong.status_code == 403
    assert wrong.json()["detail"] == "user_not_allowed"


def test_loopback_requests_are_unaffected(tunnel_client):
    assert tunnel_client.get("/api/config").status_code == 200
    assert tunnel_client.get("/api/domain-project-rules").status_code == 200
    assert tunnel_client.get("/api/miniapp-local/status").status_code == 200
    assert tunnel_client.get("/api/health").status_code == 200
    assert tunnel_client.get("/miniapp/").status_code != 403
    assert tunnel_client.get(
        "/api/miniapp/day",
        headers={"Authorization": "tma " + _make_init_data(OWNER_TG_ID)},
    ).status_code == 200
