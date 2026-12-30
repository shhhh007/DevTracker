// Pure HTML renderers for Mini App sections (no direct DOM access — testable).
import {
  escapeHtml,
  escapeAttr,
  formatDuration,
  formatHours,
  formatHm,
  formatSignedDuration,
  formatPercent,
  formatDeltaPercent,
  formatDateShort,
  formatDateFull,
  formatDateWithWeekday,
  weekdayShortRu,
  addDaysIso,
  mondayOfWeekIso,
  relativeDayLabel,
  pluralizeRu,
  projectDisplayName,
} from "./format.js";
import { describeError } from "./api.js";
import {
  SOURCE_META,
  SOURCE_KEYS,
  hourlyBarChart,
  periodBarChart,
  sourceDonut,
  distributionRows,
} from "./charts.js";

export const SECTION_TITLES = {
  home: "Главная",
  stats: "Статистика",
  days: "Дни",
  projects: "Проекты",
  productivity: "Продуктивность",
  reports: "Отчёты",
  settings: "Настройки",
};

export function renderLoading(label = "Загрузка данных…") {
  return `<div class="view-anim" aria-busy="true">
    <div class="loading-banner">
      <span class="spinner" aria-hidden="true"></span>
      <span>${escapeHtml(label)}</span>
    </div>
    <div class="skeleton skeleton-hero"></div>
    <div class="kpi-grid">
      <div class="skeleton skeleton-kpi"></div>
      <div class="skeleton skeleton-kpi"></div>
      <div class="skeleton skeleton-kpi"></div>
      <div class="skeleton skeleton-kpi"></div>
    </div>
    <div class="skeleton skeleton-chart"></div>
  </div>`;
}

export function renderErrorState(err, { contextLabel = "" } = {}) {
  const info = describeError(err);
  const ctx = contextLabel ? `<div class="error-context">${escapeHtml(contextLabel)}</div>` : "";
  return `<section class="card state-card error-card view-anim" data-state="error" data-error-kind="${escapeAttr(info.kind)}" data-error-code="${escapeAttr(info.code)}">
    <div class="state-icon error-icon" aria-hidden="true">
      <svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 8v4M12 16h.01"/></svg>
    </div>
    <h2 class="state-title">${escapeHtml(info.title)}</h2>
    <p class="state-text">${escapeHtml(info.message)}</p>
    ${ctx}
    ${info.reopenHint ? `<p class="state-hint">Как переоткрыть: Telegram → чат с ботом → команда /start → кнопка «📱 Открыть DevTracker».</p>` : ""}
    <div class="state-actions">
      <button type="button" class="btn btn-primary" data-action="retry">${escapeHtml(info.retryLabel)}</button>
      <button type="button" class="btn btn-ghost" data-nav="home">На главную</button>
    </div>
    <div class="error-code">Код: ${escapeHtml(info.code)}</div>
  </section>`;
}

export function renderInlineError(err) {
  const info = describeError(err);
  return `<div class="inline-error" role="alert" data-state="inline-error">
    <span>${escapeHtml(info.title)}: ${escapeHtml(info.message)}</span>
  </div>`;
}

export function renderEmptyState({ title, text, actionLabel = "", actionAttr = "", icon = "chart" } = {}) {
  const svg =
    icon === "folder"
      ? `<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>`
      : `<path d="M3 3v18h18"/><path d="M7 14l4-4 3 3 5-6"/>`;
  return `<div class="empty-state" data-state="empty">
    <div class="state-icon" aria-hidden="true">
      <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${svg}</svg>
    </div>
    <div class="empty-title">${escapeHtml(title)}</div>
    <p class="empty-text">${escapeHtml(text)}</p>
    ${actionLabel ? `<button type="button" class="btn btn-ghost btn-sm" ${actionAttr}>${escapeHtml(actionLabel)}</button>` : ""}
  </div>`;
}

export function renderSkeletonInitial() {
  return renderLoading("Подключение к DevTracker…");
}

// ---------------------------------------------------------------------------
// Shared pieces
// ---------------------------------------------------------------------------

function sourceIconSvg(source) {
  switch (source) {
    case "stepik":
      return `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 10L12 5 2 10l10 5 10-5z"/><path d="M6 12v5c0 1.5 2.7 3 6 3s6-1.5 6-3v-5"/></svg>`;
    case "github":
      return `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="6" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="8" r="2.5"/><path d="M6 8.5v7M18 10.5c0 3-3.5 3.5-9 4"/></svg>`;
    case "vscode":
      return `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M8 6l-5 6 5 6M16 6l5 6-5 6M14 4l-4 16"/></svg>`;
    case "powershell":
      return `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M12 15h5"/></svg>`;
    default:
      return `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>`;
  }
}

export function sourceBadge(source) {
  const meta = SOURCE_META[source];
  if (!meta) return "";
  return `<span class="source-chip" style="--chip-color:${meta.color}">${sourceIconSvg(source)}<span>${escapeHtml(meta.label)}</span></span>`;
}

function deltaBadge(seconds, percent) {
  const d = formatSignedDuration(seconds);
  const p = formatDeltaPercent(percent);
  const cls = Number(seconds) > 0 ? "delta-up" : Number(seconds) < 0 ? "delta-down" : "delta-flat";
  return `<span class="delta-badge ${cls}">${escapeHtml(d)}${p ? ` · ${escapeHtml(p)}` : ""}</span>`;
}

function eventsListHtml(events = [], { limit = 20 } = {}) {
  if (!events || !events.length) {
    return renderEmptyState({
      title: "Событий пока нет",
      text: "Когда DevTracker зафиксирует активность (окно приложения или сайт), здесь появится хронология.",
    });
  }
  return `<div class="timeline">${events
    .slice(0, limit)
    .map((ev) => {
      const srcMeta = SOURCE_META[ev.source];
      const color = srcMeta ? srcMeta.color : ev.productive ? "var(--accent)" : "#64748b";
      const title = ev.project
        ? projectDisplayName(ev.project)
        : ev.domain || ev.app || (srcMeta ? srcMeta.label : "Активность");
      const subParts = [];
      if (ev.app && ev.app !== title) subParts.push(ev.app);
      if (ev.domain && ev.domain !== title) subParts.push(ev.domain);
      if (srcMeta) subParts.push(srcMeta.label);
      const sub = subParts.join(" · ") || ev.kind || "активность";
      const liveBadge = ev.live
        ? `<span class="live-pill"><span class="live-dot"></span>Сейчас</span>`
        : "";
      const prodDot = ev.productive
        ? `<span class="prod-tag" title="Продуктивный источник">Продуктивно</span>`
        : "";
      return `<div class="timeline-item${ev.live ? " is-live" : ""}">
        <div class="timeline-icon" style="color:${color};background:color-mix(in srgb, ${color} 14%, transparent)">${sourceIconSvg(ev.source)}</div>
        <div class="timeline-body">
          <div class="timeline-title">${escapeHtml(title)}${liveBadge}</div>
          <div class="timeline-sub">${escapeHtml(ev.start_hm || "—")}–${escapeHtml(ev.end_hm || "—")} · ${escapeHtml(sub)}</div>
        </div>
        <div class="timeline-right">
          <div class="timeline-dur">${escapeHtml(formatDuration(ev.duration_seconds))}</div>
          ${prodDot}
        </div>
      </div>`;
    })
    .join("")}</div>`;
}

