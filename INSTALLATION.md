# DevTracker — INSTALLATION

## Requirements
- Windows 11 (target). The backend also runs on other platforms for development, but Windows-specific idle detection uses Windows APIs.
- Python 3.12+ (3.14 tested). No admin privileges required.
- Node.js 20+ (only needed to build the VS Code extension).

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

## Telegram setup (optional)
1. Create a bot with @BotFather and copy the token.
2. Get your chat ID (e.g. via @userinfobot).
3. Set in `.env` or in Dashboard → Settings:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
4. Save and use "Проверить Telegram" in the dashboard.

Reports are scheduled at 21:00 Europe/Berlin (daily; weekly on Sunday).

## NVIDIA AI setup (optional)
1. Create an NVIDIA API key (NVIDIA NIM / integrate.api.nvidia.com).
2. Set `NVIDIA_API_KEY` in `.env` or in Dashboard → Settings.
3. Use Dashboard → AI-анализ → "Сформировать анализ".

Only aggregated statistics are sent (totals, project names, domain names, day counts). No source code, passwords, or page contents.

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
