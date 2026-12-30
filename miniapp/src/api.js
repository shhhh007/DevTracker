// API client for Telegram Mini App.
// Security rules:
// - Authentication uses ONLY window.Telegram.WebApp.initData sent in the
//   Authorization: tma <initData> header.
// - user_id query parameters are never used for identity.
// - Bot token never exists on the client.
// - Server error strings are mapped to safe, human-readable messages (never
//   rendered raw into HTML).

export class ApiError extends Error {
  constructor({ status = 0, code = "unknown_error", kind = "http", cause = null } = {}) {
    super(code);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.kind = kind;
    if (cause) this.cause = cause;
  }
}

const SAFE_SERVER_CODES = new Set([
  "missing_init_data",
  "invalid_init_data_format",
  "duplicate_field",
  "init_data_too_large",
  "missing_hash",
  "invalid_hash",
  "invalid_signature",
  "missing_auth_date",
  "invalid_auth_date",
  "expired_auth_date",
  "auth_date_in_future",
  "missing_user",
  "invalid_user",
  "bot_token_missing",
  "user_not_allowed",
  "miniapp_not_configured",
  "invalid_period",
  "invalid_group",
  "invalid_date",
  "invalid_date_range",
  "project_name_required",
  "internal_error",
  "external_access_forbidden",
]);

export function classifyServerCode(code, status = 0) {
  const c = String(code || "").trim();
  if (status === 503 && (c === "miniapp_not_configured" || c === "bot_token_missing")) {
    return "config";
  }
  if (status === 403 || c === "user_not_allowed" || c === "external_access_forbidden") {
    return "forbidden";
  }
  if (status === 401) return "auth";
  if (
    c === "expired_auth_date" ||
    c === "auth_date_in_future" ||
    c === "invalid_signature" ||
    c === "invalid_hash" ||
    c === "missing_hash" ||
    c === "missing_init_data" ||
    c === "missing_user" ||
    c === "invalid_user"
  ) {
    return "auth";
  }
  if (status >= 500 || c === "internal_error") return "server";
  return "http";
}

export function describeError(err) {
  const kind = err instanceof ApiError ? err.kind : "network";
  const code = err instanceof ApiError ? err.code : "network_error";
  const status = err instanceof ApiError ? err.status : 0;

  switch (kind) {
    case "auth":
      if (code === "missing_init_data_on_client") {
        return {
          kind,
          code,
          title: "Откройте через Telegram",
          message:
            "Не найдены данные запуска Telegram (initData). Mini App работает только внутри Telegram — откройте бота DevTracker и нажмите «Открыть DevTracker».",
          retryLabel: "Проверить снова",
          reopenHint: true,
        };
      }
      if (code === "expired_auth_date") {
        return {
          kind,
          code,
          title: "Сессия истекла",
          message:
            "Время авторизации Telegram устарело. Полностью закройте Mini App и откройте его заново кнопкой в боте.",
          retryLabel: "Повторить",
          reopenHint: true,
        };
      }
      if (code === "auth_date_in_future") {
        return {
          kind,
          code,
          title: "Рассинхронизация часов",
          message:
            "Время авторизации опережает время сервера. Проверьте автоматическую настройку даты и времени на телефоне и компьютере, затем переоткройте Mini App.",
          retryLabel: "Повторить",
          reopenHint: true,
        };
      }
      return {
        kind,
        code,
        title: "Не удалось подтвердить вход",
        message:
          "Проверка подписи Telegram не прошла. Закройте Mini App и откройте его заново через кнопку в боте. Если ошибка повторится — проверьте, что бот не сменил токен.",
        retryLabel: "Повторить",
        reopenHint: true,
      };
    case "forbidden":
      if (code === "external_access_forbidden") {
        return {
          kind,
          code,
          title: "Доступ ограничен",
          message: "Этот адрес доступен только для Mini App.",
          retryLabel: "Повторить",
          reopenHint: false,
        };
      }
      return {
        kind,
        code,
        title: "Доступ только для владельца",
        message:
          "Ваш Telegram ID подтверждён, но этот аккаунт не является владельцем DevTracker. Статистика и проекты доступны только владельцу.",
        retryLabel: "Проверить снова",
        reopenHint: false,
      };
    case "config":
      return {
        kind,
        code,
        title: "Бот не настроен на сервере",
        message:
          "На сервере DevTracker не задан токен Telegram-бота. Укажите TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID в .env (или в настройках бота) и перезапустите сервер.",
        retryLabel: "Проверить снова",
        reopenHint: false,
      };
    case "timeout":
      return {
        kind,
        code: "timeout",
        title: "Сервер долго не отвечает",
        message:
          "Запрос превысил время ожидания. Проверьте, что сервер DevTracker на компьютере запущен и не перегружен, затем повторите.",
        retryLabel: "Повторить",
        reopenHint: false,
      };
    case "network":
      return {
        kind,
        code: "network_error",
        title: "Нет связи с сервером",
        message:
          "Не удалось подключиться к DevTracker. Проверьте, что компьютер включён, backend запущен, а HTTPS-туннель активен, и обновите данные.",
        retryLabel: "Повторить",
        reopenHint: false,
      };
    case "server":
      return {
        kind,
        code,
        title: "Ошибка сервера",
        message:
          "Backend DevTracker вернул внутреннюю ошибку при расчёте данных. Попробуйте обновить страницу через несколько секунд.",
        retryLabel: "Повторить",
        reopenHint: false,
      };
    default:
      return {
        kind: "http",
        code: status ? `http_${status}` : code,
        title: "Не удалось загрузить данные",
        message: "Запрос не выполнен. Попробуйте повторить загрузку.",
        retryLabel: "Повторить",
        reopenHint: false,
      };
  }
}

