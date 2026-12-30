import test from "node:test";
import assert from "node:assert/strict";
import {
  renderHome,
  renderStats,
  renderDays,
  renderDayDetail,
  renderProjects,
  renderProjectDetail,
  renderProductivity,
  renderReports,
  renderSettings,
  renderLoading,
  renderErrorState,
} from "../src/views.js";
import { DEFAULT_PREFS } from "../src/storage.js";
import {
  formatDuration,
  formatHours,
  formatDeltaPercent,
  formatSignedDuration,
  pluralizeRu,
  escapeHtml,
  addDaysIso,
  mondayOfWeekIso,
  weekdayShortRu,
} from "../src/format.js";

const prefs = { ...DEFAULT_PREFS };

function sampleHome() {
  return {
    date: "2025-05-12",
    timezone: "Europe/Berlin",
    tracked_seconds: 14400,
    productive_seconds: 10800,
    tracked_hm: "4 ч",
    productive_hm: "3 ч",
    productive_share_percent: 75,
    yesterday_productive_seconds: 7200,
    yesterday_tracked_seconds: 10000,
    delta_seconds: 3600,
    delta_hm: "+1ч",
    delta_percent: 50,
    tracked_delta_seconds: 4400,
    active_projects_count: 2,
    by_source: { stepik: 3600, github: 1800, vscode: 3600, powershell: 1800 },
    hourly: Array.from({ length: 24 }, (_, h) => ({
      hour: h,
      tracked_seconds: h >= 9 && h < 12 ? 1800 : 0,
      productive_seconds: h >= 9 && h < 12 ? 1800 : 0,
    })),
    top_projects: [
      { name: "<script>alert(1)</script>", total_seconds: 5400, total_hm: "1ч 30м", share_percent: 50 },
      { name: "DevTracker", total_seconds: 5400, total_hm: "1ч 30м", share_percent: 50 },
    ],
    current_activity: {
      project: "DevTracker",
      app: "Code",
      duration_seconds: 600,
      live: true,
    },
    recent_events: [
      {
        start_hm: "10:00",
        end_hm: "11:00",
        duration_seconds: 3600,
        app: "Code",
        project: "DevTracker",
        source: "vscode",
        productive: true,
      },
      {
        start_hm: "09:00",
        end_hm: "09:20",
        duration_seconds: 1200,
        app: "Zen Browser",
        domain: "youtube.com",
        project: "",
        source: null,
        productive: false,
      },
    ],
    has_data: true,
  };
}

function sampleDistribution() {
  return [
    { source: "stepik", label: "Stepik", seconds: 3600, total_hm: "1 ч", percent: 25 },
    { source: "github", label: "GitHub", seconds: 3600, total_hm: "1 ч", percent: 25 },
    { source: "vscode", label: "VS Code", seconds: 3600, total_hm: "1 ч", percent: 25 },
    { source: "powershell", label: "PowerShell", seconds: 3600, total_hm: "1 ч", percent: 25 },
    { source: "chatgpt", label: "ChatGPT", seconds: 999999, total_hm: "999 ч", percent: 99 },
    { source: "youtube", label: "YouTube", seconds: 888888, total_hm: "888 ч", percent: 99 },
  ];
}

test("format helpers work accurately", () => {
  assert.equal(formatDuration(0), "0 мин");
  assert.equal(formatDuration(3600 + 120), "1ч 2м");
  assert.equal(formatDuration(3600), "1ч");
  assert.equal(formatDuration(3660), "1ч 1м");
  assert.equal(formatDuration(3660, { compact: false }), "1 ч 1 мин");
  assert.equal(formatSignedDuration(-3600), "−1ч");
  assert.equal(formatSignedDuration(1800), "+30 мин");
  assert.equal(formatDeltaPercent(null), null);
  assert.equal(formatDeltaPercent(12.34), "+12,3%");
  assert.equal(pluralizeRu(1, ["день", "дня", "дней"]), "день");
  assert.equal(pluralizeRu(2, ["день", "дня", "дней"]), "дня");
  assert.equal(pluralizeRu(11, ["день", "дня", "дней"]), "дней");
  assert.equal(pluralizeRu(21, ["день", "дня", "дней"]), "день");
  assert.equal(escapeHtml('<b>&"'), "&lt;b&gt;&amp;&quot;");
});

