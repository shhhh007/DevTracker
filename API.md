# DevTracker — API

## Base URLs

| Access | Base URL | Scope |
| --- | --- | --- |
| Local loopback (Dashboard, extensions, setup) | `http://127.0.0.1:8765` | Dashboard + all local API + Mini App API + `/api/health` |
| Public HTTPS tunnel / reverse proxy (Telegram Mini App) | `https://<your-tunnel-domain>` | **Only** `/miniapp/*`, `/api/miniapp/*` and `/api/health` |

The backend always binds to `127.0.0.1` (`BACKEND_HOST`); publishing is done by an
external HTTPS tunnel that forwards to `127.0.0.1:8765`.

## Security model (tunnel / reverse proxy)

`backend/api/external_guard.py` inspects standard proxy headers
(`X-Forwarded-For`, `X-Forwarded-Host`, `X-Forwarded-Proto`, `X-Real-IP`,
`Forwarded`, `CF-Connecting-IP`, `CF-Ray`, `Ngrok-*`, `Tailscale-*`, …),
the `Host` header, and the socket peer. Requests classified as external/proxied
are allowed **only** on these exact paths:

- `/miniapp` and `/miniapp/*` — static Mini App build (HTML/JS/CSS, no data);
- `/api/miniapp/*` — every endpoint requires verified Telegram `initData`;
- `/api/health` — static liveness probe `{"status": "ok"}`.

Everything else returns **403**:

```json
{ "detail": "external_access_forbidden" }
```

with `Cache-Control: no-store`. This includes the Dashboard (`/`), `/docs`,
`/redoc`, `/openapi.json`, `/api/config`, `/api/status`, `/api/intervals`,
`/api/event`, `/api/data/clear`, `/api/stats/*`, `/api/websites`,
`/api/report/*`, `/api/domain-project-rules` (and aliases),
`/api/telegram/test`, `/api/ai/analyze`, `/api/miniapp-local/*`, and any path
traversal attempt. Local loopback requests without proxy headers are unaffected.

Local-only endpoints additionally check `auth.is_local_request()` (socket peer
in `127.0.0.1`, `localhost`, `::1` or `testclient`, with no proxy headers);
`POST /api/event` additionally requires `X-API-Key` matching `LOCAL_API_TOKEN`
(default `devtracker-local-token`).

### Mini App authentication (`/api/miniapp/*`)

Every `/api/miniapp/*` data endpoint goes through
`Depends(get_miniapp_context)` (`backend/api/miniapp_auth.py`):

1. `initData` is read **only** from the `Authorization: tma <initData>` header
   (fallback: `X-Telegram-Init-Data`). Query/body `user_id` is never trusted.
2. HMAC-SHA256 signature is verified using
   `secret_key = HMAC_SHA256("WebAppData", TELEGRAM_BOT_TOKEN)` and the sorted
   `key=value` data-check-string; `auth_date` must be within
   `MINIAPP_AUTH_TTL_SECONDS` (default `86400`) with 60 s clock skew.
3. The verified `user.id` must be in the owner allowlist: positive
   `TELEGRAM_CHAT_ID` (private chat id == user id) plus optional
   `MINIAPP_ALLOWED_USER_IDS` (comma-separated). Group/chat IDs are rejected.
4. Responses carry `Cache-Control: no-store` and `Vary: Authorization`.

Error codes (machine-readable, never echo user input or secrets):

| Status | `detail` | Meaning |
| --- | --- | --- |
| 401 | `missing_init_data`, `invalid_signature`, `expired_auth_date`, … | initData absent, forged or expired |
| 403 | `user_not_allowed` | valid signature, but user is not the owner |
| 403 | `external_access_forbidden` | non-allowlisted path through a proxy/tunnel |
| 503 | `miniapp_not_configured` | `TELEGRAM_BOT_TOKEN` missing on server |
| 400 | `invalid_date`, `invalid_period`, `invalid_group`, `invalid_date_range`, `project_name_required`, `invalid_domain`, `invalid_project`, `invalid_domain_project_rules` | safe validation errors |

## Public health

`GET /api/health` → `{ "status": "ok" }` (allowed through the tunnel without auth).

