import * as vscode from "vscode";
import { computeProject, computeWorkspace, FolderInfo } from "./logic";
import { postJson } from "./transport";

type EventPayload = {
  ts: number;
  type: string;
  app: string;
  process: string;
  project?: string;
  language?: string;
  workspace?: string;
};

const PROCESS_NAME = process.platform === "win32" ? "Code.exe" : "Code";

let enabled = true;
let heartbeat: NodeJS.Timeout | undefined;
let statusBar: vscode.StatusBarItem;
let lastSentAt = 0;
let lastError = "";
let lastNotifiedError = "";

function nowSec(): number {
  return Date.now() / 1000;
}

function getConfig() {
  const cfg = vscode.workspace.getConfiguration("devtracker");
  return {
    enabled: cfg.get<boolean>("enabled", true),
    backendUrl: cfg.get<string>("backendUrl", "http://127.0.0.1:8765"),
    apiToken: cfg.get<string>("apiToken", "devtracker-local-token"),
    heartbeatSeconds: cfg.get<number>("heartbeatSeconds", 30),
  };
}

function folderInfos(): FolderInfo[] {
  return (vscode.workspace.workspaceFolders || []).map((f) => ({
    name: f.name,
    fsPath: f.uri.fsPath,
  }));
}

function activeFileFsPath(): string | null {
  const editor = vscode.window.activeTextEditor;
  if (editor && editor.document.uri && editor.document.uri.scheme === "file") {
    return editor.document.uri.fsPath;
  }
  return null;
}

function workspaceFileFsPath(): string {
  return vscode.workspace.workspaceFile ? vscode.workspace.workspaceFile.fsPath : "";
}

export function currentProject(): string {
  return computeProject(folderInfos(), activeFileFsPath(), workspaceFileFsPath());
}

function currentWorkspace(): string {
  return computeWorkspace(folderInfos(), activeFileFsPath(), workspaceFileFsPath());
}

function currentLanguage(): string | undefined {
  const editor = vscode.window.activeTextEditor;
  if (!editor) {
    return undefined;
  }
  return editor.document.languageId;
}

function isCodeFocused(): boolean {
  return !!vscode.window.state.focused;
}

function notifyErrorOnce(message: string): void {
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
async function postEvent(payload: EventPayload): Promise<boolean> {
  const cfg = getConfig();
  if (!cfg.enabled || !enabled) {
    return false;
  }
  const result = await postJson(cfg.backendUrl, cfg.apiToken, payload, 3000);
  if (result.ok) {
    lastSentAt = Date.now();
    lastError = "";
    lastNotifiedError = "";
  } else {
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
  } else {
    statusBar.text = active ? "$(pulse) DevTracker" : "$(circle-slash) DevTracker";
  }
  const sent = lastSentAt ? `Last OK: ${new Date(lastSentAt).toLocaleTimeString()}` : "No events delivered yet";
  const errLine = lastError ? ` Last error: ${lastError}.` : "";
  statusBar.tooltip = active
    ? `DevTracker active. Backend: ${cfg.backendUrl}. Project: ${currentProject() || "(none)"}. ${sent}.${errLine}`
    : `DevTracker paused. ${sent}.${errLine}`;
}

function buildPayload(type: string): EventPayload {
  const p: EventPayload = {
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

async function sendFocusEvent(): Promise<void> {
  const cfg = getConfig();
  if (!cfg.enabled || !enabled) {
    return;
  }
  if (isCodeFocused()) {
    await postEvent(buildPayload("focus"));
  } else {
    await postEvent(buildPayload("stop"));
  }
}

async function sendHeartbeat(): Promise<void> {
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

export function activate(context: vscode.ExtensionContext) {
  statusBar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 100);
  statusBar.command = "devtracker.showStatus";
  context.subscriptions.push(statusBar);
  updateStatus();
  statusBar.show();

  context.subscriptions.push(
    vscode.commands.registerCommand("devtracker.toggleTracking", async () => {
      enabled = !enabled;
      updateStatus();
      if (enabled) {
        await sendFocusEvent();
      } else {
        await postEvent(buildPayload("stop"));
      }
      vscode.window.showInformationMessage(`DevTracker ${enabled ? "enabled" : "paused"}.`);
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("devtracker.showStatus", async () => {
      const cfg = getConfig();
      const active = cfg.enabled && enabled;
      const statusText = lastError ? ` Last error: ${lastError}.` : "";
      const msg = active
        ? `DevTracker active. Backend: ${cfg.backendUrl}. Project: ${currentProject() || "(none)"}.${statusText}`
        : "DevTracker is paused.";
      vscode.window.showInformationMessage(msg);
    })
  );

  context.subscriptions.push(
    vscode.window.onDidChangeWindowState(async () => {
      await sendFocusEvent();
    })
  );

  context.subscriptions.push(
    vscode.window.onDidChangeActiveTextEditor(async () => {
      await sendFocusEvent();
    })
  );

  context.subscriptions.push(
    vscode.workspace.onDidChangeWorkspaceFolders(async () => {
      await sendFocusEvent();
    })
  );

  context.subscriptions.push(
    vscode.workspace.onDidChangeConfiguration(async (e) => {
      if (e.affectsConfiguration("devtracker.heartbeatSeconds")) {
        restartHeartbeat();
      }
      if (e.affectsConfiguration("devtracker")) {
        updateStatus();
        await sendFocusEvent();
      }
    })
  );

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

export function deactivate() {
  if (heartbeat) {
    clearInterval(heartbeat);
  }
  // Best-effort stop event (fire-and-forget, no await in deactivate)
  void postEvent(buildPayload("stop"));
}
