import test from "node:test";
import assert from "node:assert/strict";
import { MiniAppController, parseRoute, routeToHash, validateCompareRange, shiftIsoDate } from "../src/app.js";
import { ApiError } from "../src/api.js";
import { createPrefsStore } from "../src/storage.js";

function makeHost() {
  const calls = [];
  return {
    html: "",
    hashes: [],
    toasts: [],
    prefsApplied: [],
    activeNavs: [],
    backButtonCalls: [],
    headers: [],
    calls,
    applyPrefs(p) {
      this.prefsApplied.push({ ...p });
    },
    render(html) {
      this.html = html;
      calls.push(html);
    },
    setHash(h) {
      this.hashes.push(h);
    },
    setHeader(t, s, opts) {
      this.headers.push({ t, s, opts });
    },
    setActiveNav(sec, settingsActive) {
      this.activeNavs.push({ sec, settingsActive });
    },
    setBackButton(visible) {
      this.backButtonCalls.push(visible);
    },
    setRefreshing(v) {
      this.lastRefreshing = v;
    },
    toast(msg) {
      this.toasts.push(msg);
    },
    scrollToTop() {
      this.scrolled = true;
    },
    async copyText() {
      return this.copyResult === undefined ? true : this.copyResult;
    },
  };
}

function makeMemoryStorage() {
  const m = new Map();
  return {
    getItem: (k) => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => m.set(k, v),
    removeItem: (k) => m.delete(k),
  };
}

function sampleSettings() {
  return {
    user: { first_name: "Owner", last_name: "", username: "owner" },
    telegram: { bot_configured: true, polling_active: true, timezone: "Europe/Berlin", daily_report_time: "21:00", weekly_report_day: "воскресенье", weekly_report_time: "21:00" },
    miniapp: { url_configured: true, auth_ttl_seconds: 86400, version: "1.0.0" },
    connection: { server_time: "2025-05-12T12:00:00+02:00", timezone: "Europe/Berlin", tracking_enabled: true, idle_timeout_seconds: 600, daily_goal_hours: 4 },
  };
}

function sampleReports() {
  return {
    date: "2025-05-12",
    week_end: "2025-05-12",
    today: "2025-05-12",
    daily: { date: "2025-05-12", tracked_hm: "2 ч", tracked_seconds: 7200, productive_hm: "1 ч", productive_seconds: 3600, prev_productive_hm: "0 мин", prev_productive_seconds: 0, delta_seconds: 3600, delta_percent: null, distribution: [], top_projects: [], text: "DAILY REPORT TEXT" },
    weekly: { start: "2025-05-06", end: "2025-05-12", productive_hm: "5 ч", tracked_hm: "6 ч", delta_seconds: 0, delta_percent: null, avg_daily_hm: "1 ч", avg_daily_seconds: 3600, best_day: null, best_day_seconds: 0, previous: {}, days: [], distribution: [], top_projects: [], text: "WEEKLY REPORT TEXT" },
    presets: [],
    best_days: [],
    top_projects: [],
  };
}

function baseFakeApi(overrides = {}) {
  return {
    auth: async () => ({ ok: true }),
    home: async () => ({
      date: "2025-05-12",
      tracked_hm: "2 ч",
      tracked_seconds: 7200,
      productive_hm: "1 ч",
      productive_seconds: 3600,
      productive_share_percent: 50,
      yesterday_productive_seconds: 1800,
      yesterday_tracked_seconds: 3600,
      delta_seconds: 1800,
      delta_percent: 100,
      tracked_delta_seconds: 3600,
      active_projects_count: 1,
      by_source: { stepik: 0, github: 0, vscode: 3600, powershell: 0 },
      hourly: [],
      top_projects: [],
      recent_events: [],
      has_data: true,
    }),
    stats: async () => ({ period: "7d", start: "2025-05-06", end: "2025-05-12", days_count: 7, active_days: 1, productive_seconds: 3600, tracked_seconds: 3600, productive_hm: "1 ч", tracked_hm: "1 ч", avg_active_day_hm: "1 ч", by_source: {}, distribution: [], daily: [], weekly: [], previous: null, domains: [], has_data: true }),
    projects: async () => ({ total_projects: 1, total_seconds: 3600, total_hm: "1 ч", projects: [{ name: "My App & Co", total_seconds: 3600, total_hm: "1 ч", week_seconds: 3600, today_seconds: 60, share_percent: 100, sessions: 1, last_active_date: "2025-05-12" }] }),
    project: async (name) => ({ name, found: true, total_seconds: 3600, total_hm: "1 ч", today_seconds: 60, week_seconds: 3600, week_hm: "1 ч", delta_seconds: 0, share_percent: 100, active_days: 1, avg_active_day_hm: "1 ч", sessions: 1, best_day: "2025-05-12", best_day_seconds: 3600, distribution: [], daily: [], history: [] }),
    productivity: async () => ({ period: "7d", total_seconds: 3600, total_hm: "1 ч", by_source: {}, distribution: [], sources: [], all_time: { total_hm: "1 ч", distribution: [] }, daily: [], weekly: [], period_has_data: true, has_data: true, note: "note" }),
    reports: async () => sampleReports(),
    compare: async () => sampleReports().presets[0] || { period1: { start: "2025-05-06", end: "2025-05-12", productive_hm: "1 ч", tracked_hm: "1 ч" }, period2: { start: "2025-04-29", end: "2025-05-05", productive_hm: "0 мин", tracked_hm: "0 мин" }, delta_seconds: 3600, delta_percent: null, by_source_delta: [] },
    settings: async () => sampleSettings(),
    ...overrides,
  };
}

