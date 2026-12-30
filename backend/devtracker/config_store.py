"""Persisted runtime settings (DB-backed, local only).

Also owns the manual domain -> project rules: normalization, matching and
stats-time application live in :mod:`devtracker.db` (next to the SQLite
layer) and are re-exported here so settings/API code has one obvious entry
point.  Rules are stored in their own ``domain_project_rules`` table, never
in ``activity_sessions`` — changing a rule immediately re-attributes both old
and new history at stats-calculation time without rewriting SQLite rows.
"""
from __future__ import annotations

import json

from sqlalchemy import select

from devtracker.db import (
    apply_domain_project_rules,
    apply_domain_rules_to_intervals,
    delete_domain_project_rule,
    domain_project_for_domain,
    domain_rule_matches,
    interval_effective_domain,
    load_domain_project_rules,
    match_domain_project_rule,
    normalize_domain_project_rules,
    normalize_project_name,
    normalize_rule_domain,
    project_for_domain,
    resolve_interval_project,
    resolve_project,
    save_domain_project_rules,
    upsert_domain_project_rule,
    with_domain_project_rules,
)
from devtracker.db import session
from devtracker.models import AppConfig

# Re-exported for callers that import the resolution helpers from here.
__all__ = [
    "KEYS",
    "load_overrides",
    "save_overrides",
    "load_domain_project_rules",
    "get_domain_project_rules",
    "save_domain_project_rules",
    "set_domain_project_rules",
    "upsert_domain_project_rule",
    "set_domain_project_rule",
    "delete_domain_project_rule",
    "remove_domain_project_rule",
    "normalize_rule_domain",
    "normalize_project_name",
    "normalize_domain_project_rules",
    "domain_rule_matches",
    "project_for_domain",
    "match_domain_project_rule",
    "domain_project_for_domain",
    "resolve_project",
    "resolve_interval_project",
    "interval_project_label",
    "interval_effective_domain",
    "apply_domain_project_rules",
    "apply_domain_rules_to_intervals",
    "with_domain_project_rules",
]

KEYS = {
    "tracking_enabled": "bool",
    "idle_timeout_seconds": "int",
    "daily_goal_hours": "float",
    "telegram_bot_token": "str",
    "telegram_chat_id": "str",
    "nvidia_api_key": "str",
    "backend_port": "int",
    "miniapp_url": "str",
    # Stored in the dedicated domain_project_rules table (see below), not in
    # app_config; listed here so load/set_overrides accept the key.
    "domain_project_rules": "str",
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
                if row.key in KEYS and row.key != "domain_project_rules":
                    try:
                        out[row.key] = _coerce(row.key, row.value)
                    except Exception:
                        out[row.key] = row.value
            try:
                out["domain_project_rules"] = load_domain_project_rules()
            except Exception:
                out["domain_project_rules"] = []
            return out
    except Exception:
        try:
            return {"domain_project_rules": load_domain_project_rules()}
        except Exception:
            return {"domain_project_rules": []}


def save_overrides(values: dict) -> dict:
    """Save AppConfig overrides; ``domain_project_rules`` goes to its table."""
    values = dict(values or {})
    rules = values.pop("domain_project_rules", None)
    # Accept the shorter alias key as well.
    if rules is None and "domain_rules" in values:
        rules = values.pop("domain_rules")
    else:
        values.pop("domain_rules", None)

    clean = {}
    for k, v in values.items():
        if k not in KEYS:
            continue
        clean[k] = v
    if clean:
        with session() as db:
            for k, v in clean.items():
                row = db.scalar(select(AppConfig).where(AppConfig.key == k))
                sval = json.dumps(v) if isinstance(v, (dict, list)) else str(v)
                if row is None:
                    db.add(AppConfig(key=k, value=sval))
                else:
                    row.value = sval
    if rules is not None:
        clean["domain_project_rules"] = save_domain_project_rules(rules)
    return clean


# ---------------------------------------------------------------------------
# Domain -> project rules (thin, explicit wrappers around the db layer)
# ---------------------------------------------------------------------------

def get_domain_project_rules() -> list:
    return load_domain_project_rules()


def set_domain_project_rules(rules) -> list:
    return save_domain_project_rules(rules)


def set_domain_project_rule(domain, project, enabled: bool = True) -> dict:
    return upsert_domain_project_rule(domain, project, enabled=enabled)


def remove_domain_project_rule(domain) -> bool:
    return delete_domain_project_rule(domain)


def interval_project_label(iv, rules=None) -> str:
    """Resolved project label for an interval («Без проекта» when unknown)."""
    from devtracker.stats import NO_PROJECT_LABEL

    return resolve_interval_project(iv, rules) or NO_PROJECT_LABEL
