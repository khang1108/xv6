"""Pydantic schemas for the interactive xv6 Code Lab IDE and automated QEMU grader."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

DifficultyLevel = Literal["Easy", "Medium", "Hard"]
ExerciseSolveStatus = Literal["todo", "attempted", "solved"]
FileDiffStatus = Literal["unchanged", "modified", "added", "deleted"]


class SubmissionSummary(BaseModel):
    id: str
    passed_all: bool
    passed_count: int
    total_count: int
    compile_ok: bool
    duration_ms: int
    created_at: str


class ExerciseSummary(BaseModel):
    topic_id: str
    lab_id: str
    slug: str
    title: str
    difficulty: DifficultyLevel
    summary: str
    workspace_initialized: bool
    status: ExerciseSolveStatus
    last_submission: SubmissionSummary | None = None


class ExerciseDetail(ExerciseSummary):
    description_md: str
    requirements: list[str]
    file_hints: list[str]
    default_open_files: list[str]
    sample_commands: list[str]
    starter_template_path: str | None = None
    starter_template_content: str | None = None


class WorkspaceFileEntry(BaseModel):
    path: str
    is_dir: bool
    size: int
    status: FileDiffStatus


class WorkspaceTreeResponse(BaseModel):
    slug: str
    initialized: bool
    qemu_running: bool
    entries: list[WorkspaceFileEntry]


class WorkspaceFileContentResponse(BaseModel):
    slug: str
    path: str
    content: str
    baseline_content: str | None = None
    status: Literal["unchanged", "modified", "added"]


class FileWriteRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=256)
    content: str = Field(..., max_length=1_048_576)


class FileCreateRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=256)
    content: str = Field(default="", max_length=1_048_576)
    is_dir: bool = False


class FileRenameRequest(BaseModel):
    old_path: str = Field(..., min_length=1, max_length=256)
    new_path: str = Field(..., min_length=1, max_length=256)


class BuildDiagnostic(BaseModel):
    path: str
    line: int
    column: int
    severity: Literal["error", "warning"]
    message: str


class WorkspaceBuildResponse(BaseModel):
    ok: bool
    exit_code: int
    output: str
    diagnostics: list[BuildDiagnostic] = Field(default_factory=list)
    duration_ms: int


class TestCaseResult(BaseModel):
    id: str
    name: str
    passed: bool
    expected: str
    actual: str
    detail: str = ""
    duration_ms: int = 0


class SubmitGradeResponse(BaseModel):
    submission_id: str
    topic_id: str
    slug: str
    compile_ok: bool
    compile_output: str
    diagnostics: list[BuildDiagnostic] = Field(default_factory=list)
    passed_all: bool
    passed_count: int
    total_count: int
    results: list[TestCaseResult]
    total_duration_ms: int
    created_at: str