test("parseRoute / routeToHash round-trip including unicode project names", () => {
  assert.deepEqual(parseRoute("#/stats"), { name: "stats" });
  assert.deepEqual(parseRoute(""), { name: "home" });
  assert.deepEqual(parseRoute("#/unknown"), { name: "home" });
  const r = parseRoute("#/project/" + encodeURIComponent("Проект А / Б"));
  assert.equal(r.name, "project");
  assert.equal(r.projectName, "Проект А / Б");
  const rt = parseRoute(routeToHash(r));
  assert.deepEqual(rt, r);
  assert.deepEqual(parseRoute(routeToHash({ name: "project", projectName: "a/b?c" })), { name: "project", projectName: "a/b?c" });
});

test("Controller shows loading then data, caches within TTL and refresh bypasses cache", async () => {
  const host = makeHost();
  let homeCalls = 0;
  const api = baseFakeApi({
    home: async () => {
      homeCalls += 1;
      return baseFakeApi().home();
    },
  });
  const c = new MiniAppController({ api, host, prefsStore: createPrefsStore(makeMemoryStorage()) });
  await c.handleRoute("#/home");
  assert.equal(homeCalls, 1);
  assert.ok(host.html.includes('data-screen="home"'));
  assert.ok(host.calls.some((h) => h.includes('aria-busy="true"')), "skeleton/loading shown first");
  assert.equal(host.lastRefreshing, false);

  // Switch away and back within TTL -> served from cache, no extra fetch
  await c.navigate("projects");
  assert.ok(host.html.includes('data-screen="projects"'));
  await c.navigate("home");
  assert.equal(homeCalls, 1, "cache hit should avoid second network request");

  // Explicit refresh clears cache and fetches again
  await c.handleAction("refresh");
  assert.equal(homeCalls, 2);
  assert.ok(host.toasts.some((t) => t.includes("обновлены")));
  c.destroy();
});

test("Initial API failures render error cards and retry recovers", async () => {
  const scenarios = [
    [new ApiError({ status: 401, code: "invalid_signature", kind: "auth" }), "auth"],
    [new ApiError({ status: 401, code: "expired_auth_date", kind: "auth" }), "auth"],
    [new ApiError({ status: 403, code: "user_not_allowed", kind: "forbidden" }), "forbidden"],
    [new ApiError({ status: 503, code: "miniapp_not_configured", kind: "config" }), "config"],
    [new ApiError({ status: 0, code: "network_error", kind: "network" }), "network"],
  ];

  for (const [failure, expectedKind] of scenarios) {
    const host = makeHost();
    let shouldFail = true;
    const api = baseFakeApi({
      home: async () => {
        if (shouldFail) throw failure;
        return baseFakeApi().home();
      },
    });
    const c = new MiniAppController({ api, host, prefsStore: createPrefsStore(makeMemoryStorage()) });
    const res = await c.handleRoute("#/home");
    assert.equal(res.ok, false);
    assert.ok(host.html.includes('data-state="error"'));
    assert.ok(host.html.includes(`data-error-kind="${expectedKind}"`));
    assert.ok(host.html.includes('data-action="retry"'));

    shouldFail = false;
    const retryRes = await c.handleAction("retry");
    assert.equal(retryRes.ok, true);
    assert.ok(host.html.includes('data-screen="home"'));
    c.destroy();
  }
});