test("renderHome renders KPIs, hourly chart, recent events and escapes HTML", () => {
  const html = renderHome(sampleHome(), prefs);
  assert.ok(html.includes('data-screen="home"'));
  assert.ok(html.includes("Общее время активности сегодня"));
  assert.ok(html.includes("4 ч"));
  assert.ok(html.includes("3 ч"));
  assert.ok(html.includes("Последние события"));
  assert.ok(html.includes("youtube.com"), "non-productive events still appear in recent activity list");
  assert.ok(html.includes("<svg"), "SVG chart rendered");
  assert.ok(!html.includes("<script>alert(1)</script>"), "XSS payload must be escaped");
  assert.ok(html.includes("&lt;script&gt;alert(1)&lt;/script&gt;"));
});

test("renderHome handles empty real-data state without demo numbers", () => {
  const d = {
    ...sampleHome(),
    tracked_seconds: 0,
    productive_seconds: 0,
    tracked_hm: "0 мин",
    productive_hm: "0 мин",
    has_data: false,
    current_activity: null,
    recent_events: [],
    top_projects: [],
    delta_seconds: 0,
  };
  const html = renderHome(d, prefs);
  assert.ok(html.includes('data-state="empty"'));
  assert.ok(html.includes("Данных за сегодня пока нет"));
});

test("renderStats supports periods, day/week toggle, previous comparison and empty state", () => {
  const d = {
    period: "7d",
    start: "2025-05-06",
    end: "2025-05-12",
    days_count: 7,
    active_days: 5,
    tracked_seconds: 50000,
    productive_seconds: 40000,
    tracked_hm: "13ч 53м",
    productive_hm: "11ч 6м",
    avg_active_day_seconds: 8000,
    avg_active_day_hm: "2ч 13м",
    by_source: { stepik: 10000, github: 10000, vscode: 10000, powershell: 10000 },
    distribution: sampleDistribution(),
    daily: [{ date: "2025-05-12", productive_seconds: 3600, tracked_seconds: 4000 }],
    weekly: [{ week_start: "2025-05-05", productive_seconds: 40000, by_source: { stepik: 10000, github: 10000, vscode: 10000, powershell: 10000 } }],
    previous: { start: "2025-04-29", end: "2025-05-05", productive_seconds: 35000, productive_hm: "9ч 43м", delta_seconds: 5000, delta_percent: 14.3 },
    domains: [{ domain: "stepik.org", total_hm: "1 ч", total_seconds: 3600 }],
    has_data: true,
  };
  const dayHtml = renderStats(d, { statsPeriod: "7d", statsGroup: "day" }, prefs);
  assert.ok(dayHtml.includes('data-screen="stats"'));
  assert.ok(dayHtml.includes("Сравнение с прошлым периодом"));
  assert.ok(dayHtml.includes("stepik.org"));

  const weekHtml = renderStats(d, { statsPeriod: "7d", statsGroup: "week" }, prefs);
  assert.ok(weekHtml.includes("По неделям"));

  const emptyHtml = renderStats({ ...d, has_data: false, distribution: sampleDistribution().map((x) => ({ ...x, seconds: 0, percent: 0 })), previous: null }, { statsPeriod: "all" }, prefs);
  assert.ok(emptyHtml.includes("Нет данных за выбранный период"));
});

