import "./styles.css";
import { createApiClient } from "./api.js";
import { createPrefsStore } from "./storage.js";
import { MiniAppController } from "./app.js";

function safeCall(fn) {
  try {
    return fn();
  } catch {
    return undefined;
  }
}

function matchesSelector(el, selector) {
  if (!el || el.nodeType !== 1) return false;
  const fn = el.matches || el.msMatchesSelector || el.webkitMatchesSelector;
  if (fn) {
    try {
      return fn.call(el, selector);
    } catch {
      return false;
    }
  }
  return false;
}

function closestWithin(start, selector, boundary) {
  let node = start;
  while (node && node !== boundary) {
    if (matchesSelector(node, selector)) return node;
    node = node.parentNode;
  }
  if (node === boundary && matchesSelector(node, selector)) return node;
  return null;
}

function createBrowserHost({ win, doc, root, tg }) {
  const view = doc.getElementById("view");
  const headerSub = doc.getElementById("header-sub");
  const backBtn = doc.getElementById("back-btn");
  const refreshBtn = doc.getElementById("refresh-btn");
  const settingsBtn = doc.getElementById("settings-btn");
  const toastRoot = doc.getElementById("toast-root");
  const ptrIndicator = doc.getElementById("ptr-indicator");

  let backCallback = null;
  let backBound = false;
  const backListener = () => {
    if (typeof backCallback === "function") backCallback();
  };
  const toasts = new Set();

  if (tg && tg.BackButton && typeof tg.BackButton.onClick === "function" && !backBound) {
    backBound = true;
    safeCall(() => tg.BackButton.onClick(backListener));
  }

  return {
    root,
    view,
    applyPrefs(prefs) {
      const html = doc.documentElement;
      html.setAttribute("data-accent", prefs.accent || "violet");
      html.setAttribute("data-compact", prefs.compact ? "1" : "0");
      html.setAttribute("data-anim", prefs.animations ? "1" : "0");
      if (win.Telegram && win.Telegram.WebApp) {
        // Keep Telegram header background consistent with dark theme.
        safeCall(() => tg.setHeaderColor && tg.setHeaderColor("#0b0f19"));
        safeCall(() => tg.setBackgroundColor && tg.setBackgroundColor("#0b0f19"));
      }
    },

    render(html) {
      if (!view) return;
      const active = doc.activeElement;
      let focusId = null;
      let selStart = null;
      let selEnd = null;
      if (active && view.contains(active) && active.id) {
        focusId = active.id;
        try {
          selStart = active.selectionStart;
          selEnd = active.selectionEnd;
        } catch {
          // non-text inputs (date etc.) throw on selectionStart
        }
      }

      view.innerHTML = html;

      if (focusId) {
        const candidates = view.querySelectorAll("[id]");
        let found = null;
        for (let i = 0; i < candidates.length; i++) {
          if (candidates[i].id === focusId) {
            found = candidates[i];
            break;
          }
        }
        if (found) {
          try {
            found.focus({ preventScroll: true });
          } catch {
            try {
              found.focus();
            } catch {
              // ignore
            }
          }
          if (typeof selStart === "number" && typeof found.setSelectionRange === "function") {
            try {
              found.setSelectionRange(selStart, selEnd);
            } catch {
              // ignore
            }
          }
        }
      }
    },

    setHeader(title, sub, { showBack } = {}) {
      if (headerSub) headerSub.textContent = showBack ? sub || title : title || "Аналитика активности";
      if (backBtn) backBtn.classList.toggle("hidden", !showBack);
    },

    setActiveNav(section, settingsActive) {
      const items = root.querySelectorAll(".nav-item[data-nav]");
      for (let i = 0; i < items.length; i++) {
        const isActive = items[i].getAttribute("data-nav") === section;
        items[i].classList.toggle("active", isActive);
        if (isActive) items[i].setAttribute("aria-current", "page");
        else items[i].removeAttribute("aria-current");
      }
      if (settingsBtn) settingsBtn.classList.toggle("active", Boolean(settingsActive));
    },

    setRefreshing(isRefreshing) {
      if (!refreshBtn) return;
      refreshBtn.classList.toggle("is-spinning", Boolean(isRefreshing));
      refreshBtn.setAttribute("aria-busy", isRefreshing ? "true" : "false");
    },

    setBackButton(visible, onBack) {
      backCallback = visible ? onBack : null;
      if (tg && tg.BackButton) {
        if (visible) safeCall(() => tg.BackButton.show && tg.BackButton.show());
        else safeCall(() => tg.BackButton.hide && tg.BackButton.hide());
      }
    },

    setHash(hash) {
      if (win.location.hash !== hash) {
        win.location.hash = hash;
      }
    },

    scrollToTop() {
      safeCall(() => win.scrollTo({ top: 0, behavior: "instant" }));
    },

    toast(message) {
      if (!toastRoot || !message) return;
      const el = doc.createElement("div");
      el.className = "toast";
      el.textContent = String(message);
      toastRoot.appendChild(el);
      toasts.add(el);
      while (toasts.size > 3) {
        const first = toasts.values().next().value;
        toasts.delete(first);
        if (first.parentNode) first.parentNode.removeChild(first);
      }
      const timer = setTimeout(() => {
        toasts.delete(el);
        if (el.parentNode) el.parentNode.removeChild(el);
      }, 3400);
      if (timer && typeof timer.unref === "function") timer.unref();
    },

    async copyText(text) {
      if (win.navigator && win.navigator.clipboard && typeof win.navigator.clipboard.writeText === "function") {
        try {
          await win.navigator.clipboard.writeText(text);
          return true;
        } catch {
          // fall through to execCommand fallback
        }
      }
      try {
        const ta = doc.createElement("textarea");
        ta.value = text;
        ta.setAttribute("readonly", "readonly");
        ta.style.position = "fixed";
        ta.style.left = "-9999px";
        ta.style.opacity = "0";
        doc.body.appendChild(ta);
        ta.focus();
        ta.select();
        const ok = doc.execCommand && doc.execCommand("copy");
        doc.body.removeChild(ta);
        return Boolean(ok);
      } catch {
        return false;
      }
    },

    setPullIndicator(progress, visible) {
      if (!ptrIndicator) return;
      ptrIndicator.classList.toggle("visible", Boolean(visible));
      ptrIndicator.classList.toggle("ready", Number(progress) >= 1);
    },

    cleanup() {
      if (tg && tg.BackButton && backBound) {
        safeCall(() => tg.BackButton.offClick && tg.BackButton.offClick(backListener));
      }
      backCallback = null;
    },
  };
}

