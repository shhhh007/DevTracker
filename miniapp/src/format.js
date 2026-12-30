// Pure formatting & escaping helpers (no DOM dependencies, safe for Node tests).

export function toNum(value) {
  const n = Number(value);
  return Number.isFinite(n) ? n : 0;
}

export function escapeHtml(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function escapeAttr(value) {
  return escapeHtml(value);
}

export function formatDuration(seconds, { compact = true } = {}) {
  let s = Math.max(0, Math.round(toNum(seconds)));
  if (s === 0) return compact ? "0 мин" : "0 мин";
  const h = Math.floor(s / 3600);
  s -= h * 3600;
  const m = Math.floor(s / 60);
  if (h > 0) {
    if (m === 0) return compact ? `${h}ч` : `${h} ч`;
    return compact ? `${h}ч ${m}м` : `${h} ч ${m} мин`;
  }
  if (m > 0) return compact ? `${m} мин` : `${m} мин`;
  return compact ? "<1 мин" : "меньше минуты";
}

export function formatHours(seconds, digits = 1) {
  const h = toNum(seconds) / 3600;
  const factor = 10 ** digits;
  const rounded = Math.round(h * factor) / factor;
  return `${rounded.toFixed(digits).replace(".", ",")} ч`;
}

export function formatHm(hmString, secondsFallback) {
  if (typeof hmString === "string" && hmString.trim()) return hmString;
  return formatDuration(secondsFallback, { compact: false });
}

export function formatSignedDuration(seconds) {
  const s = toNum(seconds);
  if (Math.round(Math.abs(s)) < 60) return "0 мин";
  const sign = s >= 0 ? "+" : "−";
  return sign + formatDuration(Math.abs(s), { compact: true });
}

export function formatPercent(value, digits = 1) {
  const n = toNum(value);
  return `${n.toFixed(digits).replace(".", ",")}%`;
}

export function formatDeltaPercent(value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return null;
  const n = Number(value);
  const rounded = Math.round(n * 10) / 10;
  const sign = rounded > 0 ? "+" : rounded < 0 ? "−" : "";
  return `${sign}${Math.abs(rounded).toFixed(Math.abs(rounded) % 1 === 0 ? 0 : 1).replace(".", ",")}%`;
}

const MONTHS_RU = [
  "января", "февраля", "марта", "апреля", "мая", "июня",
  "июля", "августа", "сентября", "октября", "ноября", "декабря",
];
const MONTHS_SHORT_RU = [
  "янв", "фев", "мар", "апр", "мая", "июн",
  "июл", "авг", "сен", "окт", "ноя", "дек",
];
const WEEKDAYS_RU = ["вс", "пн", "вт", "ср", "чт", "пт", "сб"];

export function parseIsoLocal(iso) {
  if (typeof iso !== "string") return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso.trim());
  if (!m) return null;
  const year = Number(m[1]);
  const month = Number(m[2]);
  const day = Number(m[3]);
  const d = new Date(year, month - 1, day);
  if (Number.isNaN(d.getTime())) return null;
  if (d.getFullYear() !== year || d.getMonth() !== month - 1 || d.getDate() !== day) return null;
  return d;
}

export function formatDateShort(iso) {
  const d = parseIsoLocal(iso);
  if (!d) return escapeHtml(iso || "—");
  return `${String(d.getDate()).padStart(2, "0")}.${String(d.getMonth() + 1).padStart(2, "0")}`;
}

export function formatAxisLabel(iso, daysCount) {
  const d = parseIsoLocal(iso);
  if (!d) return "";
  if (daysCount && daysCount <= 8) {
    return WEEKDAYS_RU[d.getDay()];
  }
  return `${d.getDate()} ${MONTHS_SHORT_RU[d.getMonth()]}`;
}

export function formatDateFull(iso) {
  const d = parseIsoLocal(iso);
  if (!d) return String(iso || "—");
  return `${d.getDate()} ${MONTHS_RU[d.getMonth()]}`;
}

export function formatDateWithWeekday(iso) {
  const d = parseIsoLocal(iso);
  if (!d) return String(iso || "—");
  return `${d.getDate()} ${MONTHS_RU[d.getMonth()]}, ${WEEKDAYS_RU[d.getDay()]}`;
}

export function weekdayShortRu(iso) {
  const d = parseIsoLocal(iso);
  return d ? WEEKDAYS_RU[d.getDay()] : "";
}

export function addDaysIso(iso, deltaDays) {
  const d = parseIsoLocal(iso);
  if (!d) return "";
  d.setDate(d.getDate() + Number(deltaDays || 0));
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

export function mondayOfWeekIso(iso) {
  const d = parseIsoLocal(iso);
  if (!d) return "";
  const dow = (d.getDay() + 6) % 7; // Monday = 0
  return addDaysIso(iso, -dow);
}

export function relativeDayLabel(iso, todayIso) {
  if (iso && todayIso && iso === todayIso) return "Сегодня";
  const d = parseIsoLocal(iso);
  const t = parseIsoLocal(todayIso);
  if (d && t) {
    const diffDays = Math.round((t.getTime() - d.getTime()) / 86400000);
    if (diffDays === 1) return "Вчера";
  }
  return formatDateFull(iso);
}

export function pluralizeRu(n, forms = ["день", "дня", "дней"]) {
  const num = Math.abs(Math.trunc(toNum(n)));
  const mod100 = num % 100;
  const mod10 = num % 10;
  if (mod100 > 10 && mod100 < 20) return forms[2];
  if (mod10 === 1) return forms[0];
  if (mod10 >= 2 && mod10 <= 4) return forms[1];
  return forms[2];
}

export function hourLabel(h) {
  const n = ((Math.trunc(toNum(h)) % 24) + 24) % 24;
  return `${String(n).padStart(2, "0")}:00`;
}

export function formatClockTime(isoOrTs) {
  try {
    const d = typeof isoOrTs === "number" ? new Date(isoOrTs * 1000) : new Date(isoOrTs);
    if (Number.isNaN(d.getTime())) return "—";
    return d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  } catch {
    return "—";
  }
}

export function projectDisplayName(name) {
  const s = String(name || "").trim();
  if (!s || s === "Без проекта") return "Без проекта";
  return s;
}
