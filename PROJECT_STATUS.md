# DevTracker — PROJECT STATUS

## Current state (MVP, verified by running tests)
- Backend core (config, events, engine, idle monitor, Windows API wrapper, DB/models): **implemented**.
- Stats aggregation: **implemented** (`backend/devtracker/stats.py`, `reporting.py`, `miniapp_stats.py`).
- Local API (health, config, events, intervals, stats, domain-project-rules, websites, reports, Telegram test, data clear): **implemented**.
- Manual **domain → project rules** (`domain_project_rules` table, normalization, dynamic stats-time application): **implemented**; CRUD on `/api/domain-project-rules` and `/api/miniapp-local/domain-project-rules`, read-only `GET /api/miniapp/domain-project-rules`.
- Tunnel security (`backend/api/external_guard.py`): **implemented and covered by tests** — proxied/external requests reach only `/miniapp/*`, `/api/miniapp/*` (initData HMAC + owner allowlist) and `/api/health`; Dashboard and all local API return `403 {"detail": "external_access_forbidden"}`.
- VS Code extension source + TypeScript build: **implemented and compiled** (`out/extension.js` exists).
- Zen Browser extension (MV2 WebExtension, local-only): **implemented** (manifest/background/options/popup).
- Dashboard (Russian UI, Chart.js, real API calls): **implemented** (static files served by backend at `/`).
- Telegram bot integration (optional, config-gated): **implemented** (commands, send/test, 21:00 Europe/Berlin scheduler, `/start` Web App button, `setChatMenuButton`).
- Telegram Mini App (`miniapp/`, Vite build served at `/miniapp`): **implemented** — HMAC-verified owner-only `/api/miniapp/*` API, unified `GET /api/miniapp/day?date=YYYY-MM-DD`, and screens `#/days` (Monday–Sunday week strip) and `#/day/YYYY-MM-DD` (detail with breakdowns, timeline and app/site/project filters).
- Windows install/start/stop/uninstall scripts: **implemented** (PowerShell). Scheduled-task registration requires Windows logon context to fully validate.

## Exact JSON contract for `GET /api/miniapp/day?date=YYYY-MM-DD`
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
See `API.md` for field semantics, auth, error codes and domain → project rule CRUD.

## Tests (final verification)
- `cd miniapp && npm ci && npm run build` — **OK** (Vite build produced `dist/`).
- `cd miniapp && npm test` — **39/39 passed**.
- `python -m pytest tests -q` — **280 passed, 0 failed** (1 non-fatal `StarletteDeprecationWarning` from FastAPI TestClient); baseline before tunnel security tests was 174 passed.
- Coverage: activity/engine, config, events, DB, idle monitor, local API, stats, projects/domains rules, Mini App builders and HTTP surface, Telegram integration, VS Code/Zen clients, and `tests/test_external_guard.py` (proxy header classification, exact allowlist, 403 on Dashboard/local API, initData HMAC/owner checks, path traversal, loopback unaffected).

## Verified manually during implementation
- `python -m compileall backend` passes.
- `vscode-extension`: `npm install` + `npx tsc -p .` produces `out/extension.js`.
- Backend imports and app construction succeed.
- Live `TestClient` probe of proxied requests: `/`, `/api/config`, `/api/intervals`, `/api/data/clear`, `/api/domain-project-rules`, `/api/miniapp-local/*`, `/docs`, `/openapi.json` → 403; `/api/health` → 200; `/miniapp/` → 200; `/api/miniapp/day` with valid owner initData → 200, with non-owner → 403 `user_not_allowed`, without initData → 401.

## Not fully end-to-end verified (environment / external dependency limits)
- Real Windows GetLastInputInfo foreground tracking loop against live desktop (requires running on Windows session with GUI; code path implemented and unit-safe).
- Real VS Code extension running inside VS Code Extension Host (compiled; requires VS Code UI session to smoke-test).
- Real Zen Browser temporary add-on loading (manifest/JS present; requires browser UI).
- Telegram actual message delivery / `setChatMenuButton` call (needs real bot token/chat id).
- Real HTTPS tunnel + Telegram client opening the Mini App end-to-end (needs tunnel process and Telegram app).
- Windows Task Scheduler logon trigger execution (script registers task; needs real logon/reboot to confirm).

## Known issues / limitations
- Zen Browser/Firefox temporary add-ons are removed on browser close (platform limitation). Permanent install requires signing.
- Full "not counted when window not active" relies on extension focus events + backend idle detection.
- Dashboard is local-only by design; through a tunnel `external_guard` blocks it with 403.
- No Alembic migrations; schema is created via SQLAlchemy `create_all` (suitable for local first-run).
- StarletteDeprecationWarning from TestClient; tests still pass.
- Telegram failures are handled gracefully but depend on external credentials/network.

## Deferred beyond MVP (separate stage)
- **AI analysis and recommendations** are moved to a separate post-MVP stage. The optional local NVIDIA adapter (`POST /api/ai/analyze`) is local-only and is not exposed via the tunnel or the Mini App; recommendations generation is not part of MVP.

## Next sensible improvements
- Implement the post-MVP AI analysis / recommendations stage (aggregated stats only, opt-in).
- Add DB migration/versioning (Alembic) for schema upgrades.
- Add integration smoke test that runs uvicorn and posts events end-to-end.
- Add packaging (VSIX) CI script and signed XPI instructions.