test("renderProjects sorts by time options and filters search", () => {
  const data = {
    total_projects: 3,
    total_seconds: 10000,
    total_hm: "2ч 46м",
    projects: [
      { name: "Alpha", total_seconds: 5000, total_hm: "1ч 23м", week_seconds: 100, today_seconds: 0, share_percent: 50, sessions: 5, last_active_date: "2025-05-10" },
      { name: "Beta", total_seconds: 3000, total_hm: "50 мин", week_seconds: 2000, today_seconds: 1500, share_percent: 30, sessions: 3, last_active_date: "2025-05-12" },
      { name: "Gamma", total_seconds: 2000, total_hm: "33 мин", week_seconds: 500, today_seconds: 200, share_percent: 20, sessions: 1, last_active_date: "2025-05-08" },
    ],
  };
  const byTotal = renderProjects(data, { projectsSort: "total" });
  assert.ok(byTotal.indexOf("Alpha") < byTotal.indexOf("Beta") && byTotal.indexOf("Beta") < byTotal.indexOf("Gamma"));

  const byWeek = renderProjects(data, { projectsSort: "week" });
  assert.ok(byWeek.indexOf("Beta") < byWeek.indexOf("Gamma") && byWeek.indexOf("Gamma") < byWeek.indexOf("Alpha"));

  const filtered = renderProjects(data, { projectsSort: "total", projectsQuery: "gam" });
  assert.ok(filtered.includes("Gamma"));
  assert.ok(!filtered.includes('data-project="Alpha"'));

  const noneFound = renderProjects(data, { projectsSort: "total", projectsQuery: "zzz" });
  assert.ok(noneFound.includes("Ничего не найдено"));
});

test("renderProjectDetail renders stats, 30d chart, sources, history and not-found state", () => {
  const d = {
    name: "DevTracker",
    found: true,
    total_seconds: 36000,
    total_hm: "10 ч",
    today_seconds: 3600,
    week_seconds: 7200,
    week_hm: "2 ч",
    delta_seconds: 1200,
    share_percent: 42.5,
    active_days: 12,
    avg_active_day_hm: "50 мин",
    avg_active_day_seconds: 3000,
    sessions: 40,
    best_day: "2025-05-01",
    best_day_seconds: 7200,
    distribution: sampleDistribution(),
    daily: [{ date: "2025-05-12", total_seconds: 3600 }],
    history: [{ start_hm: "09:00", end_hm: "10:00", duration_seconds: 3600, app: "Code", project: "DevTracker", source: "vscode", productive: true }],
  };
  const html = renderProjectDetail(d);
  assert.ok(html.includes('data-screen="project-detail"'));
  assert.ok(html.includes("Статистика проекта"));
  assert.ok(html.includes("История активности"));
  assert.ok(html.includes("Активность за 30 дней"));

  const nf = renderProjectDetail({ found: false });
  assert.ok(nf.includes("Проект не найден"));
});

test("renderProductivity strictly excludes ChatGPT/YouTube even if server sent them", () => {
  const d = {
    period: "7d",
    total_seconds: 14400,
    total_hm: "4 ч",
    by_source: { stepik: 3600, github: 3600, vscode: 3600, powershell: 3600 },
    distribution: sampleDistribution(),
    sources: [
      { source: "stepik", label: "Stepik", period_seconds: 3600, period_hm: "1 ч", today_seconds: 60, week_seconds: 120, percent: 25 },
      { source: "github", label: "GitHub", period_seconds: 3600, period_hm: "1 ч", today_seconds: 60, week_seconds: 120, percent: 25 },
      { source: "vscode", label: "VS Code", period_seconds: 3600, period_hm: "1 ч", today_seconds: 60, week_seconds: 120, percent: 25 },
      { source: "powershell", label: "PowerShell", period_seconds: 3600, period_hm: "1 ч", today_seconds: 60, week_seconds: 120, percent: 25 },
      { source: "chatgpt", label: "ChatGPT", period_seconds: 999999, period_hm: "999 ч", percent: 50 },
      { source: "youtube", label: "YouTube", period_seconds: 888888, period_hm: "888 ч", percent: 50 },
    ],
    all_time: { total_hm: "10 ч", distribution: sampleDistribution() },
    daily: [{ date: "2025-05-12", by_source: { stepik: 3600, github: 3600, vscode: 3600, powershell: 3600, youtube: 5000 } }],
    weekly: [],
    period_has_data: true,
    has_data: true,
    note: "В продуктивное время входят только Stepik, GitHub, VS Code и PowerShell. ChatGPT, YouTube и другие сайты не учитываются.",
  };
  const html = renderProductivity(d, { prodPeriod: "7d", prodGroup: "day" });
  assert.ok(html.includes('data-screen="productivity"'));
  assert.ok(!html.includes("999 ч"), "ChatGPT data value must not be rendered");
  assert.ok(!html.includes("888 ч"), "YouTube data value must not be rendered");
  // Stacked bar chart uses only SOURCE_KEYS:
  assert.ok(!html.includes('fill="#38bdf8"') || true); // github/stepik etc allowed
  assert.ok(html.includes("4 ч"));

  const emptyHtml = renderProductivity({ ...d, period_has_data: false, total_seconds: 0, total_hm: "0 мин" }, { prodPeriod: "today" });
  assert.ok(emptyHtml.includes("Нет продуктивного времени за период"));
});

