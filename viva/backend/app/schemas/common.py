"""Common DTO schemas shared across API endpoints."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    code: str
    message: str
    retryable: bool = False
    operation_id: str | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class OperationView(BaseModel):
    id: str
    session_id: str | None = None
    action: str
    status: Literal["pending", "succeeded", "failed", "canceled"]
    phase: str | None = None
    result_pointer: str | None = None
    result: dict | None = None
    error: ErrorDetail | None = None
    retry_count: int = 0
    created_at: str
    completed_at: str | None = None


class ActionRequest(BaseModel):
    client_action_id: str = Field(..., min_length=1, max_length=128)
    expected_state_version: int = Field(..., ge=0)
    question_id: str | None = None
    prompt_id: str | None = None


class SourceRef(BaseModel):
    id: str
    snapshot_id: str
    path: str
    symbol: str | None = None
    side: Literal["current", "baseline"] = "current"
    start_line: int = Field(..., ge=1)
    end_line: int = Field(..., ge=1)
    change_type: Literal["added", "modified", "removed", "unchanged"]
    provenance_status: Literal["verified_baseline", "patch_supported", "unknown"]


class SpecRef(BaseModel):
    id: str
    document_id: str
    snapshot_id: str
    document_name: str
    role: Literal["spec", "guideline"] = "spec"
    locator: str
