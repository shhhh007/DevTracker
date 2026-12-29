"""Server-side validation of Telegram Mini App initData (HMAC-SHA256).

Official algorithm (https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app):
- secret_key = HMAC_SHA256(key="WebAppData", msg=bot_token)
- data_check_string = all received fields EXCEPT `hash` (including `signature` when
  present), sorted alphabetically by key, formatted as `key=<value>` and joined by "\\n"
  using URL-decoded values;
- hash_hex = hex(HMAC_SHA256(key=secret_key, msg=data_check_string))

Only user identity extracted from a signature-verified `user` JSON is trusted.
Client-supplied query/body `user_id` parameters are never used for authorization.
The bot token is never logged, returned or included in exception messages.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import time
from urllib.parse import parse_qsl

from fastapi import HTTPException, Request, Response

from devtracker.config import effective_config

logger = logging.getLogger(__name__)

DEFAULT_AUTH_TTL_SECONDS = 86400
DEFAULT_CLOCK_SKEW_SECONDS = 60
MAX_INIT_DATA_LEN = 16384
MAX_INIT_DATA_FIELDS = 64

_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_POS_INT_RE = re.compile(r"^\d{1,18}$")


class InitDataError(ValueError):
    """Validation failure with a safe, non-secret machine-readable code."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def compute_secret_key(bot_token: str) -> bytes:
    return hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()


def compute_data_check_hash(params: dict[str, str], bot_token: str) -> str:
    """Compute expected hex HMAC for already-decoded fields (used by tests/tools)."""
    check_params = {k: v for k, v in params.items() if k != "hash"}
    data_check_string = "\n".join(f"{k}={check_params[k]}" for k in sorted(check_params))
    secret_key = compute_secret_key(bot_token)
    return hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()


def validate_init_data(
    init_data: str,
    bot_token: str,
    max_age_seconds: int | float = DEFAULT_AUTH_TTL_SECONDS,
    now: float | None = None,
    clock_skew_seconds: int | float = DEFAULT_CLOCK_SKEW_SECONDS,
) -> dict:
    """Validate raw initData string and return verified context.

    Returned dict: {"user_id": int, "user": dict, "auth_date": int, "params": dict}.
    Raises InitDataError on any invalid, forged or expired input.
    """
    token = str(bot_token or "").strip()
    if not token:
        raise InitDataError("bot_token_missing")
    if not isinstance(init_data, str) or not init_data.strip():
        raise InitDataError("missing_init_data")
    if len(init_data) > MAX_INIT_DATA_LEN:
        raise InitDataError("init_data_too_large")

    try:
        pairs = parse_qsl(
            init_data,
            keep_blank_values=True,
            strict_parsing=True,
            max_num_fields=MAX_INIT_DATA_FIELDS,
        )
    except Exception:
        raise InitDataError("invalid_init_data_format") from None

    if not pairs:
        raise InitDataError("invalid_init_data_format")

    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise InitDataError("duplicate_field")
    params = dict(pairs)

    hash_value = params.get("hash")
    if not hash_value:
        raise InitDataError("missing_hash")
    if not _HEX64_RE.match(hash_value):
        raise InitDataError("invalid_hash")

    expected_hash = compute_data_check_hash(params, token)
    if not hmac.compare_digest(expected_hash, hash_value.lower()):
        raise InitDataError("invalid_signature")

    auth_raw = params.get("auth_date")
    if auth_raw is None or auth_raw == "":
        raise InitDataError("missing_auth_date")
    if not re.fullmatch(r"\d{1,15}", auth_raw):
        raise InitDataError("invalid_auth_date")
    auth_ts = int(auth_raw)
    if auth_ts <= 0:
        raise InitDataError("invalid_auth_date")

    now_ts = float(now) if now is not None else time.time()
    try:
        ttl = float(max_age_seconds)
    except (TypeError, ValueError):
        ttl = float(DEFAULT_AUTH_TTL_SECONDS)
    if ttl <= 0:
        ttl = float(DEFAULT_AUTH_TTL_SECONDS)

    if now_ts - auth_ts > ttl:
        raise InitDataError("expired_auth_date")
    if auth_ts - now_ts > float(clock_skew_seconds):
        raise InitDataError("auth_date_in_future")

    user_raw = params.get("user")
    if user_raw is None or user_raw == "":
        raise InitDataError("missing_user")
    try:
        user_obj = json.loads(user_raw)
    except Exception:
        raise InitDataError("invalid_user") from None
    if not isinstance(user_obj, dict):
        raise InitDataError("invalid_user")
    uid = user_obj.get("id")
    if not isinstance(uid, int) or isinstance(uid, bool) or uid <= 0 or uid >= 2**63:
        raise InitDataError("invalid_user")

    return {
        "user_id": uid,
        "user": user_obj,
        "auth_date": auth_ts,
        "params": params,
    }