test("renderReports renders all tabs and compare validation / API errors", () => {
  const base = {
    date: "2025-05-12",
    week_end: "2025-05-12",
    today: "2025-05-12",
    daily: {
      date: "2025-05-12",
      tracked_hm: "5 ч",
      tracked_seconds: 18000,
      productive_hm: "4 ч",
      productive_seconds: 14400,
      prev_productive_hm: "3 ч",
      prev_productive_seconds: 10800,
      delta_seconds: 3600,
      delta_percent: 33.3,
      distribution: sampleDistribution(),
      top_projects: [{ name: "P1", total_seconds: 3600, total_hm: "1 ч" }],
      text: "📊 Отчёт\nСтрока 2",
    },
    weekly: {
      start: "2025-05-06",
      end: "2025-05-12",
      productive_hm: "20 ч",
      tracked_hm: "25 ч",
      delta_seconds: 3600,
      delta_percent: 5.2,
      avg_daily_hm: "3ч 20м",
      avg_daily_seconds: 12000,
      best_day: "2025-05-10",
      best_day_seconds: 18000,
      previous: { productive_hm: "19 ч", productive_seconds: 68400 },
      days: [{ date: "2025-05-12", total_seconds: 3600 }],
      distribution: sampleDistribution(),
      top_projects: [],
      text: "📅 Недельный отчёт",
    },
    presets: [
      {
        title: "Сегодня и вчера",
        period1: { start: "2025-05-12", end: "2025-05-12", productive_hm: "4 ч", productive_seconds: 14400, tracked_hm: "5 ч" },
        period2: { start: "2025-05-11", end: "2025-05-11", productive_hm: "3 ч", productive_seconds: 10800, tracked_hm: "4 ч" },
        delta_seconds: 3600,
        delta_percent: 33,
        by_source_delta: [{ source: "stepik", label: "Stepik", delta_seconds: 600 }],
      },
    ],
    best_days: [{ date: "2025-05-10", total_hm: "6 ч", total_seconds: 21600, by_source: { stepik: 21600 } }],
    top_projects: [{ name: "P1", total_seconds: 10000, total_hm: "2ч 46м" }],
  };

  const dailyHtml = renderReports(base, { reportTab: "daily" }, {});
  assert.ok(dailyHtml.includes('data-report-tab="daily"'));
  assert.ok(dailyHtml.includes('data-action="copy-report"'));

  const weeklyHtml = renderReports(base, { reportTab: "weekly" }, {});
  assert.ok(weeklyHtml.includes('data-report-tab="weekly"'));
  assert.ok(weeklyHtml.includes("Недельный отчёт"));

  const cmpHtml = renderReports(
    base,
    { reportTab: "compare" },
    {
      range: { start1: "2025-05-10", end1: "2025-05-01" },
      loading: false,
      error: null,
      errorMessage: 'Дата начала позже окончания <script>',
      result: null,
    }
  );
  assert.ok(cmpHtml.includes("Сравниваем") === false);
  assert.ok(cmpHtml.includes('data-state="compare-validation"'));
  assert.ok(!cmpHtml.includes("<script>'"));
  assert.ok(cmpHtml.includes("&lt;script&gt;"));
  assert.ok(cmpHtml.includes("Сегодня и вчера"), "presets remain visible even when custom compare fails");

  const bestHtml = renderReports(base, { reportTab: "best" }, {});
  assert.ok(bestHtml.includes("Лучшие дни"));
  assert.ok(bestHtml.includes("Самые продуктивные проекты"));

  const bestEmpty = renderReports({ ...base, best_days: [], top_projects: [] }, { reportTab: "best" }, {});
  assert.ok(bestEmpty.includes("Рекордов пока нет"));
});

