# DevTracker — INSTALLATION

## Requirements
- Windows 11 (target). The backend also runs on other platforms for development, but Windows-specific idle detection uses Windows APIs.
- Python 3.12+ (3.14 tested). No admin privileges required.
- Node.js 20+ (needed to build the VS Code extension and the Telegram Mini App).

## Quick install (Windows)
1. Open PowerShell in the project folder `C:\Users\borde\DevTracker`.
2. Run:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```
3. Start:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start.ps1
   ```
4. Open the dashboard: http://127.0.0.1:8765

`install.ps1` will:
- create a local virtual environment in `.venv`
- install Python dependencies from `backend/requirements.txt`
- create `.env` from `.env.example` if missing
- register a Windows Scheduled Task named `DevTracker` for the current user (runs on logon)
- build and install the VS Code extension (`devtracker.devtracker-vscode`) via VSIX, if Node/npm and VS Code CLI are available (use `-SkipVSCodeExtension` to skip)

## Manual install
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
copy .env.example .env
```

Run backend:
```powershell
cd backend
..\ .venv\Scripts\python.exe -m uvicorn devtracker.main:app --host 127.0.0.1 --port 8765
```
(Or from root: `.\.venv\Scripts\python.exe -m uvicorn devtracker.main:app --host 127.0.0.1 --port 8765` with working dir `backend`.)

## VS Code extension
Automatic build + VSIX packaging + installation into Visual Studio Code:
```powershell
powershell -ExecutionPolicy Bypass -File .\install-vscode-extension.ps1
```
This installs extension ID `devtracker.devtracker-vscode` (check with `code --list-extensions`).
It is **not** the Zen Browser WebExtension (`zen-extension`) — both are separate and used together.

If VS Code is already running, run **Developer: Reload Window** (or restart VS Code) so the newly installed extension activates.

Manual build / development options:
```powershell
cd vscode-extension
npm install
npm test          # compile + unit tests for project/workspace resolution
npm run package   # produces devtracker-vscode.vsix
code --install-extension .\devtracker-vscode.vsix --force
```
Alternatively, open `vscode-extension` in VS Code and press `F5` to run an Extension Development Host (temporary, only lasts while that debug window is open).

Configure in VS Code settings: `devtracker.backendUrl` (default `http://127.0.0.1:8765`), `devtracker.apiToken` (must match backend `LOCAL_API_TOKEN`, default `devtracker-local-token`), `devtracker.heartbeatSeconds` (default 30).
Note: opening VS Code without a workspace folder (a lone file or empty window) reports `project: ""` (grouped as «Без проекта»); when the extension is active, its project name always takes priority over window-title fallback.

## Zen Browser / Firefox extension
1. Open `about:debugging#/runtime/this-firefox`.
2. Click **Load Temporary Add-on...**
3. Select `zen-extension/manifest.json`.
4. Open extension options and configure allowed learning domains.

Note: temporary add-ons are removed when the browser closes (Firefox/Zen limitation). For permanent install the extension must be signed/packaged.

## Telegram + Mini App setup (owner-only)

The Mini App is a static Vite build served by the backend at `/miniapp`; its data
comes from `/api/miniapp/*`, protected by Telegram `initData` HMAC and an owner
allowlist. No bot token exists in the client.

### 1. Telegram bot and owner identity
1. Create a bot with @BotFather and copy the token.
2. Get your own **private** chat/user ID (e.g. via @userinfobot). A private chat's
   `chat.id` equals your `user.id`; group/channel IDs are rejected.
3. Set in `.env` (or via Dashboard → Settings):
   - `TELEGRAM_BOT_TOKEN=<bot token from BotFather>`
   - `TELEGRAM_CHAT_ID=<your numeric private user id>`
   - `MINIAPP_URL=https://<your-tunnel-domain>/miniapp/`
   - optional `MINIAPP_ALLOWED_USER_IDS=123456,789012` (additional verified user IDs)
   - optional `MINIAPP_AUTH_TTL_SECONDS=86400` (initData max age, default 24h)
4. Save and use «Проверить Telegram» in the dashboard. Restart the backend after
   editing `.env`.

`MINIAPP_URL` must be a valid public **HTTPS** URL without credentials,
path/query secrets, control characters or whitespace; otherwise the `/start`
button and Menu Button are not created.

### 2. Build the Mini App
```powershell
cd miniapp
npm ci
npm test
npm run build
```
The backend picks up `miniapp/dist` on startup; restart the backend after building.

### 3. HTTPS tunnel (cloudflared / ngrok / Tailscale)
Telegram requires HTTPS for Web Apps. Keep the backend bound to `127.0.0.1` and
publish only port 8765 via a tunnel, for example:

