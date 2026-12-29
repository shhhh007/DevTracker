// Display preferences persistence (localStorage with in-memory fallback).

export const DEFAULT_PREFS = Object.freeze({
  accent: "violet",
  compact: false,
  showTracked: true,
  animations: true,
  autoRefreshSec: 0,
});

export const ACCENTS = Object.freeze([
  { id: "violet", label: "Фиолетовый", swatch: "#8b5cf6" },
  { id: "blue", label: "Синий", swatch: "#38bdf8" },
  { id: "emerald", label: "Изумрудный", swatch: "#10b981" },
  { id: "amber", label: "Янтарный", swatch: "#f59e0b" },
]);

export const AUTO_REFRESH_OPTIONS = Object.freeze([
  { value: 0, label: "Выкл" },
  { value: 30, label: "30 сек" },
  { value: 60, label: "60 сек" },
]);

const STORAGE_KEY = "devtracker.miniapp.prefs.v1";

export function normalizePrefs(raw) {
  const p = raw && typeof raw === "object" ? raw : {};
  const accent = ACCENTS.some((a) => a.id === p.accent) ? p.accent : DEFAULT_PREFS.accent;
  const allowedAuto = AUTO_REFRESH_OPTIONS.map((o) => o.value);
  const auto = allowedAuto.includes(Number(p.autoRefreshSec)) ? Number(p.autoRefreshSec) : 0;
  return {
    accent,
    compact: Boolean(p.compact),
    showTracked: p.showTracked === undefined ? DEFAULT_PREFS.showTracked : Boolean(p.showTracked),
    animations: p.animations === undefined ? DEFAULT_PREFS.animations : Boolean(p.animations),
    autoRefreshSec: auto,
  };
}

export function createPrefsStore(storageLike) {
  const memory = new Map();
  const backend =
    storageLike ||
    (() => {
      try {
        return globalThis.localStorage || null;
      } catch {
        return null;
      }
    })();

  function readRaw() {
    try {
      if (backend && typeof backend.getItem === "function") {
        return backend.getItem(STORAGE_KEY);
      }
    } catch {
      // Restricted storage (e.g. Telegram WebView privacy mode) — use memory.
    }
    return memory.get(STORAGE_KEY) || null;
  }

  function writeRaw(val) {
    memory.set(STORAGE_KEY, val);
    try {
      if (backend && typeof backend.setItem === "function") {
        backend.setItem(STORAGE_KEY, val);
      }
    } catch {
      // Ignore storage quota/security errors: settings still work in session.
    }
  }

  function load() {
    const raw = readRaw();
    if (!raw) return normalizePrefs(null);
    try {
      return normalizePrefs(JSON.parse(raw));
    } catch {
      return normalizePrefs(null);
    }
  }

  function save(prefs) {
    const normalized = normalizePrefs(prefs);
    writeRaw(JSON.stringify(normalized));
    return normalized;
  }

  function reset() {
    memory.delete(STORAGE_KEY);
    try {
      if (backend && typeof backend.removeItem === "function") {
        backend.removeItem(STORAGE_KEY);
      }
    } catch {
      // ignore
    }
    return normalizePrefs(null);
  }

  return { load, save, reset };
}