## Mini App: `GET /api/miniapp/day?date=YYYY-MM-DD`

Returns **all** tracked activity for one local day (`Europe/Berlin`), both
productive and other. `date` is an ISO `YYYY-MM-DD` date; when omitted, today
in `Europe/Berlin` is used (`day=YYYY-MM-DD` is accepted as an alias).
Intervals crossing Berlin midnight are clipped to the requested day. Invalid
dates return `400 {"detail": "invalid_date"}`.

Exact JSON contract (all keys are always present, including empty arrays):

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

Field semantics:

- `date` — requested local ISO date (`YYYY-MM-DD`); `timezone` — always `"Europe/Berlin"`.
- `total_seconds` — sum of all tracked interval durations (float seconds);
  `productive_seconds` — sum of intervals with `productive: true`;
  `other_seconds` = `total_seconds - productive_seconds`.
- `by_app`, `by_domain`, `by_project` — arrays sorted by descending
  `total_seconds`, then ascending label; `sum(total_seconds)` in `by_app` and
  `by_project` equals `total_seconds`, and `by_domain` covers browser intervals
  only (bare hostnames, no URLs/paths/queries). In `by_project`, intervals
  without a known project are grouped under `"Без проекта"`; in `intervals`,
  `project` stays `""` for those intervals.
- `intervals` — sorted by `start`; `start`/`end` are Unix epoch floats,
  `start_hm`/`end_hm` are `HH:MM` in `Europe/Berlin`,
  `duration_seconds` = `end - start`; `app`, `domain`, `project` are strings
  (empty string when unknown; legacy URL-valued `app` labels are reduced to
  bare hostname). `source` is one of `"vscode"`, `"powershell"`, `"stepik"`,
  `"github"` or `null`; `productive` is `true` **iff** `source` is not `null`.
  Productive time counts only those four sources (`stepik.org` / `github.com`
  plus real subdomains, VS Code, Windows PowerShell); YouTube/ChatGPT/etc.
  appear with `productive: false` and contribute to `total_seconds` /
  `other_seconds` and the breakdowns.
- Manual domain → project rules are applied dynamically on copies of the
  intervals: explicit VS Code/extension project > matching rule > `""`
  (displayed as «Без проекта» in the Mini App). Stored `activity_sessions`
  rows are never rewritten.

Example (non-empty day):

```json
{
  "date": "2026-01-15",
  "timezone": "Europe/Berlin",
  "total_seconds": 5400.0,
  "productive_seconds": 3600.0,
  "other_seconds": 1800.0,
  "by_app": [
    { "app": "Code", "total_seconds": 3600.0 },
    { "app": "Zen Browser", "total_seconds": 1800.0 }
  ],
  "by_domain": [{ "domain": "youtube.com", "total_seconds": 1800.0 }],
  "by_project": [
    { "project": "DevTracker", "total_seconds": 3600.0 },
    { "project": "Без проекта", "total_seconds": 1800.0 }
  ],
  "intervals": [
    {
      "start": 1768460400.0,
      "end": 1768464000.0,
      "start_hm": "09:00",
      "end_hm": "10:00",
      "duration_seconds": 3600.0,
      "app": "Code",
      "domain": "",
      "project": "DevTracker",
      "source": "vscode",
      "productive": true
    },
    {
      "start": 1768464000.0,
      "end": 1768465800.0,
      "start_hm": "10:00",
      "end_hm": "10:30",
      "duration_seconds": 1800.0,
      "app": "Zen Browser",
      "domain": "youtube.com",
      "project": "",
      "source": null,
      "productive": false
    }
  ]
}
```

### Other `/api/miniapp/*` endpoints (initData + owner required)

- `GET /api/miniapp/auth` — `{ "ok": true, "user": {...}, "timezone": "Europe/Berlin", "server_time": "...", "version": "1.0.0" }`.
- `GET /api/miniapp/home` — today's totals, hourly breakdown, live snapshot.
- `GET /api/miniapp/stats?period=7d&group=day|week` — period stats.
- `GET /api/miniapp/projects`, `GET /api/miniapp/project?name=...` — project totals/detail.
- `GET /api/miniapp/productivity?period=7d` — productive breakdown by source.
- `GET /api/miniapp/reports?date=...&week_end=...` — daily/weekly presets.
- `GET /api/miniapp/compare?start1=...&end1=...&start2=...&end2=...` — period comparison.
- `GET /api/miniapp/settings` — settings info (no secrets).
- `GET /api/miniapp/domain-project-rules` — read-only list `{"rules": [...]}` (see below).

