import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  BookOpen,
  CheckCircle2,
  Code2,
  Eye,
  GitBranch,
  HelpCircle,
  Lightbulb,
  Loader2,
  Play,
  RefreshCw,
  Send,
  SkipForward,
  Sparkles,
  Square,
} from "lucide-react";
import { ApiClientError, api, pollOperation } from "../../api/client";
import type {
  DifficultyLevel,
  DiffFileView,
  HealthResponse,
  LabSummary,
  PracticeStrategy,
  ReviewView,
  SessionView,
  SourceRef,
  SourceResponse,
  TopicSummary,
} from "../../api/types";
import { EvidenceChip } from "../../components/EvidenceChip";
import { MonacoCodeViewer } from "../../components/MonacoCodeViewer";
import { SafeMermaidDiagram } from "../../components/SafeMermaidDiagram";
import {
  getLastPracticeSessionId,
  saveLastPracticeSessionId,
  useDraftStorage,
} from "../../state/useDraftStorage";

interface PracticePageProps {
  health: HealthResponse | null;
  initialScope?: { lab_ids: ("lab01" | "lab02" | "lab03")[]; topic_ids: string[] } | null;
  onClearInitialScope?: () => void;
  onNavigateSettings: () => void;
  onNavigateKnowledge: () => void;
}

