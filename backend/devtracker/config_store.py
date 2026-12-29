"""Persisted runtime settings (DB-backed, local only)."""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select

from devtracker.db import session
from devtracker.models import AppConfig


KEYS = {
    "tracking_enabled": "bool",
    "idle_timeout_seconds": "int",
    "daily_goal_hours": "float",
    "telegram_bot_token": "str",
    "telegram_chat_id": "str",
    "nvidia_api_key": "str",
    "backend_port": "int",
    "miniapp_url": "str",
}


def _coerce(key: str, value: str):
    t = KEYS.get(key, "str")
    if t == "bool":
        return str(value).lower() in {"1", "true", "yes", "on"}
    if t == "int":
        return int(value)
    if t == "float":
        return float(value)
    return value


def load_overrides() -> dict:
    try:
        with session() as db:
            rows = db.scalars(select(AppConfig)).all()
            out = {}
            for row in rows:
                if row.key in KEYS:
                    try:
                        out[row.key] = _coerce(row.key, row.value)
                    except Exception:
                        out[row.key] = row.value
            return out
    except Exception:
        return {}


def save_overrides(values: dict) -> dict:
    clean = {}
    for k, v in (values or {}).items():
        if k not in KEYS:
            continue
        clean[k] = v
    with session() as db:
        for k, v in clean.items():
            row = db.scalar(select(AppConfig).where(AppConfig.key == k))
            sval = json.dumps(v) if isinstance(v, (dict, list)) else str(v)
            if row is None:
                db.add(AppConfig(key=k, value=sval))
            else:
                row.value = sval
    return clean
