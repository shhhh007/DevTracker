# DevTracker — PRIVACY

DevTracker is local-first. The default configuration does not send your activity data to external services.

## Data collected locally
- VS Code: workspace/project name, active editor language, focus/blur timestamps, session durations.
- Browser (Zen/Firefox extension): active tab domain (only for domains you explicitly allow), tab switch/focus timestamps, session durations.
- Windows: foreground app name/class for classification (VS Code / browser / other), idle state from GetLastInputInfo.

## Data NOT collected
- No source code.
- No keystrokes.
- No file contents.
- No passwords or credentials.
- No form contents.
- No private/incognito browsing.
- No full browsing history. Only allowed learning domains are tracked; full URLs are not required to be stored.

## Storage
- All activity data is stored locally in a SQLite database (default: `%USERPROFILE%\.devtracker\devtracker.db`, configurable via `DEVTRACKER_DB`).
- Configuration secrets (Telegram token/chat id, NVIDIA API key) are stored in local `.env` or local DB config table; never hardcoded.

## Network
- Backend listens on `127.0.0.1` only.
- Local API requires `X-API-Key` for event/config mutations.
- External requests happen only when you explicitly enable them:
  - Telegram Bot API (if token/chat id configured) for reports/commands.
  - NVIDIA API (if API key configured) for AI analysis. Only aggregated statistics are sent.

## Controls
- Tracking can be disabled in VS Code extension settings and in the Zen extension popup/options.
- You can delete allowed domains in the dashboard.
- You can stop the service (`stop.ps1`) and uninstall autostart (`uninstall.ps1`).
- You can delete local data by removing the SQLite DB file and the `.devtracker` folder.
