# DevTracker — API

Base URL (default): `http://127.0.0.1:8765`

Security:
- Backend binds to localhost.
- Mutating endpoints require `X-API-Key` matching `LOCAL_API_TOKEN`.
- Read endpoints are restricted to local requests.

## Health
`GET /api/health` → `{ "status": "ok" }`

## Config
`GET /api/config` → public-safe config (no secrets; only configured flags).

`POST /api/config` (auth required)
```json
{
  "tracking_enabled": true,
  "idle_timeout_seconds": 600,
  "daily_goal_hours": 2,
  "telegram_bot_token": "...", 
  "telegram_chat_id": "...",
  "nvidia_api_key": "..."
}
```

## Events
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

## Events (productive fields)
`focus` event may include:
- `domain` (e.g. `"stepik.org"`) — domain reported by the browser extension (never inferred from window title);
- `process` (e.g. `"code.exe"`, `"powershell.exe"`, `"cmd.exe"`, `"zen.exe"`) — executable name used to classify applications accurately;
- `app` — human-readable label (`"Zen Browser"`, `"VS Code"`, `"Windows PowerShell"`, etc.).

Only `stepik.org` / `github.com` (+ real subdomains), VS Code and Windows PowerShell count toward productive stats.

For VS Code, `project` / `workspace` from the extension take priority over the window-title fallback.
While the extension is active (heartbeat/focus within 90 s TTL), title fallback never overrides its project.
When VS Code runs without the extension, the foreground monitor may derive `project` from a window title of the form `<file> - <project> - Visual Studio Code` (never from a lone file name like `script.py - Visual Studio Code`).
Explicit extension `project` is never overwritten in SQLite by an empty value.

## Stats (productive-only aggregation)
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

## Websites (reference list)
Configured domain list only (`domain`, `category`, `enabled`) — **not** visit-time statistics and does not change which domains are productive:
- `GET /api/websites` — configured domains.
- `POST /api/websites` (auth) — `{ "domain": "docs.python.org", "category": "Documentation", "enabled": true }`
- `DELETE /api/websites/{domain}` (auth)

## Reports
- `GET /api/report/today`
- `GET /api/report/week`

## Integrations
- `POST /api/telegram/test` (auth) — sends a test message.
- `POST /api/ai/analyze` (local) — runs AI analysis over aggregated stats. Returns error when not configured.
