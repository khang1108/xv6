"""Root API v1 router."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.routes_codelab import router as codelab_router
from app.api.routes_health_settings import router as health_settings_router
from app.api.routes_knowledge import router as knowledge_router
from app.api.routes_operations import router as operations_router
from app.api.routes_progress import router as progress_router
from app.api.routes_sessions import router as sessions_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health_settings_router)
api_router.include_router(knowledge_router)
api_router.include_router(sessions_router)
api_router.include_router(progress_router)
api_router.include_router(operations_router)
api_router.include_router(codelab_router)
