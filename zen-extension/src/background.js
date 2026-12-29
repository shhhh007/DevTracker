// DevTracker — Zen Browser background script (WebExtension MV2).
// Reports the active tab of the active, non-private browser window to the local
// DevTracker backend (127.0.0.1 only). Productive filtering is enforced by the
// backend (stepik.org, github.com, VS Code, PowerShell).
const PRODUCTIVE_DOMAINS = ["stepik.org", "github.com"];

const DEFAULTS = {
  enabled: true,
  backendUrl: "http://127.0.0.1:8765",
  apiToken: "devtracker-local-token",
  allowedDomains: ["stepik.org", "github.com"],
  categories: {
    "stepik.org": "Online courses",
    "github.com": "Developer communities"
  }
};

const IDLE_THRESHOLD_SECONDS = 600; // 10 minutes

function api() {
  return typeof browser !== "undefined" ? browser : chrome;
}

// Generic wrapper that works with both promise-based (Firefox/Zen `browser`)
// and callback-based (`chrome`) WebExtension APIs.
function callApi(target, method, ...args) {
  return new Promise((resolve) => {
    try {
      if (!target || typeof target[method] !== "function") {
        resolve(undefined);
        return;
      }
      if (typeof browser !== "undefined") {
        Promise.resolve(target[method](...args)).then(resolve).catch(() => resolve(undefined));
      } else {
        target[method](...args, (res) => resolve(res));
      }
    } catch (_) {
      resolve(undefined);
    }
  });
}

function storageGet(keys) {
  return new Promise((resolve) => {
    try {
      if (typeof browser !== "undefined") {
        // Firefox / Zen `browser` namespace is promise-only (callbacks throw).
        Promise.resolve(browser.storage.local.get(keys))
          .then((res) => resolve(res || {}))
          .catch(() => resolve({}));
      } else {
        chrome.storage.local.get(keys, (res) => resolve(res || {}));
      }
    } catch (_) {
      resolve({});
    }
  });
}

function storageSet(obj) {
  return new Promise((resolve) => {
    try {
      if (typeof browser !== "undefined") {
        Promise.resolve(browser.storage.local.set(obj))
          .then(() => resolve())
          .catch(() => resolve());
      } else {
        chrome.storage.local.set(obj, () => resolve());
      }
    } catch (_) {
      resolve();
    }
  });
}

function normalizeDomain(d) {
  return String(d || "").trim().toLowerCase().replace(/\.$/, "");
}

function domainMatches(domain, root) {
  const d = normalizeDomain(domain);
  const r = normalizeDomain(root);
  return !!d && !!r && (d === r || d.endsWith("." + r));
}

function isProductiveDomain(domain) {
  return PRODUCTIVE_DOMAINS.some((root) => domainMatches(domain, root));
}

async function getSettings() {
  const stored = await storageGet(Object.keys(DEFAULTS));
  const merged = { ...DEFAULTS, ...stored };
  const custom = Array.isArray(merged.allowedDomains) ? merged.allowedDomains.map(normalizeDomain).filter(Boolean) : [];
  const list = Array.from(new Set([...PRODUCTIVE_DOMAINS, ...custom]));
  merged.allowedDomains = list;
  merged.categories = { ...DEFAULTS.categories, ...(merged.categories || {}) };
  return merged;
}

function domainFromUrl(url) {
  try {
    const u = new URL(url);
    if (u.protocol !== "http:" && u.protocol !== "https:") return null;
    return normalizeDomain(u.hostname);
  } catch (_) {
    return null;
  }
}

let currentDomain = null;
let currentUrl = null;
let lastFocusTs = null;
let lastFocusedWindowId = null;

function clearLocalState() {
  currentDomain = null;
  currentUrl = null;
  lastFocusTs = null;
}

async function stopCurrent(reason) {
  const hadDomain = currentDomain;
  clearLocalState();
  const ts = Date.now() / 1000;
  const settings = await getSettings();
  // Still send stop even if tracking was just disabled so backend closes any open interval.
  await postEventRaw(settings, {
    ts,
    type: "stop",
    app: "Zen Browser",
    process: "zen.exe",
    domain: hadDomain || undefined,
    reason
  });
}

async function postEventRaw(settings, payload) {
  const url = String(settings.backendUrl || DEFAULTS.backendUrl).replace(/\/$/, "") + "/api/event";
  if (!/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?\//.test(url)) {
    return { ok: false, reason: "backend must be localhost" };
  }
  try {
    const resp = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-API-Key": settings.apiToken || DEFAULTS.apiToken
      },
      body: JSON.stringify(payload)
    });
    return { ok: resp.ok, status: resp.status };
  } catch (e) {
    return { ok: false, reason: String(e) };
  }
}