test("Race condition: slow older response never overwrites newer route", async () => {
  const host = makeHost();
  let resolveSlow;
  const slowPromise = new Promise((r) => {
    resolveSlow = r;
  });
  const api = baseFakeApi({
    stats: async () => slowPromise,
  });
  const c = new MiniAppController({ api, host, prefsStore: createPrefsStore(makeMemoryStorage()) });

  const slowTask = c.handleRoute("#/stats");
  const fastRes = await c.handleRoute("#/projects");
  assert.equal(fastRes.ok, true);
  assert.ok(host.html.includes('data-screen="projects"'));

  // Resolve slow stats AFTER projects already rendered
  resolveSlow(await baseFakeApi().stats());
  const slowRes = await slowTask;
  assert.equal(slowRes.ok, false);
  assert.equal(slowRes.stale, true);
  assert.ok(host.html.includes('data-screen="projects"'), "stale stats response must not overwrite projects screen");
  c.destroy();
});

test("Failed refresh preserves already-displayed data and shows toast", async () => {
  const host = makeHost();
  let fail = false;
  const api = baseFakeApi({
    home: async () => {
      if (fail) throw new ApiError({ status: 0, code: "network_error", kind: "network" });
      return baseFakeApi().home();
    },
  });
  const c = new MiniAppController({ api, host, prefsStore: createPrefsStore(makeMemoryStorage()) });
  await c.handleRoute("#/home");
  assert.ok(host.html.includes('data-screen="home"'));

  fail = true;
  await c.refresh();
  assert.ok(host.html.includes('data-screen="home"'), "previously loaded data remains on screen");
  assert.ok(!host.html.includes('data-state="error"'));
  assert.ok(host.toasts.some((t) => t.includes("Нет связи с сервером")));
  c.destroy();
});

test("Project detail navigation, URL encoding and BackButton flow", async () => {
  const host = makeHost();
  let lastProjectArg = null;
  const api = baseFakeApi({
    project: async (name) => {
      lastProjectArg = name;
      return baseFakeApi().project(name);
    },
  });
  const c = new MiniAppController({ api, host, prefsStore: createPrefsStore(makeMemoryStorage()) });
  await c.handleRoute("#/projects");
  await c.handleAction("open-project", { project: "My App & Co" });
  assert.equal(lastProjectArg, "My App & Co");
  assert.equal(host.hashes[host.hashes.length - 1], "#/project/My%20App%20%26%20Co");
  assert.equal(c.route.name, "project");
  assert.ok(host.backButtonCalls[host.backButtonCalls.length - 1] === true);
  assert.ok(host.activeNavs[host.activeNavs.length - 1].sec === "projects");

  await c.goBack();
  assert.equal(c.route.name, "projects");
  assert.equal(host.backButtonCalls[host.backButtonCalls.length - 1], false);
  c.destroy();
});

test("Period and sort changes: cached re-render vs network fetch", async () => {
  const host = makeHost();
  const statCalls = [];
  const api = baseFakeApi({
    stats: async (period, group) => {
      statCalls.push([period, group]);
      const d = await baseFakeApi().stats();
      return { ...d, period };
    },
  });
  const c = new MiniAppController({ api, host, prefsStore: createPrefsStore(makeMemoryStorage()) });
  await c.handleRoute("#/stats");
  assert.deepEqual(statCalls, [["7d", "day"]]);

  // Switching day -> week re-renders locally without new fetch
  await c.handleAction("set-stats-group", { value: "week" });
  assert.equal(c.ui.statsGroup, "week");
  assert.deepEqual(statCalls, [["7d", "day"]]);

  // Switching period fetches new data once; revisiting 7d uses cache
  await c.handleAction("set-stats-period", { value: "30d" });
  assert.deepEqual(statCalls[statCalls.length - 1], ["30d", "week"]);
  await c.handleAction("set-stats-period", { value: "7d" });
  assert.equal(statCalls.length, 2, "revisiting cached 7d does not refetch within TTL");
  c.destroy();
});

