import type {
  ConnectionTestRequest,
  ConnectionTestResponse,
  DifficultyLevel,
  DiffResponse,
  ErrorDetail,
  EvidenceDetail,
  ExerciseDetail,
  ExerciseSummary,
  FileEntry,
  GitImportRequest,
  HealthResponse,
  HistoryListResponse,
  LabSummary,
  OperationView,
  PracticeStrategy,
  ProgressView,
  ReviewView,
  SearchMatch,
  SessionMode,
  SessionView,
  SettingsUpdateRequest,
  SettingsView,
  SnapshotSummary,
  SourceResponse,
  SubmissionSummary,
  SubmitGradeResponse,
  TopicSummary,
  WorkspaceBuildResponse,
  WorkspaceFileContentResponse,
  WorkspaceTreeResponse,
} from "./types";

export class ApiClientError extends Error {
  detail: ErrorDetail;
  httpStatus: number;

  constructor(detail: ErrorDetail, httpStatus: number) {
    super(detail.message);
    this.detail = detail;
    this.httpStatus = httpStatus;
  }
}

export function newClientActionId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `act_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`/api/v1${path}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(init?.headers ?? {}),
    },
  });

  if (!resp.ok) {
    let detail: ErrorDetail = {
      code: "HTTP_ERROR",
      message: `Lỗi máy chủ (${resp.status}).`,
      retryable: resp.status >= 500 || resp.status === 429,
    };
    try {
      const json = await resp.json();
      if (json?.error?.code && json?.error?.message) {
        detail = json.error as ErrorDetail;
      }
    } catch {
      // keep generic error detail
    }
    throw new ApiClientError(detail, resp.status);
  }

  return (await resp.json()) as T;
}