function projectsMiniList(projects = [], { limit = 5, action = "open-project" } = {}) {
  if (!projects || !projects.length) {
    return renderEmptyState({
      title: "Нет проектов за период",
      text: "Проекты определяются автоматически по папкам VS Code и рабочим каталогам.",
      icon: "folder",
    });
  }
  return `<div class="rank-list">${projects
    .slice(0, limit)
    .map((p, idx) => {
      const name = p.name || "Без проекта";
      const secs = p.total_seconds ?? p.totalSeconds ?? 0;
      const share = p.share_percent != null ? Math.max(0, Math.min(100, Number(p.share_percent))) : 0;
      const clickable = action ? `data-action="${action}" data-project="${escapeAttr(name)}"` : "";
      const tag = action ? "button" : "div";
      return `<${tag} type="${action ? "button" : ""}" class="rank-item${action ? " rank-clickable" : ""}" ${clickable}>
        <span class="rank-num">${idx + 1}</span>
        <div class="rank-main">
          <div class="rank-title">${escapeHtml(projectDisplayName(name))}</div>
          ${action ? `<div class="progress-track slim"><div class="progress-fill accent-fill" style="width:${share.toFixed(1)}%"></div></div>` : ""}
        </div>
        <div class="rank-right">
          <div class="rank-val">${escapeHtml(p.total_hm || formatDuration(secs))}</div>
          ${p.share_percent != null ? `<div class="rank-sub">${formatPercent(p.share_percent, 0)}</div>` : ""}
        </div>
      </${tag}>`;
    })
    .join("")}</div>`;
}

