"""Local-only request checks for the backend API."""
from devtracker.config import get_config

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "testclient"}


def is_local_request(request) -> bool:
    client = getattr(request, "client", None)
    host = getattr(client, "host", None)
    return host is None or host in LOCAL_HOSTS


def check_api_key(request) -> bool:
    expected = get_config().local_api_token
    headers = getattr(request, "headers", None) or {}
    header = headers.get("X-API-Key") if hasattr(headers, "get") else None
    return header is not None and header == expected
