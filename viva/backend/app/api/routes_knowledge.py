"""Knowledge endpoints: labs, import (multipart & safe git workspace), topics, snapshots, files, source, diff, search, evidence."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Request, Response, UploadFile
from pydantic import BaseModel

from app.errors import AppError
from app.knowledge.git_importer import build_git_import_bundle
from app.knowledge.importer import ImportBundleInput, execute_snapshot_import
from app.schemas.common import ErrorDetail, OperationView
from app.schemas.knowledge import (
    DiffResponse,
    EvidenceDetail,
    FileEntry,
    GitImportRequest,
    LabSummary,
    SearchMatch,
    SnapshotSummary,
    SourceResponse,
    TopicSummary,
)

router = APIRouter(tags=["knowledge"])


def _spawn_import_operation(request: Request, action: str, bundle: ImportBundleInput) -> OperationView:
    op_repo = request.app.state.operation_repo
    db = request.app.state.db
    cfg = request.app.state.cfg
    op = op_repo.create(action=action, phase="parsing_and_indexing")

    async def _run() -> None:
        try:
            op_repo.update_phase(op.id, "indexing_snapshot")
            snap = await asyncio.to_thread(execute_snapshot_import, db, cfg, bundle)
            op_repo.complete_success(
                op.id,
                result={"snapshot": snap.model_dump(mode="json")},
                result_pointer=f"/api/v1/labs/{bundle.lab_id}/snapshots",
                phase="completed",
            )
        except AppError as exc:
            op_repo.complete_failed(
                op.id,
                ErrorDetail(
                    code=exc.code,
                    message=exc.message,
                    retryable=exc.retryable,
                    operation_id=op.id,
                ),
            )
        except Exception:
            op_repo.complete_failed(
                op.id,
                ErrorDetail(
                    code="IMPORT_FAILED",
                    message="Quá trình import snapshot gặp lỗi không mong muốn. Snapshot cũ vẫn được giữ nguyên.",
                    retryable=False,
                    operation_id=op.id,
                ),
            )

    task = asyncio.create_task(_run())
    request.app.state.background_tasks.add(task)
    task.add_done_callback(request.app.state.background_tasks.discard)
    return op


@router.get("/labs", response_model=list[LabSummary])
async def list_labs(request: Request) -> list[LabSummary]:
    return request.app.state.knowledge_repo.list_labs()


@router.post("/labs/import", response_model=OperationView, status_code=202)
async def import_lab_multipart(
    request: Request,
    lab_id: Annotated[str, Form()],
    specs: Annotated[list[UploadFile] | None, File()] = None,
    guidelines: Annotated[list[UploadFile] | None, File()] = None,
    source_zip: Annotated[UploadFile | None, File()] = None,
    patch: Annotated[UploadFile | None, File()] = None,
    baseline_zip: Annotated[UploadFile | None, File()] = None,
    selected_source_zip: Annotated[str | None, Form()] = None,
    selected_patch_path: Annotated[str | None, Form()] = None,
    baseline_commit: Annotated[str | None, Form()] = None,
) -> OperationView:
    request.app.state.knowledge_repo.get_lab_or_404(lab_id)

    spec_files: list[tuple[str, bytes]] = []
    for f in specs or []:
        if f.filename:
            spec_files.append((f.filename, await f.read()))

    guide_files: list[tuple[str, bytes]] = []
    for f in guidelines or []:
        if f.filename:
            guide_files.append((f.filename, await f.read()))

    source_zip_bytes = await source_zip.read() if source_zip is not None else None
    patch_text = (await patch.read()).decode("utf-8", errors="replace") if patch is not None else None
    baseline_zip_bytes = await baseline_zip.read() if baseline_zip is not None else None

    if not spec_files and not source_zip_bytes and not patch_text:
        raise AppError(
            "EMPTY_IMPORT",
            "Vui lòng cung cấp tối thiểu tài liệu đề bài hoặc gói mã nguồn ZIP.",
            http_status=422,
        )

    bundle = ImportBundleInput(
        lab_id=lab_id,
        spec_files=spec_files,
        guideline_files=guide_files,
        source_zip_bytes=source_zip_bytes,
        patch_text=patch_text,
        baseline_zip_bytes=baseline_zip_bytes,
        baseline_commit=baseline_commit,
        selected_source_zip=selected_source_zip,
        selected_patch_path=selected_patch_path,
    )
    return _spawn_import_operation(request, "lab_import", bundle)


@router.post("/labs/import-git", response_model=OperationView, status_code=202)
async def import_lab_from_workspace_git(
    body: GitImportRequest,
    request: Request,
) -> OperationView:
    bundle = await asyncio.to_thread(
        build_git_import_bundle,
        request.app.state.cfg,
        lab_id=body.lab_id,
        baseline_ref=body.baseline_ref,
        target_ref=body.target_ref,
        spec_paths=body.spec_paths,
        guideline_paths=body.guideline_paths,
    )
    return _spawn_import_operation(request, "lab_import_git", bundle)


@router.get("/labs/{lab_id}/topics", response_model=list[TopicSummary])
async def list_lab_topics(
    lab_id: str,
    request: Request,
    snapshot_id: str | None = Query(default=None),
) -> list[TopicSummary]:
    return request.app.state.knowledge_repo.list_topics(lab_id, snapshot_id=snapshot_id)


@router.get("/labs/{lab_id}/snapshots", response_model=list[SnapshotSummary])
async def list_lab_snapshots(lab_id: str, request: Request) -> list[SnapshotSummary]:
    return request.app.state.knowledge_repo.list_snapshots(lab_id)


@router.delete("/labs/{lab_id}/snapshots/{snapshot_id}", status_code=204)
async def delete_lab_snapshot(
    lab_id: str,
    snapshot_id: str,
    request: Request,
    cascade: bool = Query(default=False),
) -> Response:
    request.app.state.knowledge_repo.delete_snapshot(lab_id, snapshot_id, cascade=cascade)
    return Response(status_code=204)


@router.get("/labs/{lab_id}/files", response_model=list[FileEntry])
async def list_lab_files(
    lab_id: str,
    request: Request,
    snapshot_id: str | None = Query(default=None),
    prefix: str | None = Query(default=None),
    side: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[FileEntry]:
    return request.app.state.knowledge_repo.list_files(
        lab_id, snapshot_id=snapshot_id, prefix=prefix, side=side, limit=limit, offset=offset
    )


@router.get("/labs/{lab_id}/source", response_model=SourceResponse)
async def get_lab_source(
    lab_id: str,
    request: Request,
    path: str = Query(..., min_length=1),
    snapshot_id: str | None = Query(default=None),
    side: str = Query(default="current"),
    start_line: int | None = Query(default=None, ge=1),
    end_line: int | None = Query(default=None, ge=1),
) -> SourceResponse:
    return request.app.state.knowledge_repo.get_source(
        lab_id, path, snapshot_id=snapshot_id, side=side, start_line=start_line, end_line=end_line
    )


@router.get("/labs/{lab_id}/diff", response_model=DiffResponse)
async def get_lab_diff(
    lab_id: str,
    request: Request,
    snapshot_id: str | None = Query(default=None),
    path: str | None = Query(default=None),
) -> DiffResponse:
    return request.app.state.knowledge_repo.get_diff(lab_id, snapshot_id=snapshot_id, path=path)


@router.get("/labs/{lab_id}/search", response_model=list[SearchMatch])
async def search_lab_knowledge(
    lab_id: str,
    request: Request,
    q: str = Query(..., min_length=1),
    snapshot_id: str | None = Query(default=None),
    prefix: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=50),
) -> list[SearchMatch]:
    return request.app.state.knowledge_repo.search(
        lab_id, q, snapshot_id=snapshot_id, path_prefix=prefix, limit=limit
    )


@router.get("/evidence/{evidence_id}", response_model=EvidenceDetail)
async def get_evidence_detail(
    evidence_id: str,
    request: Request,
    snapshot_id: str | None = Query(default=None),
) -> EvidenceDetail:
    db = request.app.state.db
    with db.read() as conn:
        active_mocks = conn.execute(
            """
            SELECT q.evidence_ids_json
            FROM questions q
            JOIN sessions s ON s.id = q.session_id
            WHERE s.mode = 'mock' AND s.state != 'completed'
            """
        ).fetchall()
        for row in active_mocks:
            import json
            if evidence_id in json.loads(row["evidence_ids_json"] or "[]"):
                raise AppError(
                    "FORBIDDEN_IN_MOCK",
                    "Không được xem chi tiết bằng chứng khi đang thi Mock Viva.",
                    http_status=409,
                )
    return request.app.state.knowledge_repo.resolve_evidence(
        evidence_id, expected_snapshot_id=snapshot_id
    )


class LabWorkflowRequest(BaseModel):
    snapshot_id: str | None = None
    topic_id: str
    symbol: str | None = None


@router.post("/labs/{lab_id}/workflow", response_model=OperationView, status_code=202)
async def generate_lab_workflow(
    lab_id: str,
    body: LabWorkflowRequest,
    request: Request,
) -> OperationView:
    return request.app.state.orchestrator.request_lab_workflow(
        request,
        lab_id=lab_id,
        snapshot_id=body.snapshot_id,
        topic_id=body.topic_id,
        symbol=body.symbol,
    )
