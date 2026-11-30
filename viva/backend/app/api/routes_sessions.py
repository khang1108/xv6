"""Session routes for Practice and Mock Viva interactions."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.schemas.common import ActionRequest, OperationView
from app.schemas.learning import (
    AnswerRequest,
    AssistanceRequest,
    CreateSessionRequest,
    DeeperRequest,
    RetryRequest,
    ReviewView,
    SessionView,
    SessionWorkflowRequest,
)

router = APIRouter(tags=["sessions"])


@router.post("/sessions", response_model=SessionView)
async def create_session(body: CreateSessionRequest, request: Request) -> SessionView:
    return request.app.state.orchestrator.create_session(body)


@router.get("/sessions/{session_id}", response_model=SessionView)
async def get_session(session_id: str, request: Request) -> SessionView:
    return request.app.state.session_repo.build_session_view(session_id)


@router.post("/sessions/{session_id}/next", response_model=OperationView, status_code=202)
async def next_question(session_id: str, body: ActionRequest, request: Request) -> OperationView:
    return request.app.state.orchestrator.start_next_question(
        request,
        session_id,
        client_action_id=body.client_action_id,
        expected_state_version=body.expected_state_version,
    )


@router.post("/sessions/{session_id}/answer", response_model=OperationView, status_code=202)
async def submit_answer(session_id: str, body: AnswerRequest, request: Request) -> OperationView:
    return request.app.state.orchestrator.submit_answer(request, session_id, body)


@router.post("/sessions/{session_id}/hint", response_model=OperationView, status_code=202)
async def request_hint(session_id: str, body: ActionRequest, request: Request) -> OperationView:
    return request.app.state.orchestrator.request_hint(
        request,
        session_id,
        client_action_id=body.client_action_id,
        expected_state_version=body.expected_state_version,
    )


@router.post("/sessions/{session_id}/assistance", response_model=SessionView)
async def record_assistance(session_id: str, body: AssistanceRequest, request: Request) -> SessionView:
    return request.app.state.orchestrator.record_assistance(session_id, body)


@router.post("/sessions/{session_id}/explain", response_model=OperationView, status_code=202)
async def explain_question(session_id: str, body: ActionRequest, request: Request) -> OperationView:
    return request.app.state.orchestrator.request_explain(
        request,
        session_id,
        client_action_id=body.client_action_id,
        expected_state_version=body.expected_state_version,
        question_id=body.question_id,
    )


@router.post("/sessions/{session_id}/deeper", response_model=OperationView, status_code=202)
async def ask_deeper(session_id: str, body: DeeperRequest, request: Request) -> OperationView:
    return request.app.state.orchestrator.request_deeper(request, session_id, body)


@router.post("/sessions/{session_id}/skip", response_model=SessionView)
async def skip_question(session_id: str, body: ActionRequest, request: Request) -> SessionView:
    return request.app.state.orchestrator.skip_current(
        session_id,
        client_action_id=body.client_action_id,
        expected_state_version=body.expected_state_version,
    )


@router.post("/sessions/{session_id}/workflow", response_model=OperationView, status_code=202)
async def session_workflow(session_id: str, body: SessionWorkflowRequest, request: Request) -> OperationView:
    return request.app.state.orchestrator.request_session_workflow(request, session_id, body)


@router.post("/sessions/{session_id}/end", response_model=SessionView)
async def end_session(session_id: str, body: ActionRequest, request: Request) -> SessionView:
    return request.app.state.orchestrator.end_session(
        session_id,
        client_action_id=body.client_action_id,
        expected_state_version=body.expected_state_version,
    )


@router.post("/sessions/{session_id}/retry", response_model=OperationView, status_code=202)
async def retry_session_operation(session_id: str, body: RetryRequest, request: Request) -> OperationView:
    return request.app.state.orchestrator.retry_failed(request, session_id, body)


@router.get("/sessions/{session_id}/review", response_model=ReviewView)
async def get_session_review(session_id: str, request: Request) -> ReviewView:
    return request.app.state.session_repo.build_review_view(session_id)
