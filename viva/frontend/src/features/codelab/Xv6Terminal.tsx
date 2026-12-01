import { useEffect, useRef, useState } from "react";
import { AlertCircle, Eraser, Play, Send, Square, Terminal, Wrench } from "lucide-react";
import type { BuildDiagnostic } from "../../api/types";

interface Xv6TerminalProps {
  activeBottomTab: "terminal" | "build";
  onChangeBottomTab: (tab: "terminal" | "build") => void;
  terminalOutput: string;
  qemuStatus: "idle" | "building" | "running" | "stopped" | "error";
  buildOutput: string;
  diagnostics: BuildDiagnostic[];
  onStartQemu: () => void;
  onStopQemu: () => void;
  onSendTerminalData: (data: string) => void;
  onClearTerminal: () => void;
  onJumpDiagnostic: (path: string, line: number) => void;
}

export function Xv6Terminal({
  activeBottomTab,
  onChangeBottomTab,
  terminalOutput,
  qemuStatus,
  buildOutput,
  diagnostics,
  onStartQemu,
  onStopQemu,
  onSendTerminalData,
  onClearTerminal,
  onJumpDiagnostic,
}: Xv6TerminalProps) {
  const [cmdInput, setCmdInput] = useState("");
  const outputRef = useRef<HTMLPreElement | null>(null);

  useEffect(() => {
    if (outputRef.current) {
      outputRef.current.scrollTop = outputRef.current.scrollHeight;
    }
  }, [terminalOutput, activeBottomTab]);

  const handleSendLine = () => {
    if (qemuStatus !== "running") return;
    onSendTerminalData(cmdInput + "\r");
    setCmdInput("");
  };

  return (
    <div className="flex flex-col h-full bg-slate-950 border-t border-slate-800">
      {/* Drawer Header */}
      <div className="h-9 px-3 flex items-center justify-between bg-slate-900 border-b border-slate-800 shrink-0">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => onChangeBottomTab("terminal")}
            className={`px-2.5 py-1 rounded text-xs font-medium inline-flex items-center gap-1.5 ${
              activeBottomTab === "terminal"
                ? "bg-slate-800 text-emerald-300"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Terminal className="w-3.5 h-3.5" />
            <span>Terminal (make qemu)</span>
            <span
              className={`w-2 h-2 rounded-full ${
                qemuStatus === "running"
                  ? "bg-emerald-400"
                  : qemuStatus === "building"
                  ? "bg-amber-400 animate-pulse"
                  : "bg-slate-600"
              }`}
            />
          </button>

          <button
            type="button"
            onClick={() => onChangeBottomTab("build")}
            className={`px-2.5 py-1 rounded text-xs font-medium inline-flex items-center gap-1.5 ${
              activeBottomTab === "build"
                ? "bg-slate-800 text-sky-300"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Wrench className="w-3.5 h-3.5" />
            <span>Build Output</span>
            {diagnostics.length > 0 && (
              <span className="px-1.5 py-0.2 rounded-full bg-rose-500/20 text-rose-300 text-[10px] font-mono">
                {diagnostics.length}
              </span>
            )}
          </button>
        </div>

        <div className="flex items-center gap-1.5">
          {qemuStatus === "running" || qemuStatus === "building" ? (
            <>
              <button
                type="button"
                onClick={() => onSendTerminalData("\x10")}
                disabled={qemuStatus !== "running"}
                title="Gửi Ctrl+P (procdump trong xv6)"
                className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-[11px] font-mono text-slate-300 disabled:opacity-40"
              >
                Ctrl+P
              </button>
              <button
                type="button"
                onClick={onStopQemu}
                className="px-2.5 py-1 rounded bg-rose-600/80 hover:bg-rose-600 text-[11px] font-medium text-white inline-flex items-center gap-1"
              >
                <Square className="w-3 h-3" /> Stop QEMU
              </button>
            </>
          ) : (
            <button
              type="button"
              onClick={onStartQemu}
              className="px-2.5 py-1 rounded bg-emerald-600 hover:bg-emerald-500 text-[11px] font-medium text-white inline-flex items-center gap-1"
            >
              <Play className="w-3 h-3" /> Chạy make qemu
            </button>
          )}
          <button
            type="button"
            onClick={onClearTerminal}
            title="Xóa màn hình terminal"
            className="p-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-400 hover:text-slate-200"
          >
            <Eraser className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Drawer Content */}
      {activeBottomTab === "terminal" ? (
        <div className="flex-1 min-h-0 flex flex-col">
          <pre
            ref={outputRef}
            tabIndex={0}
            aria-label="Màn hình console QEMU xv6"
            onKeyDown={(e) => {
              if (qemuStatus !== "running") return;
              if (e.ctrlKey && e.key.toLowerCase() === "c") {
                e.preventDefault();
                onSendTerminalData("\x03");
              } else if (e.ctrlKey && e.key.toLowerCase() === "p") {
                e.preventDefault();
                onSendTerminalData("\x10");
              } else if (e.key === "Enter") {
                e.preventDefault();
                onSendTerminalData("\r");
              } else if (e.key === "Backspace") {
                e.preventDefault();
                onSendTerminalData("\x7f");
              } else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey) {
                e.preventDefault();
                onSendTerminalData(e.key);
              }
            }}
            className="flex-1 min-h-0 overflow-auto p-2.5 font-mono text-xs text-slate-200 whitespace-pre-wrap leading-relaxed focus:outline-none focus:ring-1 focus:ring-emerald-500/40"
          >
            {terminalOutput ||
              'Nhấn "Chạy make qemu" để biên dịch và mở shell xv6 tương tác ($ ).'}
          </pre>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleSendLine();
            }}
            className="px-2.5 py-1.5 border-t border-slate-800 bg-slate-900/70 flex items-center gap-2 shrink-0"
          >
            <span className="font-mono text-xs text-emerald-400 font-bold">$</span>
            <input
              type="text"
              value={cmdInput}
              onChange={(e) => setCmdInput(e.target.value)}
              disabled={qemuStatus !== "running"}
              placeholder={
                qemuStatus === "running"
                  ? "Nhập lệnh chạy trong xv6 shell (ví dụ: pingpong, ls, pstree)..."
                  : "Hãy khởi động make qemu trước để nhập lệnh..."
              }
              className="flex-1 bg-slate-950 border border-slate-800 rounded px-2.5 py-1 text-xs font-mono text-slate-100 disabled:opacity-50 focus:outline-none focus:border-emerald-500"
            />
            <button
              type="submit"
              disabled={qemuStatus !== "running"}
              className="px-3 py-1 rounded bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-xs font-medium text-white inline-flex items-center gap-1"
            >
              <Send className="w-3 h-3" /> Gửi
            </button>
          </form>
        </div>
      ) : (
        <div className="flex-1 min-h-0 overflow-auto p-3 space-y-2.5">
          {diagnostics.length > 0 && (
            <div className="space-y-1">
              <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                Chẩn đoán trình biên dịch (bấm để nhảy tới dòng lỗi)
              </div>
              {diagnostics.map((d, idx) => (
                <button
                  key={`${d.path}:${d.line}:${idx}`}
                  type="button"
                  onClick={() => onJumpDiagnostic(d.path, d.line)}
                  className="w-full text-left px-2.5 py-1.5 rounded border border-rose-500/30 bg-rose-950/20 hover:bg-rose-950/40 text-xs font-mono flex items-start gap-2"
                >
                  <AlertCircle className="w-3.5 h-3.5 text-rose-400 shrink-0 mt-0.5" />
                  <div>
                    <span className="text-rose-300 font-semibold">
                      {d.path}:{d.line}:{d.column}
                    </span>{" "}
                    <span className="text-slate-200">{d.message}</span>
                  </div>
                </button>
              ))}
            </div>
          )}
          <pre className="font-mono text-xs text-slate-300 whitespace-pre-wrap">
            {buildOutput || 'Nhấn "Build (make)" để kiểm tra biên dịch kernel & user programs.'}
          </pre>
        </div>
      )}
    </div>
  );
}
