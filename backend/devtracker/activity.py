"""Activity classification, productive-source rules, and interval helpers."""

import re
from dataclasses import dataclass
from urllib.parse import urlparse

# The only domains counted as productive in the browser (plus their subdomains).
PRODUCTIVE_DOMAINS = {
    "stepik": "stepik.org",
    "github": "github.com",
}
PRODUCTIVE_SOURCES = ("stepik", "github", "vscode", "powershell")

# Executable names that must never be treated as PowerShell or VS Code.
_SHELL_PROCESSES = {
    "cmd.exe",
    "cmd",
    "windowsterminal.exe",
    "windowsterminal",
    "wt.exe",
    "conhost.exe",
    "bash.exe",
    "bash",
    "sh.exe",
    "zsh.exe",
    "wsl.exe",
    "wslhost.exe",
    "ubuntu.exe",
    "mintty.exe",
    "git-bash.exe",
    "alacritty.exe",
    "wezterm.exe",
    "wezterm-gui.exe",
    "hyper.exe",
    "conemu64.exe",
    "conemu.exe",
}
_POWERSHELL_PROCESSES = {"powershell.exe", "powershell"}
_VSCODE_PROCESSES = {"code.exe", "code"}
_BROWSER_PROCESSES = {
    "zen.exe",
    "zen",
    "zen-browser.exe",
    "firefox.exe",
    "firefox",
}


@dataclass
class Interval:
    start: float
    end: float
    kind: str
    app: str = ""
    project: str = ""
    domain: str = ""
    source: str | None = None
    process: str = ""
    language: str = ""
    workspace: str = ""


def _coerce(item):
    """Accept an Interval or a (start, end, kind[, app[, project[, domain[, source]]]]) tuple."""
    if isinstance(item, Interval):
        return item
    if isinstance(item, (tuple, list)) and len(item) >= 3:
        start, end, kind = item[0], item[1], item[2]
        app = item[3] if len(item) > 3 else ""
        project = item[4] if len(item) > 4 else ""
        domain = item[5] if len(item) > 5 else ""
        source = item[6] if len(item) > 6 else None
        return Interval(
            start=start,
            end=end,
            kind=kind,
            app=app,
            project=project,
            domain=domain or "",
            source=source,
        )
    return None


def _basename(value: str) -> str:
    if not value:
        return ""
    return str(value).strip().strip('"').replace("/", "\\").rsplit("\\", 1)[-1].lower()


def normalize_domain(domain: str | None) -> str:
    """Normalize a domain or URL to a lowercase hostname without port/dot."""
    if not domain or not isinstance(domain, str):
        return ""
    d = domain.strip().lower()
    if not d:
        return ""
    if "://" in d:
        try:
            host = urlparse(d).hostname or ""
            return host.lower().rstrip(".")
        except ValueError:
            return ""
    # Bare domain or host:port/path
    if "/" in d or "?" in d or "#" in d:
        d = d.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if "@" in d:
        d = d.rsplit("@", 1)[-1]
    if d.startswith("["):
        d = d.split("]", 1)[0].lstrip("[")
    elif ":" in d:
        d = d.split(":", 1)[0]
    return d.rstrip(".")