function segControl(items, activeValue, action) {
  return `<div class="seg-control" role="tablist">${items
    .map(
      (it) =>
        `<button type="button" role="tab" aria-selected="${String(it.value === activeValue)}" class="seg-btn${
          it.value === activeValue ? " active" : ""
        }" data-action="${action}" data-value="${escapeAttr(String(it.value))}">${escapeHtml(it.label)}</button>`
    )
    .join("")}</div>`;
}

// ---------------------------------------------------------------------------
// 1. Главная
// ---------------------------------------------------------------------------

export function renderHome(data, prefs) {
  const live = data.current_activity;
  const hasToday = Number(data.tracked_seconds) > 0 || Number(data.productive_seconds) > 0;
  const hasAny = Boolean(data.has_data) || hasToday || Boolean(live);

  const liveCard = live
    ? `<div class="live-banner">
        <div class="live-banner-left">
          <span class="live-dot pulse"></span>
          <div>
            <div class="live-label">Сейчас отслеживается</div>
            <div class="live-title">${escapeHtml(live.project ? projectDisplayName(live.project) : live.domain || live.app || "Активность")}</div>
          </div>
        </div>
        <div class="live-dur">${escapeHtml(formatDuration(live.duration_seconds))}</div>
      </div>`
    : "";

  const hero = `<section class="card hero-card">
    <div class="hero-top">
      <span class="eyebrow">Общее время активности сегодня</span>
      <span class="date-pill">${escapeHtml(formatDateFull(data.date))}</span>
    </div>
    <div class="hero-value">${escapeHtml(formatHm(data.tracked_hm, data.tracked_seconds))}</div>
    <div class="hero-subline">
      <span>Продуктивно: <strong>${escapeHtml(formatHm(data.productive_hm, data.productive_seconds))}</strong></span>
      <span class="sep">·</span>
      <span>${formatPercent(data.productive_share_percent, 0)} времени</span>
    </div>
    <div class="hero-compare">
      <div>
        <div class="muted-label">Продуктивное ко вчера</div>
        <div class="compare-row">${deltaBadge(data.delta_seconds, data.delta_percent)}<span class="muted-xs">вчера: ${escapeHtml(formatHm("", data.yesterday_productive_seconds))}</span></div>
      </div>
      <div>
        <div class="muted-label">Общее ко вчера</div>
        <div class="compare-row"><span class="delta-badge ${Number(data.tracked_delta_seconds) >= 0 ? "delta-up" : "delta-down"}">${escapeHtml(formatSignedDuration(data.tracked_delta_seconds))}</span><span class="muted-xs">вчера: ${escapeHtml(formatHm("", data.yesterday_tracked_seconds))}</span></div>
      </div>
    </div>
  </section>`;

  const kpi = `<div class="kpi-grid">
    <div class="card kpi-card">
      <div class="kpi-label">Продуктивное</div>
      <div class="kpi-value accent-text">${escapeHtml(formatHm(data.productive_hm, data.productive_seconds))}</div>
      <div class="kpi-foot">${formatPercent(data.productive_share_percent, 0)} от активности</div>
    </div>
    <div class="card kpi-card">
      <div class="kpi-label">Активных проектов</div>
      <div class="kpi-value">${Number(data.active_projects_count) || 0}</div>
      <div class="kpi-foot">сегодня, с продуктивным кодом</div>
    </div>
  </div>`;

  const emptyBanner = !hasAny
    ? `<section class="card">${renderEmptyState({
        title: "Данных за сегодня пока нет",
        text: "DevTracker показывает только реальные интервалы активности с вашего компьютера. Начните работу в VS Code, PowerShell, на Stepik или GitHub — цифры появятся автоматически.",
        actionLabel: "Обновить",
        actionAttr: 'data-action="refresh"',
      })}</section>`
    : "";

  const todayDist = [
    { source: "stepik", label: "Stepik", seconds: data.by_source?.stepik || 0, percent: data.productive_seconds > 0 ? (100 * (data.by_source?.stepik || 0)) / data.productive_seconds : 0 },
    { source: "github", label: "GitHub", seconds: data.by_source?.github || 0, percent: data.productive_seconds > 0 ? (100 * (data.by_source?.github || 0)) / data.productive_seconds : 0 },
    { source: "vscode", label: "VS Code", seconds: data.by_source?.vscode || 0, percent: data.productive_seconds > 0 ? (100 * (data.by_source?.vscode || 0)) / data.productive_seconds : 0 },
    { source: "powershell", label: "PowerShell", seconds: data.by_source?.powershell || 0, percent: data.productive_seconds > 0 ? (100 * (data.by_source?.powershell || 0)) / data.productive_seconds : 0 },
  ];

  return `<div class="view-anim space-y" data-screen="home">
    ${liveCard}
    ${hero}
    ${kpi}
    ${emptyBanner}
    <section class="card">
      <div class="card-head">
        <h2 class="card-title">Активность за день</h2>
        <span class="card-meta">по часам · ${escapeHtml(data.timezone || "Europe/Berlin")}</span>
      </div>
      <div class="chart-legend">
        <span class="legend-item"><span class="dot accent-dot"></span>Продуктивное</span>
        ${prefs.showTracked ? `<span class="legend-item"><span class="dot muted-dot"></span>Общее</span>` : ""}
      </div>
      ${hourlyBarChart({ items: data.hourly || [], showSecondary: prefs.showTracked })}
      ${prefs.showTracked ? `<div class="chart-foot">Наведите на столбец, чтобы увидеть точные значения за час.</div>` : ""}
    </section>
    <section class="card">
      <div class="card-head">
        <h2 class="card-title">Источники сегодня</h2>
        <button type="button" class="link-btn" data-nav="productivity">Подробнее →</button>
      </div>
      ${distributionRows(todayDist)}
      <div class="hint-line">Учитываются только Stepik, GitHub, VS Code и PowerShell.</div>
    </section>
    <section class="card">
      <div class="card-head">
        <h2 class="card-title">Топ проектов сегодня</h2>
        <button type="button" class="link-btn" data-nav="projects">Все →</button>
      </div>
      ${projectsMiniList(data.top_projects || [], { limit: 5, action: "open-project" })}
    </section>
    <section class="card">
      <div class="card-head">
        <h2 class="card-title">Последние события</h2>
        <span class="card-meta">${(data.recent_events || []).length}</span>
      </div>
      ${eventsListHtml(data.recent_events || [], { limit: 20 })}
    </section>
  </div>`;
}

// ---------------------------------------------------------------------------
// 2. Статистика
// ---------------------------------------------------------------------------

export function renderStats(data, ui, prefs) {
  const period = ui.statsPeriod || data.period || "7d";
  const group = period === "today" ? "day" : ui.statsGroup || "day";
  const seriesItems = group === "week" ? data.weekly || [] : data.daily || [];
  const prev = data.previous;

  const comparisonCard = prev
    ? `<section class="card">
        <div class="card-head">
          <h2 class="card-title">Сравнение с прошлым периодом</h2>
          <span class="card-meta">${escapeHtml(formatDateShort(prev.start))} — ${escapeHtml(formatDateShort(prev.end))}</span>
        </div>
        <div class="compare-grid">
          <div class="compare-box">
            <div class="muted-label">Продуктивное</div>
            <div class="compare-big">${escapeHtml(formatHm(data.productive_hm, data.productive_seconds))}</div>
            ${deltaBadge(prev.delta_seconds, prev.delta_percent)}
          </div>
          <div class="compare-box">
            <div class="muted-label">Прошлый период</div>
            <div class="compare-big muted-value">${escapeHtml(prev.productive_hm || formatDuration(prev.productive_seconds))}</div>
            <div class="muted-xs">те же ${data.days_count} ${pluralizeRu(data.days_count, ["день", "дня", "дней"])}</div>
          </div>
        </div>
      </section>`
    : "";

  const chartHtml =
    group === "week"
      ? periodBarChart({ items: seriesItems, mode: "week", stackBySource: false, showTracked: prefs.showTracked })
      : periodBarChart({ items: seriesItems, mode: "day", stackBySource: false, showTracked: prefs.showTracked });

  return `<div class="view-anim space-y" data-screen="stats">
    ${segControl(
      [
        { value: "today", label: "Сегодня" },
        { value: "7d", label: "7 дней" },
        { value: "30d", label: "30 дней" },
        { value: "all", label: "Всё время" },
      ],
      period,
      "set-stats-period"
    )}
    <section class="card">
      <div class="hero-top">
        <span class="eyebrow">Продуктивное время</span>
        <span class="date-pill">${escapeHtml(formatDateShort(data.start))} — ${escapeHtml(formatDateShort(data.end))}</span>
      </div>
      <div class="hero-value">${escapeHtml(data.productive_hm || formatDuration(data.productive_seconds))}</div>
      <div class="hero-subline">Общее время активности: <strong>${escapeHtml(data.tracked_hm || formatDuration(data.tracked_seconds))}</strong></div>
      <div class="kpi-grid compact-kpis">
        <div class="mini-stat"><div class="muted-label">Среднее / активный день</div><div class="mini-val">${escapeHtml(data.avg_active_day_hm || formatDuration(data.avg_active_day_seconds))}</div></div>
        <div class="mini-stat"><div class="muted-label">Активных дней</div><div class="mini-val">${Number(data.active_days) || 0} из ${Number(data.days_count) || 0}</div></div>
      </div>
    </section>
    ${comparisonCard}
    <section class="card">
      <div class="card-head">
        <h2 class="card-title">График активности</h2>
        ${period !== "today"
          ? segControl(
              [
                { value: "day", label: "По дням" },
                { value: "week", label: "По неделям" },
              ],
              group,
              "set-stats-group"
            )
          : `<span class="card-meta">сегодня</span>`}
      </div>
      ${data.has_data
        ? `${prefs.showTracked ? `<div class="chart-legend"><span class="legend-item"><span class="dot accent-dot"></span>Продуктивное</span><span class="legend-item"><span class="dot muted-dot"></span>Общее</span></div>` : ""}${chartHtml}`
        : renderEmptyState({
            title: "Нет данных за выбранный период",
            text: "За этот период DevTracker не записал продуктивных интервалов. Попробуйте выбрать другой период.",
          })}
    </section>
    <section class="card">
      <div class="card-head">
        <h2 class="card-title">Распределение по источникам</h2>
      </div>
      ${sourceDonut(data.distribution || [], data.productive_hm || formatDuration(data.productive_seconds))}
    </section>
    ${data.domains && data.domains.length
      ? `<section class="card">
          <div class="card-head"><h2 class="card-title">Домены Stepik и GitHub</h2><span class="card-meta">${data.domains.length}</span></div>
          <div class="simple-list">${data.domains
            .slice(0, 8)
            .map(
              (d) =>
                `<div class="simple-row"><span class="mono-sm">${escapeHtml(d.domain)}</span><strong>${escapeHtml(d.total_hm || formatDuration(d.total_seconds))}</strong></div>`
            )
            .join("")}</div>
        </section>`
      : ""}
  </div>`;
}

// ---------------------------------------------------------------------------
// 3. Проекты
// ---------------------------------------------------------------------------

export function renderProjects(data, ui) {
  const sortBy = ui.projectsSort || "total";
  const query = String(ui.projectsQuery || "").trim().toLowerCase();
  const keyMap = { total: "total_seconds", week: "week_seconds", today: "today_seconds" };
  const sortKey = keyMap[sortBy] || "total_seconds";

  const all = Array.isArray(data.projects) ? data.projects : [];
  const rows = all
    .filter((p) => !query || String(p.name || "").toLowerCase().includes(query))
    .slice()
    .sort((a, b) => (Number(b[sortKey]) || 0) - (Number(a[sortKey]) || 0) || String(a.name).localeCompare(String(b.name), "ru"));

  const maxVal = Math.max(1, ...rows.map((r) => Number(r[sortKey]) || 0));

  const listHtml = !all.length
    ? renderEmptyState({
        title: "Проектов пока нет",
        text: "DevTracker привязывает время к папкам проектов VS Code и рабочим каталогам PowerShell. Как только вы поработаете в проекте, он появится здесь.",
        icon: "folder",
      })
    : !rows.length
    ? renderEmptyState({
        title: "Ничего не найдено",
        text: "По вашему запросу нет проектов. Измените поисковый запрос.",
        icon: "folder",
        actionLabel: "Сбросить поиск",
        actionAttr: 'data-action="clear-project-search"',
      })
    : `<div class="projects-list">${rows
        .map((p, i) => {
          const secs = Number(p[sortKey]) || 0;
          const width = Math.max(0, Math.min(100, (secs / maxVal) * 100));
          const name = p.name || "Без проекта";
          return `<button type="button" class="card project-card" data-action="open-project" data-project="${escapeAttr(name)}">
            <div class="project-top">
              <span class="project-rank">${i + 1}</span>
              <div class="project-name">${escapeHtml(projectDisplayName(name))}</div>
              <div class="project-time">${escapeHtml(formatDuration(secs))}</div>
              <svg class="chevron" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18l6-6-6-6"/></svg>
            </div>
            <div class="progress-track"><div class="progress-fill accent-fill" style="width:${width.toFixed(1)}%"></div></div>
            <div class="project-meta">
              <span>Всего: ${escapeHtml(p.total_hm || formatDuration(p.total_seconds))} · ${formatPercent(p.share_percent, 0)}</span>
              <span>Неделя: ${escapeHtml(formatDuration(p.week_seconds))} · Сегодня: ${escapeHtml(formatDuration(p.today_seconds))}</span>
            </div>
            <div class="project-last">Последняя активность: ${p.last_active_date ? escapeHtml(relativeDayLabel(p.last_active_date, ui.todayIso)) : "—"} · ${Number(p.sessions) || 0} ${pluralizeRu(p.sessions, ["сессия", "сессии", "сессий"])}</div>
          </button>`;
        })
        .join("")}</div>`;

  return `<div class="view-anim space-y" data-screen="projects">
    <section class="card summary-strip">
      <div>
        <div class="muted-label">Проектов с продуктивным временем</div>
        <div class="summary-number">${Number(data.total_projects) || 0}</div>
      </div>
      <div class="text-right">
        <div class="muted-label">Суммарное время</div>
        <div class="summary-number accent-text">${escapeHtml(data.total_hm || formatDuration(data.total_seconds))}</div>
      </div>
    </section>
    <div class="search-box">
      <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
      <input type="search" class="search-input" id="project-search" placeholder="Поиск проекта…" value="${escapeAttr(ui.projectsQuery || "")}" autocomplete="off" aria-label="Поиск проекта" />
    </div>
    ${segControl(
      [
        { value: "total", label: "За всё время" },
        { value: "week", label: "За неделю" },
        { value: "today", label: "Сегодня" },
      ],
      sortBy,
      "set-project-sort"
    )}
    ${listHtml}
  </div>`;
}

export function renderProjectDetail(data) {
  if (!data || data.found === false) {
    return `<div class="view-anim space-y" data-screen="project-detail">
      <section class="card">
        ${renderEmptyState({
          title: "Проект не найден в продуктивной истории",
          text: "Возможно, время по этому проекту ещё не накоплено или проект не входит в продуктивные источники.",
          icon: "folder",
          actionLabel: "К списку проектов",
          actionAttr: 'data-nav="projects"',
        })}
      </section>
    </div>`;
  }

  return `<div class="view-anim space-y" data-screen="project-detail">
    <section class="card hero-card">
      <div class="eyebrow">Проект</div>
      <h1 class="detail-title">${escapeHtml(projectDisplayName(data.name))}</h1>
      <div class="hero-value">${escapeHtml(data.total_hm || formatDuration(data.total_seconds))}</div>
      <div class="hero-subline">Доля в продуктивном времени: <strong>${formatPercent(data.share_percent, 0)}</strong></div>
      <div class="kpi-grid compact-kpis">
        <div class="mini-stat"><div class="muted-label">Сегодня</div><div class="mini-val">${escapeHtml(formatDuration(data.today_seconds))}</div></div>
        <div class="mini-stat"><div class="muted-label">Последние 7 дней</div><div class="mini-val">${escapeHtml(data.week_hm || formatDuration(data.week_seconds))}</div></div>
      </div>
      <div class="compare-row" style="margin-top:10px">${deltaBadge(data.delta_seconds, null)}<span class="muted-xs">к предыдущим 7 дням</span></div>
    </section>

    <section class="card">
      <div class="card-head"><h2 class="card-title">Статистика проекта</h2></div>
      <div class="kv-grid">
        <div class="kv-item"><span class="muted-label">Активных дней</span><strong>${Number(data.active_days) || 0}</strong></div>
        <div class="kv-item"><span class="muted-label">Среднее / активный день</span><strong>${escapeHtml(data.avg_active_day_hm || formatDuration(data.avg_active_day_seconds))}</strong></div>
        <div class="kv-item"><span class="muted-label">Лучший день</span><strong>${data.best_day ? `${escapeHtml(formatDateShort(data.best_day))} (${escapeHtml(formatDuration(data.best_day_seconds))})` : "—"}</strong></div>
        <div class="kv-item"><span class="muted-label">Интервалов активности</span><strong>${Number(data.sessions) || 0}</strong></div>
      </div>
    </section>

    <section class="card">
      <div class="card-head"><h2 class="card-title">Активность за 30 дней</h2></div>
      ${Number(data.total_seconds) > 0 ? periodBarChart({ items: (data.daily || []).map((d) => ({ ...d, productive_seconds: d.total_seconds })), mode: "day" }) : renderEmptyState({ title: "Нет интервалов", text: "За последние 30 дней по проекту нет записей." })}
    </section>

    <section class="card">
      <div class="card-head"><h2 class="card-title">Источники проекта</h2></div>
      ${sourceDonut(data.distribution || [], data.total_hm || formatDuration(data.total_seconds))}
    </section>

    <section class="card">
      <div class="card-head"><h2 class="card-title">История активности</h2><span class="card-meta">${(data.history || []).length}</span></div>
      ${eventsListHtml(data.history || [], { limit: 50 })}
    </section>
  </div>`;
}

// ---------------------------------------------------------------------------
// 3a. Дни (неделя) и день (детали по дате)
// ---------------------------------------------------------------------------

const NO_VALUE_SENTINEL = "__none__";

function breakdownRows(rows, labelKey, { total = 0, limit = 8, mono = false, noneLabel = "Без проекта" } = {}) {
  const list = (Array.isArray(rows) ? rows : []).slice(0, limit);
  if (!list.length) {
    return `<div class="muted-center">Нет данных</div>`;
  }
  return `<div class="simple-list">${list
    .map((row) => {
      const raw = String(row?.[labelKey] ?? "").trim();
      const name = raw || noneLabel;
      const secs = Number(row?.total_seconds) || 0;
      const pct = total > 0 ? formatPercent((100 * secs) / total, 0) : "0%";
      const nameHtml = mono
        ? `<span class="mono-sm">${escapeHtml(name)}</span>`
        : escapeHtml(name);
      return `<div class="simple-row">${nameHtml}<span class="row-val"><strong>${escapeHtml(
        formatDuration(secs)
      )}</strong><span class="row-pct">${pct}</span></span></div>`;
    })
    .join("")}</div>`;
}

function uniqueFilterValues(intervals, key) {
  const values = new Set();
  let hasNone = false;
  for (const iv of intervals || []) {
    const raw = String(iv?.[key] ?? "").trim();
    if (raw) values.add(raw);
    else hasNone = true;
  }
  return {
    items: [...values].sort((a, b) => a.localeCompare(b, "ru")),
    hasNone,
  };
}

function dayFilterSelect({ id, label, values, active, noneLabel }) {
  const opts = [`<option value=""${active === "" ? " selected" : ""}>Все</option>`];
  if (values.hasNone) {
    opts.push(
      `<option value="${NO_VALUE_SENTINEL}"${active === NO_VALUE_SENTINEL ? " selected" : ""}>${escapeHtml(
        noneLabel
      )}</option>`
    );
  }
  for (const value of values.items) {
    opts.push(
      `<option value="${escapeAttr(value)}"${active === value ? " selected" : ""}>${escapeHtml(value)}</option>`
    );
  }
  return `<label class="day-filter"><span class="day-filter-label">${escapeHtml(
    label
  )}</span><select id="${id}" class="input day-filter-select" data-action-change="${id}">${opts.join(
    ""
  )}</select></label>`;
}

export function renderDays(data, ui) {
  const weekStart = data?.week_start || "";
  const todayIso = data?.today_iso || ui?.todayIso || "";
  const days = Array.isArray(data?.days) ? data.days : [];
  const weekEnd = addDaysIso(weekStart, 6);
  const isCurrentWeek = Boolean(weekStart) && mondayOfWeekIso(todayIso) === weekStart;
  const canPrev = Boolean(weekStart);
  const canNext = Boolean(weekStart) && !isCurrentWeek;

  const cells = days
    .map((d) => {
      const date = d?.date || "";
      const total = Number(d?.total_seconds) || 0;
      const productive = Number(d?.productive_seconds) || 0;
      const hasError = Boolean(d?.error);
      const state = hasError ? "error" : total > 0 ? "has-data" : "no-data";
      const isToday = Boolean(todayIso && date === todayIso);
      const dayNum = date.slice(8, 10).replace(/^0/, "") || "—";
      const totalLabel = hasError ? "Ошибка" : formatHours(total);
      const prodLabel = hasError ? "Нет связи" : total > 0 ? formatHours(productive) : "—";
      const stateLabel = state === "no-data" ? " — нет данных" : state === "error" ? " — ошибка загрузки" : "";
      return `<button type="button" class="day-cell state-${state}${isToday ? " is-today" : ""}" data-action="open-day" data-date="${escapeAttr(
        date
      )}" data-value="${escapeAttr(date)}" data-day-state="${state}" aria-label="${escapeAttr(
        `${formatDateWithWeekday(date)}${stateLabel}`
      )}">
        <span class="day-week">${escapeHtml(weekdayShortRu(date))}</span>
        <span class="day-num">${escapeHtml(dayNum)}</span>
        <span class="day-total">${escapeHtml(totalLabel)}</span>
        <span class="day-prod">${escapeHtml(prodLabel)}</span>
      </button>`;
    })
    .join("");

  const chevronLeft = `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 18l-6-6 6-6"/></svg>`;
  const chevronRight = `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18l6-6-6-6"/></svg>`;

  return `<div class="view-anim space-y" data-screen="days" data-week-start="${escapeAttr(weekStart)}">
    <section class="card">
      <div class="days-toolbar">
        <button type="button" class="icon-btn" data-action="days-prev" ${canPrev ? "" : "disabled"} aria-label="Предыдущая неделя" title="Предыдущая неделя">${chevronLeft}</button>
        <div class="week-label">
          <div class="week-range">${escapeHtml(formatDateShort(weekStart))} — ${escapeHtml(formatDateShort(weekEnd))}</div>
          <div class="muted-xs">${isCurrentWeek ? "Текущая неделя" : ""}</div>
        </div>
        <button type="button" class="icon-btn" data-action="days-next" ${canNext ? "" : "disabled"} aria-label="Следующая неделя" title="Следующая неделя">${chevronRight}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-action="days-current">Текущая</button>
      </div>
    </section>
    <section class="card">
      <div class="card-head">
        <h2 class="card-title">Дни недели</h2>
        <span class="card-meta">общее · продуктивное</span>
      </div>
      <div class="days-grid">${cells}</div>
      <div class="hint-line">Верхнее число — общее время, нижнее — продуктивное. Затемнённые дни — без данных. Нажмите на день, чтобы открыть детальную статистику.</div>
    </section>
  </div>`;
}

