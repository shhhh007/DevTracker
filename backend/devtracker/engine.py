"""Central activity tracking engine.

Single source of truth for open/closed intervals:
- at most one open interval at a time (no double counting);
- switching source/domain/app closes the previous interval at the switch timestamp;
- idle closes the active interval and resumes only allowed sources on return.
"""
import threading

from .activity import (
    Interval,
    classify_source,
    domain_from_url,
    normalize_domain,
    normalize_intervals,
    project_from_workspace_path,
    source_to_kind,
)


# How long without extension heartbeats/focus events before treating it as inactive.
VSCODE_EXT_TTL = 90.0


def _proc_base(value: str) -> str:
    if not value:
        return ""
    return str(value).strip().lower().replace("/", "\\").rsplit("\\", 1)[-1]


class ActivityEngine:
    """Tracks current activity and produces non-overlapping closed intervals."""

    def __init__(self, on_close=None):
        self.current = None
        self.idle_since = None
        self.last_ts = None
        self._intervals = []
        self._on_close = on_close
        self._resume_payload = None
        self._vscode_ext_ts = None
        self._lock = threading.RLock()

    def _extract_focus(self, payload: dict) -> dict | None:
        process = str(payload.get("process") or payload.get("process_name") or "").strip()
        app = payload.get("app")
        domain = normalize_domain(payload.get("domain") or payload.get("url_domain") or "")
        url = payload.get("url")
        if not domain and isinstance(url, str):
            domain = domain_from_url(url)
        if not domain and isinstance(app, str) and app.startswith(("http://", "https://")):
            domain = domain_from_url(app)
        if app is None and process:
            app = process
        if (app is None or str(app) == "") and not domain and not process:
            return None
        app_str = str(app or "Zen Browser")

        pr_raw = payload.get("project")
        ws_raw = payload.get("workspace")
        project = str(pr_raw).strip()[:255] if pr_raw is not None else ""
        workspace = str(ws_raw).strip()[:255] if ws_raw is not None else ""
        if not project and workspace:
            project = project_from_workspace_path(workspace)
        project_specified = bool(
            ("project" in payload and pr_raw is not None)
            or ("workspace" in payload and ws_raw is not None)
        )
        if payload.get("project_source") == "window_title":
            project_source = "window_title" if project_specified else ""
        elif project_specified:
            project_source = "extension"
        else:
            project_source = ""

        language = str(payload.get("language") or "").strip()[:64]
        source = classify_source(app=app_str, domain=domain, process=process, url=url)
        kind = source_to_kind(source, app=app_str, domain=domain)
        return {
            "app": app_str,
            "domain": domain,
            "process": process,
            "project": project,
            "project_source": project_source,
            "project_specified": project_specified,
            "workspace": workspace,
            "language": language,
            "source": source,
            "kind": kind,
        }

    @staticmethod
    def _key(info: dict) -> tuple:
        # Identity that must trigger splitting when it changes.
        if info["kind"] == "browser":
            return ("browser", info["domain"], info["app"] if not info["domain"] else "", info["project"])
        if info["source"] == "vscode":
            return (info["kind"], info["source"], info.get("project") or "", "")
        if info["source"] == "powershell":
            return (info["kind"], info["source"], "", "")
        return (info["kind"], "", info["process"] or info["app"], info["project"])

    def _note_vscode_extension(self, info: dict, ts: float) -> None:
        if info.get("source") == "vscode" and info.get("project_source") == "extension":
            if self._vscode_ext_ts is None or ts > self._vscode_ext_ts:
                self._vscode_ext_ts = ts

    def _extension_active_at(self, ts: float, ttl: float = VSCODE_EXT_TTL) -> bool:
        if self._vscode_ext_ts is None:
            return False
        return abs(float(ts) - self._vscode_ext_ts) <= float(ttl)

    def has_recent_vscode_ext_project(self, now: float, ttl: float = VSCODE_EXT_TTL) -> bool:
        """True if VS Code extension recently reported explicit project context."""
        with self._lock:
            return self._extension_active_at(now, ttl)

    def _enrich_current_from_extension(self, info: dict) -> None:
        """Update project metadata of the open VS Code interval WITHOUT changing time."""
        if self.current is None or self.current.get("source") != "vscode":
            return
        self.current["project"] = info.get("project") or ""
        self.current["project_source"] = "extension"
        if info.get("workspace") or not self.current.get("workspace"):
            self.current["workspace"] = info.get("workspace") or ""
        if info.get("language"):
            self.current["language"] = info["language"]
        self._sync_resume_from_current()

    def _sync_resume_from_current(self) -> None:
        if self.current is None or self._resume_payload is None:
            return
        if self.current.get("source") != "vscode" or self._resume_payload.get("source") != "vscode":
            return
        self._resume_payload["project"] = self.current.get("project") or ""
        self._resume_payload["project_source"] = self.current.get("project_source") or ""
        self._resume_payload["workspace"] = self.current.get("workspace") or ""
        if self.current.get("language"):
            self._resume_payload["language"] = self.current["language"]

    def handle(self, payload: dict) -> None:
        if not isinstance(payload, dict):
            return
        ts = payload.get("ts")
        if isinstance(ts, bool) or not isinstance(ts, (int, float)):
            return
        if ts < 0:
            return
        t = payload.get("type")

        with self._lock:
            # Monotonic guard for focus switches, except when returning from idle.
            if self.last_ts is not None and ts < self.last_ts and t in ("focus", "app"):
                if self.idle_since is None or ts < self.idle_since:
                    # Race with ForegroundMonitor: a late-arriving VS Code extension
                    # event for the SAME open app may still enrich its project,
                    # without moving any timestamps or splitting intervals.
                    info = self._extract_focus(payload)
                    if (
                        info is not None
                        and info.get("source") == "vscode"
                        and info.get("project_source") == "extension"
                        and self.current is not None
                        and self.current.get("source") == "vscode"
                        and (self._vscode_ext_ts is None or ts >= self._vscode_ext_ts)
                    ):
                        self._note_vscode_extension(info, ts)
                        self._enrich_current_from_extension(info)
                    return
            if self.last_ts is None or ts > self.last_ts:
                self.last_ts = ts

            if t == "idle_start":
                if self.idle_since is None:
                    if self.current is not None:
                        self._close_current(min(ts, self.current["since"]) if ts < self.current["since"] else ts)
                    self.idle_since = ts
                return

            if t == "idle_end":
                if self.idle_since is not None:
                    self.idle_since = None
                    if self.current is None and self._resume_payload is not None:
                        p = self._resume_payload
                        src = classify_source(app=p["app"], domain=p["domain"], process=p["process"])
                        if src is not None:
                            info = dict(p)
                            info["source"] = src
                            self._open_current(ts, info)
                return

            if t == "stop":
                if self.current is not None and self._stop_matches(payload):
                    self._close_current(ts)
                    if self._resume_payload is not None and self._payload_matches_current(payload, self._resume_payload):
                        self._resume_payload = None
                if not (payload.get("app") or payload.get("domain") or payload.get("process")):
                    self.idle_since = None
                    self._resume_payload = None
                return

            if t in ("focus", "app"):
                info = self._extract_focus(payload)
                if info is None:
                    return

                # Project priority for VS Code: extension > window-title fallback > unknown.
                # Events without an explicit project (e.g. ForegroundMonitor) must NOT
                # wipe out a project already known for this app (or in resume context).
                if info.get("source") == "vscode":
                    prev_ctx = None
                    if self.current is not None and self.current.get("source") == "vscode":
                        prev_ctx = self.current
                    elif self._resume_payload is not None and self._resume_payload.get("source") == "vscode":
                        prev_ctx = self._resume_payload
                    if prev_ctx is not None:
                        cur_p = prev_ctx.get("project") or ""
                        cur_ps = prev_ctx.get("project_source") or ""
                        if not info.get("project_specified"):
                            info["project"] = cur_p
                            info["project_source"] = cur_ps
                            if not info.get("workspace"):
                                info["workspace"] = prev_ctx.get("workspace") or ""
                            if not info.get("language"):
                                info["language"] = prev_ctx.get("language") or ""
                        elif info["project_source"] == "window_title" and self._extension_active_at(ts):
                            # While the VS Code extension is alive (heartbeats within TTL),
                            # window-title fallback never overrides its data (even explicit "").
                            info["project"] = cur_p
                            info["project_source"] = cur_ps
                            info["workspace"] = prev_ctx.get("workspace") or info.get("workspace") or ""

                self._note_vscode_extension(info, ts)
                # Update resume context to the latest foreground context (already
                # carrying forward any known project when not explicitly changed).
                self._resume_payload = dict(info)

                # user_input defaults to True for backwards compatibility;
                # OS foreground monitor passes user_input=False so background
                # window focus changes do not cancel an active user-input idle.
                is_user_input = payload.get("user_input", True) is not False
                if self.idle_since is not None:
                    if is_user_input:
                        self.idle_since = None
                    else:
                        # Stay idle; resume will happen on idle_end from IdleMonitor.
                        return

                # Generic browser focus without a domain must not wipe out a
                # domain session reported by the browser extension on Zen.
                if (
                    info["kind"] == "browser"
                    and not info["domain"]
                    and self.current is not None
                    and self.current.get("kind") == "browser"
                    and self.current.get("domain")
                ):
                    return

                # Enrich an open VS Code interval with authoritative extension project
                # data (or when the extension confirms the same project) without split.
                if (
                    self.current is not None
                    and self.current.get("source") == "vscode"
                    and info.get("source") == "vscode"
                    and info.get("project_source") == "extension"
                ):
                    cur_p = self.current.get("project") or ""
                    cur_ps = self.current.get("project_source") or ""
                    new_p = info.get("project") or ""
                    if cur_ps != "extension" or cur_p == new_p:
                        self._enrich_current_from_extension(info)
                        return

                key = self._key(info)
                if self.current is not None and self._key(self.current) == key:
                    # Same source/domain: keep original start time (no split).
                    if info.get("language") and not self.current.get("language"):
                        self.current["language"] = info["language"]
                    return
                if self.current is not None:
                    self._close_current(ts)
                self._open_current(ts, info)
                return

        # other types (tick, etc.) do not change state

    @staticmethod
    def _payload_matches_current(payload: dict, info: dict) -> bool:
        domain = normalize_domain(payload.get("domain") or "")
        if domain:
            return domain == (info.get("domain") or "")
        process = _proc_base(payload.get("process") or "")
        if process:
            cur_proc = _proc_base(info.get("process") or "")
            cur_app = _proc_base(info.get("app") or "")
            proc_stem = process[:-4] if process.endswith(".exe") else process
            app_stem = cur_app[:-4] if cur_app.endswith(".exe") else cur_app
            return process in (cur_proc, cur_app) or (bool(proc_stem) and proc_stem == app_stem)
        app = payload.get("app")
        if app:
            return str(app) == info.get("app") or _proc_base(str(app)) == _proc_base(info.get("app") or "")
        return True

    def _stop_matches(self, payload: dict) -> bool:
        return self._payload_matches_current(payload, self.current or {})

    def _open_current(self, ts: float, info: dict) -> None:
        self.current = {
            "app": info["app"],
            "since": ts,
            "kind": info["kind"],
            "project": info.get("project") or "",
            "project_source": info.get("project_source") or "",
            "workspace": info.get("workspace") or "",
            "language": info.get("language") or "",
            "domain": info.get("domain") or "",
            "source": info.get("source"),
            "process": info.get("process") or "",
        }

    def _close_current(self, end_ts) -> None:
        if self.current is not None and end_ts > self.current["since"]:
            iv = Interval(
                start=self.current["since"],
                end=end_ts,
                kind=self.current["kind"],
                app=self.current["app"],
                project=self.current.get("project", ""),
                domain=self.current.get("domain", ""),
                source=self.current.get("source"),
                process=self.current.get("process", ""),
                language=self.current.get("language", ""),
                workspace=self.current.get("workspace", ""),
            )
            self._intervals.append(iv)
            if self._on_close is not None:
                try:
                    self._on_close(iv)
                except Exception:
                    pass
        self.current = None

    def finalize(self, now) -> None:
        with self._lock:
            if self.current is not None:
                self._close_current(now)
            if self.idle_since is not None:
                self.idle_since = None

    def add_intervals(self, intervals) -> None:
        """Merge already-persisted intervals into memory without duplicating."""
        with self._lock:
            existing = {(round(i.start, 3), round(i.end, 3), i.app, i.domain or "") for i in self._intervals}
            for iv in intervals or []:
                k = (round(iv.start, 3), round(iv.end, 3), iv.app, iv.domain or "")
                if k not in existing and iv.end > iv.start:
                    self._intervals.append(iv)
                    existing.add(k)

    def intervals(self) -> list:
        with self._lock:
            return normalize_intervals(list(self._intervals))

    def snapshot_current(self, now: float) -> Interval | None:
        """Return the current open interval as of ``now`` without closing it."""
        with self._lock:
            if self.current is None or self.idle_since is not None:
                return None
            end = float(now)
            if end <= self.current["since"]:
                return None
            return Interval(
                start=self.current["since"],
                end=end,
                kind=self.current["kind"],
                app=self.current["app"],
                project=self.current.get("project", ""),
                domain=self.current.get("domain", ""),
                source=self.current.get("source"),
                process=self.current.get("process", ""),
                language=self.current.get("language", ""),
                workspace=self.current.get("workspace", ""),
            )

    def is_idle(self) -> bool:
        with self._lock:
            return self.idle_since is not None


engine = ActivityEngine()


def get_engine():
    return engine
