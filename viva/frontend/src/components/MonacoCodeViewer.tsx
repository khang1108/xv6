import { useEffect, useMemo, useRef, useState } from "react";
import { DiffEditor, Editor, loader } from "@monaco-editor/react";
import * as monaco from "monaco-editor";
import editorWorker from "monaco-editor/esm/vs/editor/editor.worker?worker";
import { AlertTriangle, FileCode2, GitCompare } from "lucide-react";
import type { DiffFileView, SourceResponse } from "../api/types";
import { ProvenanceBadge } from "./EvidenceChip";

let monacoConfigured = false;
function ensureLocalMonacoConfigured() {
  if (monacoConfigured || typeof window === "undefined") return;
  if (typeof navigator !== "undefined" && navigator.userAgent.toLowerCase().includes("jsdom")) return;
  const g = self as unknown as { MonacoEnvironment?: { getWorker: () => Worker } };
  if (!g.MonacoEnvironment) {
    g.MonacoEnvironment = {
      getWorker() {
        return new editorWorker();
      },
    };
  }
  loader.config({ monaco });
  monacoConfigured = true;
}

interface MonacoCodeViewerProps {
  source: SourceResponse | null;
  diffFile: DiffFileView | null;
  provenanceNotice?: string;
  mode: "source" | "diff";
  onModeChange?: (mode: "source" | "diff") => void;
  highlightStart?: number | null;
  highlightEnd?: number | null;
  height?: string;
}

function detectLanguage(path: string | undefined): string {
  if (!path) return "plaintext";
  const low = path.toLowerCase();
  if (low.endsWith(".c") || low.endsWith(".h")) return "c";
  if (low.endsWith(".py")) return "python";
  if (low.endsWith(".pl")) return "perl";
  if (low.endsWith(".sh")) return "shell";
  if (low.endsWith("makefile")) return "makefile";
  return "plaintext";
}