export function renderDayDetail(data, ui) {
  const d = data || {};
  const total = Number(d.total_seconds) || 0;
  const productive = Number(d.productive_seconds) || 0;
  const other = Number(d.other_seconds) || 0;
  const share = total > 0 ? (100 * productive) / total : 0;

  const rawApp = ui?.dayFilterApp || "";
  const rawDomain = ui?.dayFilterDomain || "";
  const rawProject = ui?.dayFilterProject || "";
  const matchApp = rawApp === NO_VALUE_SENTINEL ? "" : rawApp;
  const matchDomain = rawDomain === NO_VALUE_SENTINEL ? "" : rawDomain;
  const matchProject = rawProject === NO_VALUE_SENTINEL ? "" : rawProject;
  const filtersActive = Boolean(rawApp || rawDomain || rawProject);

  const allIntervals = Array.isArray(d.intervals) ? d.intervals : [];
  const intervals = allIntervals.filter((iv) => {
    const app = String(iv?.app ?? "").trim();
    const domain = String(iv?.domain ?? "").trim();
    const project = String(iv?.project ?? "").trim();
    if (rawApp && app !== matchApp) return false;
    if (rawDomain && domain !== matchDomain) return false;
    if (rawProject && project !== matchProject) return false;
    return true;
  });
  const filteredSeconds = intervals.reduce(
    (sum, iv) => sum + (Number(iv?.duration_seconds) || 0),
    0
  );

  const appValues = uniqueFilterValues(allIntervals, "app");
  const domainValues = uniqueFilterValues(allIntervals, "domain");
  const projectValues = uniqueFilterValues(allIntervals, "project");

  const filtersHtml = `<div class="day-filters">
    ${dayFilterSelect({ id: "day-filter-app", label: "Приложение", values: appValues, active: rawApp, noneLabel: "Без приложения" })}
    ${dayFilterSelect({ id: "day-filter-domain", label: "Сайт", values: domainValues, active: rawDomain, noneLabel: "Без сайта" })}
    ${dayFilterSelect({ id: "day-filter-project", label: "Проект", values: projectValues, active: rawProject, noneLabel: "Без проекта" })}
  </div>
  <div class="day-filter-foot">
    <span class="muted-xs">Показано интервалов: ${intervals.length} · ${escapeHtml(formatDuration(filteredSeconds))}</span>
    ${filtersActive ? `<button type="button" class="link-btn" data-action="clear-day-filters">Сбросить фильтры</button>` : ""}
  </div>`;

  const timelineHtml = intervals.length
    ? `<div class="timeline">${intervals
        .map((iv, idx) => {
          const srcMeta = SOURCE_META[iv.source];
          const color = srcMeta ? srcMeta.color : iv.productive ? "var(--accent)" : "#64748b";
          const project = String(iv.project ?? "").trim();
          const domain = String(iv.domain ?? "").trim();
          const app = String(iv.app ?? "").trim();
          const title = project
            ? projectDisplayName(project)
            : domain || app || (srcMeta ? srcMeta.label : "Активность");
          const subParts = [];
          if (app) subParts.push(app);
          if (domain && domain !== app) subParts.push(domain);
          const sub = `${iv.start_hm || "—"}–${iv.end_hm || "—"} · ${subParts.join(" · ") || "активность"}`;
          return `<div class="timeline-item" data-interval-index="${idx}">
        <div class="timeline-icon" style="color:${color};background:color-mix(in srgb, ${color} 14%, transparent)">${sourceIconSvg(
            iv.source
          )}</div>
        <div class="timeline-body">
          <div class="timeline-title">${escapeHtml(title)}</div>
          <div class="timeline-sub">${escapeHtml(sub)}</div>
        </div>
        <div class="timeline-right">
          <div class="timeline-dur">${escapeHtml(formatDuration(iv.duration_seconds))}</div>
          <span class="${iv.productive ? "prod-tag" : "prod-tag prod-tag-off"}">${
            iv.productive ? "Продуктивно" : "Не продуктивно"
          }</span>
        </div>
      </div>`;
        })
        .join("")}</div>`
    : renderEmptyState({
        title: filtersActive ? "Ничего не найдено" : "Нет интервалов за день",
        text: filtersActive
          ? "По выбранным фильтрам интервалов нет. Измените или сбросьте фильтры."
          : "За этот день DevTracker не зафиксировал активности.",
      });

  const breakdownHtml = `<div class="breakdown-grid">
    <section class="card">
      <div class="card-head"><h2 class="card-title">Приложения</h2><span class="card-meta">${(d.by_app || []).length}</span></div>
      ${breakdownRows(d.by_app, "app", { total, noneLabel: "Без приложения" })}
    </section>
    <section class="card">
      <div class="card-head"><h2 class="card-title">Сайты</h2><span class="card-meta">${(d.by_domain || []).length}</span></div>
      ${breakdownRows(d.by_domain, "domain", { total, mono: true, noneLabel: "Без сайта" })}
    </section>
    <section class="card">
      <div class="card-head"><h2 class="card-title">Проекты</h2><span class="card-meta">${(d.by_project || []).length}</span></div>
      ${breakdownRows(d.by_project, "project", { total, noneLabel: "Без проекта" })}
    </section>
  </div>`;

  const emptyBanner =
    total <= 0
      ? `<section class="card">${renderEmptyState({
          title: "Данных за этот день нет",
          text: "DevTracker не зафиксировал активности в выбранный день.",
        })}</section>`
      : "";

  return `<div class="view-anim space-y" data-screen="day-detail" data-date="${escapeAttr(d.date || "")}">
    <section class="card hero-card">
      <div class="hero-top">
        <span class="eyebrow">День</span>
        <span class="date-pill">${escapeHtml(formatDateWithWeekday(d.date))}</span>
      </div>
      <div class="hero-value">${escapeHtml(formatHours(total))}</div>
      <div class="hero-subline">
        Продуктивно: <strong>${escapeHtml(formatHours(productive))}</strong><span class="sep">·</span>Остальное:
        <strong>${escapeHtml(formatHours(other))}</strong>
      </div>
      <div class="kpi-grid compact-kpis">
        <div class="mini-stat"><div class="muted-label">Всего часов</div><div class="mini-val">${escapeHtml(formatHours(total))}</div></div>
        <div class="mini-stat"><div class="muted-label">Продуктивно</div><div class="mini-val accent-text">${escapeHtml(formatHours(productive))}</div></div>
        <div class="mini-stat"><div class="muted-label">Остальное</div><div class="mini-val">${escapeHtml(formatHours(other))}</div></div>
        <div class="mini-stat"><div class="muted-label">Доля продуктивного</div><div class="mini-val">${formatPercent(share, 0)}</div></div>
      </div>
      <div class="hint-line">Часовой пояс: ${escapeHtml(d.timezone || "Europe/Berlin")}</div>
    </section>
    ${emptyBanner}
    <section class="card">
      <div class="card-head"><h2 class="card-title">Фильтры</h2>${
        filtersActive ? `<span class="card-meta">активны</span>` : ""
      }</div>
      ${filtersHtml}
    </section>
    <section class="card">
      <div class="card-head"><h2 class="card-title">Хронология</h2><span class="card-meta">${intervals.length}</span></div>
      ${timelineHtml}
    </section>
    ${breakdownHtml}
  </div>`;
}

