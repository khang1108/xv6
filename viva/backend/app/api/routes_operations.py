"""Async operation status polling endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.errors import AppError
from app.schemas.common import OperationView

router = APIRouter(tags=["operations"])


@router.get("/operations/{operation_id}", response_model=OperationView)
async def get_operation(operation_id: str, request: Request) -> OperationView:
    op = request.app.state.operation_repo.get(operation_id)
    if op is None:
        raise AppError("OPERATION_NOT_FOUND", "Không tìm thấy tác vụ yêu cầu.", http_status=404)
    return op
