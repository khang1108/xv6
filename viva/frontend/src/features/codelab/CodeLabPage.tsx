import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  CheckCircle2,
  Clock,
  FileCode2,
  Hammer,
  Play,
  RotateCcw,
  Save,
  Send,
  TerminalSquare,
  XCircle,
} from "lucide-react";
import { api, ApiClientError, getQemuWsUrl } from "../../api/client";
import type {
  BuildDiagnostic,
  ExerciseDetail,
  ExerciseSummary,
  SubmissionSummary,
  SubmitGradeResponse,
  WorkspaceFileEntry,
} from "../../api/types";
import { CodeLabEditor, type OpenEditorTab } from "./CodeLabEditor";
import { FileExplorerPane } from "./FileExplorerPane";
import { Xv6Terminal } from "./Xv6Terminal";

function difficultyClass(diff: string): string {
  if (diff === "Easy") return "bg-emerald-500/15 text-emerald-300 border-emerald-500/30";
  if (diff === "Hard") return "bg-rose-500/15 text-rose-300 border-rose-500/30";
  return "bg-amber-500/15 text-amber-300 border-amber-500/30";
}

function statusLabel(st: ExerciseSummary["status"]): string {
  if (st === "solved") return "✓ Đã qua";
  if (st === "attempted") return "• Đang làm";
  return "Chưa làm";
}

