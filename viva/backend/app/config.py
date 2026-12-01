"""Application configuration and server-side credential storage."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def _default_viva_root() -> Path:
    # .../viva/backend/app/config.py -> .../viva
    return Path(__file__).resolve().parents[2]


@dataclass(slots=True)
class AppConfig:
    viva_root: Path = field(default_factory=_default_viva_root)
    repo_root: Path = field(init=False)
    data_dir: Path = field(init=False)
    db_path: Path = field(init=False)
    credentials_path: Path = field(init=False)
    staging_dir: Path = field(init=False)
    labs_dir: Path = field(init=False)
    workspaces_dir: Path = field(init=False)
    prompts_dir: Path = field(init=False)
    frontend_dist_dir: Path = field(init=False)

    host: str = "127.0.0.1"
    port: int = 8000
    allow_loopback_hosts: tuple[str, ...] = ("127.0.0.1", "localhost", "[::1]", "::1")
    allowed_origins: tuple[str, ...] = (
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:4173",
        "http://localhost:4173",
    )

    # Budgets & limits
    max_zip_files: int = 2000
    max_zip_total_bytes: int = 50 * 1024 * 1024
    max_zip_single_file_bytes: int = 5 * 1024 * 1024
    max_zip_compression_ratio: float = 50.0
    max_source_read_lines: int = 400
    max_tool_rounds: int = 5
    max_tool_calls: int = 12
    max_tool_output_bytes: int = 64 * 1024
    max_context_chars: int = 28000
    llm_timeout_seconds: float = 60.0
    max_follow_ups: int = 2
    max_deeper_turns: int = 3

    @classmethod
    def from_env(cls, data_dir: Path | str | None = None, repo_root: Path | str | None = None) -> "AppConfig":
        cfg = cls()
        if repo_root is not None:
            cfg.repo_root = Path(repo_root).resolve()
        else:
            env_repo = os.environ.get("OS_VIVA_REPO_ROOT")
            cfg.repo_root = Path(env_repo).resolve() if env_repo else cfg.viva_root.parent

        env_data = data_dir or os.environ.get("OS_VIVA_DATA_DIR")
        cfg.data_dir = Path(env_data).resolve() if env_data else (cfg.viva_root / "data").resolve()
        cfg.db_path = cfg.data_dir / "os_viva.db"
        cfg.credentials_path = cfg.data_dir / ".credentials.json"
        cfg.staging_dir = cfg.data_dir / "staging"
        cfg.labs_dir = cfg.data_dir / "labs"
        cfg.workspaces_dir = cfg.data_dir / "workspaces"
        cfg.prompts_dir = Path(__file__).resolve().parent / "prompts"
        cfg.frontend_dist_dir = cfg.viva_root / "frontend" / "dist"
        cfg.host = os.environ.get("OS_VIVA_HOST", "127.0.0.1")
        cfg.port = int(os.environ.get("OS_VIVA_PORT", "8000"))
        return cfg

    def __post_init__(self) -> None:
        if not hasattr(self, "repo_root"):
            self.repo_root = self.viva_root.parent
        if not hasattr(self, "data_dir"):
            self.data_dir = (self.viva_root / "data").resolve()
            self.db_path = self.data_dir / "os_viva.db"
            self.credentials_path = self.data_dir / ".credentials.json"
            self.staging_dir = self.data_dir / "staging"
            self.labs_dir = self.data_dir / "labs"
            self.workspaces_dir = self.data_dir / "workspaces"
            self.prompts_dir = Path(__file__).resolve().parent / "prompts"
            self.frontend_dist_dir = self.viva_root / "frontend" / "dist"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self.workspaces_dir.mkdir(parents=True, exist_ok=True)
        for lab_id in ("lab01", "lab02", "lab03"):
            (self.labs_dir / lab_id / "snapshots").mkdir(parents=True, exist_ok=True)


class CredentialStore:
    """Server-side local secret store backed by 0600 JSON file and env fallback."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def get_api_key(self) -> str | None:
        if self._path.exists():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                val = raw.get("api_key")
                if isinstance(val, str) and val.strip():
                    return val.strip()
            except (OSError, json.JSONDecodeError):
                pass
        env_key = os.environ.get("OS_VIVA_API_KEY", "").strip()
        return env_key or None

    def is_configured(self) -> bool:
        return self.get_api_key() is not None

    def set_api_key(self, api_key: str) -> None:
        cleaned = api_key.strip()
        if not cleaned:
            self.clear_api_key()
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {"api_key": cleaned}
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self._path)
        try:
            os.chmod(self._path, 0o600)
        except OSError:
            pass

    def clear_api_key(self) -> None:
        if self._path.exists():
            try:
                self._path.unlink()
            except OSError:
                self._path.write_text("{}", encoding="utf-8")