## Domain → project rules CRUD

Rules map a browser hostname to a project label used in all stats (including
`GET /api/miniapp/day`). They are stored in the dedicated
`domain_project_rules` SQLite table, never in `activity_sessions`; changing a
rule immediately re-attributes both old and new history on the next stats call.

Exact rule object:

```json
{ "domain": "github.com", "project": "DevTracker", "enabled": true }
```

Normalization: `domain` is reduced to a bare lowercase hostname (URLs,
`*.` prefix and trailing dot are stripped; exact host and real subdomains
match, lookalikes like `notgithub.com` never match); `project` is trimmed and
bounded to 255 chars; rules are sorted by domain, later entries win on
duplicates. Invalid input returns `400` with a generic detail
(`invalid_domain`, `invalid_project` or `invalid_domain_project_rules`) that
never echoes submitted values.

### 1. Local primary API — `/api/domain-project-rules` (loopback only, never via tunnel)

Aliases: `/api/domain_project_rules`, `/api/project-domains`.

| Method | Request | Response |
| --- | --- | --- |
| `GET` | — | `{ "rules": [{ "domain": "", "project": "", "enabled": true }] }` |
| `POST` | `{ "domain": "github.com", "project": "DevTracker", "enabled": true }` (aliases `host`/`name`) → upsert one rule; or `{"rules": [...]}` → replace all | Upsert: `{ "ok": true, "rule": {...}, "rules": [...] }`; replace: `{ "ok": true, "rules": [...] }` |
| `PUT` | `{ "rules": [...] }`, bare list, mapping `{domain: project}` or a single rule → replace all | `{ "ok": true, "rules": [...] }` |
| `DELETE` | `/api/domain-project-rules/{domain}` | `{ "ok": true, "domain": "github.com", "deleted": true }` |

Rules can also be set through `POST /api/config` with
`{"domain_project_rules": [...]}` (or alias `domain_rules`).

### 2. Local Mini App setup API — `/api/miniapp-local/domain-project-rules` (loopback only, never via tunnel)

Mirrors the primary local CRUD with the same rule shape and error codes:

- `GET` → `{ "rules": [...] }`
- `POST` → upsert one rule (`{"domain", "project", "enabled"}`) or replace all (`{"rules": [...]}`); returns `{ "ok": true, "rule": {...}, "rules": [...] }` or `{ "ok": true, "rules": [...] }`
- `PUT` → replace all; returns `{ "ok": true, "rules": [...] }`
- `DELETE /api/miniapp-local/domain-project-rules/{domain}` → `{ "ok": true, "domain": "github.com", "deleted": true }`

Local-only setup endpoints in the same family:
`GET /api/miniapp-local/status` (Mini App URL / auth status, no secrets) and
`POST /api/miniapp-local/setup-menu` (calls `setChatMenuButton` for the
configured HTTPS `MINIAPP_URL`; `{"clear": true}` resets the menu button).

### 3. Public read-only view — `GET /api/miniapp/domain-project-rules` (initData + owner)

Returns `{ "rules": [{ "domain": "", "project": "", "enabled": true }] }`.
There is **no** public write endpoint for rules: creation/updating/deletion is
local-only (sections 1–2).

## Local API (loopback only, blocked through tunnel)

### Config
`GET /api/config` → public-safe config (no secrets; only configured flags),
including `miniapp_url`, `miniapp_configured` and `domain_project_rules`.

`POST /api/config` (local only)
```json
{
  "tracking_enabled": true,
  "idle_timeout_seconds": 600,
  "daily_goal_hours": 2,
  "telegram_bot_token": "...",
  "telegram_chat_id": "...",
  "miniapp_url": "https://<your-tunnel-domain>/miniapp/",
  "nvidia_api_key": "...",
  "domain_project_rules": [{ "domain": "github.com", "project": "DevTracker", "enabled": true }]
}
```
`miniapp_url` must be a valid public HTTPS URL without credentials (`is_valid_miniapp_url`).