test("Reports tabs, copy success/failure and custom compare validation & API errors", async () => {
  const host = makeHost();
  let compareCalls = 0;
  const api = baseFakeApi({
    compare: async (range) => {
      compareCalls += 1;
      if (range.start1 === "2025-01-01" && range.end1 === "2025-01-02") {
        throw new ApiError({ status: 400, code: "invalid_date_range", kind: "http" });
      }
      return {
        period1: { start: range.start1, end: range.end1, productive_hm: "2 ч", tracked_hm: "3 ч", productive_seconds: 7200 },
        period2: { start: range.start2, end: range.end2, productive_hm: "1 ч", tracked_hm: "2 ч", productive_seconds: 3600 },
        delta_seconds: 3600,
        delta_percent: 100,
        by_source_delta: [{ source: "stepik", label: "Stepik", delta_seconds: 600 }],
      };
    },
  });
  const c = new MiniAppController({ api, host, prefsStore: createPrefsStore(makeMemoryStorage()) });
  await c.handleRoute("#/reports");

  // Copy success
  const copyRes = await c.handleAction("copy-report", { reportKind: "daily" });
  assert.equal(copyRes.ok, true);
  assert.ok(host.toasts.some((t) => t.includes("скопирован")));

  // Copy failure
  host.copyResult = false;
  const copyFail = await c.handleAction("copy-report", { reportKind: "weekly" });
  assert.equal(copyFail.ok, false);

  // Switch to compare tab
  await c.handleAction("set-report-tab", { value: "compare" });
  assert.ok(host.html.includes('data-report-tab="compare"'));
  assert.ok(c.compareState.rangeInitialized, "preset ranges initialized from server today");

  // Invalid custom range -> validation message, zero network calls
  c.setCompareField("start1", "2025-05-20");
  c.setCompareField("end1", "2025-05-10");
  c.setCompareField("start2", "2025-05-01");
  c.setCompareField("end2", "2025-05-07");
  const vRes = await c.runCompare();
  assert.equal(vRes.ok, false);
  assert.ok(vRes.validation);
  assert.equal(compareCalls, 0);
  assert.ok(host.html.includes('data-state="compare-validation"'));

  // Valid range -> API called and result shown
  c.setCompareField("start1", "2025-05-05");
  c.setCompareField("end1", "2025-05-11");
  await c.runCompare();
  assert.equal(compareCalls, 1);
  assert.ok(host.html.includes('data-state="compare-result"'));

  // Server 400 error -> inline error, presets still present
  c.setCompareField("start1", "2025-01-01");
  c.setCompareField("end1", "2025-01-02");
  const eRes = await c.runCompare();
  assert.equal(eRes.ok, false);
  assert.equal(c.compareState.error.code, "invalid_date_range");
  assert.ok(host.html.includes('data-state="inline-error"'));
  c.destroy();
});

test("validateCompareRange rejects bad input shapes", () => {
  assert.ok(validateCompareRange({ start1: "2025-01-01" }));
  assert.ok(validateCompareRange({ start1: "2025-01-10", end1: "2025-01-01", start2: "2025-01-01", end2: "2025-01-05" }));
  assert.ok(validateCompareRange({ start1: "2024-01-01", end1: "2025-01-01", start2: "2025-01-01", end2: "2025-01-05" }));
  assert.equal(validateCompareRange({ start1: "2025-01-01", end1: "2025-01-07", start2: "2024-12-25", end2: "2024-12-31" }), null);
  assert.equal(shiftIsoDate("2025-05-12", -6), "2025-05-06");
});

test("Settings prefs persist and auto-refresh timer cleans up on destroy", async () => {
  const storage = makeMemoryStorage();
  const store1 = createPrefsStore(storage);
  const host = makeHost();
  const c = new MiniAppController({ api: baseFakeApi(), host, prefsStore: store1 });

  await c.handleRoute("#/settings");
  assert.ok(host.html.includes('data-screen="settings"'));

  c.setPref("accent", "emerald");
  c.setPref("compact", true);
  c.setPref("autoRefreshSec", 30);

  const store2 = createPrefsStore(storage);
  const loaded = store2.load();
  assert.equal(loaded.accent, "emerald");
  assert.equal(loaded.compact, true);
  assert.equal(loaded.autoRefreshSec, 30);
  assert.notEqual(c.autoTimer, null, "auto-refresh timer started");

  c.destroy();
  assert.equal(c.autoTimer, null, "auto-refresh timer cleared on destroy");
});
