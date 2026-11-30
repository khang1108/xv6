"""Settings and health DTO schemas (never contain raw API secrets)."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

CapabilityFlag = Literal["supported", "unknown", "unsupported"]
ProviderMode = Literal["openai_compatible", "stub"]


class ProviderCapabilities(BaseModel):
    structured_output: CapabilityFlag = "unknown"
    tool_calling: CapabilityFlag = "unknown"
    structured_output_override: Literal["auto", "supported", "unsupported"] = "auto"
    tool_calling_override: Literal["auto", "supported", "unsupported"] = "auto"


class LastTestInfo(BaseModel):
    status: Literal["untested", "ok", "failed"] = "untested"
    message: str | None = None
    tested_at: str | None = None
    latency_ms: int | None = None


class SettingsView(BaseModel):
    provider_mode: ProviderMode = "openai_compatible"
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"
    key_configured: bool = False
    context_limit: int = 32768
    capabilities: ProviderCapabilities = Field(default_factory=ProviderCapabilities)
    last_test: LastTestInfo = Field(default_factory=LastTestInfo)
    remote_privacy_notice: str = (
        "Lưu ý: Ứng dụng chạy giao diện cục bộ, nhưng khi sử dụng provider từ xa, "
        "đoạn mã nguồn liên quan, đề bài và câu trả lời sẽ được gửi tới provider đã cấu hình."
    )


class SettingsUpdateRequest(BaseModel):
    provider_mode: ProviderMode | None = None
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None  # write-only; omission retains existing key
    clear_key: bool = False
    context_limit: int | None = Field(default=None, ge=2048, le=2000000)
    structured_output_override: Literal["auto", "supported", "unsupported"] | None = None
    tool_calling_override: Literal["auto", "supported", "unsupported"] | None = None


class ConnectionTestRequest(BaseModel):
    provider_mode: ProviderMode | None = None
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None  # optional transient key, never logged or saved


class ConnectionTestResponse(BaseModel):
    ok: bool
    provider_mode: ProviderMode
    message: str
    latency_ms: int | None = None
    capabilities: ProviderCapabilities
    tested_at: str


class ReadinessSummary(BaseModel):
    total_labs: int = 3
    ready_labs: int = 0
    partial_labs: int = 0
    missing_labs: int = 3
    mock_viva_ready: bool = False
    provider_configured: bool = False


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    app: str = "os-viva"
    schema_version: str
    readiness: ReadinessSummary
