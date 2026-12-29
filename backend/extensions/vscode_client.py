"""Client for the VS Code extension (posts activity events to the backend)."""
import httpx


class VscodeClient:
    def __init__(self, base_url="http://127.0.0.1:8765", api_key=None, timeout=5.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key if api_key is not None else "devtracker-local-token"
        self.timeout = timeout

    def post_event(self, payload: dict) -> dict:
        url = self.base_url + "/api/event"
        headers = {"Content-Type": "application/json", "X-API-Key": self.api_key}
        resp = httpx.post(url, json=payload, headers=headers, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()