export async function pollOperation(
  operationId: string,
  options?: {
    onPhase?: (phase: string | null | undefined, op: OperationView) => void;
    signal?: AbortSignal;
    intervalMs?: number;
  }
): Promise<OperationView> {
  const intervalMs = options?.intervalMs ?? 250;
  for (;;) {
    if (options?.signal?.aborted) {
      throw new ApiClientError(
        { code: "ABORTED", message: "Đã hủy theo dõi tác vụ.", retryable: false, operation_id: operationId },
        0
      );
    }
    const op = await apiFetch<OperationView>(`/operations/${operationId}`, {
      signal: options?.signal,
    });
    options?.onPhase?.(op.phase, op);
    if (op.status === "succeeded") {
      return op;
    }
    if (op.status === "failed") {
      throw new ApiClientError(
        op.error ?? {
          code: "OPERATION_FAILED",
          message: "Tác vụ xử lý thất bại.",
          retryable: true,
          operation_id: op.id,
        },
        500
      );
    }
    if (op.status === "canceled") {
      throw new ApiClientError(
        {
          code: "OPERATION_CANCELED",
          message: "Tác vụ đã bị hủy.",
          retryable: false,
          operation_id: op.id,
        },
        409
      );
    }
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
}

export const api = {
  getHealth: () => apiFetch<HealthResponse>("/health"),
  getSettings: () => apiFetch<SettingsView>("/settings"),
  updateSettings: (payload: SettingsUpdateRequest) =>
    apiFetch<SettingsView>("/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  testSettings: (payload?: ConnectionTestRequest) =>
    apiFetch<ConnectionTestResponse>("/settings/test", {
      method: "POST",
      body: JSON.stringify(payload ?? {}),
    }),
  listLabs: () => apiFetch<LabSummary[]>("/labs"),
  listTopics: (labId: string, snapshotId?: string) =>
    apiFetch<TopicSummary[]>(
      `/labs/${labId}/topics${snapshotId ? `?snapshot_id=${encodeURIComponent(snapshotId)}` : ""}`
    ),
  listSnapshots: (labId: string) => apiFetch<SnapshotSummary[]>(`/labs/${labId}/snapshots`),
  importLabMultipart: (formData: FormData) =>
    apiFetch<OperationView>("/labs/import", {
      method: "POST",
      body: formData,
    }),
  importLabGit: (payload: GitImportRequest) =>
    apiFetch<OperationView>("/labs/import-git", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listFiles: (labId: string, params?: { snapshotId?: string; prefix?: string; side?: string; limit?: number }) => {
    const qs = new URLSearchParams();
    if (params?.snapshotId) qs.set("snapshot_id", params.snapshotId);
    if (params?.prefix) qs.set("prefix", params.prefix);
    if (params?.side) qs.set("side", params.side);
    if (params?.limit) qs.set("limit", String(params.limit));
    const s = qs.toString();
    return apiFetch<FileEntry[]>(`/labs/${labId}/files${s ? `?${s}` : ""}`);
  },
  getSource: (
    labId: string,
    path: string,
    params?: { snapshotId?: string; side?: "current" | "baseline"; startLine?: number; endLine?: number }
  ) => {
    const qs = new URLSearchParams({ path });
    if (params?.snapshotId) qs.set("snapshot_id", params.snapshotId);
    if (params?.side) qs.set("side", params.side);
    if (params?.startLine) qs.set("start_line", String(params.startLine));
    if (params?.endLine) qs.set("end_line", String(params.endLine));
    return apiFetch<SourceResponse>(`/labs/${labId}/source?${qs.toString()}`);
  },
  getDiff: (labId: string, params?: { snapshotId?: string; path?: string }) => {
    const qs = new URLSearchParams();
    if (params?.snapshotId) qs.set("snapshot_id", params.snapshotId);
    if (params?.path) qs.set("path", params.path);
    const s = qs.toString();
    return apiFetch<DiffResponse>(`/labs/${labId}/diff${s ? `?${s}` : ""}`);
  },
  searchKnowledge: (labId: string, q: string, snapshotId?: string) => {
    const qs = new URLSearchParams({ q });
    if (snapshotId) qs.set("snapshot_id", snapshotId);
    return apiFetch<SearchMatch[]>(`/labs/${labId}/search?${qs.toString()}`);
  },
  getEvidence: (evidenceId: string, snapshotId?: string) =>
    apiFetch<EvidenceDetail>(
      `/evidence/${evidenceId}${snapshotId ? `?snapshot_id=${encodeURIComponent(snapshotId)}` : ""}`
    ),
  generateLabWorkflow: (labId: string, payload: { snapshot_id?: string; topic_id: string; symbol?: string }) =>
    apiFetch<OperationView>(`/labs/${labId}/workflow`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  createSession: (payload: {
    mode: SessionMode;
    scope: { lab_ids: ("lab01" | "lab02" | "lab03")[]; topic_ids: string[] };
    strategy?: PracticeStrategy;
    difficulty?: DifficultyLevel;
    client_action_id?: string;
  }) =>
    apiFetch<SessionView>("/sessions", {
      method: "POST",
      body: JSON.stringify({
        ...payload,
        strategy: payload.strategy ?? "adaptive",
        difficulty: payload.difficulty ?? "auto",
        client_action_id: payload.client_action_id ?? newClientActionId(),
      }),
    }),
  getSession: (sessionId: string) => apiFetch<SessionView>(`/sessions/${sessionId}`),
  nextQuestion: (sessionId: string, expectedStateVersion: number, clientActionId?: string) =>
    apiFetch<OperationView>(`/sessions/${sessionId}/next`, {
      method: "POST",
      body: JSON.stringify({
        client_action_id: clientActionId ?? newClientActionId(),
        expected_state_version: expectedStateVersion,
      }),
    }),
  submitAnswer: (
    sessionId: string,
    payload: {
      expected_state_version: number;
      question_id: string;
      prompt_id: string;
      answer: string;
      client_action_id?: string;
    }
  ) =>
    apiFetch<OperationView>(`/sessions/${sessionId}/answer`, {
      method: "POST",
      body: JSON.stringify({
        ...payload,
        client_action_id: payload.client_action_id ?? newClientActionId(),
      }),
    }),
  requestHint: (sessionId: string, expectedStateVersion: number) =>
    apiFetch<OperationView>(`/sessions/${sessionId}/hint`, {
      method: "POST",
      body: JSON.stringify({
        client_action_id: newClientActionId(),
        expected_state_version: expectedStateVersion,
      }),
    }),
  recordAssistance: (
    sessionId: string,
    expectedStateVersion: number,
    kind: "source" | "diff" | "flow"
  ) =>
    apiFetch<SessionView>(`/sessions/${sessionId}/assistance`, {
      method: "POST",
      body: JSON.stringify({
        client_action_id: newClientActionId(),
        expected_state_version: expectedStateVersion,
        kind,
      }),
    }),
  requestExplain: (sessionId: string, expectedStateVersion: number, questionId?: string) =>
    apiFetch<OperationView>(`/sessions/${sessionId}/explain`, {
      method: "POST",
      body: JSON.stringify({
        client_action_id: newClientActionId(),
        expected_state_version: expectedStateVersion,
        question_id: questionId,
      }),
    }),
  askDeeper: (sessionId: string, expectedStateVersion: number, focus?: string) =>
    apiFetch<OperationView>(`/sessions/${sessionId}/deeper`, {
      method: "POST",
      body: JSON.stringify({
        client_action_id: newClientActionId(),
        expected_state_version: expectedStateVersion,
        focus,
      }),
    }),
  skipQuestion: (sessionId: string, expectedStateVersion: number) =>
    apiFetch<SessionView>(`/sessions/${sessionId}/skip`, {
      method: "POST",
      body: JSON.stringify({
        client_action_id: newClientActionId(),
        expected_state_version: expectedStateVersion,
      }),
    }),
  requestSessionWorkflow: (
    sessionId: string,
    expectedStateVersion: number,
    questionId?: string,
    symbol?: string
  ) =>
    apiFetch<OperationView>(`/sessions/${sessionId}/workflow`, {
      method: "POST",
      body: JSON.stringify({
        client_action_id: newClientActionId(),
        expected_state_version: expectedStateVersion,
        question_id: questionId,
        symbol,
      }),
    }),
  endSession: (sessionId: string, expectedStateVersion: number) =>
    apiFetch<SessionView>(`/sessions/${sessionId}/end`, {
      method: "POST",
      body: JSON.stringify({
        client_action_id: newClientActionId(),
        expected_state_version: expectedStateVersion,
      }),
    }),
  retryOperation: (sessionId: string, expectedStateVersion: number, failedOperationId?: string) =>
    apiFetch<OperationView>(`/sessions/${sessionId}/retry`, {
      method: "POST",
      body: JSON.stringify({
        client_action_id: newClientActionId(),
        expected_state_version: expectedStateVersion,
        failed_operation_id: failedOperationId,
      }),
    }),
  getSessionReview: (sessionId: string) => apiFetch<ReviewView>(`/sessions/${sessionId}/review`),
  getProgress: (labId?: string) =>
    apiFetch<ProgressView>(`/progress${labId ? `?lab_id=${encodeURIComponent(labId)}` : ""}`),
  listHistory: (params?: { mode?: string; lab_id?: string; cursor?: string }) => {
    const qs = new URLSearchParams();
    if (params?.mode) qs.set("mode", params.mode);
    if (params?.lab_id) qs.set("lab_id", params.lab_id);
    if (params?.cursor) qs.set("cursor", params.cursor);
    const s = qs.toString();
    return apiFetch<HistoryListResponse>(`/history${s ? `?${s}` : ""}`);
  },
  getHistoryReview: (sessionId: string) => apiFetch<ReviewView>(`/history/${sessionId}`),

  // Code Lab endpoints
  listExercises: () => apiFetch<ExerciseSummary[]>("/codelab/exercises"),
  getExercise: (slug: string) => apiFetch<ExerciseDetail>(`/codelab/exercises/${encodeURIComponent(slug)}`),
  initWorkspace: (slug: string) =>
    apiFetch<WorkspaceTreeResponse>(`/codelab/workspaces/${encodeURIComponent(slug)}/init`, {
      method: "POST",
    }),
  resetWorkspace: (slug: string) =>
    apiFetch<WorkspaceTreeResponse>(`/codelab/workspaces/${encodeURIComponent(slug)}/reset`, {
      method: "POST",
    }),
  getWorkspaceTree: (slug: string) =>
    apiFetch<WorkspaceTreeResponse>(`/codelab/workspaces/${encodeURIComponent(slug)}/tree`),
  readWorkspaceFile: (slug: string, path: string) =>
    apiFetch<WorkspaceFileContentResponse>(
      `/codelab/workspaces/${encodeURIComponent(slug)}/file?path=${encodeURIComponent(path)}`
    ),
  writeWorkspaceFile: (slug: string, path: string, content: string) =>
    apiFetch<WorkspaceFileContentResponse>(`/codelab/workspaces/${encodeURIComponent(slug)}/file`, {
      method: "PUT",
      body: JSON.stringify({ path, content }),
    }),
  createWorkspaceEntry: (slug: string, path: string, content = "", isDir = false) =>
    apiFetch<WorkspaceTreeResponse>(`/codelab/workspaces/${encodeURIComponent(slug)}/file`, {
      method: "POST",
      body: JSON.stringify({ path, content, is_dir: isDir }),
    }),
  renameWorkspaceEntry: (slug: string, oldPath: string, newPath: string) =>
    apiFetch<WorkspaceTreeResponse>(`/codelab/workspaces/${encodeURIComponent(slug)}/rename`, {
      method: "POST",
      body: JSON.stringify({ old_path: oldPath, new_path: newPath }),
    }),
  deleteWorkspaceEntry: (slug: string, path: string) =>
    apiFetch<WorkspaceTreeResponse>(
      `/codelab/workspaces/${encodeURIComponent(slug)}/file?path=${encodeURIComponent(path)}`,
      { method: "DELETE" }
    ),
  revertWorkspaceFile: (slug: string, path: string) =>
    apiFetch<WorkspaceTreeResponse>(
      `/codelab/workspaces/${encodeURIComponent(slug)}/revert?path=${encodeURIComponent(path)}`,
      { method: "POST" }
    ),
  buildWorkspace: (slug: string) =>
    apiFetch<WorkspaceBuildResponse>(`/codelab/workspaces/${encodeURIComponent(slug)}/build`, {
      method: "POST",
    }),
  stopWorkspaceQemu: (slug: string) =>
    apiFetch<{ stopped: boolean }>(`/codelab/workspaces/${encodeURIComponent(slug)}/qemu/stop`, {
      method: "POST",
    }),
  submitWorkspace: (slug: string) =>
    apiFetch<SubmitGradeResponse>(`/codelab/workspaces/${encodeURIComponent(slug)}/submit`, {
      method: "POST",
    }),
  listWorkspaceSubmissions: (slug: string) =>
    apiFetch<SubmissionSummary[]>(`/codelab/workspaces/${encodeURIComponent(slug)}/submissions`),
};

export function getQemuWsUrl(slug: string): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/api/v1/codelab/ws/qemu/${encodeURIComponent(slug)}`;
}
