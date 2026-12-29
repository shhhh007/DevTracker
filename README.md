# DevTracker

Local-first personal tracker for programming/learning activity on Windows.

## What is implemented
- Python FastAPI backend (`127.0.0.1`) with SQLite storage (closed intervals and periodic 5s checkpoints of open intervals persisted to `activity_sessions` and restored on restart).
- **Productive activity filtering** — productive time counts ONLY four sources:
  - **Stepik**: `stepik.org` and real subdomains `*.stepik.org` in Zen Browser;
  - **GitHub**: `github.com` and real subdomains `*.github.com` in Zen Browser;
  - **Visual Studio Code** (`Code.exe`);
  - **Windows PowerShell** (`powershell.exe`; `cmd.exe`, Windows Terminal and other terminals are excluded).
  Everything else (YouTube, ChatGPT, lookalike domains such as `notstepik.org` / `stepik.org.evil.com`, GitHub Desktop, CMD, etc.) does **not** increase productive time.
- Activity engine: interval splitting on source/domain switch, no double-counting, idle timeout 600s (10 min) that excludes inactivity time and resumes productive sources on return.
- Windows foreground process detection (`GetForegroundWindow` + `QueryFullProcessImageNameW`) and idle detection (`GetLastInputInfo`). Browser domains are obtained **only from the Zen WebExtension**, never guessed from window titles.
- VS Code extension (TypeScript) reporting focus/heartbeat/stop events.
- Zen Browser / Firefox WebExtension (MV2) reporting active-tab domain of the active non-private window to localhost only (domain only — no full URLs, no private windows, no history).
- Dashboard (Russian UI, Chart.js) with separate counters for Stepik, GitHub, VS Code and PowerShell.
- Telegram bot integration (optional) + 21:00 Europe/Berlin report scheduler.
- NVIDIA AI analysis adapter (optional, aggregated stats only).
- Windows scripts: `install.ps1`, `start.ps1` (with `-Restart` and `-NoBrowser`), `stop.ps1`, `uninstall.ps1`.

## Quick start
```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
powershell -ExecutionPolicy Bypass -File .\start.ps1
# Restart to load updated code:
powershell -ExecutionPolicy Bypass -File .\start.ps1 -Restart
# Stop:
powershell -ExecutionPolicy Bypass -File .\stop.ps1
```
Dashboard: http://127.0.0.1:8765

For the browser to contribute Stepik/GitHub time, load `zen-extension/manifest.json` in Zen Browser (see `zen-extension/README.md`).

Optional environment variables:
- `DEVTRACKER_DB` — path to SQLite database (default `~/.devtracker/devtracker.db`).
- `DEVTRACKER_MONITORS=false` — run backend as collector-only (disable local OS foreground/idle polling; events come from extensions/clients).

## Tests
```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
```

## Docs
- `ARCHITECTURE.md`
- `INSTALLATION.md`
- `PRIVACY.md`
- `API.md`
- `PROJECT_STATUS.md`

## Privacy
Local-only by default. No source code, no keystrokes, no passwords, no private browsing. External integrations (Telegram/NVIDIA) are optional and disabled until configured.