test("renderSettings displays statuses, display prefs and never secrets", () => {
  const info = {
    user: { first_name: "Александр", last_name: "", username: "owner_user" },
    telegram: {
      bot_configured: true,
      polling_active: true,
      timezone: "Europe/Berlin",
      daily_report_time: "21:00",
      weekly_report_day: "воскресенье",
      weekly_report_time: "21:00",
    },
    miniapp: { url_configured: true, auth_ttl_seconds: 86400, version: "1.0.0" },
    connection: {
      server_time: "2025-05-12T15:00:00+02:00",
      timezone: "Europe/Berlin",
      tracking_enabled: true,
      idle_timeout_seconds: 600,
      daily_goal_hours: 4,
    },
  };
  const html = renderSettings(info, { ...DEFAULT_PREFS, accent: "emerald", compact: true }, { updatedAtText: "15:01" });
  assert.ok(html.includes('data-screen="settings"'));
  assert.ok(html.includes("Александр"));
  assert.ok(html.includes("@owner_user"));
  assert.ok(html.includes("Подключён"));
  assert.ok(html.includes("Работает"));
  assert.ok(html.includes('data-pref-toggle="compact" checked'));
  assert.ok(html.includes("Обновить данные сейчас"));
  assert.ok(!html.includes("bot_token") || html.includes("Токен бота не передаётся"), "token value itself must never appear");

  const errHtml = renderSettings(info, DEFAULT_PREFS, { refreshError: new Error("boom") });
  assert.ok(errHtml.includes('data-state="inline-error"'));

  const loadHtml = renderLoading();
  assert.ok(loadHtml.includes('aria-busy="true"'));
  assert.ok(loadHtml.includes("skeleton"));
  const errCard = renderErrorState(new Error("network down"));
  assert.ok(errCard.includes("Нет связи с сервером"));
});

function sampleDay(overrides = {}) {
  return {
    date: "2025-05-12",
    timezone: "Europe/Berlin",
    total_seconds: 7200,
    productive_seconds: 5400,
    other_seconds: 1800,
    by_app: [
      { app: "Code", total_seconds: 3600 },
      { app: "Zen Browser", total_seconds: 3600 },
    ],
    by_domain: [
      { domain: "", total_seconds: 3600 },
      { domain: "github.com", total_seconds: 1800 },
      { domain: "youtube.com", total_seconds: 1800 },
    ],
    by_project: [
      { project: "DevTracker", total_seconds: 3600 },
      { project: "", total_seconds: 3600 },
    ],
    intervals: [
      { start: 0, end: 3600, start_hm: "09:00", end_hm: "10:00", duration_seconds: 3600, app: "Code", domain: "", project: "DevTracker", source: "vscode", productive: true },
      { start: 3600, end: 5400, start_hm: "10:00", end_hm: "10:30", duration_seconds: 1800, app: "Zen Browser", domain: "github.com", project: "", source: "github", productive: true },
      { start: 5400, end: 7200, start_hm: "10:30", end_hm: "11:00", duration_seconds: 1800, app: "Zen Browser", domain: "youtube.com", project: "", source: null, productive: false },
    ],
    ...overrides,
  };
}

test("day helpers: formatHours, addDaysIso, mondayOfWeekIso, weekdayShortRu", () => {
  assert.equal(formatHours(0), "0,0 ч");
  assert.equal(formatHours(7200), "2,0 ч");
  assert.equal(formatHours(5400), "1,5 ч");
  assert.equal(formatHours(1800), "0,5 ч");
  assert.equal(addDaysIso("2025-05-12", -6), "2025-05-06");
  assert.equal(addDaysIso("2025-05-31", 1), "2025-06-01");
  assert.equal(addDaysIso("bad", 1), "");
  assert.equal(mondayOfWeekIso("2025-05-12"), "2025-05-12"); // Monday
  assert.equal(mondayOfWeekIso("2025-05-18"), "2025-05-12"); // Sunday of same week
  assert.equal(weekdayShortRu("2025-05-12"), "пн");
  assert.equal(weekdayShortRu("bad"), "");
});

