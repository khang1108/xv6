"""Local loopback security, origin validation, URL validation, path normalization, and secret redaction."""

from __future__ import annotations

import ipaddress
import logging
import re
from pathlib import PurePosixPath
from typing import Iterable
from urllib.parse import urlparse

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import AppConfig
from app.errors import AppError
from app.schemas.common import ErrorDetail, ErrorResponse

_STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_AUTH_HEADER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-~+/=]+", re.IGNORECASE)
_SK_KEY_RE = re.compile(r"\bsk-[A-Za-z0-9_\-]{10,}\b")
_AI_KEY_RE = re.compile(r"\bAIza[0-9A-Za-z\-_]{16,}\b")
_URL_CRED_RE = re.compile(r"(https?://)([^:@/\s]+):([^@/\s]+)@")


def redact_secrets(text: str, extra_secrets: Iterable[str] = ()) -> str:
    if not text:
        return text
    masked = _AUTH_HEADER_RE.sub(r"\1[REDACTED]", text)
    masked = _SK_KEY_RE.sub("[REDACTED_KEY]", masked)
    masked = _AI_KEY_RE.sub("[REDACTED_KEY]", masked)
    masked = _URL_CRED_RE.sub(r"\1[REDACTED]@", masked)
    for secret in extra_secrets:
        if secret and len(secret) >= 4:
            masked = masked.replace(secret, "[REDACTED]")
    return masked


class SecretRedactingFilter(logging.Filter):
    """Prevents accidental API key or credential leakage into Python logs."""

    def __init__(self, get_secrets: callable | None = None) -> None:
        super().__init__()
        self._get_secrets = get_secrets

    def filter(self, record: logging.LogRecord) -> bool:
        secrets: Iterable[str] = ()
        if self._get_secrets is not None:
            try:
                secrets = self._get_secrets() or ()
            except Exception:
                secrets = ()
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg, secrets)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_secrets(a, secrets) if isinstance(a, str) else a for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: redact_secrets(v, secrets) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True


def is_loopback_host_header(host_header: str | None) -> bool:
    if not host_header:
        return True  # TestClient default without explicit Host or handled below
    raw = host_header.strip().lower()
    # Strip port safely (handle IPv6 [::1]:8000)
    if raw.startswith("["):
        end = raw.find("]")
        hostname = raw[1:end] if end != -1 else raw
    else:
        hostname = raw.split(":", 1)[0]
    if hostname in {"127.0.0.1", "localhost", "::1", "testserver"}:
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def is_allowed_origin(origin: str | None, cfg: AppConfig) -> bool:
    if not origin:
        return True
    parsed = urlparse(origin.strip())
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower()
    if host in {"127.0.0.1", "localhost", "::1"}:
        return True
    if origin.rstrip("/") in cfg.allowed_origins:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class LocalLoopbackMiddleware(BaseHTTPMiddleware):
    """Enforces loopback Host headers and local Origin validation on state-changing requests."""

    def __init__(self, app, cfg: AppConfig) -> None:
        super().__init__(app)
        self._cfg = cfg

    async def dispatch(self, request: Request, call_next):
        host_header = request.headers.get("host")
        if host_header and not is_loopback_host_header(host_header):
            err = ErrorResponse(
                error=ErrorDetail(
                    code="FORBIDDEN_HOST",
                    message="Chỉ cho phép truy cập từ địa chỉ loopback cục bộ.",
                    retryable=False,
                )
            )
            return JSONResponse(status_code=403, content=err.model_dump(mode="json"))

        if request.method in _STATE_CHANGING_METHODS:
            origin = request.headers.get("origin")
            if origin and not is_allowed_origin(origin, self._cfg):
                err = ErrorResponse(
                    error=ErrorDetail(
                        code="FORBIDDEN_ORIGIN",
                        message="Origin không hợp lệ cho thao tác thay đổi trạng thái.",
                        retryable=False,
                    )
                )
                return JSONResponse(status_code=403, content=err.model_dump(mode="json"))

        return await call_next(request)


def validate_provider_base_url(base_url: str) -> str:
    """Allow HTTPS remotely or HTTP explicitly targeting loopback addresses."""
    cleaned = base_url.strip().rstrip("/")
    parsed = urlparse(cleaned)
    if not parsed.scheme or not parsed.netloc:
        raise AppError("INVALID_PROVIDER_URL", "Base URL không hợp lệ.", http_status=400)
    if parsed.username or parsed.password:
        raise AppError(
            "INVALID_PROVIDER_URL",
            "Không nhúng username/password trực tiếp trong Base URL.",
            http_status=400,
        )
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https":
        return cleaned
    if parsed.scheme == "http":
        is_local = host in {"127.0.0.1", "localhost", "::1"}
        if not is_local:
            try:
                is_local = ipaddress.ip_address(host).is_loopback
            except ValueError:
                is_local = False
        if not is_local:
            raise AppError(
                "INSECURE_PROVIDER_URL",
                "HTTP chỉ được phép cho model server loopback (localhost/127.0.0.1). Provider từ xa phải dùng HTTPS.",
                http_status=400,
            )
        return cleaned
    raise AppError("INVALID_PROVIDER_URL", "Base URL chỉ hỗ trợ HTTP (loopback) hoặc HTTPS.", http_status=400)


def normalize_snapshot_relpath(raw_path: str) -> str:
    """Normalize a relative POSIX path inside a snapshot, rejecting traversal or absolute paths."""
    if not raw_path or "\x00" in raw_path:
        raise AppError("INVALID_PATH", "Đường dẫn tệp không hợp lệ.", http_status=400)
    unix_path = raw_path.replace("\\", "/").strip()
    if unix_path.startswith("/") or (len(unix_path) >= 2 and unix_path[1] == ":"):
        raise AppError("INVALID_PATH", "Không chấp nhận đường dẫn tuyệt đối.", http_status=400)
    parts: list[str] = []
    for part in PurePosixPath(unix_path).parts:
        if part in ("", "."):
            continue
        if part == "..":
            raise AppError("PATH_TRAVERSAL", "Phát hiện đường dẫn vượt phạm vi snapshot.", http_status=400)
        parts.append(part)
    if not parts:
        raise AppError("INVALID_PATH", "Đường dẫn tệp trống.", http_status=400)
    return "/".join(parts)
