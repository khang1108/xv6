"""Health and settings routes."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.llm.capabilities import run_connection_test
from app.schemas.settings import (
    ConnectionTestRequest,
    ConnectionTestResponse,
    HealthResponse,
    ReadinessSummary,
    SettingsUpdateRequest,
    SettingsView,
)
from app.security import validate_provider_base_url
from app.storage.db import CURRENT_SCHEMA_VERSION

router = APIRouter(tags=["health-settings"])


@router.get("/health", response_model=HealthResponse)
async def get_health(request: Request) -> HealthResponse:
    db = request.app.state.db
    creds = request.app.state.creds
    settings_repo = request.app.state.settings_repo
    raw_cfg = settings_repo.get_raw_config()
    provider_configured = raw_cfg.get("provider_mode") == "stub" or creds.is_configured()

    ready_count = 0
    partial_count = 0
    missing_count = 0
    ready_impl_labs = 0
    with db.read() as conn:
        rows = conn.execute(
            """
            SELECT l.id, s.readiness
            FROM labs l
            LEFT JOIN snapshots s ON s.id = l.active_snapshot_id
            """
        ).fetchall()
        for row in rows:
            readiness = row["readiness"]
            if readiness == "ready":
                ready_count += 1
                ready_impl_labs += 1
            elif readiness == "partial":
                partial_count += 1
            else:
                missing_count += 1

    return HealthResponse(
        schema_version=CURRENT_SCHEMA_VERSION,
        readiness=ReadinessSummary(
            total_labs=len(rows) or 3,
            ready_labs=ready_count,
            partial_labs=partial_count,
            missing_labs=missing_count,
            mock_viva_ready=(ready_impl_labs == 3),
            provider_configured=provider_configured,
        ),
    )


@router.get("/settings", response_model=SettingsView)
async def get_settings(request: Request) -> SettingsView:
    return request.app.state.settings_repo.to_view(
        key_configured=request.app.state.creds.is_configured()
    )


@router.put("/settings", response_model=SettingsView)
async def update_settings(body: SettingsUpdateRequest, request: Request) -> SettingsView:
    settings_repo = request.app.state.settings_repo
    creds = request.app.state.creds
    raw = settings_repo.get_raw_config()

    if body.provider_mode is not None:
        raw["provider_mode"] = body.provider_mode
    if body.base_url is not None:
        raw["base_url"] = validate_provider_base_url(body.base_url)
    if body.model is not None:
        cleaned_model = body.model.strip()
        if cleaned_model:
            raw["model"] = cleaned_model
    if body.context_limit is not None:
        raw["context_limit"] = body.context_limit
    if body.structured_output_override is not None:
        raw["structured_output_override"] = body.structured_output_override
    if body.tool_calling_override is not None:
        raw["tool_calling_override"] = body.tool_calling_override

    if body.clear_key:
        creds.clear_api_key()
    elif body.api_key is not None and body.api_key.strip():
        creds.set_api_key(body.api_key.strip())

    # Reset last test summary when provider details change
    if any(x is not None for x in (body.provider_mode, body.base_url, body.model, body.api_key)) or body.clear_key:
        raw["last_test"] = {
            "status": "untested",
            "message": None,
            "tested_at": None,
            "latency_ms": None,
        }

    settings_repo.save_raw_config(raw)
    return settings_repo.to_view(key_configured=creds.is_configured())


@router.post("/settings/test", response_model=ConnectionTestResponse)
async def test_settings_connection(
    request: Request,
    body: ConnectionTestRequest | None = None,
) -> ConnectionTestResponse:
    return await run_connection_test(
        cfg=request.app.state.cfg,
        creds=request.app.state.creds,
        settings_repo=request.app.state.settings_repo,
        req=body,
    )