async function startDomain(domain, url) {
  const now = Date.now() / 1000;
  const settings = await getSettings();
  const changed = currentDomain !== domain;
  currentDomain = domain;
  currentUrl = url;
  if (changed) lastFocusTs = now;
  // Send focus on switch and also on heartbeats so backend learns current domain
  // after restarts. Backend treats duplicate focus for the same source idempotently.
  // Privacy: send ONLY the domain (never full URL paths/query strings).
  await postEventRaw(settings, {
    ts: changed ? lastFocusTs : now,
    type: "focus",
    app: "Zen Browser",
    process: "zen.exe",
    domain: domain
  });
}

async function handleActiveTab() {
  const settings = await getSettings();
  if (!settings.enabled) {
    if (currentDomain !== null) await stopCurrent("disabled");
    return;
  }
  const a = api();
  try {
    const win = await callApi(a.windows, "getLastFocused");
    if (!win || win.focused === false || win.incognito) {
      await stopCurrent("window-not-focused");
      return;
    }
    lastFocusedWindowId = win.id;
    const tabs = await callApi(a.tabs, "query", { active: true, windowId: win.id });
    const tab = Array.isArray(tabs) ? tabs[0] : null;
    if (!tab || !tab.url || tab.incognito) {
      await stopCurrent("no-tab-or-private");
      return;
    }
    const domain = domainFromUrl(tab.url);
    if (!domain) {
      await stopCurrent("non-http-url");
      return;
    }
    // Report domain of active tab; backend decides productivity (Stepik/GitHub only).
    await startDomain(domain, tab.url);
  } catch (_) {
    // Never throw inside event listeners.
  }
}

const a = api();
if (a.tabs && a.tabs.onActivated) {
  a.tabs.onActivated.addListener(() => { void handleActiveTab(); });
}
if (a.tabs && a.tabs.onUpdated) {
  a.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
    if (tab && tab.active && (changeInfo.status === "complete" || changeInfo.url)) {
      void handleActiveTab();
    }
  });
}
if (a.tabs && a.tabs.onRemoved) {
  a.tabs.onRemoved.addListener(() => { void handleActiveTab(); });
}
if (a.windows && a.windows.onFocusChanged) {
  a.windows.onFocusChanged.addListener((windowId) => {
    if (windowId === a.windows.WINDOW_ID_NONE) {
      lastFocusedWindowId = null;
      void stopCurrent("window-blur");
    } else {
      lastFocusedWindowId = windowId;
      void handleActiveTab();
    }
  });
}

if (a.idle && a.idle.setDetectionInterval) {
  try { a.idle.setDetectionInterval(IDLE_THRESHOLD_SECONDS); } catch (_) {}
}
if (a.idle && a.idle.onStateChanged) {
  a.idle.onStateChanged.addListener((state) => {
    if (state === "idle" || state === "locked") {
      void stopCurrent("idle");
    } else if (state === "active") {
      void handleActiveTab();
    }
  });
}

if (a.runtime && a.runtime.onMessage) {
  a.runtime.onMessage.addListener((msg, sender, sendResponse) => {
    const work = (async () => {
      if (!msg || !msg.type) return { ok: false };
      if (msg.type === "getStatus") {
        const settings = await getSettings();
        return {
          ok: true,
          enabled: settings.enabled,
          currentDomain,
          productiveDomain: isProductiveDomain(currentDomain),
          allowedDomains: settings.allowedDomains
        };
      }
      if (msg.type === "toggleEnabled") {
        const settings = await getSettings();
        const enabled = !settings.enabled;
        await storageSet({ enabled });
        if (!enabled) await stopCurrent("disabled");
        else await handleActiveTab();
        return { ok: true, enabled };
      }
      if (msg.type === "settingsUpdated") {
        await handleActiveTab();
        return { ok: true };
      }
      return { ok: false, reason: "unknown" };
    })();
    if (typeof browser !== "undefined") {
      return work; // Firefox/Zen MV2: return Promise
    }
    work.then((res) => sendResponse(res));
    return true; // Chrome callback style
  });
}

if (a.alarms && a.alarms.create) {
  try { a.alarms.create("devtracker-heartbeat", { periodInMinutes: 0.5 }); } catch (_) {}
}
if (a.alarms && a.alarms.onAlarm) {
  a.alarms.onAlarm.addListener((alarm) => {
    if (alarm && alarm.name === "devtracker-heartbeat") {
      void handleActiveTab();
    }
  });
}

// Startup
void handleActiveTab();
