import test from "node:test";
import assert from "node:assert/strict";
import { ApiError, createApiClient, describeError } from "../src/api.js";
import { renderErrorState } from "../src/views.js";

function makeResponse(status, body, { rawText = null } = {}) {
  return {
    ok: status >= 200 && status < 300,
    status,
    async json() {
      if (rawText !== null) throw new SyntaxError("Unexpected token < in JSON");
      return body;
    },
  };
}

const INIT = "query_id=AAH123&user=%7B%22id%22%3A777%7D&auth_date=1700000000&hash=abc";

test("API client sends initData ONLY in Authorization header and never user_id in query", async () => {
  const calls = [];
  const fetchImpl = async (url, opts) => {
    calls.push({ url, opts });
    return makeResponse(200, { ok: true });
  };
  const api = createApiClient({ fetchImpl, getInitData: () => INIT });
  await api.auth();
  await api.project("Мой проект & тест");
  await api.stats("30d", "week");
  await api.compare({ start1: "2025-01-01", end1: "2025-01-07", start2: "2024-12-25", end2: "2024-12-31" });

  assert.equal(calls.length, 4);
  for (const c of calls) {
    assert.equal(c.opts.method, "GET");
    assert.equal(c.opts.headers.Authorization, `tma ${INIT}`);
    assert.equal(c.opts.headers["X-Telegram-Init-Data"], undefined);
    assert.equal(c.opts.cache, "no-store");
    assert.ok(!c.url.includes("user_id="), `URL must not contain user_id: ${c.url}`);
    assert.ok(!c.url.includes(encodeURIComponent(INIT)), "initData must not leak into URL");
  }
  const parsedUrl = new URL(calls[1].url, "http://localhost");
  assert.equal(parsedUrl.searchParams.get("name"), "Мой проект & тест");
});

test("Missing initData short-circuits without network calls and reports auth error", async () => {
  let fetchCount = 0;
  const fetchImpl = async () => {
    fetchCount += 1;
    return makeResponse(200, {});
  };
  const api = createApiClient({ fetchImpl, getInitData: () => "" });
  await assert.rejects(() => api.home(), (err) => {
    assert.ok(err instanceof ApiError);
    assert.equal(err.kind, "auth");
    assert.equal(err.code, "missing_init_data_on_client");
    return true;
  });
  assert.equal(fetchCount, 0);

  const html = renderErrorState(new ApiError({ code: "missing_init_data_on_client", kind: "auth" }));
  assert.ok(html.includes('data-state="error"'));
  assert.ok(html.includes('data-error-kind="auth"'));
  assert.ok(html.includes("Откройте через Telegram"));
  assert.ok(html.includes('data-action="retry"'));
});

test("Server error codes map to safe kinds and user messages", async () => {
  const cases = [
    [401, { detail: "missing_init_data" }, "auth", "Не удалось подтвердить вход"],
    [401, { detail: "invalid_signature" }, "auth", "Не удалось подтвердить вход"],
    [401, { detail: "expired_auth_date" }, "auth", "Сессия истекла"],
    [401, { detail: "auth_date_in_future" }, "auth", "Рассинхронизация часов"],
    [403, { detail: "user_not_allowed" }, "forbidden", "Доступ только для владельца"],
    [503, { detail: "miniapp_not_configured" }, "config", "Бот не настроен на сервере"],
    [403, { detail: "external_access_forbidden" }, "forbidden", "Доступ ограничен"],
    [400, { detail: "invalid_period" }, "http", "Не удалось загрузить данные"],
    [500, { detail: "internal_error" }, "server", "Ошибка сервера"],
  ];

  for (const [status, body, expectedKind, expectedTitle] of cases) {
    const api = createApiClient({
      fetchImpl: async () => makeResponse(status, body),
      getInitData: () => INIT,
    });
    await assert.rejects(
      () => api.home(),
      (err) => {
        assert.equal(err.kind, expectedKind, `code ${body.detail}`);
        assert.equal(err.code, body.detail);
        const info = describeError(err);
        assert.equal(info.title, expectedTitle);
        const html = renderErrorState(err);
        assert.ok(html.includes(expectedTitle));
        assert.ok(html.includes('data-action="retry"'));
        assert.ok(!html.includes(body.detail) || html.includes(`Код: ${body.detail}`));
        return true;
      }
    );
  }
});

test("Unknown or malicious server detail is NEVER rendered into UI", async () => {
  const secretLeak = "Traceback: bot123456789:SECRETTOKENABCDEFGH leaked /internal/path";
  const api = createApiClient({
    fetchImpl: async () => makeResponse(500, { detail: secretLeak }),
    getInitData: () => INIT,
  });
  await assert.rejects(
    () => api.home(),
    (err) => {
      assert.equal(err.code, "http_500");
      const html = renderErrorState(err);
      assert.ok(!html.includes("SECRETTOKEN"));
      assert.ok(!html.includes("Traceback"));
      assert.ok(!html.includes("/internal/path"));
      assert.ok(html.includes("Ошибка сервера"));
      return true;
    }
  );
});

