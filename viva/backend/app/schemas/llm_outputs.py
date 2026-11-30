"""Internal-only Pydantic schemas for structured LLM outputs (never exposed directly before review)."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class ExpectedConcept(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    description: str = Field(..., min_length=3)
    essential: bool = True


class MisconceptionItem(BaseModel):
    claim: str
    correction: str
    evidence_ids: list[str] = Field(default_factory=list)


class QuestionDraft(BaseModel):
    topic_id: str
    category: Literal["theory", "implementation", "scenario"]
    strategy: str
    difficulty: Literal["basic", "intermediate", "advanced"]
    text: str = Field(..., min_length=10)
    objective: str = Field(..., min_length=5)
    expected_concepts: list[ExpectedConcept] = Field(..., min_length=1)
    reference_answer: str = Field(..., min_length=10)
    possible_misconceptions: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)


class EvaluationDraft(BaseModel):
    status: Literal["correct", "partial", "incorrect", "unclear", "insufficient_evidence"]
    correct_concept_ids: list[str] = Field(default_factory=list)
    missing_concept_ids: list[str] = Field(default_factory=list)
    misconceptions: list[MisconceptionItem] = Field(default_factory=list)
    skills_exercised: list[Literal["theory", "implementation", "workflow", "scenario"]] = Field(
        default_factory=list
    )
    short_feedback: str = Field(..., min_length=3)
    suggested_action: Literal["consolidate", "follow_up", "clarify", "hint_or_retry", "mark_insufficient"]
    follow_up_target: str | None = None
    follow_up_question: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    confidence_note: str | None = None


class FollowUpDraft(BaseModel):
    question_text: str = Field(..., min_length=8)
    target_concept_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class HintDraft(BaseModel):
    level: Literal[1, 2, 3]
    text: str = Field(..., min_length=8)
    evidence_ids: list[str] = Field(default_factory=list)


class ExplanationDraft(BaseModel):
    direct_answer: str = Field(..., min_length=10)
    concept: str = Field(..., min_length=5)
    implementation_mapping: str = Field(..., min_length=5)
    workflow_summary: str = ""
    edge_cases: list[str] = Field(default_factory=list)
    viva_ready_response: str = Field(..., min_length=15)
    assumptions: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class WorkflowNodeDraft(BaseModel):
    id: str = Field(..., min_length=1, max_length=40)
    label: str = Field(..., min_length=1, max_length=120)
    kind: Literal["entry", "process", "decision", "syscall", "memory", "io", "exit"] = "process"
    evidence_ids: list[str] = Field(default_factory=list)


class WorkflowEdgeDraft(BaseModel):
    from_node: str = Field(..., alias="from")
    to_node: str = Field(..., alias="to")
    label: str = ""
    relation: str = "flow"
    evidence_ids: list[str] = Field(default_factory=list)
    assumption: bool = False

    model_config = {"populate_by_name": True}


class WorkflowGraphDraft(BaseModel):
    title: str = Field(..., min_length=3, max_length=160)
    diagram_type: Literal["flowchart", "sequence", "call_graph"] = "flowchart"
    nodes: list[WorkflowNodeDraft] = Field(..., min_length=1, max_length=25)
    edges: list[WorkflowEdgeDraft] = Field(default_factory=list, max_length=40)
    assumptions: list[str] = Field(default_factory=list)
