"""Progress matrix and session history endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request

from app.schemas.learning import ReviewView
from app.schemas.progress import HistoryListResponse, ProgressView

router = APIRouter(tags=["progress-history"])


@router.get("/progress", response_model=ProgressView)
async def get_progress(
    request: Request,
    lab_id: str | None = Query(default=None),
) -> ProgressView:
    return request.app.state.progress_repo.get_progress(lab_id=lab_id)


@router.get("/history", response_model=HistoryListResponse)
async def list_history(
    request: Request,
    mode: str | None = Query(default=None),
    lab_id: str | None = Query(default=None),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
) -> HistoryListResponse:
    return request.app.state.progress_repo.list_history(
        mode=mode, lab_id=lab_id, cursor=cursor, limit=limit
    )


@router.get("/history/{session_id}", response_model=ReviewView)
async def get_history_session_detail(session_id: str, request: Request) -> ReviewView:
    return request.app.state.session_repo.build_review_view(session_id)
