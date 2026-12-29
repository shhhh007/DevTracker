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
exports.deactivate = exports.activate = exports.currentProject = void 0;
const vscode = __importStar(require("vscode"));
const logic_1 = require("./logic");
const transport_1 = require("./transport");
const PROCESS_NAME = process.platform === "win32" ? "Code.exe" : "Code";
let enabled = true;
let heartbeat;
let statusBar;
let lastSentAt = 0;
let lastError = "";
let lastNotifiedError = "";
function nowSec() {
    return Date.now() / 1000;
}
function getConfig() {
    const cfg = vscode.workspace.getConfiguration("devtracker");
    return {
        enabled: cfg.get("enabled", true),
        backendUrl: cfg.get("backendUrl", "http://127.0.0.1:8765"),
        apiToken: cfg.get("apiToken", "devtracker-local-token"),
        heartbeatSeconds: cfg.get("heartbeatSeconds", 30),
    };
}
function folderInfos() {
    return (vscode.workspace.workspaceFolders || []).map((f) => ({
        name: f.name,
        fsPath: f.uri.fsPath,
    }));
}
function activeFileFsPath() {
    const editor = vscode.window.activeTextEditor;
    if (editor && editor.document.uri && editor.document.uri.scheme === "file") {
        return editor.document.uri.fsPath;
    }
    return null;
}
function workspaceFileFsPath() {
    return vscode.workspace.workspaceFile ? vscode.workspace.workspaceFile.fsPath : "";
}
function currentProject() {
    return (0, logic_1.computeProject)(folderInfos(), activeFileFsPath(), workspaceFileFsPath());
}
exports.currentProject = currentProject;
function currentWorkspace() {
    return (0, logic_1.computeWorkspace)(folderInfos(), activeFileFsPath(), workspaceFileFsPath());
}
function currentLanguage() {
    const editor = vscode.window.activeTextEditor;
    if (!editor) {
        return undefined;
    }
    return editor.document.languageId;
}
function isCodeFocused() {
    return !!vscode.window.state.focused;
}
function notifyErrorOnce(message) {
    if (lastNotifiedError === message) {
        return;
    }
    lastNotifiedError = message;
    void vscode.window.showWarningMessage(`DevTracker: не удалось отправить событие (${message}). Проверьте backend и apiToken.`);
}
/**
 * Sends an event to the backend. Resolves to true ONLY on HTTP 2xx.
 * On HTTP 4xx/5xx, timeout or network failure records lastError and does NOT
 * advance lastSentAt, so the status bar never reports a false success.
 */
async function postEvent(payload) {
    const cfg = getConfig();
    if (!cfg.enabled || !enabled) {
        return false;
    }
    const result = await (0, transport_1.postJson)(cfg.backendUrl, cfg.apiToken, payload, 3000);
    if (result.ok) {
        lastSentAt = Date.now();
        lastError = "";
        lastNotifiedError = "";
    }
    else {
        lastError = result.error || "request failed";
        notifyErrorOnce(lastError);
    }
    updateStatus();
    return result.ok;
}
function updateStatus() {
    if (!statusBar) {
        return;
    }
    const cfg = getConfig();
    const active = cfg.enabled && enabled;
    if (active && lastError) {
        statusBar.text = "$(warning) DevTracker: ошибка";
    }
    else {
        statusBar.text = active ? "$(pulse) DevTracker" : "$(circle-slash) DevTracker";
    }
    const sent = lastSentAt ? `Last OK: ${new Date(lastSentAt).toLocaleTimeString()}` : "No events delivered yet";
    const errLine = lastError ? ` Last error: ${lastError}.` : "";
    statusBar.tooltip = active
        ? `DevTracker active. Backend: ${cfg.backendUrl}. Project: ${currentProject() || "(none)"}. ${sent}.${errLine}`
        : `DevTracker paused. ${sent}.${errLine}`;
}
function buildPayload(type) {
    const p = {
        ts: nowSec(),
        type,
        app: "Code",
        process: PROCESS_NAME,
        project: currentProject(),
    };
    const ws = currentWorkspace();
    if (ws) {
        p.workspace = ws;
    }
    if (type === "focus") {
        const lang = currentLanguage();
        if (lang) {
            p.language = lang;
        }
    }
    return p;
}
async function sendFocusEvent() {
    const cfg = getConfig();
    if (!cfg.enabled || !enabled) {
        return;
    }
    if (isCodeFocused()) {
        await postEvent(buildPayload("focus"));
    }
    else {
        await postEvent(buildPayload("stop"));
    }
}
async function sendHeartbeat() {
    const cfg = getConfig();
    if (!cfg.enabled || !enabled) {
        return;
    }
    if (isCodeFocused()) {
        await postEvent(buildPayload("focus"));
    }
}
function restartHeartbeat() {
    if (heartbeat) {
        clearInterval(heartbeat);
    }
    const cfg = getConfig();
    const intervalMs = Math.max(10, cfg.heartbeatSeconds) * 1000;
    heartbeat = setInterval(() => {
        void sendHeartbeat();
    }, intervalMs);
}
function activate(context) {
    statusBar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 100);
    statusBar.command = "devtracker.showStatus";
    context.subscriptions.push(statusBar);
    updateStatus();
    statusBar.show();
    context.subscriptions.push(vscode.commands.registerCommand("devtracker.toggleTracking", async () => {
        enabled = !enabled;
        updateStatus();
        if (enabled) {
            await sendFocusEvent();
        }
        else {
            await postEvent(buildPayload("stop"));
        }
        vscode.window.showInformationMessage(`DevTracker ${enabled ? "enabled" : "paused"}.`);
    }));
    context.subscriptions.push(vscode.commands.registerCommand("devtracker.showStatus", async () => {
        const cfg = getConfig();
        const active = cfg.enabled && enabled;
        const statusText = lastError ? ` Last error: ${lastError}.` : "";
        const msg = active
            ? `DevTracker active. Backend: ${cfg.backendUrl}. Project: ${currentProject() || "(none)"}.${statusText}`
            : "DevTracker is paused.";
        vscode.window.showInformationMessage(msg);
    }));
    context.subscriptions.push(vscode.window.onDidChangeWindowState(async () => {
        await sendFocusEvent();
    }));
    context.subscriptions.push(vscode.window.onDidChangeActiveTextEditor(async () => {
        await sendFocusEvent();
    }));
    context.subscriptions.push(vscode.workspace.onDidChangeWorkspaceFolders(async () => {
        await sendFocusEvent();
    }));
    context.subscriptions.push(vscode.workspace.onDidChangeConfiguration(async (e) => {
        if (e.affectsConfiguration("devtracker.heartbeatSeconds")) {
            restartHeartbeat();
        }
        if (e.affectsConfiguration("devtracker")) {
            updateStatus();
            await sendFocusEvent();
        }
    }));
    restartHeartbeat();
    context.subscriptions.push({
        dispose: () => {
            if (heartbeat) {
                clearInterval(heartbeat);
            }
        },
    });
    void sendFocusEvent();
}
exports.activate = activate;
function deactivate() {
    if (heartbeat) {
        clearInterval(heartbeat);
    }
    // Best-effort stop event (fire-and-forget, no await in deactivate)
    void postEvent(buildPayload("stop"));
}
exports.deactivate = deactivate;
//# sourceMappingURL=extension.js.map