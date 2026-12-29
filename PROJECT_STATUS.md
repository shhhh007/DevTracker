# DevTracker — PROJECT STATUS

## Current state (verified by running tests)
- Backend core (config, events, engine, idle monitor, Windows API wrapper, DB/models): **implemented**.
- Stats aggregation: **implemented** (`backend/devtracker/stats.py`, `reporting.py`).
- API (health, config, events, stats, websites, reports, Telegram test, AI analyze): **implemented**.
- VS Code extension source + TypeScript build: **implemented and compiled** (`out/extension.js` exists).
- Zen Browser extension (MV2 WebExtension, local-only): **implemented** (manifest/background/options/popup).
- Dashboard (Russian UI, Chart.js, real API calls): **implemented** (static files served by backend).
- Telegram integration (optional, config-gated): **implemented** (send/test/scheduler). Not live-tested without real token.
- NVIDIA AI integration (optional, config-gated): **implemented** (adapter). Not live-tested without real key.
- Windows install/start/stop/uninstall scripts: **implemented** (PowerShell). Scheduled-task registration requires Windows logon context to fully validate.

## Tests
- Command: `.\.venv\Scripts\python.exe -m pytest tests -q`
- Result: **32 passed, 1 warning** (StarletteDeprecationWarning from fastapi testclient; non-fatal).
- Coverage by module: activity/engine, config, events, db, idle monitor, API, windows_api (non-Windows branch), stats, vscode client, zen client.

## Verified manually during implementation
- `python -m compileall backend` passes.
- `vscode-extension`: `npm install` + `npx tsc -p .` produces `out/extension.js`.
- Backend imports and app construction succeed.

## Not fully end-to-end verified (environment / external dependency limits)
- Real Windows GetLastInputInfo foreground tracking loop against live desktop (requires running on Windows session with GUI; code path implemented and unit-safe).
- Real VS Code extension running inside VS Code Extension Host (compiled; requires VS Code UI session to smoke-test).
- Real Zen Browser temporary add-on loading (manifest/JS present; requires browser UI).
- Telegram actual message delivery (needs real bot token/chat id).
- NVIDIA actual API call (needs real API key and network access).
- Windows Task Scheduler logon trigger execution (script registers task; needs real logon/reboot to confirm).

## Known issues / limitations
- Zen Browser/Firefox temporary add-ons are removed on browser close (platform limitation). Permanent install requires signing.
- Full "not counted when window not active" relies on extension focus events + backend idle detection; backend also classifies only by reported app name.
- Dashboard is served by the same FastAPI process; CORS is limited to localhost/null.
- No Alembic migrations; schema is created via SQLAlchemy `create_all` (suitable for local first-run).
- StarletteDeprecationWarning from TestClient; tests still pass.
- AI/Telegram failures are handled gracefully but depend on external services/credentials.

## Next sensible improvements
- Add DB migration/versioning (Alembic) for schema upgrades.
- Add integration smoke test that runs uvicorn and posts events end-to-end.
- Add packaging (VSIX) CI script and signed XPI instructions.
- Add explicit "delete my data" button in dashboard (API exists partially via DB; needs endpoint + UI confirmation).
