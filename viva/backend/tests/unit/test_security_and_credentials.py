"""Unit tests for loopback guards, credential store, URL validation, and path normalization."""

from __future__ import annotations

import logging
import stat
from pathlib import Path
import pytest

from app.config import CredentialStore
from app.errors import AppError
from app.security import (
    SecretRedactingFilter,
    is_allowed_origin,
    is_loopback_host_header,
    normalize_snapshot_relpath,
    redact_secrets,
    validate_provider_base_url,
)
from app.config import AppConfig


def test_credential_store_permissions_and_crud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OS_VIVA_API_KEY", raising=False)
    store = CredentialStore(tmp_path / ".credentials.json")
    assert not store.is_configured()
    assert store.get_api_key() is None

    store.set_api_key("sk-super-secret-value-123456")
    assert store.is_configured()
    assert store.get_api_key() == "sk-super-secret-value-123456"
    mode = stat.S_IMODE((tmp_path / ".credentials.json").stat().st_mode)
    assert mode == 0o600

    store.clear_api_key()
    assert not store.is_configured()
    assert store.get_api_key() is None


def test_secret_redaction_and_log_filter() -> None:
    secret = "sk-my-secret-token-99999"
    text = f"Authorization: Bearer {secret} failed for https://user:pass123@example.com"
    redacted = redact_secrets(text, [secret])
    assert secret not in redacted
    assert "pass123" not in redacted

    filt = SecretRedactingFilter(lambda: [secret])
    rec = logging.LogRecord("test", logging.ERROR, "x.py", 1, f"leak {secret}", None, None)
    assert filt.filter(rec) is True
    assert secret not in str(rec.msg)


def test_loopback_host_and_origin_validation() -> None:
    cfg = AppConfig.from_env()
    assert is_loopback_host_header("127.0.0.1:8000")
    assert is_loopback_host_header("localhost:5173")
    assert is_loopback_host_header("[::1]:8000")
    assert not is_loopback_host_header("evil.example.com")
    assert not is_loopback_host_header("192.168.1.50:8000")

    assert is_allowed_origin("http://127.0.0.1:5173", cfg)
    assert is_allowed_origin("http://localhost:8000", cfg)
    assert not is_allowed_origin("https://attacker.com", cfg)


def test_provider_url_validation() -> None:
    assert validate_provider_base_url("https://api.openai.com/v1/") == "https://api.openai.com/v1"
    assert validate_provider_base_url("http://127.0.0.1:11434/v1") == "http://127.0.0.1:11434/v1"
    assert validate_provider_base_url("http://localhost:11434/v1") == "http://localhost:11434/v1"

    with pytest.raises(AppError) as exc:
        validate_provider_base_url("http://api.openai.com/v1")
    assert exc.value.code == "INSECURE_PROVIDER_URL"

    with pytest.raises(AppError):
        validate_provider_base_url("https://user:pass@api.openai.com/v1")


def test_normalize_snapshot_relpath() -> None:
    assert normalize_snapshot_relpath("./kernel/proc.c") == "kernel/proc.c"
    assert normalize_snapshot_relpath("user\\pingpong.c") == "user/pingpong.c"

    for bad in ("../etc/passwd", "kernel/../../secret", "/etc/passwd", "C:\\Windows\\win.ini", "", "   "):
        with pytest.raises(AppError):
            normalize_snapshot_relpath(bad)
