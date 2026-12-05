import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  FileCode2,
  Folder,
  FolderOpen,
  Loader2,
  Search,
  X,
} from "lucide-react";
import { api, ApiClientError } from "../api/client";
import type {
  DiffFileView,
  FileEntry,
  SearchMatch,
  SourceResponse,
} from "../api/types";
import { MonacoCodeViewer } from "./MonacoCodeViewer";

export interface SnapshotIdeJump {
  path: string;
  side?: "current" | "baseline";
  startLine?: number;
  endLine?: number;
  mode?: "source" | "diff";
  seq: number;
}

interface SnapshotIdeExplorerProps {
  labId: string;
  snapshotId?: string;
  topicSlug?: string;
  mode: "source" | "diff";
  onModeChange: (mode: "source" | "diff") => void;
  externalJump?: SnapshotIdeJump | null;
  height?: string;
}

interface CachedFileData {
  source: SourceResponse;
  diffFile: DiffFileView | null;
  provenanceNotice: string;
}

function changeBadge(changeType: FileEntry["change_type"]) {
  if (changeType === "added") {
    return <span className="text-[10px] font-bold text-emerald-400 shrink-0">A</span>;
  }
  if (changeType === "modified") {
    return <span className="text-[10px] font-bold text-amber-400 shrink-0">M</span>;
  }
  if (changeType === "removed") {
    return <span className="text-[10px] font-bold text-rose-400 shrink-0">D</span>;
  }
  return null;
}