export function CodeLabPage() {
  const [exercises, setExercises] = useState<ExerciseSummary[]>([]);
  const [selectedSlug, setSelectedSlug] = useState<string>("pingpong");
  const [detail, setDetail] = useState<ExerciseDetail | null>(null);
  const [entries, setEntries] = useState<WorkspaceFileEntry[]>([]);
  const [tabs, setTabs] = useState<OpenEditorTab[]>([]);
  const [activePath, setActivePath] = useState<string | null>(null);
  const [jumpTarget, setJumpTarget] = useState<{ path: string; line: number; seq: number } | null>(null);

  const [leftTab, setLeftTab] = useState<"problem" | "results">("problem");
  const [bottomTab, setBottomTab] = useState<"terminal" | "build">("terminal");
  const [buildOutput, setBuildOutput] = useState("");
  const [diagnostics, setDiagnostics] = useState<BuildDiagnostic[]>([]);
  const [terminalOutput, setTerminalOutput] = useState("");
  const [qemuStatus, setQemuStatus] = useState<"idle" | "building" | "running" | "stopped" | "error">("idle");

  const [gradeResult, setGradeResult] = useState<SubmitGradeResponse | null>(null);
  const [submissions, setSubmissions] = useState<SubmissionSummary[]>([]);
  const [loadingExercise, setLoadingExercise] = useState(false);
  const [building, setBuilding] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);
  const [bannerError, setBannerError] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);

  const closeQemuWs = useCallback(() => {
    if (wsRef.current) {
      try {
        if (wsRef.current.readyState === WebSocket.OPEN) {
          wsRef.current.send(JSON.stringify({ type: "stop" }));
        }
        wsRef.current.close();
      } catch {
        // ignore
      }
      wsRef.current = null;
    }
    setQemuStatus("stopped");
  }, []);

  useEffect(() => {
    return () => {
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
    };
  }, []);

  const refreshExercises = useCallback(async () => {
    const list = await api.listExercises();
    setExercises(list);
    return list;
  }, []);

  const openFile = useCallback(
    async (slug: string, path: string) => {
      const existing = tabs.find((t) => t.path === path);
      if (existing) {
        setActivePath(path);
        return;
      }
      try {
        const res = await api.readWorkspaceFile(slug, path);
        setTabs((prev) => {
          if (prev.some((t) => t.path === path)) return prev;
          return [
            ...prev,
            {
              path: res.path,
              content: res.content,
              savedContent: res.content,
              baselineContent: res.baseline_content ?? null,
              status: res.status,
            },
          ];
        });
        setActivePath(path);
        setBannerError(null);
      } catch (err) {
        setBannerError(err instanceof ApiClientError ? err.message : "Không thể mở tệp.");
      }
    },
    [tabs]
  );

  const loadExercise = useCallback(
    async (slug: string) => {
      closeQemuWs();
      setLoadingExercise(true);
      setBannerError(null);
      setConfirmReset(false);
      setTabs([]);
      setActivePath(null);
      setGradeResult(null);
      setBuildOutput("");
      setDiagnostics([]);
      setTerminalOutput("");
      setQemuStatus("idle");

      try {
        const [exDetail, tree, subs] = await Promise.all([
          api.getExercise(slug),
          api.initWorkspace(slug),
          api.listWorkspaceSubmissions(slug),
        ]);
        setDetail(exDetail);
        setEntries(tree.entries);
        setSubmissions(subs);

        // Open up to first 3 suggested files that actually exist in the workspace
        const existingSet = new Set(tree.entries.filter((e) => !e.is_dir && e.status !== "deleted").map((e) => e.path));
        const toOpen = exDetail.default_open_files.filter((p) => existingSet.has(p)).slice(0, 3);
        const opened: OpenEditorTab[] = [];
        for (const path of toOpen) {
          try {
            const f = await api.readWorkspaceFile(slug, path);
            opened.push({
              path: f.path,
              content: f.content,
              savedContent: f.content,
              baselineContent: f.baseline_content ?? null,
              status: f.status,
            });
          } catch {
            // ignore missing optional hint
          }
        }
        setTabs(opened);
        setActivePath(opened[0]?.path ?? null);
      } catch (err) {
        setBannerError(err instanceof ApiClientError ? err.message : "Không thể tải bài tập Code Lab.");
      } finally {
        setLoadingExercise(false);
      }
    },
    [closeQemuWs]
  );

  useEffect(() => {
    void (async () => {
      try {
        const list = await refreshExercises();
        const initial = list.some((e) => e.slug === "pingpong") ? "pingpong" : list[0]?.slug;
        if (initial) {
          setSelectedSlug(initial);
          await loadExercise(initial);
        }
      } catch (err) {
        setBannerError(err instanceof ApiClientError ? err.message : "Không thể tải danh sách bài tập.");
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const refreshTree = useCallback(async (slug: string) => {
    const tree = await api.getWorkspaceTree(slug);
    setEntries(tree.entries);
  }, []);

  const saveSingleFile = useCallback(
    async (path: string) => {
      const tab = tabs.find((t) => t.path === path);
      if (!tab) return;
      const saved = await api.writeWorkspaceFile(selectedSlug, path, tab.content);
      setTabs((prev) =>
        prev.map((t) =>
          t.path === path
            ? {
                ...t,
                savedContent: saved.content,
                baselineContent: saved.baseline_content ?? null,
                status: saved.status,
              }
            : t
        )
      );
      await refreshTree(selectedSlug);
    },
    [tabs, selectedSlug, refreshTree]
  );

  const saveAllDirty = useCallback(async () => {
    const dirty = tabs.filter((t) => t.content !== t.savedContent);
    for (const tab of dirty) {
      await saveSingleFile(tab.path);
    }
  }, [tabs, saveSingleFile]);

  const dirtyCount = useMemo(
    () => tabs.filter((t) => t.content !== t.savedContent).length,
    [tabs]
  );

  const handleBuild = async () => {
    setBuilding(true);
    setBannerError(null);
    setBottomTab("build");
    try {
      await saveAllDirty();
      const res = await api.buildWorkspace(selectedSlug);
      setBuildOutput(res.output || (res.ok ? "Biên dịch thành công." : "Biên dịch thất bại."));
      setDiagnostics(res.diagnostics);
    } catch (err) {
      setBannerError(err instanceof ApiClientError ? err.message : "Lỗi khi biên dịch.");
    } finally {
      setBuilding(false);
    }
  };

  const handleStartQemu = async () => {
    setBannerError(null);
    setBottomTab("terminal");
    closeQemuWs();
    try {
      await saveAllDirty();
    } catch (err) {
      setBannerError(err instanceof ApiClientError ? err.message : "Lỗi khi lưu tệp trước khi chạy QEMU.");
      return;
    }

    setTerminalOutput("");
    setQemuStatus("building");
    const ws = new WebSocket(getQemuWsUrl(selectedSlug));
    wsRef.current = ws;

    ws.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        if (msg.type === "output" && typeof msg.data === "string") {
          setTerminalOutput((prev) => (prev + msg.data).slice(-60_000));
        } else if (msg.type === "status") {
          if (msg.phase === "running") setQemuStatus("running");
          else if (msg.phase === "building") setQemuStatus("building");
          else if (msg.phase === "stopped") setQemuStatus("stopped");
        } else if (msg.type === "build_failed") {
          setQemuStatus("error");
          if (Array.isArray(msg.diagnostics)) {
            setDiagnostics(msg.diagnostics as BuildDiagnostic[]);
          }
          setTerminalOutput((prev) => prev + `\n[Biên dịch thất bại với mã ${msg.exit_code}]\n`);
        }
      } catch {
        // ignore non-json frames
      }
    };

    ws.onerror = () => {
      setQemuStatus("error");
      setTerminalOutput((prev) => prev + "\n[Lỗi kết nối WebSocket tới QEMU backend]\n");
    };

    ws.onclose = () => {
      setQemuStatus((cur) => (cur === "building" || cur === "running" ? "stopped" : cur));
      if (wsRef.current === ws) {
        wsRef.current = null;
      }
    };
  };

  const handleStopQemu = async () => {
    closeQemuWs();
    try {
      await api.stopWorkspaceQemu(selectedSlug);
    } catch {
      // ignore if already stopped
    }
  };

  const handleSubmit = async () => {
    setSubmitting(true);
    setBannerError(null);
    setLeftTab("results");
    try {
      await saveAllDirty();
      const res = await api.submitWorkspace(selectedSlug);
      setGradeResult(res);
      setBuildOutput(res.compile_output);
      setDiagnostics(res.diagnostics);
      if (!res.compile_ok) {
        setBottomTab("build");
      }
      const [subs] = await Promise.all([api.listWorkspaceSubmissions(selectedSlug), refreshExercises()]);
      setSubmissions(subs);
    } catch (err) {
      setBannerError(err instanceof ApiClientError ? err.message : "Chấm bài thất bại.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleCreateEntry = async (path: string, content: string, isDir: boolean) => {
    try {
      const tree = await api.createWorkspaceEntry(selectedSlug, path, content, isDir);
      setEntries(tree.entries);
      setBannerError(null);
    } catch (err) {
      setBannerError(err instanceof ApiClientError ? err.message : "Không thể tạo mục mới.");
      throw err;
    }
  };

  const handleRenameEntry = async (oldPath: string, newPath: string) => {
    try {
      const tree = await api.renameWorkspaceEntry(selectedSlug, oldPath, newPath);
      setEntries(tree.entries);
      setTabs((prev) => prev.map((t) => (t.path === oldPath ? { ...t, path: newPath } : t)));
      if (activePath === oldPath) setActivePath(newPath);
      setBannerError(null);
    } catch (err) {
      setBannerError(err instanceof ApiClientError ? err.message : "Không thể đổi tên.");
    }
  };

  const handleDeleteEntry = async (path: string) => {
    try {
      const tree = await api.deleteWorkspaceEntry(selectedSlug, path);
      setEntries(tree.entries);
      setTabs((prev) => prev.filter((t) => t.path !== path && !t.path.startsWith(path + "/")));
      if (activePath === path) setActivePath(null);
      setBannerError(null);
    } catch (err) {
      setBannerError(err instanceof ApiClientError ? err.message : "Không thể xóa mục.");
    }
  };

  const handleRevertFile = async (path: string) => {
    try {
      const tree = await api.revertWorkspaceFile(selectedSlug, path);
      setEntries(tree.entries);
      const isOpen = tabs.some((t) => t.path === path);
      if (isOpen) {
        try {
          const fresh = await api.readWorkspaceFile(selectedSlug, path);
          setTabs((prev) =>
            prev.map((t) =>
              t.path === path
                ? {
                    path: fresh.path,
                    content: fresh.content,
                    savedContent: fresh.content,
                    baselineContent: fresh.baseline_content ?? null,
                    status: fresh.status,
                  }
                : t
            )
          );
        } catch {
          setTabs((prev) => prev.filter((t) => t.path !== path));
        }
      }
      setBannerError(null);
    } catch (err) {
      setBannerError(err instanceof ApiClientError ? err.message : "Không thể khôi phục tệp.");
    }
  };

  const handleResetExercise = async () => {
    closeQemuWs();
    try {
      await api.resetWorkspace(selectedSlug);
      setConfirmReset(false);
      await loadExercise(selectedSlug);
    } catch (err) {
      setBannerError(err instanceof ApiClientError ? err.message : "Không thể reset bài tập.");
    }
  };

  const handleCreateStarter = async () => {
    if (!detail?.starter_template_path) return;
    await handleCreateEntry(
      detail.starter_template_path,
      detail.starter_template_content ?? "",
      false
    );
    await openFile(selectedSlug, detail.starter_template_path);
  };

  const handleJumpDiagnostic = async (path: string, line: number) => {
    await openFile(selectedSlug, path);
    setJumpTarget((prev) => ({ path, line, seq: (prev?.seq ?? 0) + 1 }));
  };

  const groupedExercises = useMemo(() => {
    return {
      lab01: exercises.filter((e) => e.lab_id === "lab01"),
      lab02: exercises.filter((e) => e.lab_id === "lab02"),
      lab03: exercises.filter((e) => e.lab_id === "lab03"),
    };
  }, [exercises]);

  return (
    <div className="h-screen flex flex-col bg-slate-950 text-slate-100 overflow-hidden">
      {/* Top IDE Control Bar */}
      <header className="h-13 px-4 border-b border-slate-800 bg-slate-900/90 flex flex-wrap items-center justify-between gap-2 shrink-0">
        <div className="flex items-center gap-3 min-w-0">
          <div className="flex items-center gap-1.5 text-sm font-semibold text-emerald-300 shrink-0">
            <TerminalSquare className="w-4 h-4" />
            <span>Code Lab</span>
          </div>

          <select
            aria-label="Chọn bài tập xv6"
            value={selectedSlug}
            disabled={loadingExercise}
            onChange={(e) => {
              const slug = e.target.value;
              setSelectedSlug(slug);
              void loadExercise(slug);
            }}
            className="bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-slate-100 focus:outline-none focus:border-emerald-500 max-w-xs"
          >
            {(
              [
                ["lab01", "Lab 01 — Utilities"],
                ["lab02", "Lab 02 — System Calls"],
                ["lab03", "Lab 03 — Page Tables"],
              ] as const
            ).map(([labId, label]) => (
              <optgroup key={labId} label={label}>
                {groupedExercises[labId].map((ex) => (
                  <option key={ex.slug} value={ex.slug}>
                    {ex.title} ({statusLabel(ex.status)})
                  </option>
                ))}
              </optgroup>
            ))}
          </select>

          {detail && (
            <span
              className={`px-2 py-0.5 rounded-full border text-[11px] font-medium ${difficultyClass(
                detail.difficulty
              )}`}
            >
              {detail.difficulty}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            disabled={dirtyCount === 0}
            onClick={() => void saveAllDirty()}
            className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-xs text-slate-200 inline-flex items-center gap-1.5"
          >
            <Save className="w-3.5 h-3.5" />
            <span>Lưu ({dirtyCount})</span>
          </button>

          <button
            type="button"
            disabled={building || loadingExercise}
            onClick={() => void handleBuild()}
            className="px-3 py-1.5 rounded-lg bg-sky-600/20 hover:bg-sky-600/30 border border-sky-500/40 text-xs font-medium text-sky-200 disabled:opacity-50 inline-flex items-center gap-1.5"
          >
            <Hammer className="w-3.5 h-3.5" />
            <span>{building ? "Đang build..." : "Build (make)"}</span>
          </button>

          <button
            type="button"
            disabled={loadingExercise}
            onClick={() => void (qemuStatus === "running" ? handleStopQemu() : handleStartQemu())}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium inline-flex items-center gap-1.5 ${
              qemuStatus === "running"
                ? "bg-rose-600/80 hover:bg-rose-600 text-white"
                : "bg-slate-800 hover:bg-slate-700 border border-slate-700 text-emerald-300"
            }`}
          >
            <Play className="w-3.5 h-3.5" />
            <span>{qemuStatus === "running" ? "Stop QEMU" : "make qemu"}</span>
          </button>

          <button
            type="button"
            disabled={submitting || loadingExercise}
            onClick={() => void handleSubmit()}
            className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-xs font-semibold text-white inline-flex items-center gap-1.5"
          >
            <Send className="w-3.5 h-3.5" />
            <span>{submitting ? "Đang chấm QEMU..." : "Submit"}</span>
          </button>

          {!confirmReset ? (
            <button
              type="button"
              onClick={() => setConfirmReset(true)}
              title="Xóa code bài này và khôi phục trạng thái đề trống ban đầu"
              className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-300 inline-flex items-center gap-1"
            >
              <RotateCcw className="w-3.5 h-3.5" /> Reset bài
            </button>
          ) : (
            <div className="flex items-center gap-1 bg-rose-950/60 border border-rose-500/40 rounded-lg px-2 py-1">
              <span className="text-[11px] text-rose-200">Xóa bài làm hiện tại?</span>
              <button
                type="button"
                onClick={() => void handleResetExercise()}
                className="px-2 py-0.5 rounded bg-rose-600 text-[11px] text-white font-semibold"
              >
                Xác nhận
              </button>
              <button
                type="button"
                onClick={() => setConfirmReset(false)}
                className="px-1.5 py-0.5 rounded bg-slate-800 text-[11px] text-slate-300"
              >
                Hủy
              </button>
            </div>
          )}
        </div>
      </header>

      {bannerError && (
        <div className="px-4 py-1.5 bg-rose-950/70 border-b border-rose-500/40 text-xs text-rose-200 flex items-center justify-between shrink-0">
          <span>{bannerError}</span>
          <button
            type="button"
            onClick={() => setBannerError(null)}
            className="text-rose-300 hover:text-white text-[11px]"
          >
            Đóng
          </button>
        </div>
      )}

      {/* Main LeetCode + VS Code Workspace Grid */}
      <div className="flex-1 min-h-0 flex flex-col lg:flex-row overflow-hidden">
        {/* Left Pane: Problem Description & Submit Results */}
        <section className="lg:w-[340px] xl:w-[390px] shrink-0 border-r border-slate-800 bg-slate-900/40 flex flex-col min-h-0">
          <div className="h-9 px-2 border-b border-slate-800 flex items-center gap-1 bg-slate-900/80 shrink-0">
            <button
              type="button"
              onClick={() => setLeftTab("problem")}
              className={`px-3 py-1 rounded text-xs font-medium ${
                leftTab === "problem"
                  ? "bg-slate-800 text-emerald-300"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              Đề bài
            </button>
            <button
              type="button"
              onClick={() => setLeftTab("results")}
              className={`px-3 py-1 rounded text-xs font-medium inline-flex items-center gap-1.5 ${
                leftTab === "results"
                  ? "bg-slate-800 text-emerald-300"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <span>Kết quả Submit</span>
              {gradeResult && (
                <span
                  className={`px-1.5 rounded-full text-[10px] font-mono ${
                    gradeResult.passed_all
                      ? "bg-emerald-500/20 text-emerald-300"
                      : "bg-rose-500/20 text-rose-300"
                  }`}
                >
                  {gradeResult.passed_count}/{gradeResult.total_count}
                </span>
              )}
            </button>
          </div>

          <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-4">
            {loadingExercise && !detail ? (
              <div className="text-xs text-slate-400">Đang khởi tạo workspace cô lập cho bài tập...</div>
            ) : leftTab === "problem" && detail ? (
              <>
                <div>
                  <div className="text-[11px] uppercase tracking-wider text-slate-400 font-mono">
                    {detail.lab_id.toUpperCase()} · {detail.slug}
                  </div>
                  <h2 className="text-lg font-semibold text-slate-100 mt-0.5">{detail.title}</h2>
                  <p className="text-xs text-slate-300 mt-1">{detail.summary}</p>
                </div>

                <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs text-slate-200 whitespace-pre-wrap leading-relaxed font-sans">
                  {detail.description_md}
                </div>

                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400 mb-2">
                    Yêu cầu kiểm thử
                  </h3>
                  <ul className="space-y-1.5 text-xs text-slate-300">
                    {detail.requirements.map((req, idx) => (
                      <li key={idx} className="flex items-start gap-2">
                        <span className="text-emerald-400 font-mono mt-0.5">•</span>
                        <span>{req}</span>
                      </li>
                    ))}
                  </ul>
                </div>

                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400 mb-2">
                    Tệp liên quan (nhấn để mở)
                  </h3>
                  <div className="flex flex-wrap gap-1.5">
                    {detail.file_hints.map((path) => {
                      const exists = entries.some((e) => !e.is_dir && e.path === path && e.status !== "deleted");
                      return (
                        <button
                          key={path}
                          type="button"
                          onClick={() => {
                            if (exists) void openFile(selectedSlug, path);
                            else if (path === detail.starter_template_path) void handleCreateStarter();
                          }}
                          className={`px-2 py-1 rounded border text-[11px] font-mono inline-flex items-center gap-1 ${
                            exists
                              ? "bg-slate-900 border-slate-700 hover:border-emerald-500/60 text-sky-300"
                              : "bg-slate-900/50 border-dashed border-amber-500/40 text-amber-300 hover:bg-slate-800"
                          }`}
                          title={exists ? `Mở ${path}` : `Tạo mới ${path}`}
                        >
                          <FileCode2 className="w-3 h-3" />
                          <span>{path}</span>
                          {!exists && <span>(+)</span>}
                        </button>
                      );
                    })}
                  </div>
                </div>

                {detail.sample_commands.length > 0 && (
                  <div>
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400 mb-1.5">
                      Lệnh thử trên xv6 shell
                    </h3>
                    <div className="space-y-1">
                      {detail.sample_commands.map((cmd) => (
                        <div
                          key={cmd}
                          className="px-2.5 py-1 rounded bg-slate-950 border border-slate-800 font-mono text-[11px] text-emerald-300 flex items-center justify-between gap-2"
                        >
                          <span>$ {cmd}</span>
                          {qemuStatus === "running" && (
                            <button
                              type="button"
                              onClick={() => wsRef.current?.send(JSON.stringify({ type: "input", data: cmd + "\r" }))}
                              className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-600/20 text-emerald-200 hover:bg-emerald-600/40"
                            >
                              Chạy
                            </button>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </>
            ) : (
              <div className="space-y-3">
                {submitting && (
                  <div className="p-3 rounded-lg border border-sky-500/40 bg-sky-950/30 text-xs text-sky-200">
                    Đang sao chép workspace sạch, biên dịch RISC-V và chạy test trên QEMU...
                  </div>
                )}

                {gradeResult ? (
                  <>
                    <div
                      className={`p-3 rounded-xl border ${
                        gradeResult.passed_all
                          ? "bg-emerald-950/30 border-emerald-500/40"
                          : "bg-rose-950/30 border-rose-500/40"
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2 font-semibold text-sm">
                          {gradeResult.passed_all ? (
                            <>
                              <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                              <span className="text-emerald-300">
                                Passed ({gradeResult.passed_count}/{gradeResult.total_count})
                              </span>
                            </>
                          ) : (
                            <>
                              <XCircle className="w-4 h-4 text-rose-400" />
                              <span className="text-rose-300">
                                {gradeResult.compile_ok
                                  ? `Chưa đạt (${gradeResult.passed_count}/${gradeResult.total_count})`
                                  : "Lỗi biên dịch"}
                              </span>
                            </>
                          )}
                        </div>
                        <span className="text-[11px] font-mono text-slate-400">
                          {(gradeResult.total_duration_ms / 1000).toFixed(1)}s
                        </span>
                      </div>
                    </div>

                    <div className="space-y-2">
                      {gradeResult.results.map((tc) => (
                        <div
                          key={tc.id}
                          className={`p-3 rounded-lg border text-xs space-y-1.5 ${
                            tc.passed
                              ? "border-emerald-500/25 bg-slate-950/60"
                              : "border-rose-500/35 bg-rose-950/15"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2 font-medium">
                            <div className="flex items-center gap-1.5">
                              {tc.passed ? (
                                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                              ) : (
                                <XCircle className="w-3.5 h-3.5 text-rose-400 shrink-0" />
                              )}
                              <span className="text-slate-100">{tc.name}</span>
                            </div>
                            {tc.duration_ms > 0 && (
                              <span className="text-[10px] font-mono text-slate-500">{tc.duration_ms}ms</span>
                            )}
                          </div>
                          <div className="text-[11px] text-slate-400">
                            <span className="font-semibold text-slate-300">Kỳ vọng:</span> {tc.expected}
                          </div>
                          <div className="text-[11px] font-mono bg-slate-900/90 border border-slate-800 rounded p-2 text-slate-200 whitespace-pre-wrap break-all">
                            {tc.actual}
                          </div>
                          {tc.detail && <div className="text-[11px] text-amber-300">{tc.detail}</div>}
                        </div>
                      ))}
                    </div>
                  </>
                ) : (
                  <div className="text-xs text-slate-400">
                    Bấm <strong>Submit</strong> ở góc trên để biên dịch và chấm tự động qua các test case trên QEMU.
                  </div>
                )}

                {submissions.length > 0 && (
                  <div className="pt-2 border-t border-slate-800 space-y-1.5">
                    <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-400 flex items-center gap-1">
                      <Clock className="w-3 h-3" /> Lịch sử nộp bài
                    </div>
                    {submissions.slice(0, 6).map((sub) => (
                      <div
                        key={sub.id}
                        className="px-2.5 py-1.5 rounded bg-slate-950 border border-slate-800 flex items-center justify-between text-[11px]"
                      >
                        <span className={sub.passed_all ? "text-emerald-300 font-medium" : "text-rose-300"}>
                          {sub.passed_all ? "Passed" : sub.compile_ok ? "Failed" : "Compile Error"} (
                          {sub.passed_count}/{sub.total_count})
                        </span>
                        <span className="font-mono text-slate-500">
                          {(sub.duration_ms / 1000).toFixed(1)}s
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </section>

        {/* Right Side: VS Code Explorer + Multi-Tab Editor + Bottom QEMU Terminal */}
        <div className="flex-1 min-w-0 flex flex-col min-h-0">
          <div className="flex-1 min-h-0 flex overflow-hidden">
            <div className="w-56 xl:w-64 shrink-0 h-full overflow-hidden">
              <FileExplorerPane
                entries={entries}
                activePath={activePath}
                starterTemplatePath={detail?.starter_template_path}
                onOpenFile={(p) => void openFile(selectedSlug, p)}
                onCreateEntry={handleCreateEntry}
                onRenameEntry={handleRenameEntry}
                onDeleteEntry={handleDeleteEntry}
                onRevertFile={handleRevertFile}
                onCreateStarter={detail?.starter_template_path ? handleCreateStarter : undefined}
              />
            </div>

            <CodeLabEditor
              tabs={tabs}
              activePath={activePath}
              jumpTarget={jumpTarget}
              onSelectTab={setActivePath}
              onCloseTab={(p) => {
                setTabs((prev) => {
                  const next = prev.filter((t) => t.path !== p);
                  if (activePath === p) {
                    setActivePath(next[next.length - 1]?.path ?? null);
                  }
                  return next;
                });
              }}
              onChangeContent={(p, val) => {
                setTabs((prev) => prev.map((t) => (t.path === p ? { ...t, content: val } : t)));
              }}
              onSaveFile={saveSingleFile}
              onRevertFile={handleRevertFile}
            />
          </div>

          <div className="h-56 xl:h-64 shrink-0">
            <Xv6Terminal
              activeBottomTab={bottomTab}
              onChangeBottomTab={setBottomTab}
              terminalOutput={terminalOutput}
              qemuStatus={qemuStatus}
              buildOutput={buildOutput}
              diagnostics={diagnostics}
              onStartQemu={() => void handleStartQemu()}
              onStopQemu={() => void handleStopQemu()}
              onSendTerminalData={(data) => {
                if (wsRef.current?.readyState === WebSocket.OPEN) {
                  wsRef.current.send(JSON.stringify({ type: "input", data }));
                }
              }}
              onClearTerminal={() => setTerminalOutput("")}
              onJumpDiagnostic={(p, ln) => void handleJumpDiagnostic(p, ln)}
            />
          </div>
        </div>
      </div>
    </div>
  );
}