```powershell
# cloudflared quick tunnel (prints https://<name>.trycloudflare.com)
cloudflared tunnel --url http://127.0.0.1:8765

# or ngrok
ngrok http 127.0.0.1:8765
```

Set `MINIAPP_URL` to `https://<your-tunnel-domain>/miniapp/` (trailing slash
recommended), restart the backend, and open that URL once to confirm the Mini App
shell loads and `/api/health` returns `{"status":"ok"}`.

**Tunnel isolation**: `backend/api/external_guard.py` allows through a proxy/tunnel
ONLY `/miniapp/*`, `/api/miniapp/*` (verified initData + owner check) and
`/api/health`. The Dashboard (`/`), `/api/config`, `/api/intervals`,
`/api/data/clear`, `/api/domain-project-rules`, `/api/miniapp-local/*`, `/docs`
and `/openapi.json` return `403 {"detail": "external_access_forbidden"}`.
Local requests from `127.0.0.1` without proxy headers are unaffected.

### 4. Menu Button in BotFather
1. Open @BotFather → `/mybots` → select your bot → **Bot Settings** → **Menu Button** → **Configure Menu Button**.
   (Equivalent command: `/setmenubutton`.)
2. Send the public HTTPS Mini App URL, e.g. `https://<your-tunnel-domain>/miniapp/`.
3. Set the button text to `DevTracker`.
4. Alternatively (or additionally), with `MINIAPP_URL` and `TELEGRAM_BOT_TOKEN`
   configured, call locally:
   ```powershell
   # From 127.0.0.1 only (never reachable via tunnel):
   Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/miniapp-local/setup-menu
   ```
   This calls Telegram `setChatMenuButton` with `{"type":"web_app","text":"DevTracker"}`
   and sends an inline «📱 Открыть DevTracker» button with `/start`. Use
   `{"clear": true}` to reset the Menu Button to standard commands.

### 5. Mini App data and screens
- `GET /api/miniapp/day?date=YYYY-MM-DD` returns the exact day JSON contract
  documented in `API.md` (`date`, `timezone`, `total_seconds`,
  `productive_seconds`, `other_seconds`, `by_app`, `by_domain`, `by_project`,
  `intervals` with `start`, `end`, `start_hm`, `end_hm`, `duration_seconds`,
  `app`, `domain`, `project`, `source`, `productive`).
- `#/days` — Monday–Sunday week strip (total + productive hours per day,
  today highlight, has-data/no-data/error states, week navigation).
- `#/day/YYYY-MM-DD` — day detail (hero totals, `by_app` / `by_domain` /
  `by_project`, interactive timeline, local app/site/project filters).

### 6. Manual domain → project rules (local only)
Rules map a browser hostname to a project label and are applied dynamically to
all stats. Manage them locally via `/api/domain-project-rules` or
`/api/miniapp-local/domain-project-rules` (`GET`/`POST`/`PUT`/`DELETE`); the
Mini App has a read-only `GET /api/miniapp/domain-project-rules` for the owner.
Exact request/response JSON is documented in `API.md`.

Reports are scheduled at 21:00 Europe/Berlin (daily; weekly on Sunday).

## AI analysis — separate stage after MVP
AI analysis and recommendations are **not** part of MVP and are deferred to a
later phase. The optional NVIDIA adapter remains local-only (`POST /api/ai/analyze`)
and is never exposed through the tunnel or the Mini App.

## Stop / uninstall
```powershell
powershell -ExecutionPolicy Bypass -File .\stop.ps1
powershell -ExecutionPolicy Bypass -File .\uninstall.ps1
```
Uninstall removes the scheduled task but keeps project files and local data.

## Troubleshooting
- **Backend not starting**: check `logs/backend.err.log`.
- **Port in use**: change `BACKEND_PORT` in `.env`.
- **No data in dashboard**: confirm extensions are installed (`code --list-extensions` shows `devtracker.devtracker-vscode`) and `LOCAL_API_TOKEN` matches. Check the DevTracker status bar item in VS Code: `$(warning) DevTracker: ошибка` means HTTP/network errors (hover for details).
- **Windows idle detection**: works only on Windows; on other OS the idle API returns `None` and the monitor is harmless.
- **Telegram not sending**: verify token/chat id and that the bot can message the chat.
- **Mini App says «Сессия истекла» / «Не удалось подтвердить вход»**: reopen the Mini App from the bot button; verify `TELEGRAM_BOT_TOKEN` matches BotFather and `TELEGRAM_CHAT_ID` is your numeric private user ID.
- **Mini App says «Бот не настроен на сервере» (503)**: set `TELEGRAM_BOT_TOKEN` and restart the backend.
- **403 `{"detail": "external_access_forbidden"}` when opening Dashboard through the tunnel**: expected — the Dashboard is local-only; use the Mini App URL under `/miniapp/`.