def extract_init_data_from_request(request: Request) -> str:
    """Read initData strictly from HTTP headers (never query params)."""
    headers = request.headers
    auth_header = headers.get("Authorization")
    if auth_header:
        s = auth_header.strip()
        if s.lower().startswith("tma "):
            return s[4:].strip()
        return ""
    fallback = headers.get("X-Telegram-Init-Data")
    if fallback:
        return fallback.strip()
    return ""


def _parse_positive_int(value) -> int | None:
    s = str(value or "").strip()
    if not _POS_INT_RE.match(s):
        return None
    n = int(s)
    return n if 0 < n < 2**63 else None


def get_allowed_miniapp_user_ids(cfg=None) -> set[int]:
    """Allowed Telegram user IDs: owner (private chat_id) + optional explicit env list.

    In a private chat, Telegram chat.id equals the user's own user.id. Negative IDs
    (groups/channels) are intentionally never accepted.
    """
    if cfg is None:
        cfg = effective_config()
    allowed: set[int] = set()
    owner_id = _parse_positive_int(getattr(cfg, "telegram_chat_id", ""))
    if owner_id is not None:
        allowed.add(owner_id)
    extra = os.environ.get("MINIAPP_ALLOWED_USER_IDS", "")
    if extra:
        for part in extra.split(","):
            pid = _parse_positive_int(part)
            if pid is not None:
                allowed.add(pid)
    return allowed


def get_miniapp_context(request: Request, response: Response) -> dict:
    """FastAPI dependency protecting all /api/miniapp data endpoints.

    - Requires HMAC-valid, non-expired Telegram initData on every request.
    - Requires verified user.id to be an allowed user (owner by default).
    - Disables HTTP caching so one user's data can never be served from cache to another.
    - Never trusts `user_id` query/body parameters.
    """
    response.headers["Cache-Control"] = "no-store"
    response.headers["Vary"] = "Authorization"

    try:
        cfg = effective_config()
    except Exception:
        cfg = None

    bot_token = str(getattr(cfg, "telegram_bot_token", "") or "") if cfg is not None else ""
    if not bot_token:
        raise HTTPException(status_code=503, detail="miniapp_not_configured")

    init_data = extract_init_data_from_request(request)
    if not init_data:
        raise HTTPException(status_code=401, detail="missing_init_data")

    ttl = getattr(cfg, "miniapp_auth_ttl_seconds", DEFAULT_AUTH_TTL_SECONDS)
    try:
        ctx = validate_init_data(init_data, bot_token, max_age_seconds=ttl)
    except InitDataError as exc:
        raise HTTPException(status_code=401, detail=exc.code) from None

    allowed = get_allowed_miniapp_user_ids(cfg)
    if ctx["user_id"] not in allowed:
        logger.info("Mini App access denied for non-allowed verified user")
        raise HTTPException(status_code=403, detail="user_not_allowed")

    return ctx
