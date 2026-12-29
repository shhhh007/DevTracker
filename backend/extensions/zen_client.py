"""Client for the Zen Browser extension.

Stepik and GitHub (including subdomains) are built-in productive domains; other
configured learning domains may be reported for context, but backend productive
stats only count Stepik, GitHub, VS Code, and PowerShell.
"""
from sqlalchemy import select

import httpx

from devtracker.activity import classify_domain_source, normalize_domain
from devtracker.db import session
from devtracker.models import Website


class ZenClient:
    def __init__(self, base_url="http://127.0.0.1:8765", api_key=None, timeout=5.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key if api_key is not None else "devtracker-local-token"
        self.timeout = timeout

    def configured_domains(self) -> set:
        with session() as db:
            rows = db.scalars(select(Website.domain)).all()
            return set(rows)

    def is_allowed(self, domain: str) -> bool:
        d = normalize_domain(domain)
        if not d:
            return False
        if classify_domain_source(d) in ("stepik", "github"):
            return True
        for allowed in self.configured_domains():
            a = normalize_domain(allowed)
            if a and (d == a or d.endswith("." + a)):
                return True
        return False

    def send_tab_event(self, payload: dict) -> dict:
        domain = normalize_domain(payload.get("domain") or "")
        if not domain or not self.is_allowed(domain):
            return {"ok": False, "reason": "domain not allowed"}
        event = {
            "ts": payload.get("ts"),
            "type": payload.get("type", "focus"),
            "app": payload.get("app") or "Zen Browser",
            "process": payload.get("process") or "zen.exe",
            "domain": domain,
            "project": payload.get("project") or "",
        }
        url = self.base_url + "/api/event"
        headers = {"Content-Type": "application/json", "X-API-Key": self.api_key}
        resp = httpx.post(url, json=event, headers=headers, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()