export function PracticePage({
  health,
  initialScope,
  onClearInitialScope,
  onNavigateSettings,
  onNavigateKnowledge,
}: PracticePageProps) {
  const [labs, setLabs] = useState<LabSummary[]>([]);
  const [topicsByLab, setTopicsByLab] = useState<Record<string, TopicSummary[]>>({});
  const [selectedLabs, setSelectedLabs] = useState<("lab01" | "lab02" | "lab03")[]>(
    initialScope?.lab_ids ?? ["lab01", "lab02", "lab03"]
  );
  const [selectedTopics, setSelectedTopics] = useState<string[]>(initialScope?.topic_ids ?? []);
  const [strategy, setStrategy] = useState<PracticeStrategy>("adaptive");
  const [difficulty, setDifficulty] = useState<DifficultyLevel>("auto");
  const [showFilters, setShowFilters] = useState(Boolean(initialScope));

  const [session, setSession] = useState<SessionView | null>(null);
  const [review, setReview] = useState<ReviewView | null>(null);
  const [resumableSession, setResumableSession] = useState<SessionView | null>(null);

  // Context side panel (collapsed/concealed by default during awaiting_answer)
  const [contextOpen, setContextOpen] = useState(false);
  const [contextTab, setContextTab] = useState<"source" | "diff" | "flow">("source");
  const [sourceView, setSourceView] = useState<SourceResponse | null>(null);
  const [diffFile, setDiffFile] = useState<DiffFileView | null>(null);
  const [provenanceNotice, setProvenanceNotice] = useState<string>("");
  const [highlightRange, setHighlightRange] = useState<{ start: number; end: number } | null>(null);

  const [phaseMsg, setPhaseMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [inFlight, setInFlight] = useState(false);

  const { draft, setDraft, clearDraft } = useDraftStorage(
    session?.id,
    session?.active_question?.prompt_id
  );

  // Load labs + topics and check resumable session
  useEffect(() => {
    async function init() {
      try {
        const labList = await api.listLabs();
        setLabs(labList);
        const tMap: Record<string, TopicSummary[]> = {};
        for (const l of labList) {
          if (l.active_snapshot) {
            tMap[l.id] = await api.listTopics(l.id, l.active_snapshot.id);
          } else {
            tMap[l.id] = [];
          }
        }
        setTopicsByLab(tMap);
      } catch {
        // ignore transient init error
      }

      const lastId = getLastPracticeSessionId();
      if (lastId) {
        try {
          const prev = await api.getSession(lastId);
          if (prev.mode === "practice" && prev.state !== "completed") {
            setResumableSession(prev);
          } else {
            saveLastPracticeSessionId(null);
          }
        } catch {
          saveLastPracticeSessionId(null);
        }
      }
    }
    void init();
  }, []);

  useEffect(() => {
    if (initialScope) {
      setSelectedLabs(initialScope.lab_ids);
      setSelectedTopics(initialScope.topic_ids);
      setShowFilters(true);
    }
  }, [initialScope]);

  const syncReviewIfNeeded = useCallback(async (sv: SessionView) => {
    if (sv.review_available) {
      try {
        const rev = await api.getSessionReview(sv.id);
        setReview(rev);
      } catch {
        // ignore if locked
      }
    } else {
      setReview(null);
    }
  }, []);

  const handleOpenRef = useCallback(
    async (ref: SourceRef, preferredMode: "source" | "diff" = "source") => {
      if (!session) return;
      const topicLab = ref.path.startsWith("user/") || ref.path.startsWith("kernel/")
        ? session.active_question?.lab_id ?? "lab01"
        : session.active_question?.lab_id ?? "lab01";
      const labId =
        Object.entries(session.pinned_snapshots).find(([, sid]) => sid === ref.snapshot_id)?.[0] ??
        topicLab;

      if (session.state === "awaiting_answer" && !session.assistance_active?.[preferredMode]) {
        try {
          const updated = await api.recordAssistance(session.id, session.state_version, preferredMode);
          setSession(updated);
        } catch {
          // non-fatal
        }
      }

      try {
        const [src, df] = await Promise.all([
          api.getSource(labId, ref.path, { snapshotId: ref.snapshot_id, side: ref.side }),
          api.getDiff(labId, { snapshotId: ref.snapshot_id, path: ref.path }),
        ]);
        setSourceView(src);
        setDiffFile(df.files[0] ?? null);
        setProvenanceNotice(df.provenance_notice);
        setHighlightRange({ start: ref.start_line, end: ref.end_line });
        setContextTab(preferredMode);
        setContextOpen(true);
      } catch (err) {
        setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không mở được bằng chứng nguồn.");
      }
    },
    [session]
  );

  const handleToggleContextPanel = async (tab: "source" | "diff" | "flow") => {
    if (!session) return;
    if (session.state === "awaiting_answer") {
      if (!session.assistance_active?.[tab]) {
        try {
          const updated = await api.recordAssistance(session.id, session.state_version, tab);
          setSession(updated);
        } catch (err) {
          setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không thể ghi nhận hỗ trợ.");
          return;
        }
      }
    }
    setContextTab(tab);
    setContextOpen(true);

    // Preload current question's primary lab file if nothing loaded yet
    if (!sourceView && session.active_question) {
      const labId = session.active_question.lab_id;
      const snapId = session.pinned_snapshots[labId];
      try {
        const files = await api.listFiles(labId, { snapshotId: snapId, limit: 20 });
        const slug = session.active_question.topic_id.split(":")[1] ?? "";
        const targetFile =
          files.find((f) => f.path.toLowerCase().includes(slug)) ??
          files.find((f) => f.change_type !== "unchanged") ??
          files[0];
        if (targetFile) {
          const [src, df] = await Promise.all([
            api.getSource(labId, targetFile.path, { snapshotId: snapId, side: targetFile.side }),
            api.getDiff(labId, { snapshotId: snapId, path: targetFile.path }),
          ]);
          setSourceView(src);
          setDiffFile(df.files[0] ?? null);
          setProvenanceNotice(df.provenance_notice);
        }
      } catch {
        // ignore preview preload failure
      }
    }
  };

  const runAsyncOp = async (
    starter: () => Promise<{ id: string }>,
    loadingLabel: string,
    afterSuccess?: (sv: SessionView) => void
  ) => {
    if (inFlight) return;
    setInFlight(true);
    setErrorMsg(null);
    setPhaseMsg(loadingLabel);
    try {
      const op = await starter();
      const done = await pollOperation(op.id, {
        onPhase: (p) => {
          if (p === "retrieving_context") setPhaseMsg("Đang đọc source và ngữ cảnh liên quan...");
          else if (p === "generating_question") setPhaseMsg("Đang sinh câu hỏi mới từ snapshot...");
          else if (p === "evaluating_answer") setPhaseMsg("Đang đối chiếu câu trả lời với bằng chứng...");
          else if (p === "generating_hint") setPhaseMsg("Đang tạo gợi ý theo mức...");
          else if (p === "building_explanation") setPhaseMsg("Đang tổng hợp lời giải & dẫn chứng...");
          else if (p === "generating_workflow") setPhaseMsg("Đang tạo sơ đồ luồng tĩnh...");
        },
      });
      const updated = (done.result as { session?: SessionView } | undefined)?.session;
      if (updated) {
        setSession(updated);
        saveLastPracticeSessionId(updated.state === "completed" ? null : updated.id);
        await syncReviewIfNeeded(updated);
        afterSuccess?.(updated);
      }
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(err.detail.message);
      } else {
        setErrorMsg("Thao tác gặp lỗi kết nối.");
      }
      if (session) {
        try {
          const latest = await api.getSession(session.id);
          setSession(latest);
        } catch {
          // ignore
        }
      }
    } finally {
      setInFlight(false);
      setPhaseMsg(null);
    }
  };

  const handleStartPractice = async () => {
    if (inFlight) return;
    setErrorMsg(null);
    setInFlight(true);
    setPhaseMsg("Đang khởi tạo phiên luyện tập...");
    try {
      const eligibleLabIds = (selectedLabs.length ? selectedLabs : ["lab01", "lab02", "lab03"]).filter(
        (lid) => {
          const l = labs.find((x) => x.id === lid);
          return l && (l.readiness === "ready" || l.readiness === "partial");
        }
      ) as ("lab01" | "lab02" | "lab03")[];

      const sv = await api.createSession({
        mode: "practice",
        scope: {
          lab_ids: eligibleLabIds.length ? eligibleLabIds : ["lab01", "lab02", "lab03"],
          topic_ids: selectedTopics,
        },
        strategy,
        difficulty,
      });
      onClearInitialScope?.();
      setSession(sv);
      setReview(null);
      setContextOpen(false);
      setSourceView(null);
      setDiffFile(null);
      saveLastPracticeSessionId(sv.id);
      setInFlight(false);

      // Immediately generate the first question
      await runAsyncOp(
        () => api.nextQuestion(sv.id, sv.state_version),
        "Đang chọn chủ đề và sinh câu hỏi đầu tiên..."
      );
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không thể bắt đầu phiên.");
      setInFlight(false);
      setPhaseMsg(null);
    }
  };

  const handleResumeSession = async () => {
    if (!resumableSession) return;
    setSession(resumableSession);
    setResumableSession(null);
    await syncReviewIfNeeded(resumableSession);
  };

  const handleSubmitAnswer = async () => {
    if (!session?.active_question || !draft.trim() || inFlight) return;
    const answerText = draft.trim();
    await runAsyncOp(
      () =>
        api.submitAnswer(session.id, {
          expected_state_version: session.state_version,
          question_id: session.active_question!.id,
          prompt_id: session.active_question!.prompt_id,
          answer: answerText,
        }),
      "Đang lưu và chấm câu trả lời...",
      () => {
        clearDraft();
      }
    );
  };

  const handleNext = () => {
    if (!session) return;
    setContextOpen(false);
    setHighlightRange(null);
    void runAsyncOp(
      () => api.nextQuestion(session.id, session.state_version),
      "Đang sinh câu hỏi tiếp theo..."
    );
  };

  const handleHint = () => {
    if (!session) return;
    void runAsyncOp(
      () => api.requestHint(session.id, session.state_version),
      "Đang tạo gợi ý..."
    );
  };

  const handleExplain = () => {
    if (!session) return;
    void runAsyncOp(
      () => api.requestExplain(session.id, session.state_version, session.active_question?.id),
      "Đang tổng hợp lời giải chi tiết..."
    );
  };

  const handleDeeper = () => {
    if (!session) return;
    void runAsyncOp(
      () => api.askDeeper(session.id, session.state_version),
      "Đang tạo câu hỏi đào sâu..."
    );
  };

  const handleWorkflow = () => {
    if (!session) return;
    setContextTab("flow");
    setContextOpen(true);
    void runAsyncOp(
      () => api.requestSessionWorkflow(session.id, session.state_version, session.active_question?.id),
      "Đang dựng sơ đồ luồng..."
    );
  };

  const handleSkip = async () => {
    if (!session || inFlight) return;
    setInFlight(true);
    setErrorMsg(null);
    try {
      const updated = await api.skipQuestion(session.id, session.state_version);
      setSession(updated);
      clearDraft();
      await syncReviewIfNeeded(updated);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không thể bỏ qua.");
    } finally {
      setInFlight(false);
    }
  };

  const handleRetry = () => {
    if (!session) return;
    void runAsyncOp(
      () => api.retryOperation(session.id, session.state_version, session.last_error?.operation_id ?? undefined),
      "Đang thử lại thao tác..."
    );
  };

  const handleEnd = async () => {
    if (!session || inFlight) return;
    setInFlight(true);
    try {
      const updated = await api.endSession(session.id, session.state_version);
      setSession(updated);
      saveLastPracticeSessionId(null);
      await syncReviewIfNeeded(updated);
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không kết thúc được phiên.");
    } finally {
      setInFlight(false);
    }
  };

  // Pre-session start screen
  if (!session) {
    const readyCount = (health?.readiness.ready_labs ?? 0) + (health?.readiness.partial_labs ?? 0);
    const providerReady = health?.readiness.provider_configured ?? false;

    return (
      <div className="p-8 max-w-4xl mx-auto w-full space-y-6">
        <div>
          <h1 className="text-2xl font-bold text-slate-100">Practice — Luyện vấn đáp thích ứng</h1>
          <p className="text-sm text-slate-400 mt-1">
            Sinh câu hỏi mới từ code thật của nhóm, đào sâu chỗ còn hổng và giải thích kèm dẫn chứng mã nguồn.
          </p>
        </div>

        {!providerReady && (
          <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 flex items-center justify-between gap-4">
            <div className="flex items-center gap-3 text-sm text-amber-200">
              <AlertCircle className="w-5 h-5 text-amber-400 shrink-0" />
              <span>Chưa cấu hình API provider (hoặc chưa chọn Stub Local trong Settings).</span>
            </div>
            <button
              type="button"
              onClick={onNavigateSettings}
              className="px-3.5 py-2 rounded-lg bg-amber-500 text-slate-950 font-medium text-sm inline-flex items-center gap-1.5 shrink-0"
            >
              Go to Settings <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        )}

        {readyCount === 0 && (
          <div className="rounded-xl border border-sky-500/30 bg-sky-500/10 p-4 flex items-center justify-between gap-4">
            <div className="flex items-center gap-3 text-sm text-sky-200">
              <BookOpen className="w-5 h-5 text-sky-400 shrink-0" />
              <span>Chưa có lab nào được import. Hãy mở Knowledge để import từ Git workspace hoặc tải ZIP.</span>
            </div>
            <button
              type="button"
              onClick={onNavigateKnowledge}
              className="px-3.5 py-2 rounded-lg bg-sky-500 text-slate-950 font-medium text-sm inline-flex items-center gap-1.5 shrink-0"
            >
              Import lab <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        )}

        {errorMsg && (
          <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-300 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        {resumableSession && (
          <div className="rounded-xl border border-emerald-500/40 bg-emerald-950/25 p-4 flex items-center justify-between gap-4">
            <div className="text-sm text-emerald-200">
              Bạn có phiên luyện tập chưa hoàn tất ({resumableSession.primary_count} câu hỏi). Tiếp tục ngay?
            </div>
            <button
              type="button"
              onClick={() => void handleResumeSession()}
              className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-medium"
            >
              Tiếp tục phiên trước
            </button>
          </div>
        )}

        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-6 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <div className="text-base font-semibold text-slate-100">Bắt đầu nhanh</div>
              <div className="text-xs text-slate-400 mt-0.5">
                Mặc định chọn chủ đề thích ứng (adaptive) trên các lab đã sẵn sàng.
              </div>
            </div>
            <button
              type="button"
              disabled={!providerReady || readyCount === 0 || inFlight}
              onClick={() => void handleStartPractice()}
              className="px-5 py-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-semibold text-sm inline-flex items-center gap-2 disabled:opacity-50"
            >
              {inFlight ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
              Start Practice
            </button>
          </div>

          <div>
            <button
              type="button"
              onClick={() => setShowFilters((v) => !v)}
              className="text-xs text-slate-400 hover:text-slate-200 underline"
            >
              {showFilters ? "Ẩn bộ lọc tùy chọn" : "Tùy chỉnh phạm vi Lab / Topic / Chiến lược / Độ khó"}
            </button>
            {showFilters && (
              <div className="mt-4 pt-4 border-t border-slate-800 space-y-4">
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div>
                    <label className="block text-xs font-medium text-slate-400 mb-1">Chiến lược chọn câu</label>
                    <select
                      value={strategy}
                      onChange={(e) => setStrategy(e.target.value as PracticeStrategy)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
                    >
                      <option value="adaptive">Adaptive (Ưu tiên chưa học & điểm yếu)</option>
                      <option value="coverage">Coverage (Quét đều chủ đề mới)</option>
                      <option value="workflow">Workflow (Tập trung luồng thực thi)</option>
                      <option value="random">Random (Ngẫu nhiên)</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-400 mb-1">Độ khó</label>
                    <select
                      value={difficulty}
                      onChange={(e) => setDifficulty(e.target.value as DifficultyLevel)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
                    >
                      <option value="auto">Auto (Tự điều chỉnh theo mastery)</option>
                      <option value="basic">Basic</option>
                      <option value="intermediate">Intermediate</option>
                      <option value="advanced">Advanced</option>
                    </select>
                  </div>
                </div>

                <div>
                  <div className="text-xs font-medium text-slate-400 mb-2">Phạm vi Lab</div>
                  <div className="flex flex-wrap gap-2">
                    {(["lab01", "lab02", "lab03"] as const).map((lid) => {
                      const active = selectedLabs.includes(lid);
                      return (
                        <button
                          key={lid}
                          type="button"
                          onClick={() =>
                            setSelectedLabs((prev) =>
                              prev.includes(lid) ? prev.filter((x) => x !== lid) : [...prev, lid]
                            )
                          }
                          className={`px-3 py-1 rounded-lg border text-xs font-medium ${
                            active
                              ? "border-emerald-500 bg-emerald-500/20 text-emerald-200"
                              : "border-slate-700 bg-slate-950 text-slate-400"
                          }`}
                        >
                          {lid}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div>
                  <div className="text-xs font-medium text-slate-400 mb-2">
                    Lọc Topic cụ thể (để trống = toàn bộ topic hợp lệ)
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {selectedLabs.flatMap((lid) => topicsByLab[lid] ?? []).map((t) => {
                      const sel = selectedTopics.includes(t.id);
                      return (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() =>
                            setSelectedTopics((prev) =>
                              prev.includes(t.id) ? prev.filter((x) => x !== t.id) : [...prev, t.id]
                            )
                          }
                          className={`px-2.5 py-1 rounded border text-xs ${
                            sel
                              ? "border-sky-500 bg-sky-500/20 text-sky-200"
                              : "border-slate-800 bg-slate-950 text-slate-400"
                          }`}
                        >
                          {t.slug}
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }

  const activeQ = session.active_question;
  const activeEntry =
    review?.entries.find((e) => e.question_id === activeQ?.id) ?? review?.entries.at(-1) ?? null;
  const allowed = new Set(session.allowed_actions);

  return (
    <div className="flex-1 flex flex-col lg:flex-row min-h-0 overflow-hidden">
      {/* Center QA Workspace */}
      <div className="flex-1 flex flex-col min-w-0 overflow-y-auto p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-3">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-200 font-semibold">
              Câu #{session.primary_count}
            </span>
            {activeQ && (
              <>
                <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                  {activeQ.lab_id} · {activeQ.topic_title}
                </span>
                <span className="px-2 py-0.5 rounded bg-sky-500/15 text-sky-300 border border-sky-500/30">
                  {activeQ.category} / {activeQ.strategy}
                </span>
                <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300">
                  {activeQ.difficulty}
                </span>
              </>
            )}
            <span className="text-slate-500 font-mono">state: {session.state}</span>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() =>
                contextOpen ? setContextOpen(false) : void handleToggleContextPanel(contextTab)
              }
              className="px-2.5 py-1 rounded border border-slate-700 bg-slate-900 hover:bg-slate-800 text-xs text-slate-200 inline-flex items-center gap-1.5"
            >
              <Code2 className="w-3.5 h-3.5" />
              {contextOpen ? "Ẩn Code/Diff/Flow" : "Mở Code / Diff / Flow"}
            </button>
            {allowed.has("end") && (
              <button
                type="button"
                onClick={() => void handleEnd()}
                disabled={inFlight}
                className="px-2.5 py-1 rounded border border-slate-700 hover:border-rose-500/50 text-xs text-slate-300 inline-flex items-center gap-1"
              >
                <Square className="w-3 h-3" /> Kết thúc
              </button>
            )}
            {session.state === "completed" && (
              <button
                type="button"
                onClick={() => {
                  setSession(null);
                  setReview(null);
                }}
                className="px-3 py-1 rounded bg-emerald-600 text-white text-xs font-medium"
              >
                Phiên mới
              </button>
            )}
          </div>
        </div>

        {phaseMsg && (
          <div className="rounded-lg border border-sky-500/30 bg-sky-500/10 p-3 text-sm text-sky-200 flex items-center gap-2">
            <Loader2 className="w-4 h-4 animate-spin shrink-0" />
            <span>{phaseMsg}</span>
          </div>
        )}

        {(errorMsg || session.last_error) && (
          <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-200 flex items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
              <span>{errorMsg ?? session.last_error?.message}</span>
            </div>
            {allowed.has("retry") && (
              <button
                type="button"
                onClick={handleRetry}
                disabled={inFlight}
                className="px-3 py-1 rounded bg-rose-500 text-white text-xs font-medium inline-flex items-center gap-1 shrink-0"
              >
                <RefreshCw className="w-3.5 h-3.5" /> Thử lại
              </button>
            )}
          </div>
        )}

        {/* Active Question + Conversation Thread */}
        {activeQ && (
          <div className="space-y-4">
            {session.visible_turns.map((turn, idx) => (
              <div
                key={turn.prompt_id}
                className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-3"
              >
                <div className="flex items-center justify-between text-xs text-slate-400">
                  <span>
                    {turn.kind === "primary"
                      ? "Câu hỏi chính"
                      : turn.kind === "clarification"
                      ? "Làm rõ ý"
                      : `Follow-up #${idx}`}
                  </span>
                  {turn.assistance_used && (
                    <span className="px-2 py-0.5 rounded bg-amber-500/15 text-amber-300 border border-amber-500/30">
                      Có sử dụng hỗ trợ
                    </span>
                  )}
                </div>
                <div className="text-sm text-slate-100 font-medium leading-relaxed">{turn.prompt_text}</div>

                {idx === 0 && activeQ.snippet && (
                  <pre className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs font-mono text-slate-200 overflow-x-auto">
                    <div className="text-[10px] text-slate-500 mb-1">
                      {activeQ.snippet.path} (L{activeQ.snippet.start_line}-{activeQ.snippet.end_line})
                    </div>
                    {activeQ.snippet.code}
                  </pre>
                )}

                {turn.answer !== null && turn.answer !== undefined && (
                  <div className="rounded-lg border border-slate-700/60 bg-slate-950/70 p-3 text-sm text-slate-200">
                    <div className="text-[11px] text-slate-400 mb-1">
                      {turn.attempt_status === "skipped" ? "Đã bỏ qua câu này" : "Câu trả lời của bạn:"}
                    </div>
                    {turn.answer && <div className="whitespace-pre-wrap">{turn.answer}</div>}
                  </div>
                )}

                {turn.feedback && (
                  <div className="text-xs text-sky-200 bg-sky-500/10 border border-sky-500/20 rounded-lg p-2.5">
                    <span className="font-semibold">Nhận xét ({turn.evaluation_status}): </span>
                    {turn.feedback}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}

        {/* Revealed Hints */}
        {session.revealed_hints.length > 0 && (
          <div className="space-y-2">
            {session.revealed_hints.map((h) => (
              <div
                key={h.level}
                className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-100 space-y-2"
              >
                <div className="font-semibold text-amber-300 flex items-center gap-1.5">
                  <Lightbulb className="w-3.5 h-3.5" /> Gợi ý {h.level}/3
                </div>
                <div>{h.text}</div>
                {h.evidence_refs.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {h.evidence_refs.map((ref) => (
                      <EvidenceChip key={ref.id} sourceRef={ref} onClick={(r) => void handleOpenRef(r)} />
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}

        {/* Answer Input when awaiting_answer */}
        {session.state === "awaiting_answer" && activeQ && (
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
            <textarea
              rows={4}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                  e.preventDefault();
                  void handleSubmitAnswer();
                }
              }}
              placeholder="Nhập câu trả lời vấn đáp của bạn... (Ctrl+Enter để gửi)"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 p-3 text-sm text-slate-100 focus:outline-none focus:border-emerald-500"
            />
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={inFlight || !draft.trim()}
                onClick={() => void handleSubmitAnswer()}
                className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-medium inline-flex items-center gap-1.5 disabled:opacity-50"
              >
                <Send className="w-4 h-4" /> Gửi câu trả lời
              </button>
              {allowed.has("hint") && (
                <button
                  type="button"
                  disabled={inFlight}
                  onClick={handleHint}
                  className="px-3 py-2 rounded-lg border border-amber-500/40 bg-amber-500/10 hover:bg-amber-500/20 text-amber-200 text-sm inline-flex items-center gap-1.5 disabled:opacity-50"
                >
                  <Lightbulb className="w-4 h-4" /> Hint ({session.revealed_hints.length}/3)
                </button>
              )}
              {allowed.has("explain") && (
                <button
                  type="button"
                  disabled={inFlight}
                  onClick={handleExplain}
                  className="px-3 py-2 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 text-slate-200 text-sm inline-flex items-center gap-1.5 disabled:opacity-50"
                >
                  <Eye className="w-4 h-4" /> Xem lời giải
                </button>
              )}
              {allowed.has("skip") && (
                <button
                  type="button"
                  disabled={inFlight}
                  onClick={() => void handleSkip()}
                  className="px-3 py-2 rounded-lg border border-slate-700 text-slate-300 hover:bg-slate-800 text-sm inline-flex items-center gap-1.5 disabled:opacity-50"
                >
                  <SkipForward className="w-4 h-4" /> Bỏ qua
                </button>
              )}
            </div>
          </div>
        )}

        {/* Review & Explanation Section */}
        {(session.state === "review" || session.state === "completed") && (
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                {session.feedback?.status === "correct" ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                ) : (
                  <HelpCircle className="w-4 h-4 text-sky-400" />
                )}
                <span>
                  {session.state === "completed"
                    ? "Đã hoàn thành phiên luyện tập"
                    : `Tổng kết câu hỏi (${session.feedback?.status ?? "đã xem"})`}
                </span>
              </div>
              <div className="flex flex-wrap gap-2">
                {allowed.has("explain") && !activeEntry?.explanation && (
                  <button
                    type="button"
                    disabled={inFlight}
                    onClick={handleExplain}
                    className="px-3 py-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 hover:bg-sky-500/25 text-sky-200 text-xs font-medium inline-flex items-center gap-1.5"
                  >
                    <BookOpen className="w-3.5 h-3.5" /> Giải thích chi tiết
                  </button>
                )}
                {allowed.has("workflow") && (
                  <button
                    type="button"
                    disabled={inFlight}
                    onClick={handleWorkflow}
                    className="px-3 py-1.5 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium inline-flex items-center gap-1.5"
                  >
                    <GitBranch className="w-3.5 h-3.5" /> Sơ đồ luồng
                  </button>
                )}
                {allowed.has("deeper") && (
                  <button
                    type="button"
                    disabled={inFlight}
                    onClick={handleDeeper}
                    className="px-3 py-1.5 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium inline-flex items-center gap-1.5"
                  >
                    <Sparkles className="w-3.5 h-3.5" /> Hỏi sâu hơn
                  </button>
                )}
                {allowed.has("next") && (
                  <button
                    type="button"
                    disabled={inFlight}
                    onClick={handleNext}
                    className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold inline-flex items-center gap-1.5"
                  >
                    Câu tiếp theo <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>
            </div>

            {session.feedback?.evidence_refs && session.feedback.evidence_refs.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {session.feedback.evidence_refs.map((ref) => (
                  <EvidenceChip key={ref.id} sourceRef={ref} onClick={(r) => void handleOpenRef(r)} />
                ))}
              </div>
            )}

            {activeEntry && (
              <div className="space-y-3 text-xs border-t border-slate-800 pt-3">
                <div>
                  <div className="font-semibold text-emerald-300 mb-1">Đáp án chuẩn tham khảo:</div>
                  <div className="text-slate-200">{activeEntry.reference_answer}</div>
                </div>
                {activeEntry.source_refs.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {activeEntry.source_refs.map((ref) => (
                      <EvidenceChip key={ref.id} sourceRef={ref} onClick={(r) => void handleOpenRef(r)} />
                    ))}
                  </div>
                )}
              </div>
            )}

            {activeEntry?.explanation && (
              <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-4 space-y-2.5 text-xs">
                <div>
                  <span className="font-semibold text-emerald-300">Trả lời trực tiếp: </span>
                  <span className="text-slate-200">{activeEntry.explanation.direct_answer}</span>
                </div>
                <div>
                  <span className="font-semibold text-sky-300">Nguyên lý OS: </span>
                  <span className="text-slate-200">{activeEntry.explanation.concept}</span>
                </div>
                <div>
                  <span className="font-semibold text-sky-300">Ánh xạ mã nguồn: </span>
                  <span className="text-slate-200">{activeEntry.explanation.implementation_mapping}</span>
                </div>
                {activeEntry.explanation.workflow_summary && (
                  <div>
                    <span className="font-semibold text-sky-300">Luồng thực thi: </span>
                    <span className="text-slate-200">{activeEntry.explanation.workflow_summary}</span>
                  </div>
                )}
                {activeEntry.explanation.edge_cases.length > 0 && (
                  <div>
                    <div className="font-semibold text-amber-300 mb-1">Edge cases cần nhớ:</div>
                    <ul className="list-disc pl-5 text-slate-300 space-y-0.5">
                      {activeEntry.explanation.edge_cases.map((ec, i) => (
                        <li key={i}>{ec}</li>
                      ))}
                    </ul>
                  </div>
                )}
                <div className="rounded border border-emerald-500/20 bg-emerald-500/10 p-2.5 text-emerald-100">
                  <div className="font-semibold text-emerald-300 mb-1">Gợi ý trình bày vấn đáp (30–90s):</div>
                  <div>{activeEntry.explanation.viva_ready_response}</div>
                </div>
              </div>
            )}

            {activeEntry?.graph && (
              <SafeMermaidDiagram
                workflow={activeEntry.graph}
                onSelectEvidence={(ref) => void handleOpenRef(ref)}
              />
            )}
          </div>
        )}
      </div>

      {/* Right Context Panel (Collapsible) */}
      {contextOpen && (
        <aside className="w-full lg:w-[460px] shrink-0 border-t lg:border-t-0 lg:border-l border-slate-800 bg-slate-900/40 p-4 flex flex-col gap-3 overflow-y-auto">
          <div className="flex items-center justify-between">
            <div className="flex gap-1">
              {(["source", "diff", "flow"] as const).map((tab) => (
                <button
                  key={tab}
                  type="button"
                  onClick={() => void handleToggleContextPanel(tab)}
                  className={`px-2.5 py-1 rounded text-xs font-medium capitalize ${
                    contextTab === tab
                      ? "bg-emerald-600 text-white"
                      : "bg-slate-800 text-slate-300 hover:bg-slate-700"
                  }`}
                >
                  {tab}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => setContextOpen(false)}
              className="text-xs text-slate-400 hover:text-slate-200"
            >
              Đóng
            </button>
          </div>

          {contextTab === "flow" ? (
            activeEntry?.graph ? (
              <SafeMermaidDiagram
                workflow={activeEntry.graph}
                onSelectEvidence={(ref) => void handleOpenRef(ref)}
              />
            ) : (
              <div className="text-xs text-slate-400 p-4 border border-slate-800 rounded-lg">
                Nhấn "Sơ đồ luồng" sau khi xem đánh giá để dựng đồ thị tĩnh cho câu hỏi này.
              </div>
            )
          ) : (
            <MonacoCodeViewer
              source={sourceView}
              diffFile={diffFile}
              provenanceNotice={provenanceNotice}
              mode={contextTab === "diff" ? "diff" : "source"}
              onModeChange={(m) => setContextTab(m)}
              highlightStart={highlightRange?.start}
              highlightEnd={highlightRange?.end}
              height="520px"
            />
          )}
        </aside>
      )}
    </div>
  );
}
