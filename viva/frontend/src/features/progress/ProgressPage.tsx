import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  CircleDashed,
  Clock,
  Eye,
  History,
  Loader2,
  TrendingUp,
} from "lucide-react";
import { ApiClientError, api } from "../../api/client";
import type {
  HistoryListResponse,
  MasteryLevel,
  ProgressView,
  ReviewView,
  SkillCell,
  SkillName,
  SourceRef,
  SourceResponse,
} from "../../api/types";
import { EvidenceChip } from "../../components/EvidenceChip";
import { MonacoCodeViewer } from "../../components/MonacoCodeViewer";
import { QuestionTextView } from "../../components/QuestionTextView";

interface ProgressPageProps {
  onPracticeTopics: (labIds: ("lab01" | "lab02" | "lab03")[], topicIds: string[]) => void;
}

const LEVEL_BADGE: Record<
  MasteryLevel,
  { label: string; cls: string; icon: typeof CheckCircle2 }
> = {
  unpracticed: {
    label: "Chưa luyện",
    cls: "border-slate-700 bg-slate-900 text-slate-400",
    icon: CircleDashed,
  },
  needs_review: {
    label: "Cần ôn lại",
    cls: "border-rose-500/40 bg-rose-500/15 text-rose-300",
    icon: AlertCircle,
  },
  developing: {
    label: "Đang nắm",
    cls: "border-amber-500/40 bg-amber-500/15 text-amber-200",
    icon: TrendingUp,
  },
  solid: {
    label: "Vững",
    cls: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
    icon: CheckCircle2,
  },
};

const SKILL_LABELS: Record<SkillName, string> = {
  theory: "Theory",
  implementation: "Implementation",
  workflow: "Workflow",
  scenario: "Scenario",
};

