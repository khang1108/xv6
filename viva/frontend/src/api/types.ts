export type CapabilityFlag = "supported" | "unknown" | "unsupported";
export type ProviderMode = "openai_compatible" | "stub";

export interface ErrorDetail {
  code: string;
  message: string;
  retryable: boolean;
  operation_id?: string | null;
}

export interface OperationView {
  id: string;
  session_id?: string | null;
  action: string;
  status: "pending" | "succeeded" | "failed" | "canceled";
  phase?: string | null;
  result_pointer?: string | null;
  result?: Record<string, unknown> | null;
  error?: ErrorDetail | null;
  retry_count: number;
  created_at: string;
  completed_at?: string | null;
}

export interface ProviderCapabilities {
  structured_output: CapabilityFlag;
  tool_calling: CapabilityFlag;
  structured_output_override: "auto" | "supported" | "unsupported";
  tool_calling_override: "auto" | "supported" | "unsupported";
}

export interface LastTestInfo {
  status: "untested" | "ok" | "failed";
  message?: string | null;
  tested_at?: string | null;
  latency_ms?: number | null;
}

export interface SettingsView {
  provider_mode: ProviderMode;
  base_url: string;
  model: string;
  key_configured: boolean;
  context_limit: number;
  capabilities: ProviderCapabilities;
  last_test: LastTestInfo;
  remote_privacy_notice: string;
}

export interface SettingsUpdateRequest {
  provider_mode?: ProviderMode;
  base_url?: string;
  model?: string;
  api_key?: string;
  clear_key?: boolean;
  context_limit?: number;
  structured_output_override?: "auto" | "supported" | "unsupported";
  tool_calling_override?: "auto" | "supported" | "unsupported";
}

export interface ConnectionTestRequest {
  provider_mode?: ProviderMode;
  base_url?: string;
  model?: string;
  api_key?: string;
}

export interface ConnectionTestResponse {
  ok: boolean;
  provider_mode: ProviderMode;
  message: string;
  latency_ms?: number | null;
  capabilities: ProviderCapabilities;
  tested_at: string;
}

export interface ReadinessSummary {
  total_labs: number;
  ready_labs: number;
  partial_labs: number;
  missing_labs: number;
  mock_viva_ready: boolean;
  provider_configured: boolean;
}

export interface HealthResponse {
  status: "ok";
  app: string;
  schema_version: string;
  readiness: ReadinessSummary;
}

export type ReadinessStatus = "ready" | "partial" | "failed" | "missing";
export type ProvenanceStatus = "verified_baseline" | "patch_supported" | "unknown";
export type ChangeType = "added" | "modified" | "removed" | "unchanged";

export interface SnapshotSummary {
  id: string;
  lab_id: string;
  content_hash: string;
  baseline_commit?: string | null;
  readiness: "ready" | "partial" | "failed";
  provenance_status: ProvenanceStatus;
  validation: Record<string, unknown>;
  warnings: string[];
  index_version: string;
  created_at: string;
  is_active: boolean;
}

export interface LabSummary {
  id: string;
  title: string;
  description: string;
  topic_count: number;
  readiness: ReadinessStatus;
  provenance_status: ProvenanceStatus;
  active_snapshot?: SnapshotSummary | null;
  warnings: string[];
}

export interface TopicSummary {
  id: string;
  lab_id: string;
  slug: string;
  title: string;
  display_order: number;
  eligible_categories: ("theory" | "implementation" | "scenario")[];
  link_count: number;
  anchors: string[];
}

export interface FileEntry {
  path: string;
  side: "current" | "baseline";
  line_count: number;
  change_type: ChangeType;
  provenance_status: ProvenanceStatus;
  symbol_count: number;
}

export interface SymbolEntry {
  id: string;
  name: string;
  kind: string;
  start_line: number;
  end_line: number;
  change_type: ChangeType;
  provenance_status: ProvenanceStatus;
}

export interface SourceLine {
  line_no: number;
  text: string;
  change_type: ChangeType;
  provenance_status: ProvenanceStatus;
}

export interface SourceResponse {
  snapshot_id: string;
  path: string;
  side: "current" | "baseline";
  start_line: number;
  end_line: number;
  total_lines: number;
  change_type: ChangeType;
  provenance_status: ProvenanceStatus;
  lines: SourceLine[];
  symbols: SymbolEntry[];
  truncated: boolean;
}

export interface DiffHunkView {
  id: string;
  old_path: string;
  new_path: string;
  old_start: number;
  old_count: number;
  new_start: number;
  new_count: number;
  text: string;
  validation_status: string;
}

export interface DiffFileView {
  path: string;
  change_type: ChangeType;
  provenance_status: ProvenanceStatus;
  has_baseline: boolean;
  current_text?: string | null;
  baseline_text?: string | null;
  hunks: DiffHunkView[];
}

export interface DiffResponse {
  snapshot_id: string;
  files: DiffFileView[];
  provenance_notice: string;
}

