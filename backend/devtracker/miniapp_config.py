"""Helpers for Mini App publication URL configuration (non-secret)."""
from __future__ import annotations

from urllib.parse import urlparse

_HOST_RE_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.:-")
MAX_MINIAPP_URL_LEN = 512


def normalize_miniapp_url(raw) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raw = str(raw)
    return raw.strip()


def is_valid_miniapp_url(url) -> bool:
    """Only public HTTPS URLs without credentials/control chars are accepted.

    Telegram WebAppInfo and MenuButton require an HTTPS URL; rejecting non-HTTPS,
    userinfo, backslashes, whitespace and overlong strings prevents malformed or
    unsafe button targets. Empty string is NOT valid here (callers handle "unset").
    """
    if not isinstance(url, str):
        return False
    u = url.strip()
    if not u or len(u) > MAX_MINIAPP_URL_LEN:
        return False
    if not u.lower().startswith("https://"):
        return False
    if "\\" in u:
        return False
    for ch in u:
        o = ord(ch)
        if o < 32 or o == 127 or ch.isspace():
            return False
    try:
        parsed = urlparse(u)
        host = parsed.hostname or ""
        port = parsed.port  # raises ValueError for invalid port
        _ = port
    except ValueError:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    if not host or len(host) > 253:
        return False
    if not all(c in _HOST_RE_CHARS for c in host):
        return False
    return True


def get_configured_miniapp_url() -> str:
    """Effective Mini App URL if valid HTTPS, otherwise empty string."""
    from devtracker.config import effective_config

    cfg = effective_config()
    raw = normalize_miniapp_url(getattr(cfg, "miniapp_url", ""))
    return raw if is_valid_miniapp_url(raw) else ""