export function ProgressPage({ onPracticeTopics }: ProgressPageProps) {
  const [labFilter, setLabFilter] = useState<string>("");
  const [modeFilter, setModeFilter] = useState<string>("");
  const [progress, setProgress] = useState<ProgressView | null>(null);
  const [history, setHistory] = useState<HistoryListResponse | null>(null);
  const [selectedReview, setSelectedReview] = useState<ReviewView | null>(null);
  const [histSource, setHistSource] = useState<SourceResponse | null>(null);
  const [histHighlight, setHistHighlight] = useState<{ start: number; end: number } | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [p, h] = await Promise.all([
        api.getProgress(labFilter || undefined),
        api.listHistory({ mode: modeFilter || undefined, lab_id: labFilter || undefined }),
      ]);
      setProgress(p);
      setHistory(h);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không tải được tiến độ.");
    } finally {
      setLoading(false);
    }
  }, [labFilter, modeFilter]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleOpenHistoryDetail = async (sessionId: string) => {
    setErrorMsg(null);
    setHistSource(null);
    setHistHighlight(null);
    try {
      const rev = await api.getHistoryReview(sessionId);
      setSelectedReview(rev);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không mở được chi tiết phiên học.");
    }
  };

  const handleJumpHistoricalRef = async (ref: SourceRef, labId: string) => {
    try {
      const src = await api.getSource(labId, ref.path, {
        snapshotId: ref.snapshot_id,
        side: ref.side,
      });
      setHistSource(src);
      setHistHighlight({ start: ref.start_line, end: ref.end_line });
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không tải được source lịch sử.");
    }
  };

  const renderCell = (cell: SkillCell) => {
    if (!cell.eligible) {
      return <span className="text-[11px] text-slate-600">Chưa có dữ liệu</span>;
    }
    const cfg = LEVEL_BADGE[cell.level];
    const Icon = cfg.icon;
    return (
      <div className="space-y-1">
        <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border text-[11px] font-medium ${cfg.cls}`}>
          <Icon className="w-3 h-3 shrink-0" />
          <span>{cfg.label}</span>
        </span>
        {(cell.independent_count > 0 || cell.assisted_count > 0) && (
          <div className="text-[10px] text-slate-400 font-mono">
            Độc lập: {cell.independent_count} · Hỗ trợ: {cell.assisted_count}
          </div>
        )}
      </div>
    );
  };

  const weakTopicIds =
    progress?.rows
      .filter((r) =>
        Object.values(r.cells).some(
          (c) => c.eligible && (c.level === "needs_review" || c.level === "unpracticed")
        )
      )
      .map((r) => r.topic_id) ?? [];

  return (
    <div className="p-6 max-w-7xl mx-auto w-full space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-100">Progress — Độ phủ & Lịch sử học</h1>
          <p className="text-sm text-slate-400 mt-1">
            Ước lượng hỗ trợ ôn tập dựa trên lịch sử trả lời độc lập và có trợ giúp (chỉ áp dụng cho snapshot hiện tại của mỗi lab).
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={labFilter}
            onChange={(e) => setLabFilter(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-sm text-slate-200"
          >
            <option value="">Tất cả 3 labs</option>
            <option value="lab01">Lab 01</option>
            <option value="lab02">Lab 02</option>
            <option value="lab03">Lab 03</option>
          </select>
          {weakTopicIds.length > 0 && (
            <button
              type="button"
              onClick={() => {
                const labIds = Array.from(
                  new Set(weakTopicIds.map((t) => t.split(":")[0]))
                ) as ("lab01" | "lab02" | "lab03")[];
                onPracticeTopics(labIds, weakTopicIds.slice(0, 6));
              }}
              className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-medium inline-flex items-center gap-1.5"
            >
              Ôn điểm yếu / chưa luyện <ArrowRight className="w-4 h-4" />
            </button>
          )}
        </div>
      </div>

      {errorMsg && (
        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-200">
          {errorMsg}
        </div>
      )}

      {loading ? (
        <div className="flex items-center gap-2 text-slate-400 text-sm">
          <Loader2 className="w-4 h-4 animate-spin" /> Đang tải dữ liệu tiến độ...
        </div>
      ) : (
        <>
          {progress && (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
                <div className="text-xs text-slate-400">Độ phủ đã luyện (Coverage)</div>
                <div className="text-2xl font-bold text-slate-100 mt-1 font-mono">
                  {progress.coverage.practiced_cells} / {progress.coverage.eligible_cells}
                </div>
                <div className="text-xs text-slate-500 mt-1">ô chủ đề × kỹ năng hợp lệ</div>
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
                <div className="text-xs text-slate-400">Kỹ năng đã vững (Solid)</div>
                <div className="text-2xl font-bold text-emerald-400 mt-1 font-mono">
                  {progress.rows.reduce(
                    (acc, r) =>
                      acc + Object.values(r.cells).filter((c) => c.level === "solid").length,
                    0
                  )}
                </div>
                <div className="text-xs text-slate-500 mt-1">tối thiểu 2 biến thể đúng độc lập</div>
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
                <div className="text-xs text-slate-400">Cần ôn lại (Needs Review)</div>
                <div className="text-2xl font-bold text-rose-400 mt-1 font-mono">
                  {progress.rows.reduce(
                    (acc, r) =>
                      acc + Object.values(r.cells).filter((c) => c.level === "needs_review").length,
                    0
                  )}
                </div>
                <div className="text-xs text-slate-500 mt-1">ưu tiên luyện trong phiên adaptive</div>
              </div>
            </div>
          )}

          {/* 12 x 4 Skill Matrix */}
          {progress && (
            <div className="rounded-xl border border-slate-800 bg-slate-900/60 overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-800 bg-slate-950/60 text-slate-400">
                    <th className="p-3 font-medium">Chủ đề (12 topics)</th>
                    {(["theory", "implementation", "workflow", "scenario"] as SkillName[]).map(
                      (sk) => (
                        <th key={sk} className="p-3 font-medium">
                          {SKILL_LABELS[sk]}
                        </th>
                      )
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80">
                  {progress.rows.map((row) => (
                    <tr key={row.topic_id} className="hover:bg-slate-800/30">
                      <td className="p-3">
                        <div className="font-medium text-slate-200">{row.title}</div>
                        <div className="text-[11px] font-mono text-slate-500">{row.topic_id}</div>
                      </td>
                      {(["theory", "implementation", "workflow", "scenario"] as SkillName[]).map(
                        (sk) => (
                          <td key={sk} className="p-3 align-top">
                            {renderCell(row.cells[sk])}
                          </td>
                        )
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {/* Session History */}
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-base font-semibold text-slate-100 flex items-center gap-2">
                <History className="w-4 h-4 text-emerald-400" /> Lịch sử phiên luyện tập
              </h2>
              <select
                value={modeFilter}
                onChange={(e) => setModeFilter(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-200"
              >
                <option value="">Tất cả chế độ</option>
                <option value="practice">Practice</option>
                <option value="mock">Mock Viva</option>
              </select>
            </div>

            {!history || history.items.length === 0 ? (
              <div className="text-xs text-slate-500">Chưa có phiên luyện tập nào được lưu.</div>
            ) : (
              <div className="space-y-2">
                {history.items.map((item) => (
                  <div
                    key={item.id}
                    className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 flex flex-wrap items-center justify-between gap-3 text-xs"
                  >
                    <div className="space-y-1">
                      <div className="flex items-center gap-2">
                        <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-200 font-semibold uppercase text-[10px]">
                          {item.mode}
                        </span>
                        <span className="font-mono text-slate-300">{item.id}</span>
                        <span className="text-slate-400">· {item.primary_count} câu hỏi</span>
                        {item.completion_reason && (
                          <span className="px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-300">
                            {item.completion_reason}
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-500 flex items-center gap-2">
                        <Clock className="w-3 h-3" />
                        <span>{item.started_at}</span>
                        <span>· Labs: {item.labs.join(", ")}</span>
                      </div>
                    </div>

                    <button
                      type="button"
                      onClick={() => void handleOpenHistoryDetail(item.id)}
                      className="px-3 py-1.5 rounded border border-slate-700 hover:bg-slate-800 text-slate-200 inline-flex items-center gap-1.5"
                    >
                      <Eye className="w-3.5 h-3.5" /> Xem lại
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Historical Session Detail Drawer */}
          {selectedReview && (
            <div className="rounded-xl border border-emerald-500/40 bg-slate-900/90 p-5 space-y-4">
              <div className="flex items-center justify-between border-b border-slate-800 pb-3">
                <div className="text-sm font-semibold text-slate-100">
                  Chi tiết phiên {selectedReview.session_id} ({selectedReview.mode} ·{" "}
                  {selectedReview.completion_reason ?? "đang mở"})
                </div>
                <button
                  type="button"
                  onClick={() => setSelectedReview(null)}
                  className="text-xs text-slate-400 hover:text-slate-200"
                >
                  Đóng
                </button>
              </div>

              <div className="space-y-3">
                {selectedReview.entries.map((ent, idx) => (
                  <div
                    key={ent.question_id}
                    className="rounded-lg border border-slate-800 bg-slate-950 p-3.5 space-y-2 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 text-slate-400">
                      <span className="font-semibold text-slate-200">
                        #{idx + 1} · {ent.topic_title} ({ent.category})
                      </span>
                      <span className="font-mono text-[10px]">snapshot: {ent.snapshot_id}</span>
                    </div>
                    <QuestionTextView text={ent.question_text} className="text-slate-100" />
                    {ent.turns.map((t) => (
                      <div key={t.prompt_id} className="pl-3 border-l border-slate-700 space-y-1">
                        <div className="text-slate-300">
                          <span className="text-slate-500">Trả lời: </span>
                          {t.attempt_status === "skipped" ? "(Đã bỏ qua)" : t.answer}
                        </div>
                        {t.feedback && <div className="text-sky-300">{t.feedback}</div>}
                      </div>
                    ))}
                    <div className="text-emerald-300/90">
                      <span className="font-semibold">Đáp án chuẩn: </span>
                      {ent.reference_answer}
                    </div>
                    {ent.source_refs.length > 0 && (
                      <div className="flex flex-wrap gap-1.5 pt-1">
                        {ent.source_refs.map((r) => (
                          <EvidenceChip
                            key={r.id}
                            sourceRef={r}
                            onClick={(ref) => void handleJumpHistoricalRef(ref, ent.lab_id)}
                          />
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>

              {histSource && (
                <MonacoCodeViewer
                  source={histSource}
                  diffFile={null}
                  mode="source"
                  highlightStart={histHighlight?.start}
                  highlightEnd={histHighlight?.end}
                  height="320px"
                />
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