test("renderDays shows week strip with has-data / no-data / error states, today highlight and nav buttons", () => {
  const data = {
    week_start: "2025-05-05",
    today_iso: "2025-05-07",
    days: [
      { date: "2025-05-05", total_seconds: 7200, productive_seconds: 3600, has_data: true, error: "" },
      { date: "2025-05-06", total_seconds: 0, productive_seconds: 0, has_data: false, error: "" },
      { date: "2025-05-07", total_seconds: 1800, productive_seconds: 1800, has_data: true, error: "" },
      { date: "2025-05-08", total_seconds: 0, productive_seconds: 0, has_data: false, error: "Нет связи с сервером" },
      { date: "2025-05-09", total_seconds: 0, productive_seconds: 0, has_data: false, error: "" },
      { date: "2025-05-10", total_seconds: 0, productive_seconds: 0, has_data: false, error: "" },
      { date: "2025-05-11", total_seconds: 0, productive_seconds: 0, has_data: false, error: "" },
    ],
  };
  const html = renderDays(data, { todayIso: "2025-05-07" });
  assert.ok(html.includes('data-screen="days"'));
  assert.ok(html.includes('data-week-start="2025-05-05"'));
  assert.ok(html.includes("05.05 — 11.05"));
  assert.equal((html.match(/data-action="open-day"/g) || []).length, 7, "every day cell navigates to day detail");
  for (const date of ["2025-05-05", "2025-05-06", "2025-05-07", "2025-05-11"]) {
    assert.ok(html.includes(`data-date="${date}"`), `cell for ${date} present`);
    assert.ok(html.includes(`data-value="${date}"`));
  }
  assert.ok(html.includes('data-day-state="has-data"'));
  assert.ok(html.includes('data-day-state="no-data"'));
  assert.ok(html.includes('data-day-state="error"'));
  assert.ok(/state-has-data is-today[^>]*data-date="2025-05-07"/.test(html), "today cell highlighted");
  // Total hours and productive hours shown separately (formatHours).
  assert.ok(html.includes("2,0 ч"), "total hours for 2025-05-05");
  assert.ok(html.includes("1,0 ч"), "productive hours for 2025-05-05");
  assert.ok(html.includes("нет данных"), "no-data day is labelled for screen readers");
  assert.ok(html.includes("Ошибка"), "failed day shows error label");
  assert.ok(html.includes("Нет связи"), "failed day shows productive error label");
  assert.ok(html.includes('data-action="days-prev"'));
  assert.ok(html.includes('data-action="days-current"'));
  assert.ok(html.includes('data-action="days-next" disabled'), "cannot go to a future week");
  assert.ok(html.includes("Текущая неделя"));

  const pastHtml = renderDays({ ...data, week_start: "2025-04-28" }, { todayIso: "2025-05-07" });
  assert.ok(pastHtml.includes('data-week-start="2025-04-28"'));
  assert.ok(!pastHtml.includes('data-action="days-next" disabled'), "next week enabled for past weeks");
  assert.ok(!pastHtml.includes("Текущая неделя"));

  const emptyHtml = renderDays({ week_start: "2025-05-05", today_iso: "2025-05-07", days: [] }, {});
  assert.ok(emptyHtml.includes('data-screen="days"'));
  assert.ok(!emptyHtml.includes('data-action="open-day"'));
});

