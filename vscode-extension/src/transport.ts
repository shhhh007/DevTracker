import * as http from "http";
import * as https from "https";

export interface TransportResult {
  ok: boolean;
  status?: number;
  error?: string;
}

/**
 * POST JSON to the backend and resolve with ok=true ONLY for HTTP 2xx.
 * Never rejects for HTTP/network/timeout failures — callers get a structured result.
 */
export function postJson(
  backendUrl: string,
  apiToken: string,
  payload: unknown,
  timeoutMs: number = 3000
): Promise<TransportResult> {
  let url: URL;
  try {
    url = new URL("/api/event", backendUrl);
  } catch {
    return Promise.resolve({ ok: false, error: `invalid backendUrl: ${backendUrl}` });
  }
  const body = JSON.stringify(payload);
  const isHttps = url.protocol === "https:";
  const lib = isHttps ? https : http;

  return new Promise<TransportResult>((resolve) => {
    let settled = false;
    const finish = (res: TransportResult) => {
      if (settled) {
        return;
      }
      settled = true;
      resolve(res);
    };

    const req = lib.request(
      {
        hostname: url.hostname,
        port: url.port || (isHttps ? 443 : 80),
        path: url.pathname,
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Content-Length": Buffer.byteLength(body),
          "X-API-Key": apiToken,
        },
        timeout: timeoutMs,
      },
      (res) => {
        res.on("data", () => { /* discard body */ });
        res.on("end", () => {
          const code = res.statusCode || 0;
          if (code >= 200 && code < 300) {
            finish({ ok: true, status: code });
          } else {
            finish({ ok: false, status: code, error: `HTTP ${code}` });
          }
        });
        res.on("error", (err: Error) => finish({ ok: false, error: err.message || "response error" }));
      }
    );
    req.on("timeout", () => {
      finish({ ok: false, error: "timeout" });
      req.destroy();
    });
    req.on("error", (err: Error) => finish({ ok: false, error: err.message || "network error" }));
    req.write(body);
    req.end();
  });
}
