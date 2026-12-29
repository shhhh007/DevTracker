"""Windows-only APIs (no-ops on other platforms)."""

import os
import sys

IS_WINDOWS = sys.platform == "win32"


def get_idle_seconds() -> float | None:
    """Seconds since the last user input; None when not supported."""
    if not IS_WINDOWS:
        return None
    try:
        import ctypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", ctypes.c_uint),
                ("dwTime", ctypes.c_uint),
            ]

        info = LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(info):
            return None
        tick = ctypes.windll.kernel32.GetTickCount()
        # dwTime and GetTickCount are both 32-bit millisecond tick counters.
        idle_ms = (tick - info.dwTime) & 0xFFFFFFFF
        return max(0.0, idle_ms / 1000.0)
    except Exception:
        return None


def get_foreground_app() -> tuple[str, str] | None:
    """Return ``(window_title, process_executable_path)`` for the foreground window.

    The second item is the real executable path (e.g. ``C:\\...\\zen.exe``) when it
    can be queried via Win32, otherwise ``"unknown"``. Note: window title is NOT a
    reliable source of the active browser URL; browser domains come from the
    browser WebExtension.
    """
    if not IS_WINDOWS:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        buffer = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, buffer, len(buffer))
        title = buffer.value or ""

        exe_path = "unknown"
        try:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value:
                kernel32 = ctypes.windll.kernel32
                # PROCESS_QUERY_LIMITED_INFORMATION
                handle = kernel32.OpenProcess(0x1000, False, pid.value)
                if handle:
                    try:
                        exe_buf = ctypes.create_unicode_buffer(2048)
                        size = wintypes.DWORD(len(exe_buf))
                        if kernel32.QueryFullProcessImageNameW(handle, 0, exe_buf, ctypes.byref(size)):
                            exe_path = exe_buf.value or "unknown"
                    finally:
                        kernel32.CloseHandle(handle)
        except Exception:
            pass

        return (title, exe_path)
    except Exception:
        return None


def process_basename(process_or_path: str) -> str:
    """Return lowercase file name of an executable path/name (e.g. ``code.exe``)."""
    if not process_or_path or not isinstance(process_or_path, str):
        return ""
    s = process_or_path.strip().strip('"')
    s = s.replace("/", "\\").rsplit("\\", 1)[-1]
    return s.lower()


def get_foreground_process_name() -> str:
    """Lowercase executable file name (e.g. ``powershell.exe``) or ``""``."""
    info = get_foreground_app()
    if not info:
        return ""
    _title, exe = info
    name = process_basename(exe)
    return "" if name == "unknown" else name


def get_window_url_via_uia(hwnd=None) -> str | None:
    """Optional UI Automation URL lookup (best-effort, disabled by default).

    Firefox/Zen generally do not expose the address bar value through UIA unless
    accessibility is enabled and the address bar is focused, so this returns None
    rather than guessing from window titles. Browser URLs come from the extension.
    """
    return None
