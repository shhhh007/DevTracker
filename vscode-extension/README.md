# DevTracker — VS Code extension

Tracks active VS Code sessions and reports them to the local DevTracker backend.
Extension ID: `devtracker.devtracker-vscode`. This is separate from the Zen Browser extension (`zen-extension`).

## What it collects
- Project name: active workspace folder name (matching the active file in multi-root workspaces), falling back to the first workspace folder or `.code-workspace` file name. Returns `""` when no folder/workspace is open (never invents a name from a lone file).
- Workspace path (`workspace`): full filesystem path of the workspace folder (or `.code-workspace` file).
- Process (`process`): `Code.exe` on Windows.
- Programming language of the active editor (`languageId`).
- Focus/blur and heartbeat timestamps (domain names are not collected here).

## What it does NOT collect
- No source code, file contents or keystrokes
- No full file paths sent as `project` (only `workspace` path for context)
- No passwords or credentials
- No URLs or query strings

## Install (build VSIX and install into VS Code)
From project root (PowerShell):
```powershell
powershell -ExecutionPolicy Bypass -File .\install-vscode-extension.ps1
```
Or manually:
```powershell
cd vscode-extension
npm install
npm test
npm run package
code --install-extension .\devtracker-vscode.vsix --force
```
After installing while VS Code is open, run **Developer: Reload Window**.

Verify installation:
```powershell
code --list-extensions | findstr devtracker
```

## Development (Extension Development Host)
1. `cd vscode-extension`
2. `npm install`
3. `npm run compile`
4. Open this folder in VS Code and press `F5`.

## Status bar & error reporting
- `$(pulse) DevTracker` — active and delivering events (HTTP 2xx).
- `$(warning) DevTracker: ошибка` — last delivery failed (e.g. HTTP 403 wrong `apiToken`, HTTP 500, connection refused, timeout). `lastSentAt` is NOT updated on failures.
- Click the status bar item for current project and last error details.

## Settings
- `devtracker.enabled` (default `true`)
- `devtracker.backendUrl` (default `http://127.0.0.1:8765`)
- `devtracker.apiToken` (must match backend `LOCAL_API_TOKEN`, default `devtracker-local-token`)
- `devtracker.heartbeatSeconds` (default `30`, minimum `10`)
