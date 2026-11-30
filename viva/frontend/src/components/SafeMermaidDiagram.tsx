import { useEffect, useId, useRef, useState } from "react";
import mermaid from "mermaid";
import { AlertCircle, Eye, ListTree } from "lucide-react";
import type { SourceRef, WorkflowResponse } from "../api/types";
import { EvidenceChip } from "./EvidenceChip";

let mermaidInitialized = false;
function ensureMermaidStrict() {
  if (mermaidInitialized) return;
  mermaid.initialize({
    startOnLoad: false,
    securityLevel: "strict",
    theme: "dark",
    flowchart: { htmlLabels: false, useMaxWidth: true },
    sequence: { useMaxWidth: true },
  });
  mermaidInitialized = true;
}

interface SafeMermaidDiagramProps {
  workflow: WorkflowResponse;
  onSelectEvidence?: (ref: SourceRef) => void;
}

export function SafeMermaidDiagram({ workflow, onSelectEvidence }: SafeMermaidDiagramProps) {
  const reactId = useId().replace(/[^A-Za-z0-9_]/g, "");
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [renderFailed, setRenderFailed] = useState(false);
  const [showTextFallback, setShowTextFallback] = useState(false);

  const isJsdom =
    typeof navigator !== "undefined" && navigator.userAgent.toLowerCase().includes("jsdom");

  useEffect(() => {
    if (isJsdom || showTextFallback) return;
    let cancelled = false;
    setRenderFailed(false);

    async function renderGraph() {
      try {
        ensureMermaidStrict();
        const { svg } = await mermaid.render(`mmd_${reactId}`, workflow.mermaid_code);
        if (cancelled || !containerRef.current) return;
        containerRef.current.innerHTML = svg;

        // Wire React-safe click listeners on SVG nodes matching validated workflow nodes
        const svgEl = containerRef.current.querySelector("svg");
        if (svgEl) {
          svgEl.style.maxWidth = "100%";
          svgEl.style.height = "auto";
          const nodeEls = svgEl.querySelectorAll("g.node");
          nodeEls.forEach((el) => {
            const rawId = el.getAttribute("id") || "";
            const matched = workflow.nodes.find(
              (n) => rawId === n.id || rawId.includes(`-${n.id}-`) || rawId.endsWith(`-${n.id}`)
            );
            if (matched && matched.evidence_refs.length > 0 && onSelectEvidence) {
              (el as HTMLElement).style.cursor = "pointer";
              el.addEventListener("click", () => {
                onSelectEvidence(matched.evidence_refs[0]);
              });
            }
          });
        }
      } catch {
        if (!cancelled) {
          setRenderFailed(true);
        }
      }
    }

    void renderGraph();
    return () => {
      cancelled = true;
    };
  }, [workflow, reactId, isJsdom, showTextFallback, onSelectEvidence]);

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="text-sm font-semibold text-slate-100">{workflow.title}</div>
          <div className="text-[11px] text-sky-300 mt-0.5">{workflow.static_analysis_notice}</div>
        </div>
        <button
          type="button"
          onClick={() => setShowTextFallback((v) => !v)}
          className="px-2.5 py-1 rounded border border-slate-700 bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 inline-flex items-center gap-1.5"
        >
          {showTextFallback ? (
            <>
              <Eye className="w-3.5 h-3.5" /> Hiện sơ đồ
            </>
          ) : (
            <>
              <ListTree className="w-3.5 h-3.5" /> Xem dạng chữ
            </>
          )}
        </button>
      </div>

      {!isJsdom && !showTextFallback && !renderFailed ? (
        <div
          ref={containerRef}
          className="rounded-lg border border-slate-800 bg-slate-950 p-3 overflow-x-auto"
        />
      ) : (
        <div className="rounded-lg border border-slate-800 bg-slate-950 p-3 space-y-2 text-xs">
          {renderFailed && (
            <div className="flex items-center gap-1.5 text-amber-300 mb-2">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>Không thể vẽ SVG, hiển thị luồng xử lý dạng văn bản an toàn:</span>
            </div>
          )}
          {workflow.textual_steps.map((step, i) => (
            <div key={i} className="text-slate-200 font-mono">
              {i + 1}. {step}
            </div>
          ))}
        </div>
      )}

      {/* Node evidence chips for quick jump */}
      {workflow.nodes.some((n) => n.evidence_refs.length > 0) && (
        <div className="flex flex-wrap gap-1.5 pt-1">
          {workflow.nodes.map((n) =>
            n.evidence_refs[0] ? (
              <EvidenceChip
                key={n.id}
                sourceRef={n.evidence_refs[0]}
                onClick={onSelectEvidence}
              />
            ) : null
          )}
        </div>
      )}

      {workflow.assumptions.length > 0 && (
        <div className="text-[11px] text-amber-200/90 bg-amber-500/10 border border-amber-500/20 rounded-lg p-2.5 space-y-1">
          <div className="font-semibold">Giả định / suy luận tĩnh:</div>
          {workflow.assumptions.map((a, idx) => (
            <div key={idx}>• {a}</div>
          ))}
        </div>
      )}
    </div>
  );
}
