"""Public learning session, QA, review, and action DTOs."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

from app.schemas.common import ActionRequest, ErrorDetail, OperationView, SourceRef, SpecRef
from app.schemas.knowledge import WorkflowResponse

SessionMode = Literal["practice", "mock"]
SessionState = Literal[
    "ready",
    "generating",
    "awaiting_answer",
    "hinting",
    "evaluating",
    "review",
    "completed",
    "error",
]
QuestionCategory = Literal["theory", "implementation", "scenario"]
DifficultyLevel = Literal["auto", "basic", "intermediate", "advanced"]
PracticeStrategy = Literal["adaptive", "coverage", "random", "workflow"]


class ScopeConfig(BaseModel):
    lab_ids: list[Literal["lab01", "lab02", "lab03"]] = Field(
        default_factory=lambda: ["lab01", "lab02", "lab03"]
    )
    topic_ids: list[str] = Field(default_factory=list)


class CreateSessionRequest(BaseModel):
    mode: SessionMode = "practice"
    scope: ScopeConfig = Field(default_factory=ScopeConfig)
    strategy: PracticeStrategy = "adaptive"
    difficulty: DifficultyLevel = "auto"
    client_action_id: str = Field(..., min_length=1, max_length=128)


class AnswerRequest(ActionRequest):
    answer: str = Field(..., min_length=1)


class AssistanceRequest(ActionRequest):
    kind: Literal["source", "diff", "flow"]


class DeeperRequest(ActionRequest):
    focus: str | None = None


class RetryRequest(ActionRequest):
    failed_operation_id: str | None = None


class SessionWorkflowRequest(ActionRequest):
    symbol: str | None = None


class QuestionSnippet(BaseModel):
    path: str
    side: Literal["current", "baseline"] = "current"
    start_line: int
    end_line: int
    code: str


class PublicQuestion(BaseModel):
    id: str
    prompt_id: str
    kind: Literal["primary", "follow_up", "clarification"]
    lab_id: str
    topic_id: str
    topic_title: str
    category: QuestionCategory
    strategy: str
    difficulty: Literal["basic", "intermediate", "advanced"]
    text: str
    snippet: QuestionSnippet | None = None


class VisibleTurn(BaseModel):
    prompt_id: str
    kind: Literal["primary", "follow_up", "clarification"]
    prompt_text: str
    answer: str | None = None
    attempt_status: str | None = None
    feedback: str | None = None
    evaluation_status: str | None = None
    assistance_used: bool = False
    created_at: str


class RevealedHint(BaseModel):
    level: Literal[1, 2, 3]
    text: str
    evidence_refs: list[SourceRef] = Field(default_factory=list)
    shown_at: str


class PublicMisconception(BaseModel):
    claim: str
    correction: str
    evidence_refs: list[SourceRef] = Field(default_factory=list)


class PublicFeedback(BaseModel):
    status: Literal["correct", "partial", "incorrect", "unclear", "insufficient_evidence"]
    feedback: str
    correct_concept_ids: list[str] = Field(default_factory=list)
    missing_concept_ids: list[str] = Field(default_factory=list)
    misconceptions: list[PublicMisconception] = Field(default_factory=list)
    suggested_action: str
    confidence_note: str | None = None
    evidence_refs: list[SourceRef] = Field(default_factory=list)
    spec_refs: list[SpecRef] = Field(default_factory=list)


class MockProgress(BaseModel):
    current_slot: int
    total_slots: int = 9
    per_lab: dict[str, dict[str, int]] = Field(default_factory=dict)
    neutral_confirmation: str | None = None


class LayeredExplanation(BaseModel):
    direct_answer: str
    concept: str
    implementation_mapping: str
    workflow_summary: str = ""
    edge_cases: list[str] = Field(default_factory=list)
    viva_ready_response: str
    assumptions: list[str] = Field(default_factory=list)
    source_refs: list[SourceRef] = Field(default_factory=list)
    spec_refs: list[SpecRef] = Field(default_factory=list)


class SessionView(BaseModel):
    id: str
    mode: SessionMode
    state: SessionState
    state_version: int
    pinned_snapshots: dict[str, str]
    scope: dict
    active_question: PublicQuestion | None = None
    allowed_actions: list[str] = Field(default_factory=list)
    primary_count: int = 0
    follow_up_count: int = 0
    deeper_count: int = 0
    assistance_active: dict[str, bool] = Field(default_factory=dict)
    mock_progress: MockProgress | None = None
    visible_turns: list[VisibleTurn] = Field(default_factory=list)
    revealed_hints: list[RevealedHint] = Field(default_factory=list)
    feedback: PublicFeedback | None = None
    review_available: bool = False
    last_error: ErrorDetail | None = None
    active_operation: OperationView | None = None
    completion_reason: str | None = None


class ReviewEntry(BaseModel):
    question_id: str
    mock_slot: int | None = None
    lab_id: str
    topic_id: str
    topic_title: str
    snapshot_id: str
    category: QuestionCategory
    strategy: str
    difficulty: Literal["basic", "intermediate", "advanced"]
    question_text: str
    objective: str
    valid_status: str
    reference_answer: str
    expected_concepts: list[dict] = Field(default_factory=list)
    turns: list[VisibleTurn] = Field(default_factory=list)
    evaluation: PublicFeedback | None = None
    explanation: LayeredExplanation | None = None
    graph: WorkflowResponse | None = None
    source_refs: list[SourceRef] = Field(default_factory=list)
    spec_refs: list[SpecRef] = Field(default_factory=list)
    slot_status: str | None = None


class ReviewView(BaseModel):
    session_id: str
    mode: SessionMode
    completion_reason: str | None = None
    entries: list[ReviewEntry] = Field(default_factory=list)
    understood_concepts: list[str] = Field(default_factory=list)
    missing_concepts: list[str] = Field(default_factory=list)
    weak_topic_ids: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
