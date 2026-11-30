"""Knowledge Engine schemas (labs, topics, snapshots, source, diff, evidence, import)."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field

ReadinessStatus = Literal["ready", "partial", "failed", "missing"]
ProvenanceStatus = Literal["verified_baseline", "patch_supported", "unknown"]
ChangeType = Literal["added", "modified", "removed", "unchanged"]


class SnapshotSummary(BaseModel):
    id: str
    lab_id: str
    content_hash: str
    baseline_commit: str | None = None
    readiness: Literal["ready", "partial", "failed"]
    provenance_status: ProvenanceStatus
    validation: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    index_version: str
    created_at: str
    is_active: bool = False


class LabSummary(BaseModel):
    id: str
    title: str
    description: str
    topic_count: int
    readiness: ReadinessStatus
    provenance_status: ProvenanceStatus = "unknown"
    active_snapshot: SnapshotSummary | None = None
    warnings: list[str] = Field(default_factory=list)


class TopicSummary(BaseModel):
    id: str
    lab_id: str
    slug: str
    title: str
    display_order: int
    eligible_categories: list[Literal["theory", "implementation", "scenario"]] = Field(default_factory=list)
    link_count: int = 0
    anchors: list[str] = Field(default_factory=list)


class FileEntry(BaseModel):
    path: str
    side: Literal["current", "baseline"]
    line_count: int
    change_type: ChangeType
    provenance_status: ProvenanceStatus
    symbol_count: int = 0


class SymbolEntry(BaseModel):
    id: str
    name: str
    kind: str
    start_line: int
    end_line: int
    change_type: ChangeType
    provenance_status: ProvenanceStatus


class SourceLine(BaseModel):
    line_no: int
    text: str
    change_type: ChangeType = "unchanged"
    provenance_status: ProvenanceStatus = "unknown"


class SourceResponse(BaseModel):
    snapshot_id: str
    path: str
    side: Literal["current", "baseline"]
    start_line: int
    end_line: int
    total_lines: int
    change_type: ChangeType
    provenance_status: ProvenanceStatus
    lines: list[SourceLine]
    symbols: list[SymbolEntry] = Field(default_factory=list)
    truncated: bool = False


class DiffHunkView(BaseModel):
    id: str
    old_path: str
    new_path: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    text: str
    validation_status: str


class DiffFileView(BaseModel):
    path: str
    change_type: ChangeType
    provenance_status: ProvenanceStatus
    has_baseline: bool = False
    current_text: str | None = None
    baseline_text: str | None = None
    hunks: list[DiffHunkView] = Field(default_factory=list)


class DiffResponse(BaseModel):
    snapshot_id: str
    files: list[DiffFileView]
    provenance_notice: str


class SearchMatch(BaseModel):
    kind: Literal["source", "diff", "spec"]
    evidence_id: str
    path: str
    symbol: str | None = None
    side: Literal["current", "baseline"] = "current"
    start_line: int | None = None
    end_line: int | None = None
    locator: str | None = None
    snippet: str
    change_type: ChangeType
    provenance_status: ProvenanceStatus


class EvidenceDetail(BaseModel):
    id: str
    snapshot_id: str
    kind: Literal["source", "diff", "spec"]
    path: str
    symbol: str | None = None
    side: Literal["current", "baseline"] = "current"
    start_line: int | None = None
    end_line: int | None = None
    locator: str | None = None
    change_type: ChangeType
    provenance_status: ProvenanceStatus
    excerpt: str


class GitImportRequest(BaseModel):
    lab_id: Literal["lab01", "lab02", "lab03"]
    baseline_ref: str = Field(..., min_length=1, max_length=128)
    target_ref: str = Field(..., min_length=1, max_length=128)
    spec_paths: list[str] = Field(default_factory=list)
    guideline_paths: list[str] = Field(default_factory=list)


class WorkflowNodeView(BaseModel):
    id: str
    label: str
    kind: Literal["entry", "process", "decision", "syscall", "memory", "io", "exit"] = "process"
    evidence_refs: list[dict[str, Any]] = Field(default_factory=list)


class WorkflowEdgeView(BaseModel):
    from_node: str = Field(..., alias="from")
    to_node: str = Field(..., alias="to")
    label: str = ""
    relation: str = "flow"
    assumption: bool = False
    evidence_refs: list[dict[str, Any]] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class WorkflowResponse(BaseModel):
    snapshot_id: str
    topic_id: str
    title: str
    diagram_type: Literal["flowchart", "sequence", "call_graph"]
    mermaid_code: str
    nodes: list[WorkflowNodeView]
    edges: list[WorkflowEdgeView]
    assumptions: list[str] = Field(default_factory=list)
    textual_steps: list[str] = Field(default_factory=list)
    static_analysis_notice: str = "Sơ đồ phân tích tĩnh từ mã nguồn (không phải runtime trace)."
