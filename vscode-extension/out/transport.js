"use strict";
var __createBinding = (this && this.__createBinding) || (Object.create ? (function(o, m, k, k2) {
    if (k2 === undefined) k2 = k;
    var desc = Object.getOwnPropertyDescriptor(m, k);
    if (!desc || ("get" in desc ? !m.__esModule : desc.writable || desc.configurable)) {
      desc = { enumerable: true, get: function() { return m[k]; } };
    }
    Object.defineProperty(o, k2, desc);
}) : (function(o, m, k, k2) {
    if (k2 === undefined) k2 = k;
    o[k2] = m[k];
}));
var __setModuleDefault = (this && this.__setModuleDefault) || (Object.create ? (function(o, v) {
    Object.defineProperty(o, "default", { enumerable: true, value: v });
}) : function(o, v) {
    o["default"] = v;
});
var __importStar = (this && this.__importStar) || function (mod) {
    if (mod && mod.__esModule) return mod;
    var result = {};
    if (mod != null) for (var k in mod) if (k !== "default" && Object.prototype.hasOwnProperty.call(mod, k)) __createBinding(result, mod, k);
    __setModuleDefault(result, mod);
    return result;
};
Object.defineProperty(exports, "__esModule", { value: true });
exports.postJson = void 0;
const http = __importStar(require("http"));
const https = __importStar(require("https"));
/**
 * POST JSON to the backend and resolve with ok=true ONLY for HTTP 2xx.
 * Never rejects for HTTP/network/timeout failures — callers get a structured result.
 */
function postJson(backendUrl, apiToken, payload, timeoutMs = 3000) {
    let url;
    try {
        url = new URL("/api/event", backendUrl);
    }
    catch {
        return Promise.resolve({ ok: false, error: `invalid backendUrl: ${backendUrl}` });
    }
    const body = JSON.stringify(payload);
    const isHttps = url.protocol === "https:";
    const lib = isHttps ? https : http;
    return new Promise((resolve) => {
        let settled = false;
        const finish = (res) => {
            if (settled) {
                return;
            }
            settled = true;
            resolve(res);
        };
        const req = lib.request({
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
        }, (res) => {
            res.on("data", () => { });
            res.on("end", () => {
                const code = res.statusCode || 0;
                if (code >= 200 && code < 300) {
                    finish({ ok: true, status: code });
                }
                else {
                    finish({ ok: false, status: code, error: `HTTP ${code}` });
                }
            });
            res.on("error", (err) => finish({ ok: false, error: err.message || "response error" }));
        });
        req.on("timeout", () => {
            finish({ ok: false, error: "timeout" });
            req.destroy();
        });
        req.on("error", (err) => finish({ ok: false, error: err.message || "network error" }));
        req.write(body);
        req.end();
    });
}
exports.postJson = postJson;
//# sourceMappingURL=transport.js.map