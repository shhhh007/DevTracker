// MiniAppController: navigation, data loading, caching, race protection, errors,
// preferences and Telegram BackButton coordination. Host-agnostic and fully
// unit-testable in Node (browser host lives in main.js).
import { createApiClient, describeError } from "./api.js";
import { createPrefsStore, DEFAULT_PREFS } from "./storage.js";
import { parseIsoLocal, addDaysIso, mondayOfWeekIso, formatDateWithWeekday } from "./format.js";
import {
  SECTION_TITLES,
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
} from "./views.js";

export const ROUTES = ["home", "stats", "days", "projects", "productivity", "reports", "settings"];

export function normalizeRouteName(name) {
  return ROUTES.includes(name) ? name : "home";
}

export function parseRoute(hash) {
  const raw = String(hash || "").replace(/^#/, "");
  const trimmed = raw.startsWith("/") ? raw.slice(1) : raw;
  if (!trimmed) return { name: "home" };
  const [head, ...rest] = trimmed.split("/");
  if (head === "days") {
    return { name: "days" };
  }
  if (head === "day" && rest.length) {
    const date = rest.join("/");
    if (parseIsoLocal(date)) return { name: "day", date };
    return { name: "days" };
  }
  if (head === "project" && rest.length) {
    let name = rest.join("/");
    try {
      name = decodeURIComponent(name);
    } catch {
      // keep raw string if malformed percent-encoding
    }
    return name.trim() ? { name: "project", projectName: name } : { name: "projects" };
  }
  if (head === "projects" && rest.length) {
    let name = rest.join("/");
    try {
      name = decodeURIComponent(name);
    } catch {
      // ignore
    }
    return name.trim() ? { name: "project", projectName: name } : { name: "projects" };
  }
  return { name: normalizeRouteName(head) };
}

export function routeToHash(route) {
  if (route.name === "project") {
    return `#/project/${encodeURIComponent(route.projectName)}`;
  }
  if (route.name === "day") {
    return `#/day/${route.date}`;
  }
  return `#/${normalizeRouteName(route.name)}`;
}

export function navSectionForRoute(route) {
  if (route.name === "project") return "projects";
  if (route.name === "day") return "days";
  if (route.name === "settings") return "";
  return normalizeRouteName(route.name);
}

export function shiftIsoDate(iso, deltaDays) {
  return addDaysIso(iso, deltaDays);
}

export function todayBerlinIso(now = new Date()) {
  try {
    return now.toLocaleDateString("en-CA", { timeZone: "Europe/Berlin" });
  } catch {
    return now.toISOString().slice(0, 10);
  }
}

export function validateCompareRange(range) {
  const r = range || {};
  const s1 = String(r.start1 || "").trim();
  const e1 = String(r.end1 || "").trim();
  const s2 = String(r.start2 || "").trim();
  const e2 = String(r.end2 || "").trim();
  if (!s1 || !e1 || !s2 || !e2) {
    return "Заполните даты начала и окончания для обоих периодов.";
  }
  const d1 = parseIsoLocal(s1);
  const d2 = parseIsoLocal(e1);
  const d3 = parseIsoLocal(s2);
  const d4 = parseIsoLocal(e2);
  if (!d1 || !d2 || !d3 || !d4) {
    return "Даты должны быть в формате ГГГГ-ММ-ДД.";
  }
  if (d2.getTime() < d1.getTime() || d4.getTime() < d3.getTime()) {
    return "Дата окончания не может быть раньше даты начала периода.";
  }
  const days1 = Math.round((d2.getTime() - d1.getTime()) / 86400000) + 1;
  const days2 = Math.round((d4.getTime() - d3.getTime()) / 86400000) + 1;
  if (days1 > 366 || days2 > 366) {
    return "Каждый период сравнения должен быть не длиннее 366 дней.";
  }
  return null;
}

function formatTimeHm(ts) {
  try {
    return new Date(ts).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  } catch {
    return "—";
  }
}

export class MiniAppController {
  constructor({ api, host, prefsStore, cacheTtlMs = 20000, nowFn } = {}) {
    this.host = host;
    this.api = api || createApiClient({});
    this.prefsStore = prefsStore || createPrefsStore();
    this.prefs = this.prefsStore.load();
    this.cacheTtlMs = cacheTtlMs;
    this.nowFn = nowFn || (() => Date.now());

    this.cache = new Map();
    this.inflight = new Map();
    this.loadSeq = 0;
    this.lastRouteHash = "";
    this.compareSeq = 0;
    this.destroyed = false;
    this.route = { name: "home" };
    this.currentData = null;
    this.currentDataKey = null;
    this.loading = false;

    const todayIso = todayBerlinIso(new Date(this.nowFn()));
    this.ui = {
      statsPeriod: "7d",
      statsGroup: "day",
      prodPeriod: "7d",
      prodGroup: "day",
      projectsSort: "total",
      projectsQuery: "",
      reportTab: "daily",
      reportDate: "",
      reportWeekEnd: "",
      todayIso,
      daysWeekStart: mondayOfWeekIso(todayIso),
      dayFilterApp: "",
      dayFilterDomain: "",
      dayFilterProject: "",
    };

    this.compareState = {
      range: { start1: "", end1: "", start2: "", end2: "" },
      rangeInitialized: false,
      loading: false,
      error: null,
      errorMessage: "",
      result: null,
    };

    this.settingsMeta = { refreshing: false, refreshError: null, updatedAtText: "" };
    this.autoTimer = null;
    this.onBackHandler = null;

    this.applyPrefs();
  }

  // -------------------------------------------------------------------------
  // Preferences
  // -------------------------------------------------------------------------

  applyPrefs() {
    if (typeof this.host.applyPrefs === "function") {
      this.host.applyPrefs(this.prefs);
    }
    this.scheduleAutoRefresh();
  }

  setPref(key, value) {
    if (!(key in DEFAULT_PREFS)) return;
    const next = { ...this.prefs, [key]: value };
    this.prefs = this.prefsStore.save(next);
    this.applyPrefs();
    if (this.route.name === "settings" && this.currentData) {
      this.host.render(renderSettings(this.currentData, this.prefs, this.settingsMeta));
    } else if (this.currentData && (key === "showTracked" || key === "compact")) {
      this._renderCurrentFromCacheOnly();
    }
  }

  scheduleAutoRefresh() {
    if (this.autoTimer !== null) {
      clearInterval(this.autoTimer);
      this.autoTimer = null;
    }
    const sec = Number(this.prefs.autoRefreshSec || 0);
    if (sec > 0) {
      const intervalMs = sec * 1000;
      this.autoTimer = setInterval(() => {
        if (this.destroyed || this.loading) return;
        this.refresh({ background: true }).catch(() => {});
      }, intervalMs);
      if (this.autoTimer && typeof this.autoTimer.unref === "function") {
        this.autoTimer.unref();
      }
    }
  }

  // -------------------------------------------------------------------------
  // Navigation
  // -------------------------------------------------------------------------

  navigate(name, param) {
    let nextRoute;
    if (name === "project" || name === "projectsDetail") {
      nextRoute = { name: "project", projectName: String(param || "") };
    } else if (name === "day") {
      nextRoute = { name: "day", date: String(param || "") };
    } else {
      nextRoute = { name: normalizeRouteName(name) };
    }
    const hash = routeToHash(nextRoute);
    if (typeof this.host.setHash === "function") {
      this.host.setHash(hash);
    }
    return this.handleRoute(hash);
  }

  goBack() {
    if (this.route.name === "project") {
      return this.navigate("projects");
    }
    if (this.route.name === "day") {
      return this.navigate("days");
    }
    return Promise.resolve();
  }

  async handleRoute(hash, { force = false } = {}) {
    const next = parseRoute(hash);
    const routeHash = routeToHash(next);
    const isRouteChange = this.lastRouteHash !== routeHash;
    this.lastRouteHash = routeHash;
    this.route = next;
    const isDetail = next.name === "project" || next.name === "day";
    const section = navSectionForRoute(next);
    this._syncChrome(next, section, isDetail);
    if (isRouteChange && typeof this.host.scrollToTop === "function") {
      this.host.scrollToTop();
    }
    return this._loadForRoute({ force });
  }

  _syncChrome(route, section, isDetail) {
    const baseName =
      route.name === "project" ? "projects" : route.name === "day" ? "days" : normalizeRouteName(route.name);
    let title = SECTION_TITLES[baseName];
    let sub = "Аналитика активности";
    if (route.name === "project") {
      title = "Проект";
      sub = route.projectName;
    } else if (route.name === "day") {
      title = "День";
      sub = formatDateWithWeekday(route.date);
    } else if (route.name === "home") {
      sub = `Сегодня · ${this.ui.todayIso}`;
    } else if (route.name === "days") {
      sub = "Общее и продуктивное время по дням";
    }
    if (typeof this.host.setHeader === "function") {
      this.host.setHeader(title, sub, { showBack: isDetail });
    }
    if (typeof this.host.setActiveNav === "function") {
      this.host.setActiveNav(section, route.name === "settings");
    }
    this.onBackHandler = isDetail ? () => this.goBack() : null;
    if (typeof this.host.setBackButton === "function") {
      this.host.setBackButton(isDetail, () => this.goBack());
    }
  }

  // -------------------------------------------------------------------------
  // Data loading
  // -------------------------------------------------------------------------

  _loaderForRoute() {
    const r = this.route;
    switch (r.name) {
      case "home":
        return {
          key: "home",
          fetcher: () => this.api.home(),
          render: (d) => renderHome(d, this.prefs),
          label: "Главная",
        };
      case "days":
        return {
          key: `days:${this.ui.daysWeekStart || ""}`,
          fetcher: () => this._fetchDays(this.ui.daysWeekStart),
          render: (d) => renderDays(d, this.ui),
          label: "Дни",
        };
      case "day":
        return {
          key: `day:${r.date}`,
          fetcher: () => this.api.day(r.date),
          render: (d) => renderDayDetail(d, this.ui),
          label: `День ${r.date}`,
        };
      case "stats": {
        const p = this.ui.statsPeriod || "7d";
        const group = p === "today" ? "day" : this.ui.statsGroup || "day";
        return {
          key: `stats:${p}`,
          fetcher: () => this.api.stats(p, group),
          render: (d) => renderStats(d, this.ui, this.prefs),
          label: "Статистика",
        };
      }
      case "projects":
        return {
          key: "projects",
          fetcher: () => this.api.projects(),
          render: (d) => renderProjects(d, this.ui),
          label: "Проекты",
        };
      case "project":
        return {
          key: `project:${r.projectName}`,
          fetcher: () => this.api.project(r.projectName),
          render: (d) => renderProjectDetail(d),
          label: `Проект «${r.projectName}»`,
        };
      case "productivity": {
        const p = this.ui.prodPeriod || "7d";
        return {
          key: `productivity:${p}`,
          fetcher: () => this.api.productivity(p),
          render: (d) => renderProductivity(d, this.ui),
          label: "Продуктивность",
        };
      }
      case "reports":
        return {
          key: `reports:${this.ui.reportDate || ""}:${this.ui.reportWeekEnd || ""}`,
          fetcher: () => this.api.reports(this.ui.reportDate || undefined, this.ui.reportWeekEnd || undefined),
          render: (d) => {
            this._ensureReportDefaults(d);
            return renderReports(d, this.ui, this.compareState);
          },
          label: "Отчёты",
        };
      case "settings":
        return {
          key: "settings",
          fetcher: () => this.api.settings(),
          render: (d) => renderSettings(d, this.prefs, this.settingsMeta),
          label: "Настройки",
        };
      default:
        return {
          key: "home",
          fetcher: () => this.api.home(),
          render: (d) => renderHome(d, this.prefs),
          label: "Главная",
        };
    }
  }

  // Fetch a full Monday..Sunday week. Days are cached individually under the
  // same `day:<date>` keys used by the day detail route, so opening a day and
  // coming back to the week strip does not refetch it within the TTL.
  async _fetchDays(weekStartIso) {
    const dates = [];
    for (let i = 0; i < 7; i += 1) {
      dates.push(shiftIsoDate(weekStartIso, i));
    }
    const now = this.nowFn();
    const entries = dates.map((date) => {
      const cached = this.cache.get(`day:${date}`);
      if (cached && now - cached.ts < this.cacheTtlMs) {
        return { date, data: cached.data, error: null };
      }
      return { date, data: null, error: null };
    });

    const missing = entries.filter((e) => !e.data).map((e) => e.date);
    if (missing.length) {
      const results = await Promise.all(
        missing.map(async (date) => {
          try {
            const data = await this.api.day(date);
            this.cache.set(`day:${date}`, { data, ts: this.nowFn() });
            return { date, data, error: null };
          } catch (err) {
            return { date, data: null, error: err };
          }
        })
      );
      const byDate = new Map(results.map((r) => [r.date, r]));
      for (const entry of entries) {
        if (!entry.data && byDate.has(entry.date)) {
          const res = byDate.get(entry.date);
          entry.data = res.data;
          entry.error = res.error;
        }
      }
    }

    const loaded = entries.filter((e) => e.data);
    if (!loaded.length && entries.length) {
      const failed = entries.find((e) => e.error);
      if (failed) throw failed.error;
    }

    return {
      week_start: weekStartIso,
      today_iso: this.ui.todayIso,
      days: entries.map((e) => {
        const d = e.data || {};
        const total = Number(d.total_seconds) || 0;
        return {
          date: e.date,
          total_seconds: total,
          productive_seconds: Number(d.productive_seconds) || 0,
          has_data: total > 0,
          error: e.error ? describeError(e.error).title : "",
        };
      }),
    };
  }

  _ensureReportDefaults(d) {
    if (!d || typeof d !== "object") return;
    if (!this.ui.reportDate && d.date) this.ui.reportDate = d.date;
    if (!this.ui.reportWeekEnd && (d.week_end || d.today)) {
      this.ui.reportWeekEnd = d.week_end || d.today;
    }
    if (!this.compareState.rangeInitialized && d.today) {
      const t = d.today;
      this.compareState.range = {
        start1: shiftIsoDate(t, -6),
        end1: t,
        start2: shiftIsoDate(t, -13),
        end2: shiftIsoDate(t, -7),
      };
      this.compareState.rangeInitialized = true;
    }
  }

  _commitData(key, data, render) {
    this.currentData = data;
    this.currentDataKey = key;
    if (this.route.name === "reports") this._ensureReportDefaults(data);
    if (key === "settings") {
      this.settingsMeta.updatedAtText = formatTimeHm(this.nowFn());
    }
    this.host.render(render(data));
    if (typeof this.host.setRefreshing === "function") {
      this.host.setRefreshing(false);
    }
  }

  _renderCurrentFromCacheOnly() {
    if (!this.currentData) return;
    const loader = this._loaderForRoute();
    this.host.render(loader.render(this.currentData));
  }

  async _loadForRoute({ force = false, background = false } = {}) {
    const loader = this._loaderForRoute();
    const { key, fetcher, render, label } = loader;
    const now = this.nowFn();
    const cached = this.cache.get(key);
    const fresh = cached && now - cached.ts < this.cacheTtlMs;

    if (!force && this.inflight.has(key)) {
      return this.inflight.get(key);
    }

    if (cached && !force && fresh) {
      this._commitData(key, cached.data, render);
      return { ok: true, data: cached.data, fromCache: true };
    }

    const promise = this._runFetch({ key, fetcher, render, label });
    this.inflight.set(key, promise);
    try {
      return await promise;
    } finally {
      if (this.inflight.get(key) === promise) {
        this.inflight.delete(key);
      }
    }
  }

  async _runFetch({ key, fetcher, render, label }) {
    const cached = this.cache.get(key);
    const hasCurrentForKey = Boolean(this.currentData) && this.currentDataKey === key;
    const token = ++this.loadSeq;
    this.loading = true;

    if (!cached && !hasCurrentForKey) {
      this.currentData = null;
      this.currentDataKey = null;
      this.host.render(renderLoading(`${label} — загрузка…`));
    }
    if (typeof this.host.setRefreshing === "function") {
      this.host.setRefreshing(true);
    }

    try {
      const data = await fetcher();
      if (this.destroyed || token !== this.loadSeq) {
        return { ok: false, stale: true };
      }
      this.cache.set(key, { data, ts: this.nowFn() });
      this.loading = false;
      this._commitData(key, data, render);
      return { ok: true, data };
    } catch (err) {
      if (this.destroyed || token !== this.loadSeq) {
        return { ok: false, stale: true };
      }
      this.loading = false;
      if (typeof this.host.setRefreshing === "function") {
        this.host.setRefreshing(false);
      }
      const info = describeError(err);
      const stillVisible = Boolean(this.currentData) && this.currentDataKey === key;

      if (stillVisible) {
        if (key === "settings") {
          this.settingsMeta.refreshError = err;
        }
        this.host.render(render( this.currentData ));
        if (key !== "settings") {
          this.host.toast(`${info.title}. Показаны последние загруженные данные.`);
        }
      } else {
        this.currentData = null;
        this.currentDataKey = null;
        this.host.render(renderErrorState(err, { contextLabel: label }));
      }
      return { ok: false, error: err };
    }
  }

  async refresh({ background = false } = {}) {
    // Clear caches so navigating afterwards also shows fresh data.
    this.cache.clear();
    if (this.route.name === "settings" && this.currentData) {
      this.settingsMeta.refreshing = true;
      this.settingsMeta.refreshError = null;
      this.host.render(renderSettings(this.currentData, this.prefs, this.settingsMeta));
    }
    const res = await this._loadForRoute({ force: true, background });
    if (this.route.name === "settings") {
      this.settingsMeta.refreshing = false;
      if (res.ok) this.settingsMeta.refreshError = null;
      else if (this.currentData) this.settingsMeta.refreshError = res.error;
      if (this.currentData && this.currentDataKey === "settings") {
        this.host.render(renderSettings(this.currentData, this.prefs, this.settingsMeta));
      }
    }
    if (res.ok && !background) {
      this.host.toast("Данные обновлены");
    }
    return res;
  }

  // -------------------------------------------------------------------------
  // Compare custom ranges
  // -------------------------------------------------------------------------

  setCompareField(field, value) {
    if (!(field in this.compareState.range)) return;
    this.compareState.range[field] = String(value || "").slice(0, 10);
  }

  async runCompare() {
    const range = { ...this.compareState.range };
    const errMsg = validateCompareRange(range);
    if (errMsg) {
      this.compareState.error = null;
      this.compareState.errorMessage = errMsg;
      this.compareState.result = null;
      this._renderCompareIfVisible();
      return { ok: false, validation: errMsg };
    }

    const token = ++this.compareSeq;
    this.compareState.loading = true;
    this.compareState.error = null;
    this.compareState.errorMessage = "";
    this._renderCompareIfVisible();

    try {
      const res = await this.api.compare(range);
      if (this.destroyed || token !== this.compareSeq) return { ok: false, stale: true };
      this.compareState.result = res;
      this.compareState.error = null;
      this.compareState.errorMessage = "";
      return { ok: true, data: res };
    } catch (err) {
      if (this.destroyed || token !== this.compareSeq) return { ok: false, stale: true };
      this.compareState.result = null;
      this.compareState.error = err;
      this.compareState.errorMessage = "";
      return { ok: false, error: err };
    } finally {
      if (!this.destroyed && token === this.compareSeq) {
        this.compareState.loading = false;
        this._renderCompareIfVisible();
      }
    }
  }

  _renderCompareIfVisible() {
    if (
      this.route.name === "reports" &&
      this.ui.reportTab === "compare" &&
      this.currentData &&
      this.currentData.presets
    ) {
      this.host.render(renderReports(this.currentData, this.ui, this.compareState));
    }
  }

  // -------------------------------------------------------------------------
  // Event actions (invoked by DOM delegation in main.js or directly in tests)
  // -------------------------------------------------------------------------

  async handleAction(action, dataset = {}) {
    const value = dataset.value;
    switch (action) {
      case "retry":
      case "refresh":
        return this.refresh();

      case "set-stats-period":
        if (value && ["today", "7d", "30d", "all"].includes(value)) {
          this.ui.statsPeriod = value;
          if (value === "today") this.ui.statsGroup = "day";
          this._syncChrome(this.route, "stats", false);
          return this._loadForRoute();
        }
        break;

      case "set-stats-group":
        if (value === "day" || value === "week") {
          this.ui.statsGroup = value;
          this._renderCurrentFromCacheOnly();
        }
        break;

      case "set-prod-period":
        if (value && ["today", "7d", "30d", "all"].includes(value)) {
          this.ui.prodPeriod = value;
          if (value === "today") this.ui.prodGroup = "day";
          this._syncChrome(this.route, "productivity", false);
          return this._loadForRoute();
        }
        break;

      case "set-prod-group":
        if (value === "day" || value === "week") {
          this.ui.prodGroup = value;
          this._renderCurrentFromCacheOnly();
        }
        break;

      case "set-project-sort":
        if (["total", "week", "today"].includes(value)) {
          this.ui.projectsSort = value;
          this._renderCurrentFromCacheOnly();
        }
        break;

      case "clear-project-search":
        this.ui.projectsQuery = "";
        this._renderCurrentFromCacheOnly();
        break;

      case "open-project": {
        const name = dataset.project;
        if (name) return this.navigate("project", name);
        break;
      }

      case "open-day": {
        const date = dataset.date || value;
        if (date && parseIsoLocal(date)) return this.navigate("day", date);
        break;
      }

      case "days-prev":
        if (this.ui.daysWeekStart) {
          this.ui.daysWeekStart = shiftIsoDate(this.ui.daysWeekStart, -7);
          return this._loadForRoute();
        }
        break;

      case "days-next":
        if (this.ui.daysWeekStart && this.ui.daysWeekStart < mondayOfWeekIso(this.ui.todayIso)) {
          this.ui.daysWeekStart = shiftIsoDate(this.ui.daysWeekStart, 7);
          return this._loadForRoute();
        }
        break;

      case "days-current":
        this.ui.daysWeekStart = mondayOfWeekIso(this.ui.todayIso);
        return this._loadForRoute();

      case "clear-day-filters":
        this.ui.dayFilterApp = "";
        this.ui.dayFilterDomain = "";
        this.ui.dayFilterProject = "";
        this._renderCurrentFromCacheOnly();
        break;

      case "set-report-tab":
        if (["daily", "weekly", "compare", "best"].includes(value)) {
          this.ui.reportTab = value;
          this._renderCurrentFromCacheOnly();
        }
        break;

      case "run-compare":
        return this.runCompare();

      case "copy-report": {
        const kind = dataset.reportKind === "weekly" ? "weekly" : "daily";
        const block = this.currentData && this.currentData[kind];
        const text = block && typeof block.text === "string" ? block.text : "";
        if (!text) {
          this.host.toast("Текст отчёта ещё не загружен");
          return { ok: false };
        }
        try {
          const ok = typeof this.host.copyText === "function" ? await this.host.copyText(text) : false;
          this.host.toast(ok ? "Отчёт скопирован в буфер обмена" : "Не удалось скопировать — выделите текст вручную");
          return { ok: Boolean(ok) };
        } catch {
          this.host.toast("Не удалось скопировать — выделите текст вручную");
          return { ok: false };
        }
      }

      case "set-accent":
        if (["violet", "blue", "emerald", "amber"].includes(value)) {
          this.setPref("accent", value);
        }
        break;

      case "set-auto-refresh":
        this.setPref("autoRefreshSec", Number(value) || 0);
        break;

      case "reset-prefs":
        this.prefs = this.prefsStore.reset();
        this.applyPrefs();
        if (this.route.name === "settings" && this.currentData) {
          this.host.render(renderSettings(this.currentData, this.prefs, this.settingsMeta));
        }
        this.host.toast("Настройки отображения сброшены");
        break;

      default:
        break;
    }
    return undefined;
  }

  handleInput(targetId, value) {
    if (targetId === "project-search") {
      this.ui.projectsQuery = String(value || "");
      if (this.route.name === "projects" && this.currentData && this.currentData.projects) {
        this._renderCurrentFromCacheOnly();
      }
      return;
    }
  }

  handleChange(targetId, value, extra = {}) {
    if (targetId === "report-date") {
      if (value && parseIsoLocal(value)) {
        this.ui.reportDate = value;
        return this._loadForRoute();
      }
      return undefined;
    }
    if (targetId === "report-week-end") {
      if (value && parseIsoLocal(value)) {
        this.ui.reportWeekEnd = value;
        return this._loadForRoute();
      }
      return undefined;
    }
    if (
      targetId === "day-filter-app" ||
      targetId === "day-filter-domain" ||
      targetId === "day-filter-project"
    ) {
      const v = value == null ? "" : String(value);
      if (targetId === "day-filter-app") this.ui.dayFilterApp = v;
      else if (targetId === "day-filter-domain") this.ui.dayFilterDomain = v;
      else this.ui.dayFilterProject = v;
      if (this.route.name === "day" && this.currentData) {
        this._renderCurrentFromCacheOnly();
      }
      return undefined;
    }
    if (extra.compareField) {
      this.setCompareField(extra.compareField, value);
      return undefined;
    }
    if (extra.prefToggle) {
      this.setPref(extra.prefToggle, Boolean(value));
      return undefined;
    }
    return undefined;
  }

  destroy() {
    this.destroyed = true;
    this.loadSeq += 1;
    this.compareSeq += 1;
    if (this.autoTimer !== null) {
      clearInterval(this.autoTimer);
      this.autoTimer = null;
    }
    if (typeof this.host.cleanup === "function") {
      this.host.cleanup();
    }
  }
}

