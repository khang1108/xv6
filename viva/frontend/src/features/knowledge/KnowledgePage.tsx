import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  FolderGit2,
  GitBranch,
  Loader2,
  Search,
  Upload,
} from "lucide-react";
import { ApiClientError, api, pollOperation } from "../../api/client";
import type {
  DiffResponse,
  FileEntry,
  GitImportRequest,
  LabSummary,
  SearchMatch,
  SourceRef,
  SourceResponse,
  TopicSummary,
  WorkflowResponse,
} from "../../api/types";
import { MonacoCodeViewer } from "../../components/MonacoCodeViewer";
import { SafeMermaidDiagram } from "../../components/SafeMermaidDiagram";

interface KnowledgePageProps {
  onLabsChanged?: () => void;
}

const WORKSPACE_PRESETS: Record<"lab01" | "lab02" | "lab03", GitImportRequest> = {
  lab01: {
    lab_id: "lab01",
    baseline_ref: "79e8024",
    target_ref: "4e029f2",
    spec_paths: ["docs/CQ_Lab01.docx"],
    guideline_paths: [],
  },
  lab02: {
    lab_id: "lab02",
    baseline_ref: "4e029f2",
    target_ref: "71ced26",
    spec_paths: ["docs/Lab2_OS_System_Call.docx"],
    guideline_paths: [],
  },
  lab03: {
    lab_id: "lab03",
    baseline_ref: "71ced26",
    target_ref: "7a1d026",
    spec_paths: ["docs/Lab3_OS_PageTable.pdf"],
    guideline_paths: ["docs/Hướng dẫn project 3 - PageTable.pdf"],
  },
};

