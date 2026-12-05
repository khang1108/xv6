import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  BookOpen,
  CheckCircle2,
  Code2,
  GitBranch,
  GraduationCap,
  Loader2,
  Play,
  RefreshCw,
  Send,
  SkipForward,
  Square,
} from "lucide-react";
import { ApiClientError, api, pollOperation } from "../../api/client";
import type {
  HealthResponse,
  LabSummary,
  ReviewView,
  SessionView,
  SourceRef,
  SourceResponse,
} from "../../api/types";
import { EvidenceChip } from "../../components/EvidenceChip";
import { MonacoCodeViewer } from "../../components/MonacoCodeViewer";
import { QuestionTextView } from "../../components/QuestionTextView";
import { SafeMermaidDiagram } from "../../components/SafeMermaidDiagram";
import { SnapshotIdeExplorer } from "../../components/SnapshotIdeExplorer";
import { useDraftStorage } from "../../state/useDraftStorage";

interface MockVivaPageProps {
  health: HealthResponse | null;
  onPracticeWeakTopics: (labIds: ("lab01" | "lab02" | "lab03")[], topicIds: string[]) => void;
  onNavigateKnowledge: () => void;
  onNavigateSettings: () => void;
}

export function MockVivaPage({
  health,
  onPracticeWeakTopics,
  onNavigateKnowledge,
  onNavigateSettings,
}: MockVivaPageProps) {
  const [labs, setLabs] = useState<LabSummary[]>([]);
  const [session, setSession] = useState<SessionView | null>(null);
  const [review, setReview] = useState<ReviewView | null>(null);
  const [reviewSource, setReviewSource] = useState<SourceResponse | null>(null);
  const [reviewHighlight, setReviewHighlight] = useState<{ start: number; end: number } | null>(null);
  const [ideOpen, setIdeOpen] = useState(false);
  const [ideMode, setIdeMode] = useState<"source" | "diff">("source");

  const [busyMsg, setBusyMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [inFlight, setInFlight] = useState(false);

  const { draft, setDraft, clearDraft } = useDraftStorage(
    session?.id,
    session?.active_question?.prompt_id
  );

  useEffect(() => {
    void api
      .listLabs()
      .then(setLabs)
      .catch(() => {});
  }, [health]);

  const loadReview = useCallback(async (sessionId: string) => {
    const rev = await api.getSessionReview(sessionId);
    setReview(rev);
  }, []);

  const fetchNextSlot = useCallback(
    async (sv: SessionView) => {
      setInFlight(true);
      setBusyMsg(`Đang chuẩn bị câu ${sv.mock_progress?.current_slot ?? 1}/9...`);
      setErrorMsg(null);
      try {
        const op = await api.nextQuestion(sv.id, sv.state_version);
        const done = await pollOperation(op.id);
        const nextSv = (done.result as { session?: SessionView } | undefined)?.session;
        if (nextSv) {
          setSession(nextSv);
        }
      } catch (err) {
        setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không tạo được câu hỏi Mock.");
        try {
          setSession(await api.getSession(sv.id));
        } catch {
          // ignore
        }
      } finally {
        setInFlight(false);
        setBusyMsg(null);
      }
    },
    []
  );

  const handleStartMock = async () => {
    if (inFlight) return;
    setInFlight(true);
    setErrorMsg(null);
    setBusyMsg("Đang lập lịch 9 câu Mock Viva...");
    try {
      const sv = await api.createSession({
        mode: "mock",
        scope: { lab_ids: ["lab01", "lab02", "lab03"], topic_ids: [] },
      });
      setSession(sv);
      setReview(null);
      setReviewSource(null);
      setInFlight(false);
      await fetchNextSlot(sv);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không thể bắt đầu Mock Viva.");
      setInFlight(false);
      setBusyMsg(null);
    }
  };

  const handleSubmitMockAnswer = async () => {
    if (!session?.active_question || !draft.trim() || inFlight) return;
    setInFlight(true);
    setErrorMsg(null);
    setBusyMsg("Đang ghi nhận câu trả lời...");
    try {
      const op = await api.submitAnswer(session.id, {
        expected_state_version: session.state_version,
        question_id: session.active_question.id,
        prompt_id: session.active_question.prompt_id,
        answer: draft.trim(),
      });
      const done = await pollOperation(op.id);
      const updated = (done.result as { session?: SessionView } | undefined)?.session;
      if (updated) {
        clearDraft();
        setSession(updated);
        if (updated.state === "completed") {
          await loadReview(updated.id);
        } else if (updated.state === "ready") {
          setInFlight(false);
          await fetchNextSlot(updated);
          return;
        }
      }
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Lỗi khi gửi câu trả lời.");
      try {
        setSession(await api.getSession(session.id));
      } catch {
        // ignore
      }
    } finally {
      setInFlight(false);
      setBusyMsg(null);
    }
  };

  const handleSkipMock = async () => {
    if (!session || inFlight) return;
    setInFlight(true);
    setErrorMsg(null);
    try {
      const updated = await api.skipQuestion(session.id, session.state_version);
      clearDraft();
      setSession(updated);
      if (updated.state === "completed") {
        await loadReview(updated.id);
      } else if (updated.state === "ready") {
        setInFlight(false);
        await fetchNextSlot(updated);
        return;
      }
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không thể bỏ qua câu này.");
    } finally {
      setInFlight(false);
    }
  };

  const handleEndEarly = async () => {
    if (!session || inFlight) return;
    setInFlight(true);
    setErrorMsg(null);
    try {
      const ended = await api.endSession(session.id, session.state_version);
      setSession(ended);
      await loadReview(ended.id);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không thể kết thúc phiên.");
    } finally {
      setInFlight(false);
    }
  };

  const handleRetryMock = async () => {
    if (!session || inFlight) return;
    setInFlight(true);
    setErrorMsg(null);
    setBusyMsg("Đang thử lại...");
    try {
      const op = await api.retryOperation(
        session.id,
        session.state_version,
        session.last_error?.operation_id ?? undefined
      );
      const done = await pollOperation(op.id);
      const updated = (done.result as { session?: SessionView } | undefined)?.session;
      if (updated) {
        setSession(updated);
        if (updated.state === "completed") {
          await loadReview(updated.id);
        } else if (updated.state === "ready") {
          setInFlight(false);
          await fetchNextSlot(updated);
          return;
        }
      }
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Thử lại thất bại.");
    } finally {
      setInFlight(false);
      setBusyMsg(null);
    }
  };

  const handleExplainReviewQuestion = async (questionId: string) => {
    if (!session || inFlight) return;
    setInFlight(true);
    setBusyMsg("Đang tạo giải thích chi tiết...");
    try {
      const op = await api.requestExplain(session.id, session.state_version, questionId);
      const done = await pollOperation(op.id);
      const updated = (done.result as { session?: SessionView } | undefined)?.session;
      if (updated) setSession(updated);
      await loadReview(session.id);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không tạo được giải thích.");
    } finally {
      setInFlight(false);
      setBusyMsg(null);
    }
  };

  const handleWorkflowReviewQuestion = async (questionId: string) => {
    if (!session || inFlight) return;
    setInFlight(true);
    setBusyMsg("Đang dựng sơ đồ luồng...");
    try {
      const op = await api.requestSessionWorkflow(session.id, session.state_version, questionId);
      const done = await pollOperation(op.id);
      const updated = (done.result as { session?: SessionView } | undefined)?.session;
      if (updated) setSession(updated);
      await loadReview(session.id);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không tạo được sơ đồ luồng.");
    } finally {
      setInFlight(false);
      setBusyMsg(null);
    }
  };

  const handleJumpReviewRef = async (ref: SourceRef, labId: string) => {
    try {
      const src = await api.getSource(labId, ref.path, {
        snapshotId: ref.snapshot_id,
        side: ref.side,
      });
      setReviewSource(src);
      setReviewHighlight({ start: ref.start_line, end: ref.end_line });
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không tải được nguồn.");
    }
  };

  // Pre-start view
  if (!session) {
    const mockReady = Boolean(health?.readiness.mock_viva_ready);
    const providerReady = Boolean(health?.readiness.provider_configured);

    return (
      <div className="p-8 max-w-4xl mx-auto w-full space-y-6">
        <div>
          <h1 className="text-2xl font-bold text-slate-100 flex items-center gap-2">
            <GraduationCap className="w-6 h-6 text-emerald-400" /> Mock Viva — Phiên tổng hợp 9 câu
          </h1>
          <p className="text-sm text-slate-400 mt-1">
            3 lab × 3 nhóm câu (theory, implementation, scenario). Không hiển thị gợi ý, code nguồn hay đáp án trong suốt lúc trả lời; toàn bộ nhận xét mở sau khi hoàn thành hoặc kết thúc sớm.
          </p>
        </div>

        {!providerReady && (
          <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 flex items-center justify-between gap-4">
            <div className="flex items-center gap-2 text-sm text-amber-200">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>Chưa cấu hình provider trong Settings.</span>
            </div>
            <button
              type="button"
              onClick={onNavigateSettings}
              className="px-3 py-1.5 rounded-lg bg-amber-500 text-slate-950 text-xs font-semibold"
            >
              Mở Settings
            </button>
          </div>
        )}

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {labs.map((lab) => (
            <div
              key={lab.id}
              className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-1.5"
            >
              <div className="flex items-center justify-between">
                <span className="font-semibold text-sm text-slate-100">{lab.id.toUpperCase()}</span>
                <span
                  className={`px-2 py-0.5 rounded text-xs font-medium ${
                    lab.readiness === "ready"
                      ? "bg-emerald-500/20 text-emerald-300"
                      : "bg-rose-500/20 text-rose-300"
                  }`}
                >
                  {lab.readiness}
                </span>
              </div>
              <div className="text-xs text-slate-400">{lab.title}</div>
            </div>
          ))}
        </div>

        {!mockReady && (
          <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 flex items-center justify-between gap-4 text-sm text-rose-200">
            <span>Cần cả 3 lab đạt trạng thái ready để bắt đầu Mock Viva.</span>
            <button
              type="button"
              onClick={onNavigateKnowledge}
              className="px-3 py-1.5 rounded-lg bg-rose-500 text-white text-xs font-medium shrink-0"
            >
              Mở Knowledge
            </button>
          </div>
        )}

        {errorMsg && (
          <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-200">
            {errorMsg}
          </div>
        )}

        <div>
          <button
            type="button"
            disabled={!mockReady || !providerReady || inFlight}
            onClick={() => void handleStartMock()}
            className="px-5 py-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-semibold text-sm inline-flex items-center gap-2 disabled:opacity-50"
          >
            {inFlight ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
            Bắt đầu Mock Viva (9 câu)
          </button>
        </div>
      </div>
    );
  }

  // Final Review Screen
  if (session.state === "completed" && review) {
    return (
      <div className="p-6 max-w-6xl mx-auto w-full space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-4">
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-2xl font-bold text-slate-100">Tổng kết Mock Viva</h1>
              <span
                className={`px-2.5 py-0.5 rounded text-xs font-semibold ${
                  review.completion_reason === "incomplete"
                    ? "bg-amber-500/20 text-amber-300"
                    : "bg-emerald-500/20 text-emerald-300"
                }`}
              >
                {review.completion_reason === "incomplete"
                  ? "Kết thúc sớm (Incomplete)"
                  : "Hoàn thành 9/9 câu"}
              </span>
            </div>
            <p className="text-xs text-slate-400 mt-1">
              Mục tiêu là phát hiện lỗ hổng để ôn tập hiệu quả, không phải điểm thi chính thức.
            </p>
          </div>

          <div className="flex flex-wrap gap-2">
            {review.weak_topic_ids.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  const labIds = Array.from(
                    new Set(review.weak_topic_ids.map((t) => t.split(":")[0]))
                  ) as ("lab01" | "lab02" | "lab03")[];
                  onPracticeWeakTopics(labIds, review.weak_topic_ids);
                }}
                className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-semibold inline-flex items-center gap-1.5"
              >
                Luyện các chủ đề yếu <ArrowRight className="w-4 h-4" />
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                setSession(null);
                setReview(null);
              }}
              className="px-3.5 py-2 rounded-lg border border-slate-700 bg-slate-800 text-slate-200 text-sm"
            >
              Phiên Mock mới
            </button>
          </div>
        </div>

        {busyMsg && (
          <div className="rounded-lg border border-sky-500/30 bg-sky-500/10 p-3 text-sm text-sky-200 flex items-center gap-2">
            <Loader2 className="w-4 h-4 animate-spin" />
            <span>{busyMsg}</span>
          </div>
        )}

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
            <div className="font-semibold text-emerald-300">Ý đã nắm vững</div>
            {review.understood_concepts.length ? (
              <ul className="list-disc pl-4 text-slate-300 space-y-1">
                {review.understood_concepts.map((c, i) => (
                  <li key={i}>{c}</li>
                ))}
              </ul>
            ) : (
              <div className="text-slate-500">Chưa có ý xác nhận vững.</div>
            )}
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
            <div className="font-semibold text-amber-300">Lỗ hổng kiến thức</div>
            {review.missing_concepts.length ? (
              <ul className="list-disc pl-4 text-slate-300 space-y-1">
                {review.missing_concepts.map((c, i) => (
                  <li key={i}>{c}</li>
                ))}
              </ul>
            ) : (
              <div className="text-slate-500">Không ghi nhận lỗ hổng lớn.</div>
            )}
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
            <div className="font-semibold text-sky-300">Khuyến nghị ôn tập</div>
            <ul className="list-disc pl-4 text-slate-300 space-y-1">
              {review.recommendations.map((r, i) => (
                <li key={i}>{r}</li>
              ))}
            </ul>
          </div>
        </div>

        <div className="space-y-4">
          {review.entries.map((ent, idx) => (
            <div
              key={ent.question_id}
              className="rounded-xl border border-slate-800 bg-slate-900/60 p-5 space-y-3 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-200 font-semibold">
                    Slot {ent.mock_slot ?? idx + 1} / 9
                  </span>
                  <span className="font-semibold text-emerald-300">
                    {ent.lab_id} · {ent.topic_title} ({ent.category})
                  </span>
                  {ent.slot_status === "skipped" ? (
                    <span className="px-2 py-0.5 rounded bg-slate-800 text-amber-300">
                      Đã bỏ qua (not_attempted)
                    </span>
                  ) : (
                    ent.evaluation && (
                      <span className="px-2 py-0.5 rounded bg-sky-500/20 text-sky-200">
                        {ent.evaluation.status}
                      </span>
                    )
                  )}
                </div>

                <div className="flex gap-2">
                  {!ent.explanation && (
                    <button
                      type="button"
                      disabled={inFlight}
                      onClick={() => void handleExplainReviewQuestion(ent.question_id)}
                      className="px-2.5 py-1 rounded border border-sky-500/40 bg-sky-500/10 text-sky-200 inline-flex items-center gap-1"
                    >
                      <BookOpen className="w-3 h-3" /> Giải thích
                    </button>
                  )}
                  {!ent.graph && (
                    <button
                      type="button"
                      disabled={inFlight}
                      onClick={() => void handleWorkflowReviewQuestion(ent.question_id)}
                      className="px-2.5 py-1 rounded border border-slate-700 bg-slate-800 text-slate-200 inline-flex items-center gap-1"
                    >
                      <GitBranch className="w-3 h-3" /> Sơ đồ luồng
                    </button>
                  )}
                </div>
              </div>

              <QuestionTextView text={ent.question_text} className="text-sm text-slate-100 font-medium" />

              {ent.turns.map((t) => (
                <div key={t.prompt_id} className="rounded bg-slate-950/70 border border-slate-800 p-3">
                  <div className="text-slate-400 mb-1">Câu trả lời của bạn:</div>
                  <div className="text-slate-200">
                    {t.attempt_status === "skipped" ? "(Đã bỏ qua)" : t.answer}
                  </div>
                </div>
              ))}

              {ent.evaluation && (
                <div className="text-sky-200">
                  <span className="font-semibold">Nhận xét: </span>
                  {ent.evaluation.feedback}
                </div>
              )}

              <div className="text-emerald-200">
                <span className="font-semibold">Đáp án chuẩn tham khảo: </span>
                {ent.reference_answer}
              </div>

              {ent.explanation && (
                <div className="rounded-lg border border-slate-800 bg-slate-950 p-3 space-y-1.5">
                  <div>
                    <span className="font-semibold text-emerald-300">Tổng hợp nói 30-90s: </span>
                    {ent.explanation.viva_ready_response}
                  </div>
                </div>
              )}

              {ent.graph && (
                <SafeMermaidDiagram
                  workflow={ent.graph}
                  onSelectEvidence={(ref) => void handleJumpReviewRef(ref, ent.lab_id)}
                />
              )}

              {ent.source_refs.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {ent.source_refs.map((r) => (
                    <EvidenceChip
                      key={r.id}
                      sourceRef={r}
                      onClick={(ref) => void handleJumpReviewRef(ref, ent.lab_id)}
                    />
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>

        {reviewSource && (
          <MonacoCodeViewer
            source={reviewSource}
            diffFile={null}
            mode="source"
            highlightStart={reviewHighlight?.start}
            highlightEnd={reviewHighlight?.end}
            height="360px"
          />
        )}
      </div>
    );
  }

  // Active Mock Viva screen (Zero hints, zero source panel, zero verdict feedback)
  const mp = session.mock_progress;
  const activeQ = session.active_question;
  const showIde = ideOpen && session.state === "awaiting_answer" && Boolean(activeQ);

  return (
    <div className="flex-1 flex flex-col lg:flex-row min-h-0 overflow-hidden">
      <div className="flex-1 min-w-0 overflow-y-auto p-6 space-y-5">
        <div className="max-w-4xl mx-auto w-full space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-4">
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <span className="px-2.5 py-1 rounded bg-emerald-600/20 text-emerald-300 border border-emerald-500/30 text-sm font-bold">
                  Question {mp?.current_slot ?? 1} / 9
                </span>
                {activeQ && (
                  <span className="px-2.5 py-1 rounded bg-slate-800 text-slate-200 text-xs font-medium">
                    {activeQ.lab_id.toUpperCase()} · {activeQ.category}
                  </span>
                )}
              </div>
              {mp && (
                <div className="flex gap-3 text-xs text-slate-400 font-mono">
                  {(["lab01", "lab02", "lab03"] as const).map((lid) => (
                    <span key={lid}>
                      {lid}: {mp.per_lab[lid]?.done ?? 0}/3
                    </span>
                  ))}
                </div>
              )}
            </div>

            <div className="flex items-center gap-2">
              {activeQ && session.state === "awaiting_answer" && (
                <button
                  type="button"
                  onClick={() => setIdeOpen((v) => !v)}
                  className="px-3 py-1.5 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 text-slate-200 text-xs font-medium inline-flex items-center gap-1.5"
                >
                  <Code2 className="w-3.5 h-3.5" />
                  {ideOpen ? "Ẩn IDE tra cứu" : "Mở IDE tra cứu code"}
                </button>
              )}
              <button
                type="button"
                disabled={inFlight}
                onClick={() => void handleEndEarly()}
                className="px-3 py-1.5 rounded-lg border border-rose-500/40 text-rose-300 hover:bg-rose-500/10 text-xs font-medium inline-flex items-center gap-1.5"
              >
                <Square className="w-3.5 h-3.5" /> Kết thúc sớm
              </button>
            </div>
          </div>

          {mp?.neutral_confirmation && (
            <div className="rounded-lg border border-slate-700 bg-slate-900/70 px-3 py-2 text-xs text-slate-300 flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
              <span>{mp.neutral_confirmation}</span>
            </div>
          )}

          {busyMsg && (
            <div className="rounded-lg border border-sky-500/30 bg-sky-500/10 p-3 text-sm text-sky-200 flex items-center gap-2">
              <Loader2 className="w-4 h-4 animate-spin shrink-0" />
              <span>{busyMsg}</span>
            </div>
          )}

          {(errorMsg || session.last_error) && (
            <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-200 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
                <span>{errorMsg ?? session.last_error?.message}</span>
              </div>
              {session.allowed_actions.includes("retry") && (
                <button
                  type="button"
                  disabled={inFlight}
                  onClick={() => void handleRetryMock()}
                  className="px-3 py-1 rounded bg-rose-500 text-white text-xs font-medium inline-flex items-center gap-1"
                >
                  <RefreshCw className="w-3.5 h-3.5" /> Thử lại
                </button>
              )}
            </div>
          )}

          {activeQ && (
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-6 space-y-4">
              <QuestionTextView text={activeQ.text} className="text-base font-medium text-slate-100 leading-relaxed" />

              {session.state === "awaiting_answer" && (
                <>
                  {!ideOpen && (activeQ.category === "implementation" || activeQ.category === "scenario") && (
                    <div className="rounded-lg border border-sky-500/25 bg-sky-500/10 px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-xs text-sky-200">
                      <span>Bạn có thể mở IDE chỉ đọc để tự tra cứu mã nguồn lab thay vì nhớ code.</span>
                      <button
                        type="button"
                        onClick={() => setIdeOpen(true)}
                        className="px-2.5 py-1 rounded bg-sky-600/30 hover:bg-sky-600/45 border border-sky-400/40 text-sky-100 font-medium inline-flex items-center gap-1.5 shrink-0"
                      >
                        <Code2 className="w-3.5 h-3.5" /> Mở IDE tra cứu code
                      </button>
                    </div>
                  )}

                  <textarea
                    rows={5}
                    value={draft}
                    onChange={(e) => setDraft(e.target.value)}
                    placeholder="Nhập câu trả lời cho lượt Mock Viva này (có thể mở IDE tra cứu code; chưa có gợi ý hay đáp án trước khi tổng kết)..."
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 p-3 text-sm text-slate-100 focus:outline-none focus:border-emerald-500"
                  />
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      disabled={inFlight || !draft.trim()}
                      onClick={() => void handleSubmitMockAnswer()}
                      className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-medium inline-flex items-center gap-1.5 disabled:opacity-50"
                    >
                      <Send className="w-4 h-4" /> Nộp câu trả lời
                    </button>
                    <button
                      type="button"
                      disabled={inFlight}
                      onClick={() => void handleSkipMock()}
                      className="px-3.5 py-2 rounded-lg border border-slate-700 text-slate-300 hover:bg-slate-800 text-sm inline-flex items-center gap-1.5 disabled:opacity-50"
                    >
                      <SkipForward className="w-4 h-4" /> Bỏ qua câu này
                    </button>
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      </div>

      {showIde && activeQ && (
        <aside className="w-full lg:w-[540px] xl:w-[640px] shrink-0 border-t lg:border-t-0 lg:border-l border-slate-800 bg-slate-900/40 p-4 flex flex-col gap-3 overflow-y-auto">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-200">
              IDE tra cứu mã nguồn ({activeQ.lab_id.toUpperCase()})
            </span>
            <button
              type="button"
              onClick={() => setIdeOpen(false)}
              className="text-xs text-slate-400 hover:text-slate-200"
            >
              Đóng
            </button>
          </div>
          <SnapshotIdeExplorer
            labId={activeQ.lab_id}
            snapshotId={session.pinned_snapshots[activeQ.lab_id]}
            topicSlug={activeQ.topic_id.split(":")[1]}
            mode={ideMode}
            onModeChange={setIdeMode}
            height="480px"
          />
        </aside>
      )}
    </div>
  );
}
