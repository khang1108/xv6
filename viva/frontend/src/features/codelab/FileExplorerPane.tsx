import { useMemo, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  FileCode2,
  FilePlus2,
  Folder,
  FolderOpen,
  FolderPlus,
  Pencil,
  RotateCcw,
  Sparkles,
  Trash2,
} from "lucide-react";
import type { WorkspaceFileEntry } from "../../api/types";

interface FileExplorerPaneProps {
  entries: WorkspaceFileEntry[];
  activePath: string | null;
  starterTemplatePath?: string | null;
  onOpenFile: (path: string) => void;
  onCreateEntry: (path: string, content: string, isDir: boolean) => Promise<void>;
  onRenameEntry: (oldPath: string, newPath: string) => Promise<void>;
  onDeleteEntry: (path: string) => Promise<void>;
  onRevertFile: (path: string) => Promise<void>;
  onCreateStarter?: () => Promise<void>;
}

const PROTECTED_ROOTS = new Set(["Makefile", "README", ".gdbinit.tmpl-riscv", "kernel", "user", "mkfs"]);

function statusBadge(status: WorkspaceFileEntry["status"]) {
  if (status === "modified") {
    return <span className="text-[10px] font-bold text-amber-400" title="Đã chỉnh sửa">M</span>;
  }
  if (status === "added") {
    return <span className="text-[10px] font-bold text-emerald-400" title="Tệp mới thêm">U</span>;
  }
  if (status === "deleted") {
    return <span className="text-[10px] font-bold text-rose-400" title="Đã xóa so với bản gốc">D</span>;
  }
  return null;
}