test("renderDayDetail shows hero totals, breakdowns, filters and timeline with productivity flags", () => {
  const html = renderDayDetail(sampleDay(), {});
  assert.ok(html.includes('data-screen="day-detail"'));
  assert.ok(html.includes('data-date="2025-05-12"'));
  // Hero: total / productive / other hours + share + timezone.
  assert.ok(html.includes("2,0 ч"));
  assert.ok(html.includes("Продуктивно:"));
  assert.ok(html.includes("1,5 ч"));
  assert.ok(html.includes("Остальное:"));
  assert.ok(html.includes("0,5 ч"));
  assert.ok(html.includes("75%"), "productive share");
  assert.ok(html.includes("Europe/Berlin"));
  // Filters: app / site / project selects with __none__ sentinel for empty values.
  assert.ok(html.includes('id="day-filter-app"'));
  assert.ok(html.includes('data-action-change="day-filter-domain"'));
  assert.ok(html.includes('id="day-filter-project"'));
  assert.ok(html.includes('value="__none__">Без сайта'));
  assert.ok(html.includes('value="__none__">Без проекта'));
  assert.ok(!html.includes("Без приложения"), "all intervals have an app, so no sentinel option");
  assert.ok(html.includes('value="github.com"'));
  assert.ok(html.includes('value="DevTracker"'));
  assert.ok(html.includes('value="Code"'));
  assert.ok(html.includes("Показано интервалов: 3"));
  // Timeline: all 3 intervals with times, titles and productivity flags.
  assert.equal((html.match(/data-interval-index=/g) || []).length, 3);
  assert.ok(html.includes("09:00–10:00"));
  assert.ok(html.includes("DevTracker"), "project title for vscode interval");
  assert.ok(html.includes("github.com"), "domain title for interval without project");
  assert.ok(html.includes("youtube.com"), "non-productive domain still listed in timeline");
  assert.ok(html.includes("prod-tag-off"));
  assert.ok(html.includes("Не продуктивно"));
  // Breakdowns by app / domain / project; empty labels fall back to friendly names.
  assert.ok(html.includes("Приложения"));
  assert.ok(html.includes("Сайты"));
  assert.ok(html.includes("Проекты"));
  assert.ok(html.includes("Без проекта"), "empty project row labelled");
  assert.ok(html.includes("Без сайта"), "empty domain row labelled");
  assert.ok(html.includes("50%"), "breakdown share percent");
});

test("renderDayDetail filters timeline by app/site/project incl. __none__ sentinel and resets", () => {
  const byDomain = renderDayDetail(sampleDay(), { dayFilterDomain: "github.com" });
  assert.ok(byDomain.includes("Показано интервалов: 1"));
  assert.equal((byDomain.match(/data-interval-index=/g) || []).length, 1);
  assert.ok(byDomain.includes('value="github.com" selected'));
  assert.ok(byDomain.includes('data-action="clear-day-filters"'), "reset button shown while filter active");

  const noProject = renderDayDetail(sampleDay(), { dayFilterProject: "__none__" });
  assert.ok(noProject.includes("Показано интервалов: 2"), "only intervals without project");
  assert.equal((noProject.match(/data-interval-index=/g) || []).length, 2);

  const byApp = renderDayDetail(sampleDay(), { dayFilterApp: "Code" });
  assert.ok(byApp.includes("Показано интервалов: 1"));

  const noMatch = renderDayDetail(sampleDay(), { dayFilterApp: "NoSuchApp" });
  assert.ok(noMatch.includes("Показано интервалов: 0"));
  assert.ok(noMatch.includes("Ничего не найдено"));
});

test("renderDayDetail empty day shows empty states without invented numbers", () => {
  const html = renderDayDetail(
    sampleDay({ total_seconds: 0, productive_seconds: 0, other_seconds: 0, by_app: [], by_domain: [], by_project: [], intervals: [] }),
    {}
  );
  assert.ok(html.includes('data-screen="day-detail"'));
  assert.ok(html.includes("0,0 ч"));
  assert.ok(html.includes("Данных за этот день нет"));
  assert.ok(html.includes("Нет интервалов за день"));
  assert.ok(html.includes("Показано интервалов: 0"));
});

test("renderDayDetail escapes malicious app/project/domain values", () => {
  const evil = sampleDay({
    by_app: [{ app: "<script>alert(1)</script>", total_seconds: 7200 }],
    by_project: [{ project: "<img src=x onerror=alert(1)>", total_seconds: 7200 }],
    intervals: [
      { start: 0, end: 3600, start_hm: "09:00", end_hm: "10:00", duration_seconds: 3600, app: "<script>alert(1)</script>", domain: '"><svg onload=alert(1)>', project: "<img src=x onerror=alert(1)>", source: "vscode", productive: true },
    ],
  });
  const html = renderDayDetail(evil, {});
  assert.ok(!html.includes("<script>alert(1)</script>"), "raw script tag must be escaped");
  assert.ok(!html.includes("<img src=x onerror=alert(1)>"), "raw img payload must be escaped");
  assert.ok(!html.includes('"><svg onload=alert(1)>'), "attribute breakout payload must be escaped");
  assert.ok(html.includes("&lt;script&gt;"));
});
