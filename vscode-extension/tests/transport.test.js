"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const { postJson } = require("../out/transport.js");

function startServer(handler) {
  return new Promise((resolve) => {
    const srv = http.createServer(handler);
    srv.listen(0, "127.0.0.1", () => {
      const port = srv.address().port;
      resolve({ srv, url: `http://127.0.0.1:${port}` });
    });
  });
}

function stopServer(srv) {
  return new Promise((resolve) => srv.close(() => resolve()));
}

test("HTTP 200 resolves ok=true and sends api key + payload fields", async () => {
  let seen = null;
  const { srv, url } = await startServer((req, res) => {
    let body = "";
    req.on("data", (c) => { body += c; });
    req.on("end", () => {
      seen = { method: req.method, path: req.url, key: req.headers["x-api-key"], body: JSON.parse(body) };
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end('{"ok":true}');
    });
  });
  try {
    const payload = {
      ts: 123.5,
      type: "focus",
      app: "Code",
      process: "Code.exe",
      project: "DevTracker",
      workspace: "C:\\Users\\borde\\DevTracker",
      language: "typescript",
    };
    const res = await postJson(url, "secret-token", payload);
    assert.deepEqual(res, { ok: true, status: 200 });
    assert.equal(seen.method, "POST");
    assert.equal(seen.path, "/api/event");
    assert.equal(seen.key, "secret-token");
    assert.deepEqual(seen.body, payload);
  } finally {
    await stopServer(srv);
  }
});

test("HTTP 403 and HTTP 500 resolve ok=false (never report success)", async () => {
  let nextStatus = 403;
  const { srv, url } = await startServer((req, res) => {
    req.resume();
    req.on("end", () => {
      res.writeHead(nextStatus);
      res.end('{"detail":"forbidden"}');
    });
  });
  try {
    nextStatus = 403;
    const r403 = await postJson(url, "bad-token", { type: "focus" });
    assert.equal(r403.ok, false);
    assert.equal(r403.status, 403);
    assert.match(r403.error, /403/);

    nextStatus = 500;
    const r500 = await postJson(url, "tok", { type: "focus" });
    assert.equal(r500.ok, false);
    assert.equal(r500.status, 500);
  } finally {
    await stopServer(srv);
  }
});

test("timeout and connection refused resolve ok=false without unhandled errors", async () => {
  const { srv, url } = await startServer((req, res) => {
    req.resume();
    // Never respond before client timeout.
  });
  try {
    const t = await postJson(url, "tok", { type: "focus" }, 150);
    assert.equal(t.ok, false);
    assert.equal(t.error, "timeout");
  } finally {
    await stopServer(srv);
  }

  // Server port is now closed -> connection refused.
  const refused = await postJson(url, "tok", { type: "focus" }, 1000);
  assert.equal(refused.ok, false);
  assert.ok(refused.error && refused.error.length > 0);

  const badUrl = await postJson("not a url", "tok", { type: "focus" });
  assert.equal(badUrl.ok, false);
});
