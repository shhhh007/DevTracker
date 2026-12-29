"""Protect local-only HTTP endpoints when the server is exposed via an HTTPS tunnel.

When a tunnel (cloudflared, ngrok, etc.) runs on the same machine, requests arrive
at 127.0.0.1, so socket-level `is_local_request()` sees a loopback client and would
allow `/api/config`, `/api/data/clear`, `/api/intervals`, `/` (dashboard), etc.

This module classifies requests as *external/proxied* by Host header and standard
reverse-proxy headers. External requests are allowed ONLY to:
  - `/miniapp` and `/miniapp/...` (static Mini App shell/assets, no data);
  - `/api/miniapp/...` (every endpoint requires verified Telegram initData HMAC);
  - `/api/health` (static {"status": "ok"} liveness probe).

Everything else (dashboard, /api/config, /api/intervals, /api/data/clear,
/api/telegram/test, /api/miniapp-local/*, /docs, /openapi.json, ...) returns 403.
Local loopback requests without proxy headers are completely unaffected.
"""
from __future__ import annotations

from urllib.parse import urlsplit

from fastapi.responses import JSONResponse

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "testclient", "testserver"})
_PROXY_HEADER_NAMES = (
    "x-forwarded-for",
    "x-forwarded-host",
    "x-forwarded-proto",
    "x-real-ip",
    "forwarded",
    "cf-connecting-ip",
    "cf-ray",
    "cf-visitor",
    "cf-ipcountry",
    "x-original-host",
    "x-envoy-external-address",
    "fly-client-ip",
    "true-client-ip",
)


def _host_hostname(host_header: str) -> str:
    raw = (host_header or "").strip().lower()
    if not raw:
        return ""
    try:
        return (urlsplit(f"//{raw}").hostname or "").lower()
    except ValueError:
        return ""


def has_proxy_headers(request) -> bool:
    headers = getattr(request, "headers", {}) or {}
    for name in _PROXY_HEADER_NAMES:
        val = headers.get(name)
        if val and str(val).strip():
            return True
    for key in headers.keys():
        lk = str(key).lower()
        if lk.startswith("ngrok-") or lk.startswith("tailscale-") or lk.startswith("cf-") or lk.startswith("x-forwarded-"):
            return True
    return False


def is_external_or_proxied(request) -> bool:
    """True when request arrives through a tunnel/reverse proxy or non-loopback Host."""
    if has_proxy_headers(request):
        return True

    client = getattr(request, "client", None)
    client_host = str(getattr(client, "host", "") or "").strip().lower()
    if client_host and client_host not in _LOOPBACK_HOSTS:
        # Non-loopback socket peer: existing _require_local already blocks it,
        # marking external too ensures defence-in-depth consistency.
        return True

    headers = getattr(request, "headers", {}) or {}
    host_header = headers.get("host") or headers.get("Host") or ""
    if host_header:
        hostname = _host_hostname(host_header)
        if hostname and hostname not in _LOOPBACK_HOSTS:
            # Starlette TestClient uses Host: testserver with client=testclient.
            if hostname == "testserver" and client_host == "testclient":
                return False
            return True
    return False


def is_public_miniapp_path(path: str) -> bool:
    if path == "/miniapp" or path.startswith("/miniapp/"):
        return True
    if path == "/api/miniapp" or path.startswith("/api/miniapp/"):
        return True
    if path == "/api/health":
        return True
    return False


def external_guard_response(request) -> JSONResponse | None:
    if not is_external_or_proxied(request):
        return None
    path = request.url.path
    if is_public_miniapp_path(path):
        return None
    return JSONResponse(
        status_code=403,
        content={"detail": "external_access_forbidden"},
        headers={"Cache-Control": "no-store"},
    )