### Events
`POST /api/event` (auth required)
```json
{
  "ts": 1710000000.0,
  "type": "focus",
  "app": "Code",
  "project": "my-project",
  "language": "python",
  "workspace": "my-project"
}
```
Types: `focus`, `stop`, `idle_start`, `idle_end`. `ts` is Unix seconds.

`focus` event may include:
- `domain` (e.g. `"stepik.org"`) — domain reported by the browser extension (never inferred from window title);
- `process` (e.g. `"code.exe"`, `"powershell.exe"`, `"cmd.exe"`, `"zen.exe"`) — executable name used to classify applications accurately;
- `app` — human-readable label (`"Zen Browser"`, `"VS Code"`, `"Windows PowerShell"`, etc.).

Only `stepik.org` / `github.com` (+ real subdomains), VS Code and Windows PowerShell count toward productive stats.

For VS Code, `project` / `workspace` from the extension take priority over the window-title fallback.
While the extension is active (heartbeat/focus within 90 s TTL), title fallback never overrides its project.
When VS Code runs without the extension, the foreground monitor may derive `project` from a window title of the form `<file> - <project> - Visual Studio Code` (never from a lone file name like `script.py - Visual Studio Code`).
Explicit extension `project` is never overwritten in SQLite by an empty value.

### Stats (productive-only aggregation, with dynamic domain → project rules)
- `GET /api/intervals` — all closed intervals (timeline context, includes non-productive ones).
- `GET /api/stats/summary` — productive summary:
  ```json
  {
    "total_seconds": 440.0,
    "by_source": { "stepik": 100.0, "github": 80.0, "vscode": 120.0, "powershell": 140.0 },
    "sources": { "stepik": 100.0, "github": 80.0, "vscode": 120.0, "powershell": 140.0 },
    "stepik_seconds": 100.0, "github_seconds": 80.0,
    "vscode_seconds": 120.0, "powershell_seconds": 140.0,
    "by_kind": { "vscode": 120.0, "browser": 180.0, "other": 140.0 },
    "projects": {}, "domains": { "stepik.org": 100.0, "github.com": 80.0 }
  }
  ```
- `GET /api/stats/daily` — daily productive series (`date`, `total_seconds`, `vs_code_seconds`, `powershell_seconds`, `stepik_seconds`, `github_seconds`, `browser_seconds`, `by_source`).
- `GET /api/stats/weekly` — weekly productive series.
- `GET /api/stats/projects` — productive project totals (`{"projects": [{"name", "total_seconds"}]}`). Productive intervals without a known project are grouped under `"Без проекта"`.
- `GET /api/stats/domains` — **all** observed browser domains by default, with productivity flag:
  ```json
  { "domains": [ { "domain": "chatgpt.com", "total_seconds": 120.0, "productive": false }, { "domain": "stepik.org", "total_seconds": 90.0, "productive": true } ] }
  ```
  `productive` is `true` only for `stepik.org` / `github.com` (and their subdomains). ChatGPT, YouTube and other sites appear here for visibility with `productive: false`, but are **never** included in `/api/stats/summary`, `/api/stats/daily`, `/api/stats/weekly` or reports.
  Use `GET /api/stats/domains?scope=productive` to get only `productive: true` domains.

### Websites (reference list)
Configured domain list only (`domain`, `category`, `enabled`) — **not** visit-time statistics and does not change which domains are productive:
- `GET /api/websites` — configured domains.
- `POST /api/websites` (auth) — `{ "domain": "docs.python.org", "category": "Documentation", "enabled": true }`
- `DELETE /api/websites/{domain}` (auth)

### Reports
- `GET /api/report/today`
- `GET /api/report/week`

### Data management
- `POST /api/data/clear` — clears in-memory engine intervals and DB activity/stat/AI rows.

### Integrations
- `POST /api/telegram/test` (auth) — sends a test message.
- `POST /api/ai/analyze` (local) — **post-MVP stage only**: AI analysis and recommendations are explicitly deferred out of the MVP scope; the local adapter exists as an optional experiment and is never exposed through the tunnel or the Mini App.