export function KnowledgePage({ onLabsChanged }: KnowledgePageProps) {
  const [labs, setLabs] = useState<LabSummary[]>([]);
  const [selectedLab, setSelectedLab] = useState<"lab01" | "lab02" | "lab03">("lab01");
  const [topics, setTopics] = useState<TopicSummary[]>([]);
  const [files, setFiles] = useState<FileEntry[]>([]);
  const [selectedFile, setSelectedFile] = useState<FileEntry | null>(null);
  const [sourceView, setSourceView] = useState<SourceResponse | null>(null);
  const [diffView, setDiffView] = useState<DiffResponse | null>(null);
  const [viewMode, setViewMode] = useState<"source" | "diff">("source");
  const [highlightRange, setHighlightRange] = useState<{ start: number; end: number } | null>(null);
  const [workflow, setWorkflow] = useState<WorkflowResponse | null>(null);
  const [selectedTopicId, setSelectedTopicId] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState("");
  const [searchMatches, setSearchMatches] = useState<SearchMatch[]>([]);

  // Import form state
  const [showUpload, setShowUpload] = useState(false);
  const [specFiles, setSpecFiles] = useState<FileList | null>(null);
  const [guideFiles, setGuideFiles] = useState<FileList | null>(null);
  const [sourceZip, setSourceZip] = useState<File | null>(null);
  const [patchFile, setPatchFile] = useState<File | null>(null);
  const [baselineZip, setBaselineZip] = useState<File | null>(null);
  const [selectedNestedSource, setSelectedNestedSource] = useState("");
  const [selectedNestedPatch, setSelectedNestedPatch] = useState("");

  const [busyMsg, setBusyMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const loadLabDetails = useCallback(async (labId: "lab01" | "lab02" | "lab03", labList?: LabSummary[]) => {
    const activeLabs = labList ?? labs;
    const lab = activeLabs.find((l) => l.id === labId);
    const tList = await api.listTopics(labId);
    setTopics(tList);
    setSelectedTopicId(tList[0]?.id ?? "");
    setWorkflow(null);
    setHighlightRange(null);
    if (lab?.active_snapshot) {
      const fList = await api.listFiles(labId, { snapshotId: lab.active_snapshot.id });
      setFiles(fList);
      const preferred =
        fList.find((f) => f.change_type !== "unchanged") ?? fList[0] ?? null;
      setSelectedFile(preferred);
      if (preferred) {
        const [src, df] = await Promise.all([
          api.getSource(labId, preferred.path, {
            snapshotId: lab.active_snapshot.id,
            side: preferred.side,
          }),
          api.getDiff(labId, {
            snapshotId: lab.active_snapshot.id,
            path: preferred.path,
          }),
        ]);
        setSourceView(src);
        setDiffView(df);
      } else {
        setSourceView(null);
        setDiffView(null);
      }
    } else {
      setFiles([]);
      setSelectedFile(null);
      setSourceView(null);
      setDiffView(null);
    }
  }, [labs]);

  const refreshAll = useCallback(async (keepLab?: "lab01" | "lab02" | "lab03") => {
    const labList = await api.listLabs();
    setLabs(labList);
    await loadLabDetails(keepLab ?? selectedLab, labList);
  }, [loadLabDetails, selectedLab]);

  useEffect(() => {
    void refreshAll("lab01");
  }, []);

  const handleSelectLab = async (labId: "lab01" | "lab02" | "lab03") => {
    setSelectedLab(labId);
    setSearchMatches([]);
    setErrorMsg(null);
    await loadLabDetails(labId);
  };

  const handleSelectFile = async (entry: FileEntry) => {
    setSelectedFile(entry);
    const lab = labs.find((l) => l.id === selectedLab);
    if (!lab?.active_snapshot) return;
    try {
      const [src, df] = await Promise.all([
        api.getSource(selectedLab, entry.path, {
          snapshotId: lab.active_snapshot.id,
          side: entry.side,
        }),
        api.getDiff(selectedLab, {
          snapshotId: lab.active_snapshot.id,
          path: entry.path,
        }),
      ]);
      setSourceView(src);
      setDiffView(df);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không tải được tệp nguồn.");
    }
  };

  const handleGitPresetImport = async (labId: "lab01" | "lab02" | "lab03") => {
    setBusyMsg(`Đang import ${labId} từ Git workspace...`);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const op = await api.importLabGit(WORKSPACE_PRESETS[labId]);
      await pollOperation(op.id, {
        onPhase: (p) => setBusyMsg(`Đang import ${labId}: ${p ?? "xử lý"}...`),
      });
      await refreshAll(labId);
      setSelectedLab(labId);
      onLabsChanged?.();
      setSuccessMsg(`Đã import thành công ${labId} từ repository cục bộ.`);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Import Git thất bại.");
    } finally {
      setBusyMsg(null);
    }
  };

  const handleImportAllPresets = async () => {
    for (const id of ["lab01", "lab02", "lab03"] as const) {
      await handleGitPresetImport(id);
    }
  };

  const handleMultipartUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusyMsg(`Đang import gói upload cho ${selectedLab}...`);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const fd = new FormData();
      fd.append("lab_id", selectedLab);
      if (specFiles) {
        Array.from(specFiles).forEach((f) => fd.append("specs", f));
      }
      if (guideFiles) {
        Array.from(guideFiles).forEach((f) => fd.append("guidelines", f));
      }
      if (sourceZip) fd.append("source_zip", sourceZip);
      if (patchFile) fd.append("patch", patchFile);
      if (baselineZip) fd.append("baseline_zip", baselineZip);
      if (selectedNestedSource.trim()) fd.append("selected_source_zip", selectedNestedSource.trim());
      if (selectedNestedPatch.trim()) fd.append("selected_patch_path", selectedNestedPatch.trim());

      const op = await api.importLabMultipart(fd);
      await pollOperation(op.id);
      await refreshAll(selectedLab);
      onLabsChanged?.();
      setShowUpload(false);
      setSuccessMsg(`Đã tạo snapshot mới cho ${selectedLab}.`);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Upload import thất bại.");
    } finally {
      setBusyMsg(null);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!searchQuery.trim()) return;
    try {
      const matches = await api.searchKnowledge(selectedLab, searchQuery.trim());
      setSearchMatches(matches);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Tìm kiếm thất bại.");
    }
  };

  const handleJumpToSourceRef = useCallback(
    async (ref: SourceRef) => {
      try {
        const [src, df] = await Promise.all([
          api.getSource(selectedLab, ref.path, {
            snapshotId: ref.snapshot_id,
            side: ref.side,
          }),
          api.getDiff(selectedLab, { snapshotId: ref.snapshot_id, path: ref.path }),
        ]);
        setSourceView(src);
        setDiffView(df);
        setHighlightRange({ start: ref.start_line, end: ref.end_line });
        setViewMode("source");
      } catch (err) {
        setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không mở được tham chiếu nguồn.");
      }
    },
    [selectedLab]
  );

  const handleGenerateTopicWorkflow = async () => {
    if (!selectedTopicId || !currentLab?.active_snapshot) return;
    setBusyMsg("Đang dựng sơ đồ luồng tĩnh từ mã nguồn...");
    setErrorMsg(null);
    try {
      const op = await api.generateLabWorkflow(selectedLab, {
        snapshot_id: currentLab.active_snapshot.id,
        topic_id: selectedTopicId,
      });
      const done = await pollOperation(op.id);
      const wf = (done.result as { workflow?: WorkflowResponse } | undefined)?.workflow;
      if (wf) setWorkflow(wf);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không tạo được sơ đồ luồng.");
    } finally {
      setBusyMsg(null);
    }
  };

  const currentLab = labs.find((l) => l.id === selectedLab);

  return (
    <div className="p-6 max-w-7xl mx-auto w-full space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-100">Knowledge — Dữ liệu & Snapshot 3 Labs</h1>
          <p className="text-sm text-slate-400 mt-1">
            Mỗi lab có snapshot bất biến riêng, phân biệt code verified baseline, patch-supported và unknown provenance.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => void handleImportAllPresets()}
            disabled={!!busyMsg}
            className="px-3.5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-medium inline-flex items-center gap-2 disabled:opacity-50"
          >
            <FolderGit2 className="w-4 h-4" />
            Import cả 3 Lab từ Git Workspace
          </button>
          <button
            type="button"
            onClick={() => setShowUpload((v) => !v)}
            className="px-3.5 py-2 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 text-slate-100 text-sm font-medium inline-flex items-center gap-2"
          >
            <Upload className="w-4 h-4" />
            Upload ZIP / Patch / Spec
          </button>
        </div>
      </div>

      {busyMsg && (
        <div className="rounded-lg border border-sky-500/30 bg-sky-500/10 p-3 text-sm text-sky-200 flex items-center gap-2">
          <Loader2 className="w-4 h-4 animate-spin" />
          <span>{busyMsg}</span>
        </div>
      )}
      {successMsg && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-sm text-emerald-300 flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4" />
          <span>{successMsg}</span>
        </div>
      )}
      {errorMsg && (
        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-300 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* 3 Lab Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {labs.map((lab) => {
          const isSel = lab.id === selectedLab;
          return (
            <div
              key={lab.id}
              onClick={() => void handleSelectLab(lab.id as "lab01" | "lab02" | "lab03")}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") void handleSelectLab(lab.id as "lab01" | "lab02" | "lab03");
              }}
              className={`rounded-xl border p-4 cursor-pointer transition-colors space-y-2.5 ${
                isSel
                  ? "border-emerald-500/60 bg-emerald-950/20"
                  : "border-slate-800 bg-slate-900/60 hover:border-slate-700"
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <div className="font-semibold text-slate-100 text-sm">{lab.title}</div>
                <span
                  className={`px-2 py-0.5 rounded text-xs font-medium shrink-0 ${
                    lab.readiness === "ready"
                      ? "bg-emerald-500/20 text-emerald-300"
                      : lab.readiness === "partial"
                      ? "bg-amber-500/20 text-amber-300"
                      : "bg-slate-800 text-slate-400"
                  }`}
                >
                  {lab.readiness}
                </span>
              </div>
              <div className="text-xs text-slate-400 flex flex-wrap gap-x-4 gap-y-1">
                <span>Topics: {lab.topic_count}</span>
                <span>Nguồn gốc: {lab.provenance_status}</span>
              </div>
              {lab.active_snapshot && (
                <div className="text-[11px] font-mono text-slate-500 truncate">
                  {lab.active_snapshot.id} ({lab.active_snapshot.content_hash.slice(0, 8)})
                </div>
              )}
              <div className="pt-1 flex justify-end">
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    void handleGitPresetImport(lab.id as "lab01" | "lab02" | "lab03");
                  }}
                  disabled={!!busyMsg}
                  className="text-xs px-2.5 py-1 rounded border border-slate-700 hover:bg-slate-800 text-slate-300"
                >
                  Import {lab.id} từ Git
                </button>
              </div>
            </div>
          );
        })}
      </div>

      {showUpload && (
        <form onSubmit={handleMultipartUpload} className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
          <div className="font-semibold text-sm text-slate-200">Upload gói bài cho {selectedLab}</div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
            <div>
              <label className="block text-slate-400 mb-1">Đề bài (PDF/DOCX)</label>
              <input type="file" multiple accept=".pdf,.docx,.md,.txt" onChange={(e) => setSpecFiles(e.target.files)} className="text-slate-300 w-full" />
            </div>
            <div>
              <label className="block text-slate-400 mb-1">Hướng dẫn (tùy chọn)</label>
              <input type="file" multiple accept=".pdf,.docx,.md,.txt" onChange={(e) => setGuideFiles(e.target.files)} className="text-slate-300 w-full" />
            </div>
            <div>
              <label className="block text-slate-400 mb-1">Source ZIP (hoặc gói nộp lồng ZIP)</label>
              <input type="file" accept=".zip" onChange={(e) => setSourceZip(e.target.files?.[0] ?? null)} className="text-slate-300 w-full" />
            </div>
            <div>
              <label className="block text-slate-400 mb-1">Patch / Diff (tùy chọn)</label>
              <input type="file" accept=".patch,.diff,.txt" onChange={(e) => setPatchFile(e.target.files?.[0] ?? null)} className="text-slate-300 w-full" />
            </div>
            <div>
              <label className="block text-slate-400 mb-1">Baseline ZIP (tùy chọn)</label>
              <input type="file" accept=".zip" onChange={(e) => setBaselineZip(e.target.files?.[0] ?? null)} className="text-slate-300 w-full" />
            </div>
            <div className="space-y-1">
              <input
                type="text"
                value={selectedNestedSource}
                onChange={(e) => setSelectedNestedSource(e.target.value)}
                placeholder="Tên Source.zip nếu lồng nhiều ZIP"
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs"
              />
              <input
                type="text"
                value={selectedNestedPatch}
                onChange={(e) => setSelectedNestedPatch(e.target.value)}
                placeholder="Tên .patch nếu có nhiều patch"
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs"
              />
            </div>
          </div>
          <div className="flex gap-2">
            <button type="submit" disabled={!!busyMsg} className="px-4 py-1.5 rounded-lg bg-emerald-600 text-white text-sm font-medium">
              Bắt đầu Import
            </button>
            <button type="button" onClick={() => setShowUpload(false)} className="px-4 py-1.5 rounded-lg border border-slate-700 text-slate-300 text-sm">
              Đóng
            </button>
          </div>
        </form>
      )}

      {/* Warnings & Topics */}
      {currentLab?.warnings && currentLab.warnings.length > 0 && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200 space-y-1">
          {currentLab.warnings.map((w, i) => (
            <div key={i}>• {w}</div>
          ))}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        {topics.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setSelectedTopicId(t.id)}
            className={`px-3 py-1.5 rounded-lg border text-xs flex items-center gap-2 transition-colors ${
              selectedTopicId === t.id
                ? "border-emerald-500/60 bg-emerald-950/30 text-emerald-200"
                : "border-slate-800 bg-slate-900 text-slate-300 hover:border-slate-700"
            }`}
          >
            <span className="font-medium">{t.title}</span>
            <span className="text-slate-500">({t.eligible_categories.join(", ") || "chưa đủ dữ liệu"})</span>
          </button>
        ))}
        {currentLab?.active_snapshot && selectedTopicId && (
          <button
            type="button"
            onClick={() => void handleGenerateTopicWorkflow()}
            disabled={!!busyMsg}
            className="px-3 py-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 hover:bg-sky-500/25 text-sky-200 text-xs font-medium inline-flex items-center gap-1.5"
          >
            <GitBranch className="w-3.5 h-3.5" />
            Xem sơ đồ luồng ({selectedTopicId.split(":")[1]})
          </button>
        )}
      </div>

      {workflow && (
        <SafeMermaidDiagram workflow={workflow} onSelectEvidence={(ref) => void handleJumpToSourceRef(ref)} />
      )}

      {/* Explorer */}
      {currentLab?.active_snapshot && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <div className="lg:col-span-4 rounded-xl border border-slate-800 bg-slate-900/60 p-3 space-y-3 max-h-[560px] flex flex-col">
            <form onSubmit={handleSearch} className="flex gap-1.5">
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Tìm symbol, hàm, đề bài..."
                className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs"
              />
              <button type="submit" className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200">
                <Search className="w-3.5 h-3.5" />
              </button>
            </form>

            {searchMatches.length > 0 && (
              <div className="border-b border-slate-800 pb-2 space-y-1 max-h-40 overflow-y-auto">
                <div className="text-[11px] font-semibold text-emerald-400">Kết quả tìm kiếm ({searchMatches.length})</div>
                {searchMatches.map((m) => (
                  <button
                    key={m.evidence_id}
                    type="button"
                    onClick={() => {
                      const matchFile = files.find((f) => f.path === m.path && f.side === m.side);
                      if (matchFile) void handleSelectFile(matchFile);
                    }}
                    className="w-full text-left p-1.5 rounded hover:bg-slate-800 text-xs"
                  >
                    <div className="font-mono text-slate-200 truncate">{m.path} {m.symbol ? `· ${m.symbol}` : ""}</div>
                    <div className="text-[11px] text-slate-400 truncate">{m.snippet}</div>
                  </button>
                ))}
              </div>
            )}

            <div className="text-xs font-medium text-slate-400">Tệp trong snapshot ({files.length})</div>
            <div className="flex-1 overflow-y-auto space-y-1">
              {files.map((f) => {
                const active = selectedFile?.path === f.path && selectedFile?.side === f.side;
                return (
                  <button
                    key={`${f.side}:${f.path}`}
                    type="button"
                    onClick={() => void handleSelectFile(f)}
                    className={`w-full text-left px-2.5 py-1.5 rounded text-xs flex items-center justify-between gap-2 ${
                      active ? "bg-emerald-600/20 text-emerald-300" : "text-slate-300 hover:bg-slate-800"
                    }`}
                  >
                    <span className="font-mono truncate">{f.path}</span>
                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 shrink-0">
                      {f.change_type}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="lg:col-span-8">
            <MonacoCodeViewer
              source={sourceView}
              diffFile={diffView?.files[0] ?? null}
              provenanceNotice={diffView?.provenance_notice}
              mode={viewMode}
              onModeChange={setViewMode}
              highlightStart={highlightRange?.start}
              highlightEnd={highlightRange?.end}
              height="500px"
            />
          </div>
        </div>
      )}
    </div>
  );
}
