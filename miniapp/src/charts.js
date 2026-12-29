// Dependency-free responsive SVG charts (pure string builders, unit-testable).
import { escapeHtml, formatDuration, formatAxisLabel, hourLabel, toNum } from "./format.js";

export const SOURCE_META = {
  stepik: { label: "Stepik", color: "#22d3ee" },
  github: { label: "GitHub", color: "#a78bfa" },
  vscode: { label: "VS Code", color: "#38bdf8" },
  powershell: { label: "PowerShell", color: "#34d399" },
};

export const SOURCE_KEYS = ["stepik", "github", "vscode", "powershell"];

let uidCounter = 0;
function nextUid(prefix) {
  uidCounter += 1;
  return `${prefix}-${uidCounter}`;
}

function niceMax(v) {
  const val = Math.max(0, toNum(v));
  if (val <= 0) return 3600;
  const rough = val / 4;
  const pow = Math.pow(10, Math.floor(Math.log10(rough)));
  const norm = rough / pow;
  let stepNorm = 1;
  if (norm > 5) stepNorm = 10;
  else if (norm > 2) stepNorm = 5;
  else if (norm > 1) stepNorm = 2;
  return stepNorm * pow * 4;
}

function gridLines(maxVal, padTop, padBottom, chartH, fmt) {
  const lines = [];
  const left = 44;
  const right = 500;
  for (let i = 0; i <= 4; i++) {
    const frac = i / 4;
    const y = padTop + chartH - frac * chartH;
    const val = maxVal * frac;
    lines.push(
      `<line x1="${left}" y1="${y.toFixed(1)}" x2="${right}" y2="${y.toFixed(1)}" class="chart-grid" />`
    );
    lines.push(
      `<text x="${left - 7}" y="${(y + 3.5).toFixed(1)}" text-anchor="end" class="chart-axis">${escapeHtml(
        fmt(val)
      )}</text>`
    );
  }
  return lines.join("");
}

const AXIS_FMT = (sec) => {
  const s = Math.round(toNum(sec));
  if (s <= 0) return "0";
  const h = s / 3600;
  if (h >= 1) return `${Math.round(h * 10) / 10}ч`;
  return `${Math.round(s / 60)}м`;
};

/** Grouped / dual vertical bar chart (e.g. hourly tracked + productive). */
export function hourlyBarChart({ items = [], primaryKey = "productive_seconds", secondaryKey = "tracked_seconds", showSecondary = true } = {}) {
  const W = 520;
  const H = 210;
  const padTop = 16;
  const padBottom = 28;
  const chartH = H - padTop - padBottom;
  const left = 44;
  const plotW = W - left - 16;

  const maxVal = niceMax(
    Math.max(
      0,
      ...items.map((it) =>
        Math.max(toNum(it[primaryKey]), showSecondary ? toNum(it[secondaryKey]) : 0)
      )
    )
  );

  const n = items.length || 1;
  const slot = plotW / n;
  const barW = Math.max(3, Math.min(13, slot * 0.56));
  const gid = nextUid("hgrad");
  const gid2 = nextUid("hgrad2");

  const defs = `
    <defs>
      <linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="var(--accent)" stop-opacity="0.95"/>
        <stop offset="100%" stop-color="var(--accent)" stop-opacity="0.45"/>
      </linearGradient>
      <linearGradient id="${gid2}" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="var(--text-muted)" stop-opacity="0.55"/>
        <stop offset="100%" stop-color="var(--text-muted)" stop-opacity="0.22"/>
      </linearGradient>
    </defs>`;

  let bars = "";
  items.forEach((it, i) => {
    const cx = left + slot * (i + 0.5);
    const sec = Math.max(0, toNum(it[secondaryKey]));
    const prod = Math.max(0, toNum(it[primaryKey]));
    const hSec = (Math.min(sec, maxVal) / maxVal) * chartH;
    const hProd = (Math.min(prod, maxVal) / maxVal) * chartH;
    const ySec = padTop + chartH - hSec;
    const yProd = padTop + chartH - hProd;
    const label = hourLabel(it.hour ?? i);
    const tip = `${label} — общее: ${formatDuration(sec)}, продуктивное: ${formatDuration(prod)}`;
    if (showSecondary && hSec > 0.5) {
      bars += `<rect x="${(cx - barW / 2).toFixed(1)}" y="${ySec.toFixed(1)}" width="${barW.toFixed(1)}" height="${hSec.toFixed(1)}" rx="3" fill="url(#${gid2})"><title>${escapeHtml(tip)}</title></rect>`;
    }
    if (hProd > 0.5) {
      bars += `<rect x="${(cx - barW / 2).toFixed(1)}" y="${yProd.toFixed(1)}" width="${barW.toFixed(1)}" height="${hProd.toFixed(1)}" rx="3" fill="url(#${gid})"><title>${escapeHtml(tip)}</title></rect>`;
    }
    const hourVal = toNum(it.hour ?? i);
    if (hourVal % 3 === 0) {
      bars += `<text x="${cx.toFixed(1)}" y="${H - 8}" text-anchor="middle" class="chart-axis">${String(hourVal).padStart(2, "0")}</text>`;
    }
  });

  return `<svg viewBox="0 0 ${W} ${H}" class="chart-svg" role="img" aria-label="График активности по часам">${defs}${gridLines(
    maxVal,
    padTop,
    padBottom,
    chartH,
    AXIS_FMT
  )}${bars}</svg>`;
}