export function bootstrapMiniApp({ win = window, doc = document } = {}) {
  const root = doc.getElementById("app");
  const tg = (win.Telegram && win.Telegram.WebApp) || null;

  if (tg) {
    safeCall(() => tg.ready && tg.ready());
    safeCall(() => tg.expand && tg.expand());
    safeCall(() => tg.disableVerticalSwipes && tg.disableVerticalSwipes());
    safeCall(() => tg.setHeaderColor && tg.setHeaderColor("#0b0f19"));
    safeCall(() => tg.setBackgroundColor && tg.setBackgroundColor("#0b0f19"));
  }

  const host = createBrowserHost({ win, doc, root, tg });
  const api = createApiClient({
    getInitData: () => (tg && typeof tg.initData === "string" ? tg.initData : ""),
    timeoutMs: 15000,
  });
  const prefsStore = createPrefsStore();

  const controller = new MiniAppController({ api, host, prefsStore });

  const haptic = (style) => {
    if (tg && tg.HapticFeedback && typeof tg.HapticFeedback.impactOccurred === "function") {
      safeCall(() => tg.HapticFeedback.impactOccurred(style || "light"));
    }
  };

  const onClick = (event) => {
    const target = event.target;
    if (!target || !root) return;

    const backBtn = doc.getElementById("back-btn");
    if (backBtn && (target === backBtn || (backBtn.contains && backBtn.contains(target)))) {
      event.preventDefault();
      haptic("light");
      controller.goBack();
      return;
    }

    const navEl = closestWithin(target, "[data-nav]", root);
    if (navEl) {
      event.preventDefault();
      const dest = navEl.getAttribute("data-nav");
      haptic("light");
      controller.navigate(dest);
      return;
    }

    const actionEl = closestWithin(target, "[data-action]", root);
    if (actionEl) {
      if (actionEl.disabled) return;
      event.preventDefault();
      const action = actionEl.getAttribute("data-action");
      const ds = actionEl.dataset || {};
      controller.handleAction(action, {
        value: actionEl.getAttribute("data-value") ?? ds.value,
        project: actionEl.getAttribute("data-project") ?? ds.project,
        date: actionEl.getAttribute("data-date") ?? ds.date,
        reportKind: actionEl.getAttribute("data-report-kind") ?? ds.reportKind,
      });
    }
  };

  let searchTimer = null;
  const onInput = (event) => {
    const t = event.target;
    if (!t || !t.id) return;
    if (t.id === "project-search") {
      const val = t.value;
      if (searchTimer) clearTimeout(searchTimer);
      searchTimer = setTimeout(() => controller.handleInput("project-search", val), 120);
    }
  };

  const onChange = (event) => {
    const t = event.target;
    if (!t || !t.getAttribute) return;
    const actionChange = t.getAttribute("data-action-change");
    if (actionChange) {
      controller.handleChange(actionChange, t.value);
      return;
    }
    const cmpField = t.getAttribute("data-compare-field");
    if (cmpField) {
      controller.handleChange(t.id || cmpField, t.value, { compareField: cmpField });
      return;
    }
    const prefToggle = t.getAttribute("data-pref-toggle");
    if (prefToggle) {
      controller.setPref(prefToggle, Boolean(t.checked));
    }
  };

  const onHashChange = () => {
    controller.handleRoute(win.location.hash || "#/home");
  };

  if (root && root.addEventListener) {
    root.addEventListener("click", onClick);
    root.addEventListener("input", onInput);
    root.addEventListener("change", onChange);
  }
  if (win.addEventListener) {
    win.addEventListener("hashchange", onHashChange);
  }

  // Pull-to-refresh gesture (only when already at the top of the page).
  let touchStartY = null;
  let pullActive = false;
  let pullProgress = 0;
  const ptrThreshold = 64;

  doc.addEventListener(
    "touchstart",
    (e) => {
      if (win.scrollY > 2 || controller.loading) {
        touchStartY = null;
        return;
      }
      if (e.touches && e.touches.length === 1) {
        touchStartY = e.touches[0].clientY;
        pullActive = false;
        pullProgress = 0;
      }
    },
    { passive: true }
  );

  doc.addEventListener(
    "touchmove",
    (e) => {
      if (touchStartY === null || !e.touches || !e.touches.length) return;
      const dy = e.touches[0].clientY - touchStartY;
      if (dy > 12 && win.scrollY <= 0) {
        pullActive = true;
        pullProgress = Math.min(1.3, dy / ptrThreshold);
        host.setPullIndicator(pullProgress, true);
      }
    },
    { passive: true }
  );

  doc.addEventListener(
    "touchend",
    () => {
      if (touchStartY !== null && pullActive && pullProgress >= 1) {
        haptic("medium");
        controller.refresh();
      }
      touchStartY = null;
      pullActive = false;
      pullProgress = 0;
      host.setPullIndicator(0, false);
    },
    { passive: true }
  );

  // Silent background refresh when Telegram WebApp becomes visible again after >60s.
  doc.addEventListener("visibilitychange", () => {
    if (doc.visibilityState === "visible" && controller.currentData && !controller.loading) {
      // Clear cache entries older than 60s and refresh current screen in background.
      const now = Date.now();
      let staleAny = false;
      controller.cache.forEach((entry, k) => {
        if (now - entry.ts > 60000) {
          controller.cache.delete(k);
          staleAny = true;
        }
      });
      if (staleAny) controller._loadForRoute({ background: true }).catch(() => {});
    }
  });

  const initialHash = win.location.hash || "#/home";
  if (!win.location.hash) {
    safeCall(() => win.history && win.history.replaceState && win.history.replaceState(null, "", initialHash));
  }
  controller.handleRoute(initialHash);

  win.__devtrackerMiniApp = controller;
  return controller;
}

if (typeof document !== "undefined" && document.getElementById("app")) {
  bootstrapMiniApp();
}