// ---------------------------------------------------------------------------
// 4. Продуктивность
// ---------------------------------------------------------------------------

export function renderProductivity(data, ui) {
  const period = ui.prodPeriod || data.period || "7d";
  const useWeekly = ui.prodGroup === "week" && period !== "today";
  const series = useWeekly
    ? (data.weekly || []).map((w) => ({ ...w, productive_seconds: w.total_seconds }))
    : (data.daily || []).map((d) => ({ ...d, productive_seconds: d.total_seconds }));

  const rawSources = Array.isArray(data.sources) ? data.sources : [];
  const normalizedSources = SOURCE_KEYS.map((k) => {
    return (
      rawSources.find((s) => s && s.source === k) || {
        source: k,
        label: SOURCE_META[k].label,
        period_seconds: 0,
        period_hm: formatDuration(0),
        today_seconds: 0,
        week_seconds: 0,
        percent: 0,
      }
    );
  });

  const cardsHtml = normalizedSources
    .map((s) => {
      const meta = SOURCE_META[s.source] || { color: "#94a3b8" };
      return `<div class="card source-card" style="--source-color:${meta.color}">
        <div class="source-card-head">
          <span class="source-icon-box">${sourceIconSvg(s.source)}</span>
          <span class="source-name">${escapeHtml(s.label)}</span>
          <span class="source-pct">${formatPercent(s.percent, 0)}</span>
        </div>
        <div class="source-period-val">${escapeHtml(s.period_hm || formatDuration(s.period_seconds))}</div>
        <div class="source-card-sub">
          <span>Сегодня: ${escapeHtml(formatDuration(s.today_seconds))}</span>
          <span>7 дн.: ${escapeHtml(formatDuration(s.week_seconds))}</span>
        </div>
        <div class="progress-track slim"><div class="progress-fill" style="width:${Math.max(0, Math.min(100, Number(s.percent) || 0)).toFixed(1)}%;background:${meta.color}"></div></div>
      </div>`;
    })
    .join("");

  return `<div class="view-anim space-y" data-screen="productivity">
    ${segControl(
      [
        { value: "today", label: "Сегодня" },
        { value: "7d", label: "7 дней" },
        { value: "30d", label: "30 дней" },
        { value: "all", label: "Всё время" },
      ],
      period,
      "set-prod-period"
    )}
    <section class="card hero-card">
      <div class="eyebrow">Продуктивное время за период</div>
      <div class="hero-value">${escapeHtml(data.total_hm || formatDuration(data.total_seconds))}</div>
      <div class="source-note">${escapeHtml(data.note || "В продуктивное время входят только Stepik, GitHub, VS Code и PowerShell. ChatGPT, YouTube и другие сайты не учитываются.")}</div>
    </section>
    ${!data.period_has_data ? `<section class="card">${renderEmptyState({ title: "Нет продуктивного времени за период", text: "За выбранный период не зафиксировано время в Stepik, GitHub, VS Code или PowerShell. Ниже показаны карточки с нулевыми значениями за период и реальными данными за сегодня и неделю." })}</section>` : ""}
    <div class="source-grid">${cardsHtml}</div>
    <section class="card">
      <div class="card-head">
        <h2 class="card-title">Распределение по источникам</h2>
      </div>
      ${sourceDonut(data.distribution || [], data.total_hm || formatDuration(data.total_seconds))}
    </section>
    <section class="card">
      <div class="card-head">
        <h2 class="card-title">Динамика по источникам</h2>
        ${period !== "today"
          ? segControl(
              [
                { value: "day", label: "Дни" },
                { value: "week", label: "Недели" },
              ],
              useWeekly ? "week" : "day",
              "set-prod-group"
            )
          : ""}
      </div>
      ${data.period_has_data ? periodBarChart({ items: series, mode: useWeekly ? "week" : "day", stackBySource: true }) : `<div class="muted-center">Нет данных для построения графика</div>`}
      <div class="stack-legend">${SOURCE_KEYS.map(
        (k) => `<span class="legend-item"><span class="dot" style="background:${SOURCE_META[k].color}"></span>${SOURCE_META[k].label}</span>`
      ).join("")}</div>
    </section>
    <section class="card">
      <div class="card-head"><h2 class="card-title">За всё время</h2><span class="card-meta">${escapeHtml(data.all_time?.total_hm || "")}</span></div>
      ${data.has_data ? distributionRows(data.all_time?.distribution || []) : `<div class="muted-center">Продуктивная история пока пуста</div>`}
    </section>
  </div>`;
}

