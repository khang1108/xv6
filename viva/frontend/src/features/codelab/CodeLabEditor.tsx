import { useEffect, useRef, useState } from "react";
import { DiffEditor, Editor } from "@monaco-editor/react";
import * as monaco from "monaco-editor";
import { FileText, GitCompare, RotateCcw, Save, X } from "lucide-react";
import {
  detectLanguage,
  ensureLocalMonacoConfigured,
  isJsdomEnv,
} from "../../components/monacoSetup";

export interface OpenEditorTab {
  path: string;
  content: string;
  savedContent: string;
  baselineContent: string | null;
  status: "unchanged" | "modified" | "added";
}

interface CodeLabEditorProps {
  tabs: OpenEditorTab[];
  activePath: string | null;
  jumpTarget: { path: string; line: number; seq: number } | null;
  onSelectTab: (path: string) => void;
  onCloseTab: (path: string) => void;
  onChangeContent: (path: string, newContent: string) => void;
  onSaveFile: (path: string) => Promise<void>;
  onRevertFile: (path: string) => Promise<void>;
}

export function CodeLabEditor({
  tabs,
  activePath,
  jumpTarget,
  onSelectTab,
  onCloseTab,
  onChangeContent,
  onSaveFile,
  onRevertFile,
}: CodeLabEditorProps) {
  const isJsdom = isJsdomEnv();
  if (!isJsdom) {
    ensureLocalMonacoConfigured();
  }

  const editorRef = useRef<monaco.editor.IStandaloneCodeEditor | null>(null);
  const activePathRef = useRef<string | null>(activePath);
  const onSaveRef = useRef(onSaveFile);
  activePathRef.current = activePath;
  onSaveRef.current = onSaveFile;
  const [diffMode, setDiffMode] = useState(false);
  const [rawTextMode, setRawTextMode] = useState(false);

  const activeTab = tabs.find((t) => t.path === activePath) ?? null;
  const activeDirty = activeTab ? activeTab.content !== activeTab.savedContent : false;
  const lang = detectLanguage(activeTab?.path);

  useEffect(() => {
    setDiffMode(false);
  }, [activePath]);

  useEffect(() => {
    if (!jumpTarget || !activeTab || jumpTarget.path !== activeTab.path) return;
    const ed = editorRef.current;
    if (ed && jumpTarget.line > 0) {
      ed.revealLineInCenter(jumpTarget.line);
      ed.setPosition({ lineNumber: jumpTarget.line, column: 1 });
      ed.focus();
    }
  }, [jumpTarget, activeTab]);

  return (
    <div className="flex flex-col flex-1 min-h-0 bg-slate-950">
      {/* Tabs bar */}
      <div className="flex items-center justify-between border-b border-slate-800 bg-slate-900/90 min-h-[36px] overflow-x-auto shrink-0">
        <div className="flex items-center min-w-0 overflow-x-auto">
          {tabs.map((tab) => {
            const isActive = tab.path === activePath;
            const dirty = tab.content !== tab.savedContent;
            const name = tab.path.includes("/") ? tab.path.split("/").pop() : tab.path;
            return (
              <div
                key={tab.path}
                onClick={() => onSelectTab(tab.path)}
                className={`group flex items-center gap-1.5 px-3 py-1.5 text-xs font-mono border-r border-slate-800 cursor-pointer shrink-0 ${
                  isActive
                    ? "bg-slate-950 text-slate-100 border-t-2 border-t-emerald-500"
                    : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-200 border-t-2 border-t-transparent"
                }`}
                title={tab.path}
              >
                <span
                  className={
                    tab.status === "added"
                      ? "text-emerald-300"
                      : tab.status === "modified"
                      ? "text-amber-200"
                      : ""
                  }
                >
                  {name}
                </span>
                {dirty && <span className="text-amber-400 text-[10px]" title="Chưa lưu">●</span>}
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    onCloseTab(tab.path);
                  }}
                  aria-label={`Đóng tab ${tab.path}`}
                  className="p-0.5 rounded hover:bg-slate-700 text-slate-500 hover:text-slate-100"
                >
                  <X className="w-3 h-3" />
                </button>
              </div>
            );
          })}
          {tabs.length === 0 && (
            <span className="px-3 text-xs text-slate-500">Chọn một tệp từ Explorer để bắt đầu code</span>
          )}
        </div>

        {activeTab && (
          <div className="flex items-center gap-1.5 px-2 shrink-0">
            {!isJsdom && (
              <button
                type="button"
                onClick={() => {
                  setDiffMode(false);
                  setRawTextMode((v) => !v);
                }}
                aria-label="Chế độ Text thuần"
                className={`px-2 py-1 rounded text-[11px] inline-flex items-center gap-1 ${
                  rawTextMode && !diffMode
                    ? "bg-sky-600 text-white"
                    : "bg-slate-800 text-slate-300 hover:bg-slate-700"
                }`}
              >
                <FileText className="w-3 h-3" /> Text thuần
              </button>
            )}
            {activeTab.baselineContent !== null && (
              <button
                type="button"
                onClick={() => setDiffMode((v) => !v)}
                className={`px-2 py-1 rounded text-[11px] inline-flex items-center gap-1 ${
                  diffMode ? "bg-indigo-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
                }`}
              >
                <GitCompare className="w-3 h-3" /> Diff gốc
              </button>
            )}
            {activeTab.status === "modified" && (
              <button
                type="button"
                onClick={() => void onRevertFile(activeTab.path)}
                title="Khôi phục tệp này về bản gốc"
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-[11px] text-amber-300 inline-flex items-center gap-1"
              >
                <RotateCcw className="w-3 h-3" /> Hoàn tác
              </button>
            )}
            <button
              type="button"
              disabled={!activeDirty}
              onClick={() => void onSaveFile(activeTab.path)}
              className="px-2.5 py-1 rounded bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-[11px] text-white font-medium inline-flex items-center gap-1"
            >
              <Save className="w-3 h-3" /> Lưu
            </button>
          </div>
        )}
      </div>

      {/* Editor surface */}
      <div className="flex-1 min-h-0 relative">
        {!activeTab ? (
          <div className="h-full flex items-center justify-center text-xs text-slate-500 p-6 text-center">
            Mở một tệp từ thanh Explorer bên trái (hoặc bấm nút "Tạo khung" nếu bài yêu cầu file mới).
          </div>
        ) : diffMode && activeTab.baselineContent !== null && !isJsdom ? (
          <DiffEditor
            height="100%"
            theme="vs-dark"
            language={lang}
            original={activeTab.baselineContent}
            modified={activeTab.content}
            options={{
              readOnly: true,
              renderSideBySide: true,
              minimap: { enabled: false },
              scrollBeyondLastLine: false,
              fontSize: 13,
            }}
          />
        ) : isJsdom || rawTextMode ? (
          <textarea
            aria-label={`Trình soạn thảo ${activeTab.path}`}
            value={activeTab.content}
            onChange={(e) => onChangeContent(activeTab.path, e.target.value)}
            onKeyDown={(e) => {
              if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
                e.preventDefault();
                void onSaveFile(activeTab.path);
              }
              if (e.key === "Tab") {
                e.preventDefault();
                const el = e.currentTarget;
                const start = el.selectionStart;
                const end = el.selectionEnd;
                const insert = lang === "makefile" ? "\t" : "  ";
                const updated =
                  activeTab.content.slice(0, start) + insert + activeTab.content.slice(end);
                onChangeContent(activeTab.path, updated);
                requestAnimationFrame(() => {
                  el.selectionStart = el.selectionEnd = start + insert.length;
                });
              }
            }}
            className="w-full h-full bg-slate-950 text-slate-100 font-mono text-xs p-3 focus:outline-none resize-none"
          />
        ) : (
          <Editor
            height="100%"
            theme="vs-dark"
            path={activeTab.path}
            language={lang}
            value={activeTab.content}
            onChange={(val) => onChangeContent(activeTab.path, val ?? "")}
            onMount={(editor) => {
              editorRef.current = editor;
              editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => {
                if (activePathRef.current) {
                  void onSaveRef.current(activePathRef.current);
                }
              });
            }}
            options={{
              readOnly: false,
              automaticLayout: true,
              minimap: { enabled: false },
              scrollBeyondLastLine: false,
              fontSize: 13,
              tabSize: lang === "makefile" ? 8 : 2,
              insertSpaces: lang !== "makefile",
              detectIndentation: false,
            }}
          />
        )}
      </div>
    </div>
  );
}