export function createApiClient({
  fetchImpl,
  getInitData,
  baseUrl = "",
  timeoutMs = 15000,
} = {}) {
  const doFetch = fetchImpl || ((...args) => globalThis.fetch(...args));
  const getRawInitData =
    getInitData ||
    (() => {
      try {
        return globalThis.window?.Telegram?.WebApp?.initData || "";
      } catch {
        return "";
      }
    });

  async function request(path, { query } = {}) {
    const rawInit = getRawInitData();
    const initData = typeof rawInit === "string" ? rawInit.trim() : "";
    if (!initData) {
      throw new ApiError({
        status: 0,
        code: "missing_init_data_on_client",
        kind: "auth",
      });
    }

    let url = `${baseUrl}${path}`;
    if (query && typeof query === "object") {
      const params = new URLSearchParams();
      for (const [k, v] of Object.entries(query)) {
        if (v === undefined || v === null || v === "") continue;
        params.set(k, String(v));
      }
      const qs = params.toString();
      if (qs) url += (url.includes("?") ? "&" : "?") + qs;
    }

    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    let timer = null;
    let timedOut = false;
    if (controller && timeoutMs > 0) {
      timer = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, timeoutMs);
    }

    let res;
    try {
      res = await doFetch(url, {
        method: "GET",
        headers: {
          Accept: "application/json",
          Authorization: `tma ${initData}`,
        },
        cache: "no-store",
        credentials: "same-origin",
        signal: controller ? controller.signal : undefined,
      });
    } catch (err) {
      if (timedOut || (err && err.name === "AbortError")) {
        throw new ApiError({ status: 0, code: "timeout", kind: "timeout", cause: err });
      }
      throw new ApiError({ status: 0, code: "network_error", kind: "network", cause: err });
    } finally {
      if (timer !== null) clearTimeout(timer);
    }

    let data = null;
    if (res && typeof res.json === "function") {
      try {
        data = await res.json();
      } catch {
        data = null;
      }
    }

    const status = res && typeof res.status === "number" ? res.status : 0;
    if (!res || !res.ok || status >= 400) {
      let detail = "";
      if (data && typeof data.detail === "string") detail = data.detail.trim();
      const known = SAFE_SERVER_CODES.has(detail) ? detail : "";
      const code = known || (status ? `http_${status}` : "bad_response");
      throw new ApiError({
        status,
        code,
        kind: classifyServerCode(code, status),
      });
    }
    return data;
  }

  return {
    request,
    auth: () => request("/api/miniapp/auth"),
    home: () => request("/api/miniapp/home"),
    day: (date) => request("/api/miniapp/day", { query: { date } }),
    stats: (period = "7d", group = "day") =>
      request("/api/miniapp/stats", { query: { period, group } }),
    projects: () => request("/api/miniapp/projects"),
    project: (name) => request("/api/miniapp/project", { query: { name } }),
    productivity: (period = "7d") =>
      request("/api/miniapp/productivity", { query: { period } }),
    reports: (date, weekEnd) =>
      request("/api/miniapp/reports", {
        query: { date: date || undefined, week_end: weekEnd || undefined },
      }),
    compare: (range) =>
      request("/api/miniapp/compare", {
        query: {
          start1: range?.start1,
          end1: range?.end1,
          start2: range?.start2,
          end2: range?.end2,
        },
      }),
    settings: () => request("/api/miniapp/settings"),
  };
}
