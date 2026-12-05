import { useMemo } from "react";

interface QuestionTextViewProps {
  text: string;
  className?: string;
}

type Segment =
  | { kind: "text"; content: string }
  | { kind: "code"; lang: string; content: string };

const FENCE_RE = /```([a-zA-Z0-9_-]*)\r?\n([\s\S]*?)```/g;

export function QuestionTextView({ text, className = "text-sm text-slate-100 leading-relaxed" }: QuestionTextViewProps) {
  const segments = useMemo<Segment[]>(() => {
    const out: Segment[] = [];
    let last = 0;
    FENCE_RE.lastIndex = 0;
    let m: RegExpExecArray | null;
    while ((m = FENCE_RE.exec(text)) !== null) {
      if (m.index > last) {
        out.push({ kind: "text", content: text.slice(last, m.index).trimEnd() });
      }
      out.push({
        kind: "code",
        lang: (m[1] || "c").toLowerCase(),
        content: m[2].replace(/\r?\n$/, ""),
      });
      last = FENCE_RE.lastIndex;
    }
    if (last < text.length) {
      out.push({ kind: "text", content: text.slice(last).trimStart() });
    }
    if (out.length === 0) {
      out.push({ kind: "text", content: text });
    }
    return out;
  }, [text]);

  return (
    <div className={`space-y-2.5 ${className}`}>
      {segments.map((seg, idx) =>
        seg.kind === "text" ? (
          seg.content ? (
            <div key={idx} className="whitespace-pre-wrap">
              {seg.content}
            </div>
          ) : null
        ) : (
          <pre
            key={idx}
            className="rounded-lg border border-slate-700/80 bg-slate-950 p-3 text-xs font-mono text-slate-200 overflow-x-auto leading-relaxed"
          >
            {seg.content.split("\n").map((line, lineIdx) => {
              const isBlank = line.includes("___") || line.includes("ĐIỀN");
              return (
                <div
                  key={lineIdx}
                  className={isBlank ? "bg-amber-500/15 text-amber-200 px-1.5 -mx-1.5 rounded font-semibold" : ""}
                >
                  {line || " "}
                </div>
              );
            })}
          </pre>
        )
      )}
    </div>
  );
}
