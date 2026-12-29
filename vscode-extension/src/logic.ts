export interface FolderInfo {
  name: string;
  fsPath: string;
}

export function normalizeFsPath(p: string): string {
  return (p || "").replace(/\//g, "\\").replace(/\\+$/, "").toLowerCase();
}

/**
 * Choose the workspace folder that owns the active file (longest path prefix),
 * falling back to the first workspace folder. Multi-root safe.
 */
export function pickActiveFolder(
  folders: FolderInfo[],
  activeFileFsPath: string | null | undefined
): FolderInfo | undefined {
  if (!folders || folders.length === 0) {
    return undefined;
  }
  if (activeFileFsPath) {
    const target = normalizeFsPath(activeFileFsPath);
    let best: FolderInfo | undefined;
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

export function projectFromWorkspaceFile(workspaceFileFsPath: string | null | undefined): string {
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

/**
 * Project name comes ONLY from real VS Code workspace context:
 * active workspace folder -> first folder -> .code-workspace file name -> "".
 * Never invents a project name from a lone file name.
 */
export function computeProject(
  folders: FolderInfo[],
  activeFileFsPath: string | null | undefined,
  workspaceFileFsPath?: string | null
): string {
  const folder = pickActiveFolder(folders, activeFileFsPath);
  if (folder) {
    return (folder.name || "").trim();
  }
  return projectFromWorkspaceFile(workspaceFileFsPath);
}

export function computeWorkspace(
  folders: FolderInfo[],
  activeFileFsPath: string | null | undefined,
  workspaceFileFsPath?: string | null
): string {
  const folder = pickActiveFolder(folders, activeFileFsPath);
  if (folder) {
    return folder.fsPath || "";
  }
  return (workspaceFileFsPath || "").trim();
}
