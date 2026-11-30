"""Capability negotiation and provider factory."""

from __future__ import annotations

from app.config import AppConfig, CredentialStore
from app.errors import AppError
from app.llm.gateway import LLMProvider, OpenAICompatibleProvider, StubLLMProvider
from app.schemas.settings import ConnectionTestRequest, ConnectionTestResponse, ProviderCapabilities
from app.storage.db import utc_now_iso
from app.storage.repositories.settings_repo import SettingsRepository


def build_provider_from_settings(
    cfg: AppConfig,
    creds: CredentialStore,
    settings_repo: SettingsRepository,
    *,
    require_configured: bool = True,
) -> tuple[LLMProvider, dict]:
    raw = settings_repo.get_raw_config()
    mode = raw.get("provider_mode", "openai_compatible")
    if mode == "stub":
        return StubLLMProvider(model=raw.get("model") or "stub-local"), raw

    api_key = creds.get_api_key()
    if require_configured and not api_key:
        # Allow local loopback servers (like Ollama) without strict key only if base_url is loopback and user intentionally left key blank?
        # Keep AGENTS.md rule clear: check either key configured or loopback no-key explicit, safest to require key unless loopback or prompt user in Settings.
        base_url = raw.get("base_url", "")
        if not ("127.0.0.1" in base_url or "localhost" in base_url):
            raise AppError(
                "PROVIDER_NOT_CONFIGURED",
                "Chưa cấu hình API key cho provider. Hãy vào Settings để thiết lập hoặc chuyển sang chế độ Stub.",
                http_status=400,
                retryable=False,
            )

    provider = OpenAICompatibleProvider(
        base_url=raw.get("base_url", "https://api.openai.com/v1"),
        api_key=api_key,
        model=raw.get("model", "gpt-4o-mini"),
        timeout_seconds=cfg.llm_timeout_seconds,
    )
    return provider, raw


async def run_connection_test(
    cfg: AppConfig,
    creds: CredentialStore,
    settings_repo: SettingsRepository,
    req: ConnectionTestRequest | None = None,
) -> ConnectionTestResponse:
    raw = settings_repo.get_raw_config()
    mode = req.provider_mode if req and req.provider_mode else raw.get("provider_mode", "openai_compatible")
    base_url = req.base_url if req and req.base_url else raw.get("base_url", "https://api.openai.com/v1")
    model = req.model if req and req.model else raw.get("model", "gpt-4o-mini")
    transient_key = req.api_key.strip() if req and req.api_key and req.api_key.strip() else creds.get_api_key()

    if mode == "stub":
        provider: LLMProvider = StubLLMProvider(model=model or "stub-local")
    else:
        if not transient_key and not ("127.0.0.1" in base_url or "localhost" in base_url):
            raise AppError(
                "PROVIDER_NOT_CONFIGURED",
                "Chưa có API key để kiểm tra kết nối.",
                http_status=400,
            )
        provider = OpenAICompatibleProvider(
            base_url=base_url,
            api_key=transient_key,
            model=model,
            timeout_seconds=min(cfg.llm_timeout_seconds, 20.0),
        )

    tested_at = utc_now_iso()
    try:
        ok, message, latency_ms, detected = await provider.test_connection()
    except AppError as exc:
        # Update persisted last_test status only when testing current saved config
        if req is None or (req.base_url is None and req.api_key is None and req.model is None and req.provider_mode is None):
            raw["last_test"] = {
                "status": "failed",
                "message": exc.message,
                "tested_at": tested_at,
                "latency_ms": None,
            }
            settings_repo.save_raw_config(raw)
        raise

    so_override = raw.get("structured_output_override", "auto")
    tc_override = raw.get("tool_calling_override", "auto")
    caps = ProviderCapabilities(
        structured_output=detected["structured_output"] if so_override == "auto" else so_override,
        tool_calling=detected["tool_calling"] if tc_override == "auto" else tc_override,
        structured_output_override=so_override,
        tool_calling_override=tc_override,
    )
    if req is None or (req.api_key is None and req.base_url is None):
        raw["structured_output"] = detected["structured_output"]
        raw["tool_calling"] = detected["tool_calling"]
        raw["last_test"] = {
            "status": "ok" if ok else "failed",
            "message": message,
            "tested_at": tested_at,
            "latency_ms": latency_ms,
        }
        settings_repo.save_raw_config(raw)

    return ConnectionTestResponse(
        ok=ok,
        provider_mode=mode,
        message=message,
        latency_ms=latency_ms,
        capabilities=caps,
        tested_at=tested_at,
    )
