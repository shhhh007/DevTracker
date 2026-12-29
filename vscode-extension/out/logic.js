"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.computeWorkspace = exports.computeProject = exports.projectFromWorkspaceFile = exports.pickActiveFolder = exports.normalizeFsPath = void 0;
function normalizeFsPath(p) {
    return (p || "").replace(/\//g, "\\").replace(/\\+$/, "").toLowerCase();
}
exports.normalizeFsPath = normalizeFsPath;
/**
 * Choose the workspace folder that owns the active file (longest path prefix),
 * falling back to the first workspace folder. Multi-root safe.
 */
function pickActiveFolder(folders, activeFileFsPath) {
    if (!folders || folders.length === 0) {
        return undefined;
    }
    if (activeFileFsPath) {
        const target = normalizeFsPath(activeFileFsPath);
        let best;
        let bestLen = -1;
        for (const f of folders) {
            const fp = normalizeFsPath(f.fsPath);
            if (!fp) {
                continue;
            }
            if (target === fp || target.startsWith(fp + "\\")) {
                if (fp.length > bestLen) {
                    best = f;
                    bestLen = fp.length;
                }
            }
        }
        if (best) {
            return best;
        }
    }
    return folders[0];
}
exports.pickActiveFolder = pickActiveFolder;
function projectFromWorkspaceFile(workspaceFileFsPath) {
    const p = (workspaceFileFsPath || "").trim();
    if (!p) {
        return "";
    }
    const base = p.replace(/\\/g, "/").split("/").pop() || "";
    if (/\.code-workspace$/i.test(base)) {
        return base.slice(0, -".code-workspace".length);
    }
    return "";
}
exports.projectFromWorkspaceFile = projectFromWorkspaceFile;
/**
 * Project name comes ONLY from real VS Code workspace context:
 * active workspace folder -> first folder -> .code-workspace file name -> "".
 * Never invents a project name from a lone file name.
 */
function computeProject(folders, activeFileFsPath, workspaceFileFsPath) {
    const folder = pickActiveFolder(folders, activeFileFsPath);
    if (folder) {
        return (folder.name || "").trim();
    }
    return projectFromWorkspaceFile(workspaceFileFsPath);
}
exports.computeProject = computeProject;
function computeWorkspace(folders, activeFileFsPath, workspaceFileFsPath) {
    const folder = pickActiveFolder(folders, activeFileFsPath);
    if (folder) {
        return folder.fsPath || "";
    }
    return (workspaceFileFsPath || "").trim();
}
exports.computeWorkspace = computeWorkspace;
//# sourceMappingURL=logic.js.map