// ---------------------------------------------------------------------------
// 5. Отчёты
// ---------------------------------------------------------------------------

function comparisonResultHtml(c) {
  if (!c || !c.period1 || !c.period2) return "";
  return `<div class="compare-result" data-state="compare-result">
    <div class="compare-grid">
      <div class="compare-box accent-border">
        <div class="muted-label">${escapeHtml(formatDateShort(c.period1.start))} — ${escapeHtml(formatDateShort(c.period1.end))}</div>
        <div class="compare-big">${escapeHtml(c.period1.productive_hm || formatDuration(c.period1.productive_seconds))}</div>
        <div class="muted-xs">Общее: ${escapeHtml(c.period1.tracked_hm || formatDuration(c.period1.tracked_seconds))}</div>
      </div>
      <div class="compare-box">
        <div class="muted-label">${escapeHtml(formatDateShort(c.period2.start))} — ${escapeHtml(formatDateShort(c.period2.end))}</div>
        <div class="compare-big muted-value">${escapeHtml(c.period2.productive_hm || formatDuration(c.period2.productive_seconds))}</div>
        <div class="muted-xs">Общее: ${escapeHtml(c.period2.tracked_hm || formatDuration(c.period2.tracked_seconds))}</div>
      </div>
    </div>
    <div class="compare-total-row">
      <span>Разница (период 1 − период 2):</span>
      ${deltaBadge(c.delta_seconds, c.delta_percent)}
    </div>
    <div class="simple-list" style="margin-top:12px">${(c.by_source_delta || [])
      .map(
        (row) =>
          `<div class="simple-row"><span>${escapeHtml(row.label)}</span><span class="${
            row.delta_seconds > 0 ? "accent-text" : row.delta_seconds < 0 ? "neg-text" : ""
          }">${escapeHtml(formatSignedDuration(row.delta_seconds))}</span></div>`
      )
      .join("")}</div>
  </div>`;
}

export function renderReports(data, ui, compareState) {
  const tab = ui.reportTab || "daily";
  const tabs = segControl(
    [
      { value: "daily", label: "Дневной" },
      { value: "weekly", label: "Недельный" },
      { value: "compare", label: "Сравнение" },
      { value: "best", label: "Лучшие дни" },
    ],
    tab,
    "set-report-tab"
  );

  let body = "";
  if (tab === "daily") {
    const d = data.daily || {};
    body = `
      <div class="field-row">
        <label class="field-label" for="report-date">Дата отчёта</label>
        <input type="date" id="report-date" class="input" value="${escapeAttr(ui.reportDate || data.date)}" max="${escapeAttr(data.today)}" data-action-change="report-date" />
      </div>
      <section class="card">
        <div class="card-head">
          <h2 class="card-title">${escapeHtml(relativeDayLabel(d.date || data.date, data.today))}, ${escapeHtml(formatDateFull(d.date || data.date))}</h2>
          ${deltaBadge(d.delta_seconds, d.delta_percent)}
        </div>
        <div class="kpi-grid compact-kpis">
          <div class="mini-stat"><div class="muted-label">Общее время</div><div class="mini-val">${escapeHtml(d.tracked_hm || formatDuration(d.tracked_seconds))}</div></div>
          <div class="mini-stat"><div class="muted-label">Продуктивное</div><div class="mini-val accent-text">${escapeHtml(d.productive_hm || formatDuration(d.productive_seconds))}</div></div>
        </div>
        <div class="hint-line">Вчера продуктивное: ${escapeHtml(d.prev_productive_hm || formatDuration(d.prev_productive_seconds))}</div>
      </section>
      <section class="card">
        <div class="card-head"><h2 class="card-title">Источники дня</h2></div>
        ${sourceDonut(d.distribution || [], d.productive_hm || "")}
      </section>
      <section class="card">
        <div class="card-head"><h2 class="card-title">Топ проектов дня</h2></div>
        ${projectsMiniList(d.top_projects || [], { limit: 8, action: "open-project" })}
      </section>
      <section class="card">
        <div class="card-head">
          <h2 class="card-title">Текст отчёта</h2>
          <button type="button" class="btn btn-ghost btn-sm" data-action="copy-report" data-report-kind="daily">Скопировать</button>
        </div>
        <pre class="report-pre" id="report-text-daily">${escapeHtml(d.text || "")}</pre>
      </section>`;
  } else if (tab === "weekly") {
    const w = data.weekly || {};
    body = `
      <div class="field-row">
        <label class="field-label" for="report-week-end">7 дней по дату (включительно)</label>
        <input type="date" id="report-week-end" class="input" value="${escapeAttr(ui.reportWeekEnd || data.week_end)}" max="${escapeAttr(data.today)}" data-action-change="report-week-end" />
      </div>
      <section class="card">
        <div class="card-head">
          <h2 class="card-title">Недельный отчёт · ${escapeHtml(formatDateShort(w.start))} — ${escapeHtml(formatDateShort(w.end))}</h2>
          ${deltaBadge(w.delta_seconds, w.delta_percent)}
        </div>
        <div class="hero-value">${escapeHtml(w.productive_hm || formatDuration(w.productive_seconds))}</div>
        <div class="hero-subline">Общее время активности: <strong>${escapeHtml(w.tracked_hm || formatDuration(w.tracked_seconds))}</strong></div>
        <div class="kv-grid">
          <div class="kv-item"><span class="muted-label">Среднее за активный день</span><strong>${escapeHtml(w.avg_daily_hm || formatDuration(w.avg_daily_seconds))}</strong></div>
          <div class="kv-item"><span class="muted-label">Лучший день</span><strong>${w.best_day ? `${escapeHtml(formatDateShort(w.best_day))} (${escapeHtml(formatDuration(w.best_day_seconds))})` : "—"}</strong></div>
          <div class="kv-item"><span class="muted-label">Предыдущие 7 дней</span><strong>${escapeHtml(w.previous?.productive_hm || formatDuration(w.previous?.productive_seconds))}</strong></div>
        </div>
      </section>
      <section class="card">
        <div class="card-head"><h2 class="card-title">По дням периода</h2></div>
        ${periodBarChart({ items: (w.days || []).map((d) => ({ ...d, productive_seconds: d.total_seconds })), mode: "day" })}
      </section>
      <section class="card">
        <div class="card-head"><h2 class="card-title">Источники</h2></div>
        ${sourceDonut(w.distribution || [], w.productive_hm || "")}
      </section>
      <section class="card">
        <div class="card-head"><h2 class="card-title">Проекты недели</h2></div>
        ${projectsMiniList(w.top_projects || [], { limit: 5, action: "open-project" })}
      </section>
      <section class="card">
        <div class="card-head">
          <h2 class="card-title">Текст отчёта</h2>
          <button type="button" class="btn btn-ghost btn-sm" data-action="copy-report" data-report-kind="weekly">Скопировать</button>
        </div>
        <pre class="report-pre" id="report-text-weekly">${escapeHtml(w.text || "")}</pre>
      </section>`;
  } else if (tab === "compare") {
    const cs = compareState || {};
    const cr = cs.range || {};
    body = `
      <section class="card">
        <div class="card-head"><h2 class="card-title">Быстрое сравнение</h2></div>
        <div class="space-y-sm">${(data.presets || [])
          .map((p, idx) => `<div class="preset-block">
            <div class="preset-title">${escapeHtml(p.title || `Сравнение ${idx + 1}`)}</div>
            ${comparisonResultHtml(p)}
          </div>`)
          .join("")}</div>
      </section>
      <section class="card">
        <div class="card-head"><h2 class="card-title">Свои периоды</h2></div>
        <p class="muted-sm">Выберите два диапазона дат (до 366 дней каждый, по Europe/Berlin).</p>
        <div class="compare-inputs">
          <div class="compare-col">
            <div class="field-label">Период 1</div>
            <label class="field-sublabel">С <input type="date" class="input" id="cmp-start1" value="${escapeAttr(cr.start1 || "")}" data-compare-field="start1" /></label>
            <label class="field-sublabel">По <input type="date" class="input" id="cmp-end1" value="${escapeAttr(cr.end1 || "")}" data-compare-field="end1" /></label>
          </div>
          <div class="compare-col">
            <div class="field-label">Период 2</div>
            <label class="field-sublabel">С <input type="date" class="input" id="cmp-start2" value="${escapeAttr(cr.start2 || "")}" data-compare-field="start2" /></label>
            <label class="field-sublabel">По <input type="date" class="input" id="cmp-end2" value="${escapeAttr(cr.end2 || "")}" data-compare-field="end2" /></label>
          </div>
        </div>
        <button type="button" class="btn btn-primary btn-block" data-action="run-compare" ${cs.loading ? "disabled" : ""}>${cs.loading ? "Сравниваем…" : "Сравнить периоды"}</button>
        ${cs.errorMessage ? `<div class="inline-error" role="alert" data-state="compare-validation"><span>${escapeHtml(cs.errorMessage)}</span></div>` : cs.error ? renderInlineError(cs.error) : ""}
        ${cs.loading ? `<div class="loading-banner" style="margin-top:12px"><span class="spinner"></span><span>Считаем разницу…</span></div>` : ""}
        ${cs.result ? comparisonResultHtml(cs.result) : ""}
      </section>`;
  } else {
    body = `
      <section class="card">
        <div class="card-head"><h2 class="card-title">Лучшие дни</h2><span class="card-meta">за всё время · по продуктивному времени</span></div>
        ${
          data.best_days && data.best_days.length
            ? `<div class="best-days-list">${data.best_days
                .map(
                  (b, i) => `<div class="best-day-row${i === 0 ? " best-day-first" : ""}">
                    <span class="best-medal">${i === 0 ? "🏆" : i + 1}</span>
                    <div class="best-day-main">
                      <div class="best-day-date">${escapeHtml(formatDateWithWeekday(b.date))}</div>
                      <div class="best-day-sub">${SOURCE_KEYS.filter((k) => Number(b.by_source?.[k]) > 0)
                        .map((k) => `${SOURCE_META[k].label} ${formatDuration(b.by_source[k])}`)
                        .join(" · ") || "—"}</div>
                    </div>
                    <div class="best-day-val">${escapeHtml(b.total_hm || formatDuration(b.total_seconds))}</div>
                  </div>`
                )
                .join("")}</div>`
            : renderEmptyState({
                title: "Рекордов пока нет",
                text: "Лучшие дни появятся, когда будет накоплено продуктивное время за день.",
              })
        }
      </section>
      <section class="card">
        <div class="card-head"><h2 class="card-title">Самые продуктивные проекты</h2><span class="card-meta">за всё время</span></div>
        ${projectsMiniList(data.top_projects || [], { limit: 5, action: "open-project" })}
      </section>`;
  }

  return `<div class="view-anim space-y" data-screen="reports" data-report-tab="${escapeAttr(tab)}">
    ${tabs}
    ${body}
  </div>`;
}

// ---------------------------------------------------------------------------
// 6. Настройки
// ---------------------------------------------------------------------------

function statusPill(ok, okText, badText) {
  return `<span class="status-pill ${ok ? "status-ok" : "status-warn"}"><span class="status-dot"></span>${escapeHtml(ok ? okText : badText)}</span>`;
}

export function renderSettings(data, prefs, meta = {}) {
  const user = data.user || {};
  const tg = data.telegram || {};
  const mp = data.miniapp || {};
  const conn = data.connection || {};
  const displayName = [user.first_name, user.last_name].filter(Boolean).join(" ") || user.username || "Пользователь Telegram";

  return `<div class="view-anim space-y" data-screen="settings">
    ${meta.refreshError ? renderInlineError(meta.refreshError) : ""}
    ${meta.refreshing ? `<div class="loading-banner"><span class="spinner"></span><span>Обновляем данные с сервера…</span></div>` : ""}
    <section class="card profile-card">
      <div class="avatar" aria-hidden="true">${escapeHtml((user.first_name || user.username || "U").slice(0, 1).toUpperCase())}</div>
      <div>
        <div class="profile-name">${escapeHtml(displayName)}</div>
        <div class="profile-sub">${user.username ? `@${escapeHtml(user.username)} · ` : ""}Вход подтверждён Telegram</div>
      </div>
    </section>

    <section class="card">
      <div class="card-head">
        <h2 class="card-title">Статус Telegram-интеграции</h2>
        ${statusPill(tg.bot_configured, "Подключён", "Не настроен")}
      </div>
      <div class="kv-list">
        <div class="kv-row"><span>Бот настроен</span><strong>${tg.bot_configured ? "Да" : "Нет (нет токена/chat_id)"}</strong></div>
        <div class="kv-row"><span>Фоновый polling бота</span><strong>${tg.polling_active ? "Работает" : "Не активен в этом процессе"}</strong></div>
        <div class="kv-row"><span>Часовой пояс отчётов</span><strong>${escapeHtml(tg.timezone || "Europe/Berlin")}</strong></div>
        <div class="kv-row"><span>Дневной отчёт</span><strong>каждый день в ${escapeHtml(tg.daily_report_time || "21:00")}</strong></div>
        <div class="kv-row"><span>Недельный отчёт</span><strong>${escapeHtml(tg.weekly_report_day || "воскресенье")} в ${escapeHtml(tg.weekly_report_time || "21:00")}</strong></div>
      </div>
    </section>

    <section class="card">
      <div class="card-head"><h2 class="card-title">Настройки отображения</h2></div>
      <div class="field-label" style="margin-bottom:8px">Акцентный цвет</div>
      <div class="accent-picker">
        ${ACCENT_OPTIONS_HTML(prefs.accent)}
      </div>
      <div class="toggle-list">
        <label class="toggle-row">
          <div><div class="toggle-title">Компактный режим</div><div class="toggle-sub">Меньше отступов и плотнее списки</div></div>
          <input type="checkbox" class="switch" data-pref-toggle="compact" ${prefs.compact ? "checked" : ""} />
        </label>
        <label class="toggle-row">
          <div><div class="toggle-title">Показывать общее время на графиках</div><div class="toggle-sub">Второй ряд столбцов вместе с продуктивным</div></div>
          <input type="checkbox" class="switch" data-pref-toggle="showTracked" ${prefs.showTracked ? "checked" : ""} />
        </label>
        <label class="toggle-row">
          <div><div class="toggle-title">Плавные анимации</div><div class="toggle-sub">Переходы между экранами и шкалы</div></div>
          <input type="checkbox" class="switch" data-pref-toggle="animations" ${prefs.animations ? "checked" : ""} />
        </label>
      </div>
      <div class="field-label" style="margin:14px 0 8px">Автообновление данных</div>
      <div class="seg-control">${[
        { value: 0, label: "Выкл" },
        { value: 30, label: "30 сек" },
        { value: 60, label: "60 сек" },
      ]
        .map(
          (o) =>
            `<button type="button" class="seg-btn ${Number(prefs.autoRefreshSec) === o.value ? "active" : ""}" data-action="set-auto-refresh" data-value="${o.value}">${o.label}</button>`
        )
        .join("")}</div>
      <div class="state-actions" style="margin-top:14px">
        <button type="button" class="btn btn-ghost btn-sm" data-action="reset-prefs">Сбросить оформление</button>
      </div>
    </section>

    <section class="card">
      <div class="card-head"><h2 class="card-title">Информация о подключении</h2></div>
      <div class="kv-list">
        <div class="kv-row"><span>Отслеживание на ПК</span><strong>${conn.tracking_enabled ? "Включено" : "Выключено"}</strong></div>
        <div class="kv-row"><span>Таймаут простоя</span><strong>${Math.round(Number(conn.idle_timeout_seconds || 0))} сек</strong></div>
        <div class="kv-row"><span>Дневная цель</span><strong>${Number(conn.daily_goal_hours || 0).toFixed(1).replace(".", ",")} ч</strong></div>
        <div class="kv-row"><span>Mini App HTTPS URL</span><strong>${mp.url_configured ? "Настроен" : "Не настроен"}</strong></div>
        <div class="kv-row"><span>Время жизни initData (TTL)</span><strong>${Math.round(Number(mp.auth_ttl_seconds || 86400) / 3600)} ч</strong></div>
        <div class="kv-row"><span>Версия Mini App</span><strong>${escapeHtml(mp.version || "1.0.0")}</strong></div>
        <div class="kv-row"><span>Последнее обновление</span><strong>${escapeHtml(meta.updatedAtText || "—")}</strong></div>
      </div>
      <div class="hint-line">Время сервера: ${escapeHtml(conn.server_time || "—")}</div>
    </section>

    <section class="card">
      <div class="card-head"><h2 class="card-title">Данные и безопасность</h2></div>
      <p class="muted-sm">Каждый запрос к API проверяется на сервере по подписи HMAC-SHA256 Telegram (<code>initData</code>). Токен бота не передаётся в приложение, чужие Telegram-аккаунты получают отказ в доступе.</p>
      <div class="state-actions">
        <button type="button" class="btn btn-primary btn-block" data-action="refresh" ${meta.refreshing ? "disabled" : ""}>${meta.refreshing ? "Обновление…" : "Обновить данные сейчас"}</button>
      </div>
    </section>
  </div>`;
}

function ACCENT_OPTIONS_HTML(active) {
  const colors = [
    { id: "violet", label: "Фиолетовый", swatch: "#8b5cf6" },
    { id: "blue", label: "Синий", swatch: "#38bdf8" },
    { id: "emerald", label: "Изумрудный", swatch: "#10b981" },
    { id: "amber", label: "Янтарный", swatch: "#f59e0b" },
  ];
  return colors
    .map(
      (c) =>
        `<button type="button" class="accent-swatch-btn ${c.id === active ? "active" : ""}" data-action="set-accent" data-value="${c.id}" aria-pressed="${c.id === active}"><span class="swatch-circle" style="background:${c.swatch}"></span><span>${c.label}</span></button>`
    )
    .join("");
}
