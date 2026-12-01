"""FastAPI application entry point for OS Viva."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.router import api_router
from app.codelab.qemu_manager import QemuSessionManager
from app.codelab.workspace_manager import WorkspaceManager
from app.config import AppConfig, CredentialStore
from app.errors import register_exception_handlers
from app.knowledge.catalog import seed_catalog
from app.learning.orchestrator import LearningOrchestrator
from app.security import LocalLoopbackMiddleware, SecretRedactingFilter
from app.storage.db import Database
from app.storage.repositories.codelab_repo import CodelabRepository
from app.storage.repositories.knowledge_repo import KnowledgeRepository
from app.storage.repositories.operation_repo import OperationRepository
from app.storage.repositories.progress_repo import ProgressRepository
from app.storage.repositories.session_repo import SessionRepository
from app.storage.repositories.settings_repo import SettingsRepository


def create_app(config: AppConfig | None = None) -> FastAPI:
    cfg = config or AppConfig.from_env()
    cfg.ensure_dirs()
    creds = CredentialStore(cfg.credentials_path)

    # Install secret redacting filter on root logger
    secret_filter = SecretRedactingFilter(
        get_secrets=lambda: [creds.get_api_key()] if creds.get_api_key() else []
    )
    logging.getLogger().addFilter(secret_filter)
    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access", "httpx"):
        logging.getLogger(logger_name).addFilter(secret_filter)

    db = Database(cfg.db_path)
    settings_repo = SettingsRepository(db)
    operation_repo = OperationRepository(db)
    knowledge_repo = KnowledgeRepository(db, cfg)
    progress_repo = ProgressRepository(db, knowledge_repo)
    session_repo = SessionRepository(db, knowledge_repo, operation_repo)
    codelab_repo = CodelabRepository(db)
    workspace_manager = WorkspaceManager(cfg)
    qemu_manager = QemuSessionManager(workspace_manager)
    orchestrator = LearningOrchestrator(
        db=db,
        cfg=cfg,
        creds=creds,
        settings_repo=settings_repo,
        krepo=knowledge_repo,
        op_repo=operation_repo,
        srepo=session_repo,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.apply_migrations()
        seed_catalog(db)
        operation_repo.recover_orphaned_pending_operations()
        app.state.background_tasks = set()
        yield
        await qemu_manager.stop_active()
        # Cancel any still-running background tasks cleanly on shutdown
        for task in list(app.state.background_tasks):
            if not task.done():
                task.cancel()

    app = FastAPI(
        title="OS Viva API",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    app.state.cfg = cfg
    app.state.creds = creds
    app.state.db = db
    app.state.settings_repo = settings_repo
    app.state.operation_repo = operation_repo
    app.state.knowledge_repo = knowledge_repo
    app.state.progress_repo = progress_repo
    app.state.session_repo = session_repo
    app.state.codelab_repo = codelab_repo
    app.state.workspace_manager = workspace_manager
    app.state.qemu_manager = qemu_manager
    app.state.orchestrator = orchestrator
    app.state.background_tasks = set()

    app.add_middleware(LocalLoopbackMiddleware, cfg=cfg)
    register_exception_handlers(app)
    app.include_router(api_router)

    # Serve production static frontend if built
    dist_dir = cfg.frontend_dist_dir
    if dist_dir.exists() and (dist_dir / "index.html").is_file():
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa(full_path: str):
            # Do not mask /api/* routes
            if full_path.startswith("api/"):
                from fastapi import HTTPException
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (dist_dir / full_path).resolve()
            if full_path and candidate.is_file() and str(candidate).startswith(str(dist_dir.resolve())):
                return FileResponse(candidate)
            return FileResponse(dist_dir / "index.html")

    return app


app = create_app()
