"""Foreground application monitor (Windows)."""
from __future__ import annotations

import threading

from .activity import project_from_vscode_title
from .engine import VSCODE_EXT_TTL
from .windows_api import get_foreground_app, process_basename, IS_WINDOWS

_FRIENDLY_APP = {
    "code.exe": "Code",
    "powershell.exe": "Windows PowerShell",
    "zen.exe": "Zen Browser",
    "firefox.exe": "Firefox",
}


class ForegroundMonitor:
    """Polls the foreground window process and reports changes to the engine.

    Browser URLs are never guessed from window titles: for browser processes we
    only report that the browser is in the foreground; the browser WebExtension
    supplies the actual domain of the active tab. Tracking continues to be gated
    by idle detection and the `tracking_enabled` setting.
    """

    def __init__(
        self,
        engine,
        poll_interval: float = 1.0,
        enabled: bool = True,
        get_foreground=None,
        vscode_ext_ttl: float | None = None,
    ):
        self.engine = engine
        self.poll_interval = poll_interval
        self.enabled = enabled
        self.get_foreground = get_foreground or get_foreground_app
        self.vscode_ext_ttl = float(VSCODE_EXT_TTL if vscode_ext_ttl is None else vscode_ext_ttl)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_key: str | None = None
        self._disabled_stopped = False

    def _extension_project_active(self, now: float) -> bool:
        """True when the VS Code extension recently supplied explicit project context."""
        checker = getattr(self.engine, "has_recent_vscode_ext_project", None)
        if callable(checker):
            try:
                return bool(checker(now, ttl=self.vscode_ext_ttl))
            except Exception:
                return False
        return False

    def start(self):
        if not self.enabled or not IS_WINDOWS:
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def poll_once(self, now: float) -> None:
        import time

        now = time.time() if now is None else now
        tracking_enabled = self.enabled
        try:
            from devtracker.config import effective_config

            tracking_enabled = bool(effective_config().tracking_enabled) and self.enabled
        except Exception:
            pass

        if not tracking_enabled:
            if not self._disabled_stopped and self.engine is not None:
                self.engine.handle({"ts": now, "type": "stop"})
            self._disabled_stopped = True
            self._last_key = None
            return
        self._disabled_stopped = False

        info = self.get_foreground()
        if not info or self.engine is None:
            return
        title, exe_path = info
        exe_name = process_basename(exe_path or "")
        if exe_name == "unknown":
            exe_name = ""
        if exe_name:
            key = exe_name
            app = _FRIENDLY_APP.get(exe_name) or (exe_name if exe_name.endswith(".exe") else exe_name)
            # For non-Code/non-PowerShell/non-browser processes pass the executable
            # name so classification relies on process identity, not window title.
            if exe_name not in _FRIENDLY_APP and exe_name not in ("zen.exe",):
                app = exe_name
            if exe_name == "zen.exe":
                app = "Zen Browser"
        else:
            key = (title or "").strip()
            app = key
        if not key or app == "":
            return

        # Careful fallback for VS Code project detection via window title ONLY when
        # the VS Code extension is not actively reporting project context.
        title_project = ""
        if exe_name == "code.exe" and not self._extension_project_active(now):
            title_project = project_from_vscode_title(title)
            if title_project:
                key = f"{key}|title_proj={title_project}"

        if key == self._last_key:
            return
        self._last_key = key
        payload = {
            "ts": now,
            "type": "focus",
            "app": app,
            "process": exe_name or "",
            "user_input": False,
            "origin": "foreground_monitor",
        }
        if title_project:
            payload["project"] = title_project
            payload["project_source"] = "window_title"
        self.engine.handle(payload)

    def _run(self):
        import time

        while not self._stop.is_set():
            try:
                self.poll_once(time.time())
            except Exception:
                pass
            self._stop.wait(self.poll_interval)
