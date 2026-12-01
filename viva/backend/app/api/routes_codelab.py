"""Code Lab endpoints: exercises, isolated VS Code file ops, make build, WebSocket QEMU PTY, automated Submit grader."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Query, Request, WebSocket

from app.codelab.exercises import EXERCISES, get_exercise_or_404
from app.codelab.grader import grade_exercise
from app.codelab.qemu_manager import run_make_build
from app.schemas.codelab import (
    ExerciseDetail,
    ExerciseSummary,
    FileCreateRequest,
    FileRenameRequest,
    FileWriteRequest,
    SubmissionSummary,
    SubmitGradeResponse,
    WorkspaceBuildResponse,
    WorkspaceFileContentResponse,
    WorkspaceTreeResponse,
)
from app.security import is_allowed_origin, is_loopback_host_header

router = APIRouter(prefix="/codelab", tags=["codelab"])


@router.get("/exercises", response_model=list[ExerciseSummary])
async def list_exercises(request: Request) -> list[ExerciseSummary]:
    ws_mgr = request.app.state.workspace_manager
    codelab_repo = request.app.state.codelab_repo
    status_map = codelab_repo.get_status_by_slug()

    items: list[ExerciseSummary] = []
    for ex in EXERCISES:
        st_tuple = status_map.get(ex.slug)
        solve_status = st_tuple[0] if st_tuple else "todo"
        last_sub = st_tuple[1] if st_tuple else None
        items.append(
            ExerciseSummary(
                topic_id=ex.topic_id,
                lab_id=ex.lab_id,
                slug=ex.slug,
                title=ex.title,
                difficulty=ex.difficulty,
                summary=ex.summary,
                workspace_initialized=ws_mgr.is_initialized(ex.slug),
                status=solve_status,
                last_submission=last_sub,
            )
        )
    return items


@router.get("/exercises/{slug}", response_model=ExerciseDetail)
async def get_exercise(request: Request, slug: str) -> ExerciseDetail:
    ex = get_exercise_or_404(slug)
    ws_mgr = request.app.state.workspace_manager
    codelab_repo = request.app.state.codelab_repo
    status_map = codelab_repo.get_status_by_slug()
    st_tuple = status_map.get(ex.slug)

    return ExerciseDetail(
        topic_id=ex.topic_id,
        lab_id=ex.lab_id,
        slug=ex.slug,
        title=ex.title,
        difficulty=ex.difficulty,
        summary=ex.summary,
        workspace_initialized=ws_mgr.is_initialized(ex.slug),
        status=st_tuple[0] if st_tuple else "todo",
        last_submission=st_tuple[1] if st_tuple else None,
        description_md=ex.description_md,
        requirements=list(ex.requirements),
        file_hints=list(ex.file_hints),
        default_open_files=list(ex.default_open_files),
        sample_commands=list(ex.sample_commands),
        starter_template_path=ex.starter_template_path,
        starter_template_content=ex.starter_template_content,
    )


@router.post("/workspaces/{slug}/init", response_model=WorkspaceTreeResponse)
async def init_workspace(request: Request, slug: str) -> WorkspaceTreeResponse:
    ws_mgr = request.app.state.workspace_manager
    qemu_mgr = request.app.state.qemu_manager
    await asyncio.to_thread(ws_mgr.ensure_initialized, slug)
    return await asyncio.to_thread(ws_mgr.get_tree, slug, qemu_running=qemu_mgr.is_running(slug))


@router.post("/workspaces/{slug}/reset", response_model=WorkspaceTreeResponse)
async def reset_workspace(request: Request, slug: str) -> WorkspaceTreeResponse:
    ws_mgr = request.app.state.workspace_manager
    qemu_mgr = request.app.state.qemu_manager
    await qemu_mgr.stop_active(slug)
    return await asyncio.to_thread(ws_mgr.reset_workspace, slug)


@router.get("/workspaces/{slug}/tree", response_model=WorkspaceTreeResponse)
async def get_workspace_tree(request: Request, slug: str) -> WorkspaceTreeResponse:
    ws_mgr = request.app.state.workspace_manager
    qemu_mgr = request.app.state.qemu_manager
    return await asyncio.to_thread(ws_mgr.get_tree, slug, qemu_running=qemu_mgr.is_running(slug))


@router.get("/workspaces/{slug}/file", response_model=WorkspaceFileContentResponse)
async def read_workspace_file(
    request: Request,
    slug: str,
    path: Annotated[str, Query(min_length=1)],
) -> WorkspaceFileContentResponse:
    ws_mgr = request.app.state.workspace_manager
    return await asyncio.to_thread(ws_mgr.read_file, slug, path)


@router.put("/workspaces/{slug}/file", response_model=WorkspaceFileContentResponse)
async def write_workspace_file(
    request: Request,
    slug: str,
    body: FileWriteRequest,
) -> WorkspaceFileContentResponse:
    ws_mgr = request.app.state.workspace_manager
    return await asyncio.to_thread(ws_mgr.write_file, slug, body.path, body.content)


@router.post("/workspaces/{slug}/file", response_model=WorkspaceTreeResponse)
async def create_workspace_entry(
    request: Request,
    slug: str,
    body: FileCreateRequest,
) -> WorkspaceTreeResponse:
    ws_mgr = request.app.state.workspace_manager
    return await asyncio.to_thread(ws_mgr.create_entry, slug, body.path, body.content, body.is_dir)


@router.post("/workspaces/{slug}/rename", response_model=WorkspaceTreeResponse)
async def rename_workspace_entry(
    request: Request,
    slug: str,
    body: FileRenameRequest,
) -> WorkspaceTreeResponse:
    ws_mgr = request.app.state.workspace_manager
    return await asyncio.to_thread(ws_mgr.rename_entry, slug, body.old_path, body.new_path)


@router.delete("/workspaces/{slug}/file", response_model=WorkspaceTreeResponse)
async def delete_workspace_entry(
    request: Request,
    slug: str,
    path: Annotated[str, Query(min_length=1)],
) -> WorkspaceTreeResponse:
    ws_mgr = request.app.state.workspace_manager
    return await asyncio.to_thread(ws_mgr.delete_entry, slug, path)


@router.post("/workspaces/{slug}/revert", response_model=WorkspaceTreeResponse)
async def revert_workspace_file(
    request: Request,
    slug: str,
    path: Annotated[str, Query(min_length=1)],
) -> WorkspaceTreeResponse:
    ws_mgr = request.app.state.workspace_manager
    return await asyncio.to_thread(ws_mgr.revert_file, slug, path)


@router.post("/workspaces/{slug}/build", response_model=WorkspaceBuildResponse)
async def build_workspace(request: Request, slug: str) -> WorkspaceBuildResponse:
    ws_mgr = request.app.state.workspace_manager
    await asyncio.to_thread(ws_mgr.ensure_initialized, slug)
    return await asyncio.to_thread(run_make_build, ws_mgr.current_dir(slug), 60.0)


@router.post("/workspaces/{slug}/qemu/stop")
async def stop_workspace_qemu(request: Request, slug: str) -> dict[str, bool]:
    get_exercise_or_404(slug)
    qemu_mgr = request.app.state.qemu_manager
    stopped = await qemu_mgr.stop_active(slug)
    return {"stopped": stopped}


@router.post("/workspaces/{slug}/submit", response_model=SubmitGradeResponse)
async def submit_workspace_solution(request: Request, slug: str) -> SubmitGradeResponse:
    cfg = request.app.state.cfg
    ws_mgr = request.app.state.workspace_manager
    codelab_repo = request.app.state.codelab_repo

    grade = await asyncio.to_thread(grade_exercise, cfg, ws_mgr, slug)
    codelab_repo.save_submission(grade)
    return grade


@router.get("/workspaces/{slug}/submissions", response_model=list[SubmissionSummary])
async def list_workspace_submissions(request: Request, slug: str) -> list[SubmissionSummary]:
    get_exercise_or_404(slug)
    return request.app.state.codelab_repo.list_submissions(slug)


@router.websocket("/ws/qemu/{slug}")
async def qemu_terminal_ws(websocket: WebSocket, slug: str) -> None:
    cfg = websocket.app.state.cfg
    host_header = websocket.headers.get("host")
    origin_header = websocket.headers.get("origin")
    if (host_header and not is_loopback_host_header(host_header)) or (
        origin_header and not is_allowed_origin(origin_header, cfg)
    ):
        await websocket.close(code=1008)
        return

    try:
        get_exercise_or_404(slug)
    except Exception:
        await websocket.close(code=1008)
        return

    qemu_mgr = websocket.app.state.qemu_manager
    await qemu_mgr.run_websocket(websocket, slug)