export interface SearchMatch {
  kind: "source" | "diff" | "spec";
  evidence_id: string;
  path: string;
  symbol?: string | null;
  side: "current" | "baseline";
  start_line?: number | null;
  end_line?: number | null;
  locator?: string | null;
  snippet: string;
  change_type: ChangeType;
  provenance_status: ProvenanceStatus;
}

export interface EvidenceDetail {
  id: string;
  snapshot_id: string;
  kind: "source" | "diff" | "spec";
  path: string;
  symbol?: string | null;
  side: "current" | "baseline";
  start_line?: number | null;
  end_line?: number | null;
  locator?: string | null;
  change_type: ChangeType;
  provenance_status: ProvenanceStatus;
  excerpt: string;
}

export interface GitImportRequest {
  lab_id: "lab01" | "lab02" | "lab03";
  baseline_ref: string;
  target_ref: string;
  spec_paths: string[];
  guideline_paths: string[];
}

export interface SourceRef {
  id: string;
  snapshot_id: string;
  path: string;
  symbol?: string | null;
  side: "current" | "baseline";
  start_line: number;
  end_line: number;
  change_type: ChangeType;
  provenance_status: ProvenanceStatus;
}

export interface SpecRef {
  id: string;
  document_id: string;
  snapshot_id: string;
  document_name: string;
  role: "spec" | "guideline";
  locator: string;
}

export interface WorkflowNodeView {
  id: string;
  label: string;
  kind: "entry" | "process" | "decision" | "syscall" | "memory" | "io" | "exit";
  evidence_refs: SourceRef[];
}

export interface WorkflowEdgeView {
  from: string;
  to: string;
  label: string;
  relation: string;
  assumption: boolean;
  evidence_refs: SourceRef[];
}

export interface WorkflowResponse {
  snapshot_id: string;
  topic_id: string;
  title: string;
  diagram_type: "flowchart" | "sequence" | "call_graph";
  mermaid_code: string;
  nodes: WorkflowNodeView[];
  edges: WorkflowEdgeView[];
  assumptions: string[];
  textual_steps: string[];
  static_analysis_notice: string;
}

export type SessionMode = "practice" | "mock";
export type SessionState =
  | "ready"
  | "generating"
  | "awaiting_answer"
  | "hinting"
  | "evaluating"
  | "review"
  | "completed"
  | "error";
export type QuestionCategory = "theory" | "implementation" | "scenario";
export type DifficultyLevel = "auto" | "basic" | "intermediate" | "advanced";
export type PracticeStrategy = "adaptive" | "coverage" | "random" | "workflow";

export interface PublicQuestion {
  id: string;
  prompt_id: string;
  kind: "primary" | "follow_up" | "clarification";
  lab_id: string;
  topic_id: string;
  topic_title: string;
  category: QuestionCategory;
  strategy: string;
  difficulty: "basic" | "intermediate" | "advanced";
  text: string;
  snippet?: {
    path: string;
    side: "current" | "baseline";
    start_line: number;
    end_line: number;
    code: string;
  } | null;
}

export interface VisibleTurn {
  prompt_id: string;
  kind: "primary" | "follow_up" | "clarification";
  prompt_text: string;
  answer?: string | null;
  attempt_status?: string | null;
  feedback?: string | null;
  evaluation_status?: string | null;
  assistance_used: boolean;
  created_at: string;
}

export interface RevealedHint {
  level: 1 | 2 | 3;
  text: string;
  evidence_refs: SourceRef[];
  shown_at: string;
}

export interface PublicMisconception {
  claim: string;
  correction: string;
  evidence_refs: SourceRef[];
}

export interface PublicFeedback {
  status: "correct" | "partial" | "incorrect" | "unclear" | "insufficient_evidence";
  feedback: string;
  correct_concept_ids: string[];
  missing_concept_ids: string[];
  misconceptions: PublicMisconception[];
  suggested_action: string;
  confidence_note?: string | null;
  evidence_refs: SourceRef[];
  spec_refs: SpecRef[];
}

export interface MockProgress {
  current_slot: number;
  total_slots: number;
  per_lab: Record<string, { done: number; skipped: number; total: number }>;
  neutral_confirmation?: string | null;
}

export interface LayeredExplanation {
  direct_answer: string;
  concept: string;
  implementation_mapping: string;
  workflow_summary: string;
  edge_cases: string[];
  viva_ready_response: string;
  assumptions: string[];
  source_refs: SourceRef[];
  spec_refs: SpecRef[];
}

