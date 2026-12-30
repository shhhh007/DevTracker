# DevTracker

Local-first personal tracker for programming/learning activity on Windows, with an
optional Telegram Mini App for viewing your own statistics from a phone.

## What is implemented (MVP)
- Python FastAPI backend (`127.0.0.1:8765`) with SQLite storage (closed intervals and periodic 5s checkpoints of open intervals persisted to `activity_sessions` and restored on restart).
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
- Manual **domain → project rules** (`domain_project_rules` table) applied dynamically to all stats; no rewriting of stored intervals.
- Telegram bot integration (optional) + 21:00 Europe/Berlin report scheduler.
- Telegram Mini App (Vite build served at `/miniapp`) with owner-only initData-protected JSON API, `#/days` week strip and `#/day/YYYY-MM-DD` day detail screen.
- Windows scripts: `install.ps1`, `start.ps1` (with `-Restart` and `-NoBrowser`), `stop.ps1`, `uninstall.ps1`.

## Deferred beyond MVP
- **AI analysis and recommendations are a separate later stage**, not part of MVP. The optional local NVIDIA adapter (`POST /api/ai/analyze`) is not exposed through the public tunnel or the Mini App.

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

Build the Mini App before exposing it through the tunnel:
```powershell
cd miniapp
npm ci
npm run build
```

### Environment variables
- `DEVTRACKER_DB` — path to SQLite database (default `~/.devtracker/devtracker.db`).
- `DEVTRACKER_MONITORS=false` — run backend as collector-only (disable local OS foreground/idle polling; events come from extensions/clients).
- `TELEGRAM_BOT_TOKEN` — bot token from @BotFather; required to verify Mini App `initData` HMAC.
- `TELEGRAM_CHAT_ID` — owner's **private** chat/user ID; only this user (plus optional `MINIAPP_ALLOWED_USER_IDS`) may access `/api/miniapp/*`.
- `MINIAPP_URL` — public HTTPS URL of the Mini App, e.g. `https://<your-tunnel-domain>/miniapp/`; used by `/start` and the Telegram Menu Button.
- `MINIAPP_AUTH_TTL_SECONDS` — max age of `initData.auth_date` (default `86400`).

See `INSTALLATION.md` for HTTPS tunnel + BotFather Menu Button setup.

## Mini App API contract: `GET /api/miniapp/day?date=YYYY-MM-DD`

Requires `Authorization: tma <initData>` (HMAC-SHA256 verified against `TELEGRAM_BOT_TOKEN`) and owner `user.id`. Full documentation is in `API.md`. Exact JSON shape:

```json
{
  "date": "YYYY-MM-DD",
  "timezone": "Europe/Berlin",
  "total_seconds": 0,
  "productive_seconds": 0,
  "other_seconds": 0,
  "by_app": [{ "app": "", "total_seconds": 0 }],
  "by_domain": [{ "domain": "", "total_seconds": 0 }],
  "by_project": [{ "project": "", "total_seconds": 0 }],
  "intervals": [
    {
      "start": 0,
      "end": 0,
      "start_hm": "HH:MM",
      "end_hm": "HH:MM",
      "duration_seconds": 0,
      "app": "",
      "domain": "",
      "project": "",
      "source": "vscode|powershell|stepik|github|null",
      "productive": true
    }
  ]
}
```

`total_seconds` covers all tracked activity; `productive_seconds` counts only the four productive sources (`source != null`); `other_seconds = total_seconds - productive_seconds`. All times are local to `Europe/Berlin`; `start`/`end` are Unix seconds and `start_hm`/`end_hm` are `HH:MM`. Only bare hostnames are exposed.

## Mini App screens `#/days` and `#/day/YYYY-MM-DD`
- **`#/days`** — Monday–Sunday week strip of 7 day cells (each backed by `GET /api/miniapp/day?date=YYYY-MM-DD`, cached per `day:<date>`), showing total and productive hours per day, today highlight, `has-data` / `no-data` / `error` states, buttons for previous/next/current week (next disabled on the current week). Tapping a day opens `#/day/YYYY-MM-DD`.
- **`#/day/YYYY-MM-DD`** — day detail: hero totals (`total_seconds`, `productive_seconds`, `other_seconds` and productive share), `by_app` / `by_domain` / `by_project` breakdowns, timeline of `intervals` (`start_hm`–`end_hm`, source icon, app/domain/project, productive flag), and local filters by application, site and project (with `__none__` sentinel for empty values, «Сбросить фильтры» button, back to `#/days`).

## Tunnel security
`backend/api/external_guard.py` blocks every non-Mini-App route on proxied/external requests with `403 {"detail": "external_access_forbidden"}`. Through the HTTPS tunnel only `/miniapp/*`, `/api/miniapp/*` (initData + owner check) and `/api/health` are reachable; the Dashboard, `/api/config`, `/api/intervals`, `/api/data/clear`, `/api/domain-project-rules`, `/api/miniapp-local/*`, `/docs` and `/openapi.json` all return 403.

Domain → project rule CRUD is local-only on `/api/domain-project-rules` and `/api/miniapp-local/domain-project-rules`; `/api/miniapp/domain-project-rules` is a read-only owner-authenticated view.

## Tests
```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
cd miniapp; npm ci; npm test; npm run build
```

## Docs
- `ARCHITECTURE.md`
- `INSTALLATION.md`
- `PRIVACY.md`
- `API.md`
- `PROJECT_STATUS.md`
- `CHANGELOG.md`

## Privacy
Local-only by default. No source code, no keystrokes, no passwords, no private browsing. External integrations (Telegram/NVIDIA) are optional and disabled until configured. Through a tunnel, only the authenticated owner's own Mini App data is reachable.