test("Non-JSON 502/504 responses and network failures are handled cleanly", async () => {
  const badGateway = createApiClient({
    fetchImpl: async () => makeResponse(502, null, { rawText: "<html>Bad Gateway</html>" }),
    getInitData: () => INIT,
  });
  await assert.rejects(
    () => badGateway.home(),
    (err) => {
      assert.equal(err.status, 502);
      const html = renderErrorState(err);
      assert.ok(html.includes("Ошибка сервера") || html.includes("Не удалось загрузить данные"));
      assert.ok(!html.includes("<html>"));
      return true;
    }
  );

  const offline = createApiClient({
    fetchImpl: async () => {
      throw new TypeError("fetch failed ECONNREFUSED 127.0.0.1");
    },
    getInitData: () => INIT,
  });
  await assert.rejects(
    () => offline.home(),
    (err) => {
      assert.equal(err.kind, "network");
      const html = renderErrorState(err);
      assert.ok(html.includes("Нет связи с сервером"));
      assert.ok(html.includes("HTTPS-туннель"));
      assert.ok(!html.includes("ECONNREFUSED"), "raw network stack must not leak into UI");
      return true;
    }
  );
});

test("Timeout abort produces timeout kind and retryable error state", async () => {
  const api = createApiClient({
    timeoutMs: 20,
    getInitData: () => INIT,
    fetchImpl: (url, opts) =>
      new Promise((resolve, reject) => {
        opts.signal.addEventListener("abort", () => {
          const err = new Error("aborted");
          err.name = "AbortError";
          reject(err);
        });
      }),
  });
  await assert.rejects(
    () => api.home(),
    (err) => {
      assert.equal(err.kind, "timeout");
      const html = renderErrorState(err);
      assert.ok(html.includes("Сервер долго не отвечает"));
      assert.ok(html.includes('data-action="retry"'));
      return true;
    }
  );
});

const SAMPLE_DAY = {
  date: "2025-05-12",
  timezone: "Europe/Berlin",
  total_seconds: 7200,
  productive_seconds: 5400,
  other_seconds: 1800,
  by_app: [{ app: "Code", total_seconds: 3600 }],
  by_domain: [{ domain: "github.com", total_seconds: 1800 }],
  by_project: [{ project: "DevTracker", total_seconds: 3600 }],
  intervals: [
    {
      start: 0,
      end: 3600,
      start_hm: "09:00",
      end_hm: "10:00",
      duration_seconds: 3600,
      app: "Code",
      domain: "",
      project: "DevTracker",
      source: "vscode",
      productive: true,
    },
  ],
};

test("day(date) requests GET /api/miniapp/day?date= with tma auth and returns contract payload unchanged", async () => {
  const calls = [];
  const api = createApiClient({
    fetchImpl: async (url, opts) => {
      calls.push({ url, opts });
      return makeResponse(200, SAMPLE_DAY);
    },
    getInitData: () => INIT,
  });
  const data = await api.day("2025-05-12");
  assert.deepEqual(data, SAMPLE_DAY);
  assert.equal(calls.length, 1);
  const parsed = new URL(calls[0].url, "http://localhost");
  assert.equal(parsed.pathname, "/api/miniapp/day");
  assert.equal(parsed.searchParams.get("date"), "2025-05-12");
  assert.equal(calls[0].opts.method, "GET");
  assert.equal(calls[0].opts.headers.Authorization, `tma ${INIT}`);
  assert.ok(!calls[0].url.includes("user_id="), "day() must not send user_id");
  assert.ok(!calls[0].url.includes(encodeURIComponent(INIT)), "initData must not leak into URL");
});

test("day() without initData short-circuits without network calls", async () => {
  let fetchCount = 0;
  const api = createApiClient({
    fetchImpl: async () => {
      fetchCount += 1;
      return makeResponse(200, SAMPLE_DAY);
    },
    getInitData: () => "",
  });
  await assert.rejects(() => api.day("2025-05-12"), (err) => {
    assert.ok(err instanceof ApiError);
    assert.equal(err.kind, "auth");
    assert.equal(err.code, "missing_init_data_on_client");
    return true;
  });
  assert.equal(fetchCount, 0);
});

test("day() maps invalid_date server error to a safe retryable error state", async () => {
  const api = createApiClient({
    fetchImpl: async () => makeResponse(400, { detail: "invalid_date" }),
    getInitData: () => INIT,
  });
  await assert.rejects(() => api.day("2025-13-40"), (err) => {
    assert.ok(err instanceof ApiError);
    assert.equal(err.code, "invalid_date");
    const html = renderErrorState(err);
    assert.ok(html.includes('data-action="retry"'));
    return true;
  });
});
