"""Shared pytest fixtures for OS Viva tests."""

from __future__ import annotations

from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.config import AppConfig
from app.main import create_app


@pytest.fixture()
def temp_config(tmp_path: Path) -> AppConfig:
    data_dir = tmp_path / "viva_data"
    cfg = AppConfig.from_env(data_dir=data_dir)
    cfg.ensure_dirs()
    return cfg


@pytest.fixture()
def client(temp_config: AppConfig):
    app = create_app(temp_config)
    with TestClient(app, base_url="http://127.0.0.1:8000") as test_client:
        yield test_client
