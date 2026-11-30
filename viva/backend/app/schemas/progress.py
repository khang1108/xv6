"""Progress matrix and session history DTO schemas."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

MasteryLevel = Literal["unpracticed", "needs_review", "developing", "solid"]
SkillName = Literal["theory", "implementation", "workflow", "scenario"]


class SkillCell(BaseModel):
    skill: SkillName
    level: MasteryLevel = "unpracticed"
    eligible: bool = False
    independent_count: int = 0
    assisted_count: int = 0
    distinct_independent_correct: int = 0
    last_practiced_at: str | None = None
    unresolved_gaps: list[str] = Field(default_factory=list)


class TopicProgressRow(BaseModel):
    topic_id: str
    lab_id: str
    slug: str
    title: str
    snapshot_id: str | None = None
    cells: dict[SkillName, SkillCell]


class CoverageSummary(BaseModel):
    practiced_cells: int
    eligible_cells: int


class ProgressView(BaseModel):
    policy_version: str
    coverage: CoverageSummary
    rows: list[TopicProgressRow]


class SessionHistoryItem(BaseModel):
    id: str
    mode: Literal["practice", "mock"]
    state: str
    primary_count: int
    completion_reason: str | None = None
    started_at: str
    ended_at: str | None = None
    labs: list[str] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list)


class HistoryListResponse(BaseModel):
    items: list[SessionHistoryItem] = Field(default_factory=list)
    next_cursor: str | None = None