def domain_from_url(url: str | None) -> str:
    if not url or not isinstance(url, str) or "://" not in url:
        return ""
    try:
        return (urlparse(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def domain_matches(domain: str | None, root: str) -> bool:
    """True only for ``root`` itself or a real subdomain ``*.root``."""
    d = normalize_domain(domain)
    r = normalize_domain(root)
    if not d or not r:
        return False
    return d == r or d.endswith("." + r)


def _app_label_base(app: str) -> str:
    """For app labels like ``Code`` or ``powershell.exe``, return clean base name."""
    b = _basename(app)
    return b


def _is_vscode(app: str, process: str) -> bool:
    if process:
        pb = _basename(process)
        if pb in _VSCODE_PROCESSES:
            return True
        # An explicit process executable other than Code decides the app identity.
        if pb.endswith(".exe") or "/" not in app and "\\" not in app:
            return False
    if not app:
        return False
    ab = _app_label_base(app)
    if ab in _VSCODE_PROCESSES:
        return True
    low = app.strip().lower()
    if low in ("code", "vs code", "vscode", "visual studio code"):
        return True
    if "visual studio code" in low:
        # Exclude paths/strings clearly belonging to another executable.
        if not low.endswith(".exe") or "code.exe" in low:
            return True
    return False


def _is_powershell(app: str, process: str) -> bool:
    if process:
        pb = _basename(process)
        if pb in _POWERSHELL_PROCESSES:
            return True
        # cmd.exe, WindowsTerminal.exe, Git Bash etc. are never PowerShell here.
        return False
    if not app:
        return False
    ab = _app_label_base(app)
    if ab in _SHELL_PROCESSES:
        return False
    if ab in _POWERSHELL_PROCESSES:
        return True
    low = app.strip().lower()
    return low in ("powershell", "windows powershell")


def _is_browser(app: str, process: str) -> bool:
    if process:
        pb = _basename(process)
        if pb in _BROWSER_PROCESSES or "zen" in pb and pb.endswith(".exe"):
            return True
        if pb.endswith(".exe"):
            return False
    low = (app or "").lower()
    if not low:
        return False
    if "zen" in low or "firefox" in low:
        return True
    return classify_app(app) == "browser"


def classify_domain_source(domain: str | None) -> str | None:
    """Map a domain to ``stepik`` / ``github`` or ``None`` (subdomains included)."""
    d = normalize_domain(domain)
    if not d:
        return None
    if domain_matches(d, PRODUCTIVE_DOMAINS["stepik"]):
        return "stepik"
    if domain_matches(d, PRODUCTIVE_DOMAINS["github"]):
        return "github"
    return None


def classify_source(app: str = "", domain: str | None = None, process: str = "", url: str | None = None) -> str | None:
    """Return the productive source (``stepik``, ``github``, ``vscode``, ``powershell``) or ``None``.

    - Browser productivity is decided ONLY by an explicit domain/URL from the
      browser (never guessed from window titles).
    - App productivity (VS Code, Windows PowerShell) is decided by process name
      when available, falling back to explicit app labels/paths.
    """
    d = normalize_domain(domain) or domain_from_url(url)
    if not d and isinstance(app, str) and app.startswith(("http://", "https://")):
        d = domain_from_url(app)

    # 1. Explicit process identity takes precedence over window title.
    if process:
        pb = _basename(process)
        if pb in _POWERSHELL_PROCESSES:
            return "powershell"
        if pb in _VSCODE_PROCESSES:
            return "vscode"
        if pb in _BROWSER_PROCESSES or (pb.startswith("zen") and pb.endswith(".exe")):
            return classify_domain_source(d)
        # Non-browser process (cmd.exe, notepad.exe, GitHubDesktop.exe, etc.)
        # cannot count as Stepik/GitHub just because a domain field was attached.
        return None

    # 2. No process supplied: use domain when this is a browser/URL context.
    if _is_vscode(app, ""):
        return "vscode"
    if _is_powershell(app, ""):
        return "powershell"
    if d and (_is_browser(app, "") or app.startswith(("http://", "https://")) or not app):
        return classify_domain_source(d)
    return None


_NON_PROJECT_TITLES = {
    "",
    "welcome",
    "settings",
    "user settings",
    "workspace settings",
    "extensions",
    "keyboard shortcuts",
    "new file",
    "release notes",
    "getting started",
}

_FILE_EXTENSIONS_HINT = {
    "py", "pyi", "js", "mjs", "cjs", "ts", "tsx", "jsx", "json", "jsonc", "md",
    "html", "htm", "css", "scss", "sass", "less", "txt", "ps1", "psm1", "bat",
    "cmd", "sh", "bash", "zsh", "java", "c", "h", "cpp", "cc", "hpp", "cs", "go",
    "rs", "rb", "php", "sql", "yaml", "yml", "toml", "ini", "cfg", "xml", "vue",
    "svelte", "ipynb", "lua", "swift", "kt", "gradle", "lock", "log",
}


def project_from_workspace_path(path: str | None) -> str:
    """Derive a folder/workspace-file name from a filesystem path (never invents one)."""
    p = str(path or "").strip().rstrip("/\\")
    if not p:
        return ""
    name = re.split(r"[\\/]", p)[-1].strip()
    if name.lower().endswith(".code-workspace"):
        name = name[: -len(".code-workspace")]
    return name


_REMOTE_SUFFIX_RE = re.compile(
    r"\s+\[(?:WSL(?::[^\]]*)?|SSH(?::[^\]]*)?|Dev Container[^\]]*|Codespaces[^\]]*)\]$",
    re.IGNORECASE,
)


def _clean_title_candidate(value: str, allow_file_ext_check: bool = True) -> str:
    v = (value or "").strip().strip('"')
    v = _REMOTE_SUFFIX_RE.sub("", v).strip()
    low = v.lower()
    if low in _NON_PROJECT_TITLES or low.startswith("untitled"):
        return ""
    if low.startswith("extensions:") or low.startswith("output:") or low.startswith("terminal"):
        return ""
    if allow_file_ext_check and "." in v and not v.startswith("."):
        ext = v.rsplit(".", 1)[-1].lower()
        if ext in _FILE_EXTENSIONS_HINT:
            return ""
    return v


def project_from_vscode_title(title: str | None) -> str:
    """Careful best-effort fallback for VS Code window titles.

    Typical titles:
      ``main.py - MyProject - Visual Studio Code`` -> ``MyProject``
      ``MyProject - Visual Studio Code`` -> ``MyProject``
      ``script.py - Visual Studio Code`` -> ``""`` (a file name is not a project)
      ``Untitled - Visual Studio Code`` / ``Welcome - Visual Studio Code`` -> ``""``
    """
    if not title or not isinstance(title, str):
        return ""
    t = title.strip()
    low = t.lower()
    idx = low.rfind("visual studio code")
    if idx == -1:
        return ""
    tail = t[idx + len("visual studio code"):]
    # Only a suffix like " [Admin]" or whitespace is allowed after the app name.
    tail_clean = tail.strip()
    if tail_clean and not (tail_clean.startswith("[") and tail_clean.endswith("]")):
        return ""
    prefix = t[:idx].rstrip().rstrip("-—").rstrip()
    if not prefix:
        return ""
    parts = [p.strip() for p in re.split(r"\s+[-—]\s+", prefix) if p.strip()]
    if len(parts) >= 2:
        # Standard title: "<file> - <rootName> [- <profileName>]".
        # parts[1] is rootName unless the file name itself contained " - ".
        cand = _clean_title_candidate(parts[1], allow_file_ext_check=True)
        if cand:
            return cand
        return _clean_title_candidate(parts[-1], allow_file_ext_check=True)
    if parts:
        return _clean_title_candidate(parts[0], allow_file_ext_check=True)
    return ""


def source_to_kind(source: str | None, app: str = "", domain: str = "") -> str:
    if source in ("stepik", "github"):
        return "browser"
    if source == "vscode":
        return "vscode"
    if source == "powershell":
        return "powershell"
    return classify_app(app, domain=domain)


def classify_app(app_name: str, domain: str = "") -> str:
    """Map an application name to a coarse category (vscode/browser/powershell/other)."""
    if not app_name and not domain:
        return "other"
    name = str(app_name or "").lower()
    if domain:
        return "browser"
    ab = _basename(app_name)
    if ab in _VSCODE_PROCESSES:
        return "vscode"
    if "visual studio code" in name or name.strip() in ("code", "vs code", "vscode"):
        return "vscode"
    if ab in _POWERSHELL_PROCESSES or name.strip() in ("powershell", "windows powershell"):
        return "powershell"
    if "zen" in name or "firefox" in name or "browser" in name or ab in _BROWSER_PROCESSES:
        return "browser"
    return "other"


def normalize_intervals(intervals) -> list:
    """Drop empty intervals, sort by (start, end), drop overlapping duplicates."""
    items = []
    for item in intervals or []:
        iv = _coerce(item)
        if iv is not None and iv.end > iv.start:
            items.append(iv)
    items.sort(key=lambda i: (i.start, i.end))
    result = []
    for iv in items:
        if not result or iv.start >= result[-1].end:
            result.append(iv)
    return result


def merge_intervals(intervals, gap: float = 0.0) -> list:
    """Merge touching/overlapping intervals with the same kind, domain, and source."""
    items = []
    for item in intervals or []:
        iv = _coerce(item)
        if iv is not None:
            items.append(iv)
    items.sort(key=lambda i: (i.start, i.end))
    result = []
    for iv in items:
        if not result:
            result.append(iv)
            continue
        last = result[-1]
        same_identity = (
            last.kind == iv.kind
            and (last.domain or "") == (iv.domain or "")
            and (last.source or "") == (iv.source or "")
            and (last.project or "") == (iv.project or "")
        )
        if same_identity and iv.start <= last.end + gap:
            new_end = max(last.end, iv.end)
            if new_end > last.end:
                result[-1] = Interval(
                    start=last.start,
                    end=new_end,
                    kind=last.kind,
                    app=last.app,
                    project=last.project,
                    domain=last.domain or iv.domain,
                    source=last.source or iv.source,
                    process=last.process or iv.process,
                    language=last.language or iv.language,
                    workspace=last.workspace or iv.workspace,
                )
        else:
            result.append(iv)
    return result


def total_seconds(intervals) -> float:
    """Sum of (end - start) over all intervals."""
    total = 0.0
    for item in intervals or []:
        iv = _coerce(item)
        if iv is not None:
            total += iv.end - iv.start
    return float(total)