export function MonacoCodeViewer({
  source,
  diffFile,
  provenanceNotice,
  mode,
  onModeChange,
  highlightStart,
  highlightEnd,
  height = "460px",
}: MonacoCodeViewerProps) {
  const isJsdom =
    typeof navigator !== "undefined" && navigator.userAgent.toLowerCase().includes("jsdom");
  if (!isJsdom) {
    ensureLocalMonacoConfigured();
  }

  const editorRef = useRef<monaco.editor.IStandaloneCodeEditor | null>(null);
  const decorationsRef = useRef<monaco.editor.IEditorDecorationsCollection | null>(null);
  const [monacoError, setMonacoError] = useState(false);

  const codeText = useMemo(() => {
    if (!source) return "";
    return source.lines.map((l) => l.text).join("\n");
  }, [source]);

  const lang = detectLanguage(source?.path ?? diffFile?.path);

  // Apply line highlights & scroll when highlightStart/source changes
  useEffect(() => {
    const ed = editorRef.current;
    if (!ed || !source || mode !== "source") return;

    const offset = Math.max(0, source.start_line - 1);
    const decs: monaco.editor.IModelDeltaDecoration[] = [];

    // Highlight changed/added lines subtly
    for (const ln of source.lines) {
      if (ln.change_type === "added" || ln.change_type === "modified" || ln.change_type === "removed") {
        const rel = ln.line_no - offset;
        decs.push({
          range: new monaco.Range(rel, 1, rel, 1),
          options: {
            isWholeLine: true,
            className: ln.change_type === "removed" ? "bg-rose-500/15" : "bg-emerald-500/10",
          },
        });
      }
    }

    if (highlightStart && highlightStart >= source.start_line) {
      const sRel = highlightStart - offset;
      const eRel = Math.max(sRel, (highlightEnd ?? highlightStart) - offset);
      decs.push({
        range: new monaco.Range(sRel, 1, eRel, 1),
        options: {
          isWholeLine: true,
          className: "bg-amber-400/25 border-l-2 border-amber-400",
        },
      });
      ed.revealLineInCenter(sRel);
    }

    if (decorationsRef.current) {
      decorationsRef.current.set(decs);
    } else {
      decorationsRef.current = ed.createDecorationsCollection(decs);
    }
  }, [source, mode, highlightStart, highlightEnd]);

  const activeProv = source?.provenance_status ?? diffFile?.provenance_status ?? "unknown";
  const activeChange = source?.change_type ?? diffFile?.change_type ?? "unchanged";

  return (
    <div className="flex flex-col border border-slate-800 rounded-xl bg-slate-950 overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 bg-slate-900/90 border-b border-slate-800">
        <div className="flex items-center gap-2 min-w-0">
          <span className="font-mono text-xs text-slate-100 truncate">
            {source ? `${source.path} (${source.side})` : diffFile ? diffFile.path : "Chưa chọn tệp"}
          </span>
          {(source || diffFile) && (
            <ProvenanceBadge changeType={activeChange} provenanceStatus={activeProv} />
          )}
        </div>

        {onModeChange && (
          <div className="flex gap-1 shrink-0">
            <button
              type="button"
              onClick={() => onModeChange("source")}
              className={`px-2.5 py-1 rounded text-xs inline-flex items-center gap-1 ${
                mode === "source" ? "bg-emerald-600 text-white" : "bg-slate-800 text-slate-300"
              }`}
            >
              <FileCode2 className="w-3.5 h-3.5" /> Source
            </button>
            <button
              type="button"
              onClick={() => onModeChange("diff")}
              className={`px-2.5 py-1 rounded text-xs inline-flex items-center gap-1 ${
                mode === "diff" ? "bg-emerald-600 text-white" : "bg-slate-800 text-slate-300"
              }`}
            >
              <GitCompare className="w-3.5 h-3.5" /> Diff
            </button>
          </div>
        )}
      </div>

      {activeProv === "unknown" && (source || diffFile) && (
        <div className="px-3 py-1.5 bg-amber-500/10 border-b border-amber-500/20 text-[11px] text-amber-200 flex items-center gap-1.5">
          <AlertTriangle className="w-3.5 h-3.5 text-amber-400 shrink-0" />
          <span>
            Chưa rõ nguồn gốc (thiếu baseline gốc hoặc không nằm trong patch khớp); không khẳng định code này chưa thay đổi.
          </span>
        </div>
      )}

      {mode === "diff" && provenanceNotice && (
        <div className="px-3 py-1.5 bg-slate-900/70 border-b border-slate-800 text-[11px] text-slate-400">
          {provenanceNotice}
        </div>
      )}

      <div style={{ height }} className="w-full overflow-auto">
        {mode === "source" && source ? (
          isJsdom || monacoError ? (
            <pre className="p-3 text-xs font-mono text-slate-200 leading-relaxed">
              {source.lines.map((ln) => {
                const isHl =
                  highlightStart != null &&
                  ln.line_no >= highlightStart &&
                  ln.line_no <= (highlightEnd ?? highlightStart);
                return (
                  <div
                    key={ln.line_no}
                    className={`flex gap-3 px-1 ${
                      isHl
                        ? "bg-amber-400/25 text-amber-100"
                        : ln.change_type !== "unchanged"
                        ? "bg-emerald-500/10 text-emerald-200"
                        : ""
                    }`}
                  >
                    <span className="w-10 text-right text-slate-500 select-none shrink-0">{ln.line_no}</span>
                    <span>{ln.text}</span>
                  </div>
                );
              })}
            </pre>
          ) : (
            <Editor
              height={height}
              theme="vs-dark"
              language={lang}
              value={codeText}
              onMount={(editor) => {
                editorRef.current = editor;
              }}
              onValidate={() => setMonacoError(false)}
              options={{
                readOnly: true,
                domReadOnly: true,
                minimap: { enabled: false },
                scrollBeyondLastLine: false,
                fontSize: 12,
                lineNumbers: (n) => String((source.start_line - 1) + n),
              }}
            />
          )
        ) : mode === "diff" && diffFile ? (
          diffFile.has_baseline && !isJsdom && !monacoError ? (
            <DiffEditor
              height={height}
              theme="vs-dark"
              language={lang}
              original={diffFile.baseline_text ?? ""}
              modified={diffFile.current_text ?? ""}
              options={{
                readOnly: true,
                renderSideBySide: true,
                minimap: { enabled: false },
                scrollBeyondLastLine: false,
                fontSize: 12,
              }}
            />
          ) : (
            <div className="p-3 space-y-3 font-mono text-xs">
              {diffFile.hunks.length > 0 ? (
                diffFile.hunks.map((h) => (
                  <div key={h.id} className="rounded-lg border border-slate-800 bg-slate-900 p-2.5">
                    <div className="text-[11px] text-slate-400 mb-1.5">
                      {h.old_path} (-{h.old_start},{h.old_count}) → {h.new_path} (+{h.new_start},{h.new_count}) · {h.validation_status}
                    </div>
                    <pre className="whitespace-pre-wrap text-slate-200">{h.text}</pre>
                  </div>
                ))
              ) : (
                <div className="text-slate-400">Không có diff hunk cho tệp này.</div>
              )}
            </div>
          )
        ) : (
          <div className="p-6 text-xs text-slate-500">Chọn tệp hoặc tham chiếu nguồn để xem mã nguồn.</div>
        )}
      </div>
    </div>
  );
}
