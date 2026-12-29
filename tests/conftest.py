import os
import socket
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DEVTRACKER_DB", ":memory:")

# Never use real Telegram credentials from .env or the host environment in tests,
# and never compete with a running server for getUpdates long polling.
os.environ["TELEGRAM_BOT_TOKEN"] = ""
os.environ["TELEGRAM_CHAT_ID"] = ""

from devtracker.config import reset_config  # noqa: E402

reset_config()


@pytest.fixture(autouse=True)
def _block_external_network(monkeypatch):
    """Fail-safe: no test may open a real external TCP connection (e.g. Telegram)."""
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def _is_local(address) -> bool:
        if not isinstance(address, tuple) or not address:
            return True  # unix sockets / non-inet
        host = str(address[0])
        return host in ("127.0.0.1", "localhost", "::1", "0.0.0.0", "") or host.startswith("127.")

    def guard_connect(self, address):
        if not _is_local(address):
            raise OSError(f"External network blocked in tests: {address[0]}")
        return real_connect(self, address)

    def guard_connect_ex(self, address):
        if not _is_local(address):
            return 10061  # ECONNREFUSED — never reach external hosts from tests
        return real_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", guard_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guard_connect_ex)
