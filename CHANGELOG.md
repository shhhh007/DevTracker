# DevTracker — CHANGELOG

## Session 4 — final security verification, build check and documentation (MVP)
- Added `tests/test_external_guard.py`: comprehensive verification that through a
  public HTTPS proxy/tunnel only `/miniapp/*`, `/api/miniapp/*` (verified
  Telegram `initData` HMAC + owner allowlist) and `/api/health` are reachable,
  while Dashboard, `/api/config`, `/api/intervals`, `/api/data/clear`,
  `/api/domain-project-rules`, `/api/miniapp-local/*`, `/docs` and
  `/openapi.json` return `403 {"detail": "external_access_forbidden"}`.
  No changes to endpoints or UI were required; the guard already enforced the
  allowlist.
- Verified build and test suite: `cd miniapp && npm ci && npm run build` (OK),
  `npm test` (39/39), `python -m pytest tests -q` (**280 passed, 0 failed**;
  ≥174 baseline).
- Updated `README.md`, `INSTALLATION.md`, `API.md`, `PROJECT_STATUS.md` and this
  changelog with:
  - the exact JSON contract of `GET /api/miniapp/day?date=YYYY-MM-DD`
    (`date`, `timezone`, `total_seconds`, `productive_seconds`,
    `other_seconds`, `by_app`, `by_domain`, `by_project`, `intervals` with
    `start`, `end`, `start_hm`, `end_hm`, `duration_seconds`, `app`, `domain`,
    `project`, `source`, `productive`);
  - CRUD for `domain_project_rules` across `/api/domain-project-rules`,
    `/api/miniapp/domain-project-rules` and
    `/api/miniapp-local/domain-project-rules`;
  - Mini App screens `#/days` and `#/day/YYYY-MM-DD`;
  - `MINIAPP_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, HTTPS tunnel and
    Menu Button setup in BotFather;
  - tunnel isolation rules and owner-only `initData` authentication.
- Explicitly moved **AI analysis and recommendations to a separate stage after
  MVP** (local-only adapter remains, not exposed through the tunnel/Mini App).

## Session 3 — Mini App `#/days` and `#/day/YYYY-MM-DD` screens (commit 933b355)
- `api.js`: `day(date)` → `GET /api/miniapp/day?date=YYYY-MM-DD` with `tma` auth.
- `app.js`: `days` / `day` routes, Monday–Sunday week fetch with shared per-day
  cache (`day:<date>`), week navigation and local day filters.
- `views.js`: `renderDays` (total/productive hours, has-data/no-data/error,
  today highlight) and `renderDayDetail` (hero totals, `by_app`/`by_domain`/
  `by_project`, timeline, filters with `__none__` sentinel, XSS escaping).
- `format.js`, `index.html`, `main.js`, `styles.css`, tests (+14 cases;
  `npm test` 39/39).

## Session 2 — unified Mini App day contract and backend rules (commit c716b4a)
- Unified `build_day` / `GET /api/miniapp/day?date=YYYY-MM-DD` JSON format for
  both backend and Mini App, with strict productive-source rules and bare
  hostname exposure only.
- Manual domain → project rules stored in `domain_project_rules`, applied
  dynamically to stats without rewriting `activity_sessions`.
- Local CRUD endpoints `/api/domain-project-rules` (and aliases) plus
  `/api/miniapp-local/domain-project-rules`; read-only
  `/api/miniapp/domain-project-rules`.

## Session 1 — initial project (commit 5319299)
- Local-first FastAPI backend, SQLite persistence, activity engine, productive
  source filtering, Dashboard, VS Code extension, Zen Browser WebExtension,
  Telegram bot and Windows install/start/stop scripts.