export function FileExplorerPane({
  entries,
  activePath,
  starterTemplatePath,
  onOpenFile,
  onCreateEntry,
  onRenameEntry,
  onDeleteEntry,
  onRevertFile,
  onCreateStarter,
}: FileExplorerPaneProps) {
  const [expandedDirs, setExpandedDirs] = useState<Set<string>>(() => new Set(["user", "kernel"]));
  const [createMode, setCreateMode] = useState<"file" | "dir" | null>(null);
  const [newPathInput, setNewPathInput] = useState("user/");
  const [renamingPath, setRenamingPath] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [busy, setBusy] = useState(false);

  const starterExists = useMemo(() => {
    if (!starterTemplatePath) return true;
    return entries.some((e) => !e.is_dir && e.path === starterTemplatePath && e.status !== "deleted");
  }, [entries, starterTemplatePath]);

  // Build parent -> sorted child entries mapping
  const treeGroups = useMemo(() => {
    const byParent = new Map<string, WorkspaceFileEntry[]>();
    const addChild = (parent: string, entry: WorkspaceFileEntry) => {
      const list = byParent.get(parent) ?? [];
      list.push(entry);
      byParent.set(parent, list);
    };
    for (const e of entries) {
      const idx = e.path.lastIndexOf("/");
      const parent = idx === -1 ? "" : e.path.slice(0, idx);
      addChild(parent, e);
    }
    for (const [, list] of byParent) {
      list.sort((a, b) => {
        if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1;
        return a.path.localeCompare(b.path);
      });
    }
    return byParent;
  }, [entries]);

  const toggleDir = (dirPath: string) => {
    setExpandedDirs((prev) => {
      const next = new Set(prev);
      if (next.has(dirPath)) next.delete(dirPath);
      else next.add(dirPath);
      return next;
    });
  };

  const handleCreateSubmit = async () => {
    const cleaned = newPathInput.trim();
    if (!cleaned || !createMode) return;
    setBusy(true);
    try {
      await onCreateEntry(cleaned, "", createMode === "dir");
      const firstSeg = cleaned.split("/")[0];
      if (firstSeg) {
        setExpandedDirs((prev) => new Set(prev).add(firstSeg));
      }
      if (createMode === "file") {
        onOpenFile(cleaned);
      }
      setCreateMode(null);
      setNewPathInput("user/");
    } finally {
      setBusy(false);
    }
  };

  const handleRenameSubmit = async () => {
    if (!renamingPath) return;
    const cleaned = renameValue.trim();
    if (!cleaned || cleaned === renamingPath) {
      setRenamingPath(null);
      return;
    }
    setBusy(true);
    try {
      await onRenameEntry(renamingPath, cleaned);
      setRenamingPath(null);
    } finally {
      setBusy(false);
    }
  };

  const renderNodes = (parent: string, depth: number) => {
    const items = treeGroups.get(parent) ?? [];
    return items.map((entry) => {
      const baseName = entry.path.includes("/")
        ? entry.path.slice(entry.path.lastIndexOf("/") + 1)
        : entry.path;
      const isExpanded = expandedDirs.has(entry.path);
      const isActive = activePath === entry.path;
      const isProtected = PROTECTED_ROOTS.has(entry.path);
      const isDeleted = entry.status === "deleted";

      if (renamingPath === entry.path) {
        return (
          <div key={entry.path} className="px-2 py-1 flex items-center gap-1" style={{ paddingLeft: `${depth * 12 + 8}px` }}>
            <input
              type="text"
              value={renameValue}
              onChange={(e) => setRenameValue(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") void handleRenameSubmit();
                if (e.key === "Escape") setRenamingPath(null);
              }}
              aria-label="Tên tệp mới"
              className="flex-1 min-w-0 bg-slate-950 border border-emerald-500 rounded px-1.5 py-0.5 text-xs font-mono text-slate-100 focus:outline-none"
              autoFocus
            />
          </div>
        );
      }

      return (
        <div key={entry.path}>
          <div
            className={`group flex items-center justify-between gap-1 pr-2 py-1 text-xs cursor-pointer rounded mx-1 ${
              isActive
                ? "bg-emerald-600/20 text-emerald-200 border border-emerald-500/30"
                : "text-slate-300 hover:bg-slate-800/70 border border-transparent"
            }`}
            style={{ paddingLeft: `${depth * 12 + 6}px` }}
            onClick={() => {
              if (entry.is_dir) toggleDir(entry.path);
              else if (!isDeleted) onOpenFile(entry.path);
            }}
          >
            <div className="flex items-center gap-1.5 min-w-0">
              {entry.is_dir ? (
                <>
                  {isExpanded ? (
                    <ChevronDown className="w-3.5 h-3.5 shrink-0 text-slate-400" />
                  ) : (
                    <ChevronRight className="w-3.5 h-3.5 shrink-0 text-slate-400" />
                  )}
                  {isExpanded ? (
                    <FolderOpen className="w-3.5 h-3.5 shrink-0 text-amber-400/90" />
                  ) : (
                    <Folder className="w-3.5 h-3.5 shrink-0 text-amber-400/80" />
                  )}
                </>
              ) : (
                <>
                  <span className="w-3.5 shrink-0" />
                  <FileCode2 className="w-3.5 h-3.5 shrink-0 text-sky-400/90" />
                </>
              )}
              <span
                className={`font-mono truncate ${isDeleted ? "line-through text-rose-400/80" : ""}`}
                title={entry.path}
              >
                {baseName}
              </span>
            </div>

            <div className="flex items-center gap-1 shrink-0">
              {statusBadge(entry.status)}
              {!entry.is_dir && (entry.status === "modified" || entry.status === "deleted") && (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    void onRevertFile(entry.path);
                  }}
                  title={`Khôi phục ${entry.path} về bản gốc`}
                  aria-label={`Khôi phục ${entry.path}`}
                  className="opacity-70 group-hover:opacity-100 p-0.5 rounded hover:bg-slate-700 text-slate-400 hover:text-amber-300"
                >
                  <RotateCcw className="w-3 h-3" />
                </button>
              )}
              {!isProtected && !isDeleted && (
                <>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      setRenamingPath(entry.path);
                      setRenameValue(entry.path);
                    }}
                    title={`Đổi tên ${entry.path}`}
                    aria-label={`Đổi tên ${entry.path}`}
                    className="opacity-0 group-hover:opacity-100 p-0.5 rounded hover:bg-slate-700 text-slate-400 hover:text-slate-100"
                  >
                    <Pencil className="w-3 h-3" />
                  </button>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      void onDeleteEntry(entry.path);
                    }}
                    title={`Xóa ${entry.path}`}
                    aria-label={`Xóa ${entry.path}`}
                    className="opacity-0 group-hover:opacity-100 p-0.5 rounded hover:bg-slate-700 text-slate-400 hover:text-rose-400"
                  >
                    <Trash2 className="w-3 h-3" />
                  </button>
                </>
              )}
            </div>
          </div>

          {entry.is_dir && isExpanded && renderNodes(entry.path, depth + 1)}
        </div>
      );
    });
  };

  return (
    <div className="flex flex-col h-full bg-slate-900/60 border-r border-slate-800 select-none">
      <div className="h-9 px-2.5 flex items-center justify-between border-b border-slate-800 shrink-0">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Explorer
        </span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => {
              setCreateMode("file");
              setNewPathInput("user/");
            }}
            title="Tạo tệp mới"
            aria-label="Tạo tệp mới"
            className="p-1 rounded hover:bg-slate-800 text-slate-300 hover:text-white"
          >
            <FilePlus2 className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => {
              setCreateMode("dir");
              setNewPathInput("user/");
            }}
            title="Tạo thư mục mới"
            aria-label="Tạo thư mục mới"
            className="p-1 rounded hover:bg-slate-800 text-slate-300 hover:text-white"
          >
            <FolderPlus className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {starterTemplatePath && !starterExists && onCreateStarter && (
        <div className="p-2 border-b border-slate-800 bg-emerald-950/30">
          <button
            type="button"
            onClick={() => void onCreateStarter()}
            className="w-full px-2 py-1.5 rounded-md bg-emerald-600/20 hover:bg-emerald-600/30 border border-emerald-500/40 text-emerald-300 text-[11px] font-medium flex items-center justify-center gap-1.5"
          >
            <Sparkles className="w-3.5 h-3.5 shrink-0" />
            <span className="truncate">Tạo khung {starterTemplatePath}</span>
          </button>
        </div>
      )}

      {createMode && (
        <div className="p-2 border-b border-slate-800 bg-slate-950/90 space-y-1.5">
          <div className="text-[11px] text-slate-300 font-medium">
            {createMode === "file" ? "Đường dẫn tệp mới (vd: user/pingpong.c):" : "Thư mục mới (vd: user/helpers):"}
          </div>
          <input
            type="text"
            value={newPathInput}
            onChange={(e) => setNewPathInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void handleCreateSubmit();
              if (e.key === "Escape") setCreateMode(null);
            }}
            aria-label="Đường dẫn mục mới"
            className="w-full bg-slate-900 border border-emerald-500 rounded px-2 py-1 text-xs font-mono text-slate-100 focus:outline-none"
            autoFocus
          />
          <div className="flex justify-end gap-1">
            <button
              type="button"
              onClick={() => setCreateMode(null)}
              className="px-2 py-0.5 rounded bg-slate-800 text-[11px] text-slate-300"
            >
              Hủy
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleCreateSubmit()}
              className="px-2 py-0.5 rounded bg-emerald-600 text-[11px] text-white font-medium disabled:opacity-50"
            >
              Tạo
            </button>
          </div>
        </div>
      )}

      <div className="flex-1 overflow-y-auto py-1.5">{renderNodes("", 0)}</div>
    </div>
  );
}