export function SnapshotIdeExplorer({
  labId,
  snapshotId,
  topicSlug,
  mode,
  onModeChange,
  externalJump,
  height = "460px",
}: SnapshotIdeExplorerProps) {
  const [files, setFiles] = useState<FileEntry[]>([]);
  const [loadingTree, setLoadingTree] = useState(false);
  const [onlyChanged, setOnlyChanged] = useState(false);
  const [expandedDirs, setExpandedDirs] = useState<Set<string>>(() => new Set(["user", "kernel"]));

  const [openTabs, setOpenTabs] = useState<{ path: string; side: "current" | "baseline" }[]>([]);
  const [activeTabKey, setActiveTabKey] = useState<string | null>(null);
  const [cache, setCache] = useState<Record<string, CachedFileData>>({});
  const cacheRef = useRef<Record<string, CachedFileData>>({});
  cacheRef.current = cache;

  const [highlightRange, setHighlightRange] = useState<{ start: number; end: number } | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<SearchMatch[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const tabKey = (path: string, side: "current" | "baseline") => `${side}:${path}`;

  const openFileTab = useCallback(
    async (
      path: string,
      side: "current" | "baseline" = "current",
      range?: { start: number; end: number } | null
    ) => {
      const key = tabKey(path, side);
      setErrorMsg(null);

      // Expand parent directories in explorer
      const parts = path.split("/");
      if (parts.length > 1) {
        setExpandedDirs((prev) => {
          const next = new Set(prev);
          for (let i = 1; i < parts.length; i++) {
            next.add(parts.slice(0, i).join("/"));
          }
          return next;
        });
      }

      setOpenTabs((prev) => {
        if (prev.some((t) => tabKey(t.path, t.side) === key)) return prev;
        return [...prev, { path, side }];
      });
      setActiveTabKey(key);
      setHighlightRange(range ?? null);

      if (cacheRef.current[key]) {
        return;
      }

      try {
        const [src, df] = await Promise.all([
          api.getSource(labId, path, { snapshotId, side }),
          api.getDiff(labId, { snapshotId, path }),
        ]);
        const entry: CachedFileData = {
          source: src,
          diffFile: df.files[0] ?? null,
          provenanceNotice: df.provenance_notice,
        };
        setCache((prev) => ({ ...prev, [key]: entry }));
      } catch (err) {
        setErrorMsg(err instanceof ApiClientError ? err.detail.message : `Không đọc được tệp ${path}.`);
      }
    },
    [labId, snapshotId]
  );

  // Load file list when labId/snapshotId changes
  useEffect(() => {
    let cancelled = false;
    setFiles([]);
    setOpenTabs([]);
    setActiveTabKey(null);
    setCache({});
    setSearchResults(null);
    setHighlightRange(null);
    setLoadingTree(true);

    void (async () => {
      try {
        const list = await api.listFiles(labId, { snapshotId, limit: 300 });
        if (cancelled) return;
        setFiles(list);

        if (list.length > 0) {
          const slugLow = (topicSlug ?? "").toLowerCase();
          const preferred =
            (slugLow &&
              list.find(
                (f) => f.side === "current" && f.path.toLowerCase().includes(slugLow)
              )) ||
            list.find((f) => f.side === "current" && f.change_type !== "unchanged") ||
            list.find((f) => f.side === "current") ||
            list[0];
          if (preferred) {
            await openFileTab(preferred.path, preferred.side, null);
          }
        }
      } catch (err) {
        if (!cancelled) {
          setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không tải được danh sách tệp.");
        }
      } finally {
        if (!cancelled) setLoadingTree(false);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [labId, snapshotId, topicSlug, openFileTab]);

  // Handle external jumps (e.g. clicking EvidenceChip in Practice / Review)
  useEffect(() => {
    if (!externalJump) return;
    if (externalJump.mode) {
      onModeChange(externalJump.mode);
    }
    const range =
      externalJump.startLine && externalJump.startLine >= 1
        ? {
            start: externalJump.startLine,
            end: externalJump.endLine ?? externalJump.startLine,
          }
        : null;
    void openFileTab(externalJump.path, externalJump.side ?? "current", range);
  }, [externalJump, onModeChange, openFileTab]);

  const handleSearch = async () => {
    const q = searchQuery.trim();
    if (!q) {
      setSearchResults(null);
      return;
    }
    setSearching(true);
    setErrorMsg(null);
    try {
      const matches = await api.searchKnowledge(labId, q, snapshotId);
      setSearchResults(matches.filter((m) => m.kind !== "spec"));
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không thể tìm kiếm mã nguồn.");
    } finally {
      setSearching(false);
    }
  };

  // Deduplicate current vs baseline by preferring 'current' unless only 'baseline' exists
  const dedupedFiles = useMemo(() => {
    const byPath = new Map<string, FileEntry>();
    for (const f of files) {
      const existing = byPath.get(f.path);
      if (!existing || f.side === "current") {
        byPath.set(f.path, f);
      }
    }
    const arr = Array.from(byPath.values());
    arr.sort((a, b) => {
      const aChanged = a.change_type !== "unchanged" ? 0 : 1;
      const bChanged = b.change_type !== "unchanged" ? 0 : 1;
      if (aChanged !== bChanged) return aChanged - bChanged;
      return a.path.localeCompare(b.path);
    });
    return arr;
  }, [files]);

  const changedCount = useMemo(
    () => dedupedFiles.filter((f) => f.change_type !== "unchanged").length,
    [dedupedFiles]
  );

  const visibleFiles = useMemo(
    () => (onlyChanged && changedCount > 0 ? dedupedFiles.filter((f) => f.change_type !== "unchanged") : dedupedFiles),
    [dedupedFiles, onlyChanged, changedCount]
  );

  // Group into folders + root files
  const groupedTree = useMemo(() => {
    const folders = new Map<string, FileEntry[]>();
    const rootFiles: FileEntry[] = [];
    for (const f of visibleFiles) {
      const slash = f.path.indexOf("/");
      if (slash === -1) {
        rootFiles.push(f);
      } else {
        const dir = f.path.slice(0, slash);
        const list = folders.get(dir) ?? [];
        list.push(f);
        folders.set(dir, list);
      }
    }
    return {
      dirs: Array.from(folders.entries()).sort(([a], [b]) => a.localeCompare(b)),
      rootFiles,
    };
  }, [visibleFiles]);

  const activeData = activeTabKey ? cache[activeTabKey] ?? null : null;

  return (
    <div className="flex flex-col border border-slate-800 rounded-xl bg-slate-950 overflow-hidden">
      {/* Search Bar */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void handleSearch();
        }}
        className="px-2.5 py-2 bg-slate-900/90 border-b border-slate-800 flex items-center gap-2"
      >
        <Search className="w-3.5 h-3.5 text-slate-400 shrink-0" />
        <input
          type="text"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Tìm hàm, struct, từ khóa trong code lab..."
          aria-label="Tìm kiếm mã nguồn trong IDE"
          className="flex-1 min-w-0 bg-slate-950 border border-slate-800 rounded px-2 py-1 text-xs font-mono text-slate-100 focus:outline-none focus:border-emerald-500"
        />
        {searchResults !== null && (
          <button
            type="button"
            onClick={() => {
              setSearchQuery("");
              setSearchResults(null);
            }}
            aria-label="Xóa kết quả tìm kiếm"
            className="p-1 text-slate-400 hover:text-slate-100"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        )}
        <button
          type="submit"
          disabled={searching}
          className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 shrink-0"
        >
          {searching ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : "Tìm"}
        </button>
      </form>

      {/* Search Matches Drawer */}
      {searchResults !== null && (
        <div className="max-h-36 overflow-y-auto border-b border-slate-800 bg-slate-900/70 divide-y divide-slate-800/70">
          {searchResults.length === 0 ? (
            <div className="px-3 py-2 text-[11px] text-slate-400">Không tìm thấy kết quả trong mã nguồn.</div>
          ) : (
            searchResults.slice(0, 12).map((m) => (
              <button
                key={m.evidence_id}
                type="button"
                onClick={() => {
                  onModeChange(m.kind === "diff" ? "diff" : "source");
                  void openFileTab(
                    m.path,
                    m.side,
                    m.start_line ? { start: m.start_line, end: m.end_line ?? m.start_line } : null
                  );
                }}
                className="w-full text-left px-3 py-1.5 hover:bg-slate-800/80 text-[11px] flex items-baseline gap-2"
              >
                <span className="font-mono text-emerald-300 shrink-0">
                  {m.path}
                  {m.start_line ? `:L${m.start_line}` : ""}
                </span>
                <span className="font-mono text-slate-400 truncate">{m.snippet}</span>
              </button>
            ))
          )}
        </div>
      )}

      {errorMsg && (
        <div className="px-3 py-1.5 bg-rose-950/50 border-b border-rose-500/30 text-[11px] text-rose-200">
          {errorMsg}
        </div>
      )}

      {/* Main Split: File Tree Sidebar + Tabbed Viewer */}
      <div className="flex flex-col md:flex-row min-h-0">
        {/* Read-only Explorer */}
        <div className="md:w-48 lg:w-52 shrink-0 border-b md:border-b-0 md:border-r border-slate-800 bg-slate-900/50 flex flex-col max-h-56 md:max-h-[540px]">
          <div className="px-2.5 py-1.5 border-b border-slate-800 flex items-center justify-between gap-1 shrink-0">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              Files ({visibleFiles.length})
            </span>
            {changedCount > 0 && (
              <button
                type="button"
                onClick={() => setOnlyChanged((v) => !v)}
                className={`px-1.5 py-0.5 rounded text-[10px] border ${
                  onlyChanged
                    ? "bg-amber-500/20 border-amber-500/40 text-amber-300"
                    : "bg-slate-800 border-slate-700 text-slate-300"
                }`}
              >
                Đã sửa ({changedCount})
              </button>
            )}
          </div>

          <div className="flex-1 overflow-y-auto py-1 text-xs">
            {loadingTree ? (
              <div className="px-3 py-2 text-[11px] text-slate-400 flex items-center gap-1.5">
                <Loader2 className="w-3 h-3 animate-spin" /> Đang tải cây tệp...
              </div>
            ) : (
              <>
                {groupedTree.dirs.map(([dir, items]) => {
                  const open = expandedDirs.has(dir);
                  return (
                    <div key={dir}>
                      <button
                        type="button"
                        onClick={() =>
                          setExpandedDirs((prev) => {
                            const next = new Set(prev);
                            if (next.has(dir)) next.delete(dir);
                            else next.add(dir);
                            return next;
                          })
                        }
                        className="w-full px-2 py-1 flex items-center gap-1.5 text-slate-300 hover:bg-slate-800/70 text-left"
                      >
                        {open ? (
                          <ChevronDown className="w-3 h-3 text-slate-400 shrink-0" />
                        ) : (
                          <ChevronRight className="w-3 h-3 text-slate-400 shrink-0" />
                        )}
                        {open ? (
                          <FolderOpen className="w-3.5 h-3.5 text-amber-400/90 shrink-0" />
                        ) : (
                          <Folder className="w-3.5 h-3.5 text-amber-400/80 shrink-0" />
                        )}
                        <span className="font-mono text-[11px] truncate">{dir}</span>
                      </button>

                      {open &&
                        items.map((f) => {
                          const key = tabKey(f.path, f.side);
                          const active = activeTabKey === key;
                          const shortName = f.path.slice(dir.length + 1);
                          return (
                            <button
                              key={key}
                              type="button"
                              onClick={() => void openFileTab(f.path, f.side, null)}
                              title={f.path}
                              className={`w-full pl-6 pr-2 py-1 flex items-center justify-between gap-1 text-left ${
                                active
                                  ? "bg-emerald-600/20 text-emerald-200"
                                  : "text-slate-300 hover:bg-slate-800/70"
                              }`}
                            >
                              <span className="flex items-center gap-1.5 min-w-0">
                                <FileCode2 className="w-3 h-3 text-sky-400 shrink-0" />
                                <span className="font-mono text-[11px] truncate">{shortName}</span>
                              </span>
                              {changeBadge(f.change_type)}
                            </button>
                          );
                        })}
                    </div>
                  );
                })}

                {groupedTree.rootFiles.map((f) => {
                  const key = tabKey(f.path, f.side);
                  const active = activeTabKey === key;
                  return (
                    <button
                      key={key}
                      type="button"
                      onClick={() => void openFileTab(f.path, f.side, null)}
                      className={`w-full px-3 py-1 flex items-center justify-between gap-1 text-left ${
                        active
                          ? "bg-emerald-600/20 text-emerald-200"
                          : "text-slate-300 hover:bg-slate-800/70"
                      }`}
                    >
                      <span className="flex items-center gap-1.5 min-w-0">
                        <FileCode2 className="w-3 h-3 text-sky-400 shrink-0" />
                        <span className="font-mono text-[11px] truncate">{f.path}</span>
                      </span>
                      {changeBadge(f.change_type)}
                    </button>
                  );
                })}
              </>
            )}
          </div>
        </div>

        {/* Multi-Tab Editor + Outline */}
        <div className="flex-1 min-w-0 flex flex-col">
          {/* Open Tabs Bar */}
          <div className="flex items-center border-b border-slate-800 bg-slate-900/90 overflow-x-auto min-h-[32px]">
            {openTabs.map((t) => {
              const key = tabKey(t.path, t.side);
              const active = activeTabKey === key;
              const name = t.path.includes("/") ? t.path.split("/").pop() : t.path;
              return (
                <div
                  key={key}
                  onClick={() => {
                    setActiveTabKey(key);
                    setHighlightRange(null);
                  }}
                  title={`${t.path} (${t.side})`}
                  className={`flex items-center gap-1.5 px-2.5 py-1 text-[11px] font-mono border-r border-slate-800 cursor-pointer shrink-0 ${
                    active
                      ? "bg-slate-950 text-emerald-300 border-t-2 border-t-emerald-500"
                      : "text-slate-400 hover:bg-slate-800/70 border-t-2 border-t-transparent"
                  }`}
                >
                  <span>{name}</span>
                  {t.side === "baseline" && <span className="text-[9px] text-amber-400">[base]</span>}
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      setOpenTabs((prev) => {
                        const next = prev.filter((item) => tabKey(item.path, item.side) !== key);
                        if (activeTabKey === key) {
                          const last = next[next.length - 1];
                          setActiveTabKey(last ? tabKey(last.path, last.side) : null);
                        }
                        return next;
                      });
                    }}
                    aria-label={`Đóng tab ${t.path}`}
                    className="p-0.5 rounded hover:bg-slate-700 text-slate-500 hover:text-slate-100"
                  >
                    <X className="w-2.5 h-2.5" />
                  </button>
                </div>
              );
            })}
            {openTabs.length === 0 && (
              <span className="px-3 text-[11px] text-slate-500">Chọn tệp ở cột bên trái để đọc mã nguồn</span>
            )}
          </div>

          {/* Quick Symbol Outline inside active file */}
          {activeData && activeData.source.symbols.length > 0 && (
            <div className="px-2.5 py-1 border-b border-slate-800 bg-slate-900/40 flex items-center gap-1 overflow-x-auto">
              <span className="text-[10px] text-slate-500 shrink-0 mr-1">Symbols:</span>
              {activeData.source.symbols.slice(0, 12).map((sym) => (
                <button
                  key={sym.id}
                  type="button"
                  onClick={() => {
                    onModeChange("source");
                    setHighlightRange({ start: sym.start_line, end: sym.end_line });
                  }}
                  className="px-1.5 py-0.5 rounded bg-slate-800/90 hover:bg-slate-700 text-[10px] font-mono text-sky-300 shrink-0"
                >
                  {sym.name}
                </button>
              ))}
            </div>
          )}

          {/* Monaco Source/Diff Viewer */}
          <MonacoCodeViewer
            source={activeData?.source ?? null}
            diffFile={activeData?.diffFile ?? null}
            provenanceNotice={activeData?.provenanceNotice}
            mode={mode}
            onModeChange={onModeChange}
            highlightStart={highlightRange?.start}
            highlightEnd={highlightRange?.end}
            height={height}
          />
        </div>
      </div>
    </div>
  );
}