/** Daily/weekly series chart (bars or stacked by source). */
export function periodBarChart({
  items = [],
  mode = "day",
  stackBySource = false,
  showTracked = false,
  trackedKey = "tracked_seconds",
  prodKey = "productive_seconds",
  totalKey = null,
} = {}) {
  const W = 520;
  const H = 210;
  const padTop = 16;
  const padBottom = 30;
  const chartH = H - padTop - padBottom;
  const left = 44;
  const plotW = W - left - 16;

  const values = items.map((it) => {
    if (stackBySource) {
      const bs = it.by_source || {};
      return SOURCE_KEYS.reduce((acc, k) => acc + Math.max(0, toNum(bs[k])), 0);
    }
    if (totalKey) return Math.max(0, toNum(it[totalKey]));
    return Math.max(0, toNum(it[prodKey]));
  });

  const trackedVals = showTracked ? items.map((it) => toNum(it[trackedKey])) : [0];
  const maxVal = niceMax(Math.max(0, ...values, ...trackedVals));
  const n = items.length || 1;
  const slot = plotW / n;
  const barW = Math.max(2, Math.min(28, slot * 0.62));
  const gid = nextUid("pgrad");
  const defs = `<defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0%" stop-color="var(--accent)" stop-opacity="0.96"/>
    <stop offset="100%" stop-color="var(--accent)" stop-opacity="0.45"/>
  </linearGradient></defs>`;

  let bars = "";
  items.forEach((it, i) => {
    const cx = left + slot * (i + 0.5);
    const x = cx - barW / 2;
    const dateStr = it.date || it.week_start || "";
    const tipTitle =
      mode === "week"
        ? `Неделя с ${dateStr}`
        : `${dateStr}`;
    const totalVal = values[i];

    if (showTracked && !stackBySource) {
      const tr = Math.max(0, toNum(it[trackedKey]));
      const ht = (Math.min(tr, maxVal) / maxVal) * chartH;
      if (ht > 0.5) {
        bars += `<rect x="${x.toFixed(1)}" y="${(padTop + chartH - ht).toFixed(1)}" width="${barW.toFixed(1)}" height="${ht.toFixed(1)}" rx="3" class="bar-tracked"><title>${escapeHtml(
          `${tipTitle}: общее ${formatDuration(tr)}`
        )}</title></rect>`;
      }
    }

    if (stackBySource) {
      let accY = padTop + chartH;
      SOURCE_KEYS.forEach((k) => {
        const v = Math.max(0, toNum((it.by_source || {})[k]));
        if (v <= 0) return;
        const h = (Math.min(v, maxVal) / maxVal) * chartH;
        if (h < 0.4) return;
        accY -= h;
        bars += `<rect x="${x.toFixed(1)}" y="${accY.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" fill="${SOURCE_META[k].color}" class="bar-seg"><title>${escapeHtml(
          `${tipTitle}\n${SOURCE_META[k].label}: ${formatDuration(v)}`
        )}</title></rect>`;
      });
      const nonStackedTotal = Math.max(0, toNum(it[totalKey || prodKey]));
      if (nonStackedTotal !== totalVal && nonStackedTotal > totalVal) {
        const extra = nonStackedTotal - totalVal;
        const h = (extra / maxVal) * chartH;
        accY -= h;
        bars += `<rect x="${x.toFixed(1)}" y="${accY.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(0.5, h).toFixed(1)}" fill="rgba(148,163,184,0.25)"><title>Другое</title></rect>`;
      }
    } else {
      const v = totalVal;
      const h = (Math.min(v, maxVal) / maxVal) * chartH;
      if (h > 0.5) {
        const y = padTop + chartH - h;
        const tip = `${tipTitle}: ${formatDuration(v)}`;
        bars += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="${Math.min(4, barW / 2).toFixed(1)}" fill="url(#${gid})" class="bar-item"><title>${escapeHtml(tip)}</title></rect>`;
      }
    }

    const labelEvery = n > 18 ? Math.ceil(n / 6) : n > 10 ? 2 : 1;
    if (i % labelEvery === 0 || i === n - 1) {
      const lbl =
        mode === "week"
          ? formatAxisLabel(dateStr, 0)
          : formatAxisLabel(dateStr, n);
      bars += `<text x="${cx.toFixed(1)}" y="${H - 8}" text-anchor="middle" class="chart-axis">${escapeHtml(lbl)}</text>`;
    }
  });

  return `<svg viewBox="0 0 ${W} ${H}" class="chart-svg" role="img" aria-label="Динамика продуктивности">${defs}${gridLines(
    maxVal,
    padTop,
    padBottom,
    chartH,
    AXIS_FMT
  )}${bars}</svg>`;
}

function polar(cx, cy, r, angleDeg) {
  const rad = ((angleDeg - 90) * Math.PI) / 180;
  return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad) };
}

function arcPath(cx, cy, rOuter, rInner, startAngle, endAngle) {
  const span = Math.min(359.99, Math.max(0, endAngle - startAngle));
  const end = startAngle + span;
  const p1 = polar(cx, cy, rOuter, startAngle);
  const p2 = polar(cx, cy, rOuter, end);
  const p3 = polar(cx, cy, rInner, end);
  const p4 = polar(cx, cy, rInner, startAngle);
  const largeArc = span > 180 ? 1 : 0;
  return [
    `M ${p1.x.toFixed(2)} ${p1.y.toFixed(2)}`,
    `A ${rOuter} ${rOuter} 0 ${largeArc} 1 ${p2.x.toFixed(2)} ${p2.y.toFixed(2)}`,
    `L ${p3.x.toFixed(2)} ${p3.y.toFixed(2)}`,
    `A ${rInner} ${rInner} 0 ${largeArc} 0 ${p4.x.toFixed(2)} ${p4.y.toFixed(2)}`,
    "Z",
  ].join(" ");
}

export function donutChart({ segments = [], centerValue = "", centerLabel = "" } = {}) {
  const size = 164;
  const cx = size / 2;
  const cy = size / 2;
  const rOuter = 72;
  const rInner = 52;
  const total = segments.reduce((a, s) => a + Math.max(0, toNum(s.value)), 0);

  let paths = "";
  if (total > 0) {
    let angle = 0;
    segments.forEach((seg) => {
      const val = Math.max(0, toNum(seg.value));
      if (val <= 0) return;
      const span = (val / total) * 360;
      const d = arcPath(cx, cy, rOuter, rInner, angle, angle + span);
      paths += `<path d="${d}" fill="${seg.color}" class="donut-seg"><title>${escapeHtml(
        `${seg.label}: ${formatDuration(val)} (${Math.round((val / total) * 1000) / 10}%)`
      )}</title></path>`;
      angle += span;
    });
  } else {
    paths = `<circle cx="${cx}" cy="${cy}" r="${(rOuter + rInner) / 2}" fill="none" stroke="rgba(148,163,184,0.16)" stroke-width="${rOuter - rInner}"/>`;
  }

  return `<svg viewBox="0 0 ${size} ${size}" class="donut-svg" role="img" aria-label="Распределение по источникам">
    ${paths}
    <text x="${cx}" y="${cy - 2}" text-anchor="middle" class="donut-center-value">${escapeHtml(centerValue)}</text>
    <text x="${cx}" y="${cy + 18}" text-anchor="middle" class="donut-center-label">${escapeHtml(centerLabel)}</text>
  </svg>`;
}

export function filterAllowedDistribution(distribution = []) {
  const byKey = new Map();
  for (const row of Array.isArray(distribution) ? distribution : []) {
    if (row && SOURCE_KEYS.includes(row.source)) {
      byKey.set(row.source, row);
    }
  }
  return SOURCE_KEYS.map((k) => {
    const found = byKey.get(k);
    if (found) return found;
    return {
      source: k,
      label: SOURCE_META[k].label,
      seconds: 0,
      total_hm: formatDuration(0),
      percent: 0,
    };
  });
}

export function distributionRows(distribution = [], { showPercent = true } = {}) {
  const rows = filterAllowedDistribution(distribution);
  return `<div class="dist-rows">${rows
    .map((row) => {
      const meta = SOURCE_META[row.source] || { color: "#94a3b8", label: row.label || row.source };
      const pct = Math.max(0, Math.min(100, toNum(row.percent)));
      return `<div class="dist-row">
        <div class="dist-row-top">
          <span class="dist-label"><span class="dot" style="background:${meta.color}"></span>${escapeHtml(row.label || meta.label)}</span>
          <span class="dist-val">${escapeHtml(row.total_hm || formatDuration(row.seconds))}${
            showPercent ? `<span class="dist-pct">${pct.toFixed(0)}%</span>` : ""
          }</span>
        </div>
        <div class="progress-track"><div class="progress-fill" style="width:${pct.toFixed(1)}%;background:${meta.color}"></div></div>
      </div>`;
    })
    .join("")}</div>`;
}

export function sourceDonut(distribution = [], totalHm = "") {
  const filtered = filterAllowedDistribution(distribution);
  const segments = filtered.map((d) => {
    const meta = SOURCE_META[d.source];
    return { label: meta.label, value: d.seconds, color: meta.color };
  });
  const nonZero = segments.some((s) => s.value > 0);
  if (!nonZero) {
    return `<div class="donut-empty">Пока нет продуктивного времени за выбранный период</div>`;
  }
  return `<div class="donut-wrap">
    <div class="donut-box">${donutChart({ segments, centerValue: totalHm || "—", centerLabel: "продуктивно" })}</div>
    ${distributionRows(filtered)}
  </div>`;
}