export interface SessionView {
  id: string;
  mode: SessionMode;
  state: SessionState;
  state_version: number;
  pinned_snapshots: Record<string, string>;
  scope: { lab_ids?: string[]; topic_ids?: string[] };
  active_question?: PublicQuestion | null;
  allowed_actions: string[];
  primary_count: number;
  follow_up_count: number;
  deeper_count: number;
  assistance_active: Record<string, boolean>;
  mock_progress?: MockProgress | null;
  visible_turns: VisibleTurn[];
  revealed_hints: RevealedHint[];
  feedback?: PublicFeedback | null;
  review_available: boolean;
  last_error?: ErrorDetail | null;
  active_operation?: OperationView | null;
  completion_reason?: string | null;
}

export interface ReviewEntry {
  question_id: string;
  mock_slot?: number | null;
  lab_id: string;
  topic_id: string;
  topic_title: string;
  snapshot_id: string;
  category: QuestionCategory;
  strategy: string;
  difficulty: "basic" | "intermediate" | "advanced";
  question_text: string;
  objective: string;
  valid_status: string;
  reference_answer: string;
  expected_concepts: { id: string; description: string; essential: boolean }[];
  turns: VisibleTurn[];
  evaluation?: PublicFeedback | null;
  explanation?: LayeredExplanation | null;
  graph?: WorkflowResponse | null;
  source_refs: SourceRef[];
  spec_refs: SpecRef[];
  slot_status?: string | null;
}

export interface ReviewView {
  session_id: string;
  mode: SessionMode;
  completion_reason?: string | null;
  entries: ReviewEntry[];
  understood_concepts: string[];
  missing_concepts: string[];
  weak_topic_ids: string[];
  recommendations: string[];
}

export type MasteryLevel = "unpracticed" | "needs_review" | "developing" | "solid";
export type SkillName = "theory" | "implementation" | "workflow" | "scenario";

export interface SkillCell {
  skill: SkillName;
  level: MasteryLevel;
  eligible: boolean;
  independent_count: number;
  assisted_count: number;
  distinct_independent_correct: number;
  last_practiced_at?: string | null;
  unresolved_gaps: string[];
}

export interface TopicProgressRow {
  topic_id: string;
  lab_id: string;
  slug: string;
  title: string;
  snapshot_id?: string | null;
  cells: Record<SkillName, SkillCell>;
}

export interface ProgressView {
  policy_version: string;
  coverage: {
    practiced_cells: number;
    eligible_cells: number;
  };
  rows: TopicProgressRow[];
}

export interface SessionHistoryItem {
  id: string;
  mode: SessionMode;
  state: SessionState;
  primary_count: number;
  completion_reason?: string | null;
  started_at: string;
  ended_at?: string | null;
  labs: string[];
  topics: string[];
}

export interface HistoryListResponse {
  items: SessionHistoryItem[];
  next_cursor?: string | null;
}

// -------- Code Lab --------

export type CodeLabDifficulty = "Easy" | "Medium" | "Hard";
export type ExerciseSolveStatus = "todo" | "attempted" | "solved";
export type WorkspaceFileStatus = "unchanged" | "modified" | "added" | "deleted";

export interface SubmissionSummary {
  id: string;
  passed_all: boolean;
  passed_count: number;
  total_count: number;
  compile_ok: boolean;
  duration_ms: number;
  created_at: string;
}

export interface ExerciseSummary {
  topic_id: string;
  lab_id: string;
  slug: string;
  title: string;
  difficulty: CodeLabDifficulty;
  summary: string;
  workspace_initialized: boolean;
  status: ExerciseSolveStatus;
  last_submission?: SubmissionSummary | null;
}

export interface ExerciseDetail extends ExerciseSummary {
  description_md: string;
  requirements: string[];
  file_hints: string[];
  default_open_files: string[];
  sample_commands: string[];
  starter_template_path?: string | null;
  starter_template_content?: string | null;
}

export interface WorkspaceFileEntry {
  path: string;
  is_dir: boolean;
  size: number;
  status: WorkspaceFileStatus;
}

export interface WorkspaceTreeResponse {
  slug: string;
  initialized: boolean;
  qemu_running: boolean;
  entries: WorkspaceFileEntry[];
}

export interface WorkspaceFileContentResponse {
  slug: string;
  path: string;
  content: string;
  baseline_content?: string | null;
  status: "unchanged" | "modified" | "added";
}

export interface BuildDiagnostic {
  path: string;
  line: number;
  column: number;
  severity: "error" | "warning";
  message: string;
}

export interface WorkspaceBuildResponse {
  ok: boolean;
  exit_code: number;
  output: string;
  diagnostics: BuildDiagnostic[];
  duration_ms: number;
}

export interface TestCaseResult {
  id: string;
  name: string;
  passed: boolean;
  expected: string;
  actual: string;
  detail: string;
  duration_ms: number;
}

export interface SubmitGradeResponse {
  submission_id: string;
  topic_id: string;
  slug: string;
  compile_ok: boolean;
  compile_output: string;
  diagnostics: BuildDiagnostic[];
  passed_all: boolean;
  passed_count: number;
  total_count: number;
  results: TestCaseResult[];
  total_duration_ms: number;
  created_at: string;
}
