import { FileCode2, GitCommit, HelpCircle, PlusCircle, Trash2 } from "lucide-react";
import type { ChangeType, ProvenanceStatus, SourceRef } from "../api/types";

interface EvidenceChipProps {
  sourceRef: SourceRef;
  onClick?: (ref: SourceRef) => void;
}

const CHANGE_BADGE: Record<ChangeType, { label: string; cls: string }> = {
  added: { label: "+ Thêm", cls: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300" },
  modified: { label: "~ Sửa", cls: "border-sky-500/40 bg-sky-500/15 text-sky-300" },
  removed: { label: "- Xóa (baseline)", cls: "border-rose-500/40 bg-rose-500/15 text-rose-300" },
  unchanged: { label: "= Gốc", cls: "border-slate-600 bg-slate-800 text-slate-300" },
};

const PROVENANCE_LABEL: Record<ProvenanceStatus, string> = {
  verified_baseline: "Verified baseline",
  patch_supported: "Theo patch",
  unknown: "Chưa rõ nguồn gốc",
};

export function ProvenanceBadge({
  changeType,
  provenanceStatus,
}: {
  changeType: ChangeType;
  provenanceStatus: ProvenanceStatus;
}) {
  const c = CHANGE_BADGE[changeType];
  const Icon =
    changeType === "added"
      ? PlusCircle
      : changeType === "removed"
      ? Trash2
      : provenanceStatus === "unknown"
      ? HelpCircle
      : GitCommit;
  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border text-[11px] font-medium ${c.cls}`}>
      <Icon className="w-3 h-3 shrink-0" />
      <span>{c.label}</span>
      <span className="text-slate-400">· {PROVENANCE_LABEL[provenanceStatus]}</span>
    </span>
  );
}

export function EvidenceChip({ sourceRef, onClick }: EvidenceChipProps) {
  const lineRange =
    sourceRef.start_line === sourceRef.end_line
      ? `L${sourceRef.start_line}`
      : `L${sourceRef.start_line}-${sourceRef.end_line}`;

  return (
    <button
      type="button"
      onClick={() => onClick?.(sourceRef)}
      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-slate-700 bg-slate-900 hover:border-emerald-500/50 hover:bg-slate-800 text-xs text-slate-200 transition-colors"
      title={`Mở ${sourceRef.path} (${sourceRef.side}) dòng ${sourceRef.start_line}-${sourceRef.end_line} [${PROVENANCE_LABEL[sourceRef.provenance_status]}]`}
    >
      <FileCode2 className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
      <span className="font-mono">
        {sourceRef.path}:{lineRange}
      </span>
      {sourceRef.symbol && <span className="text-sky-300">({sourceRef.symbol})</span>}
      <span className="text-[10px] text-slate-400">
        [{sourceRef.side === "baseline" ? "baseline" : sourceRef.change_type}]
      </span>
    </button>
  );
}
