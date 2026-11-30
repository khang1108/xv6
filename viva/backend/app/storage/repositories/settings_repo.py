"""Repository for non-secret application settings stored in SQLite."""

from __future__ import annotations

import json
import os
from typing import Any

from app.schemas.settings import LastTestInfo, ProviderCapabilities, SettingsView
from app.storage.db import Database, utc_now_iso

_SETTINGS_KEY = "provider_config"


class SettingsRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def get_raw_config(self) -> dict[str, Any]:
        defaults: dict[str, Any] = {
            "provider_mode": os.environ.get("OS_VIVA_PROVIDER_MODE", "openai_compatible"),
            "base_url": os.environ.get("OS_VIVA_BASE_URL", "https://api.openai.com/v1"),
            "model": os.environ.get("OS_VIVA_MODEL", "gpt-4o-mini"),
            "context_limit": 32768,
            "structured_output": "unknown",
            "tool_calling": "unknown",
            "structured_output_override": "auto",
            "tool_calling_override": "auto",
            "last_test": {
                "status": "untested",
                "message": None,
                "tested_at": None,
                "latency_ms": None,
            },
        }
        with self._db.read() as conn:
            row = conn.execute(
                "SELECT value_json FROM settings WHERE key = ?", (_SETTINGS_KEY,)
            ).fetchone()
        if not row:
            return defaults
        try:
            saved = json.loads(row["value_json"])
        except json.JSONDecodeError:
            return defaults
        merged = {**defaults, **saved}
        if isinstance(saved.get("last_test"), dict):
            merged["last_test"] = {**defaults["last_test"], **saved["last_test"]}
        return merged

    def save_raw_config(self, data: dict[str, Any]) -> None:
        now = utc_now_iso()
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                  value_json = excluded.value_json,
                  updated_at = excluded.updated_at
                """,
                (_SETTINGS_KEY, json.dumps(data), now),
            )

    def to_view(self, key_configured: bool) -> SettingsView:
        raw = self.get_raw_config()
        so_override = raw.get("structured_output_override", "auto")
        tc_override = raw.get("tool_calling_override", "auto")
        so_effective = raw.get("structured_output", "unknown") if so_override == "auto" else so_override
        tc_effective = raw.get("tool_calling", "unknown") if tc_override == "auto" else tc_override
        return SettingsView(
            provider_mode=raw.get("provider_mode", "openai_compatible"),
            base_url=raw.get("base_url", "https://api.openai.com/v1"),
            model=raw.get("model", "gpt-4o-mini"),
            key_configured=key_configured,
            context_limit=int(raw.get("context_limit", 32768)),
            capabilities=ProviderCapabilities(
                structured_output=so_effective,
                tool_calling=tc_effective,
                structured_output_override=so_override,
                tool_calling_override=tc_override,
            ),
            last_test=LastTestInfo(**raw.get("last_test", {})),
        )
