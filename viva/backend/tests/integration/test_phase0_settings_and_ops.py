"""Phase 0 integration tests: health, settings, secret non-leakage, host/origin guards, DB persistence, orphan op recovery."""

from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from app.config import AppConfig
from app.main import create_app
from app.storage.repositories.operation_repo import OperationRepository
from app.storage.db import Database


def test_health_and_catalog_seeded(client: TestClient) -> None:
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["readiness"]["total_labs"] == 3
    assert body["readiness"]["missing_labs"] == 3
    assert body["readiness"]["mock_viva_ready"] is False


def test_settings_save_test_stub_and_no_secret_leak(temp_config: AppConfig, monkeypatch) -> None:
    monkeypatch.delenv("OS_VIVA_API_KEY", raising=False)
    app = create_app(temp_config)
    secret = "sk-test-secret-never-leak-987654"

    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        # Save remote URL + key first, verify key is never echoed
        put_resp = c.put(
            "/api/v1/settings",
            json={
                "provider_mode": "stub",
                "base_url": "https://api.openai.com/v1",
                "model": "stub-local",
                "api_key": secret,
            },
        )
        assert put_resp.status_code == 200
        assert secret not in put_resp.text
        data = put_resp.json()
        assert data["key_configured"] is True
        assert data["provider_mode"] == "stub"

        # Update model without api_key -> retains key
        put_resp2 = c.put("/api/v1/settings", json={"model": "stub-v2"})
        assert put_resp2.status_code == 200
        assert put_resp2.json()["key_configured"] is True
        assert put_resp2.json()["model"] == "stub-v2"

        # Test connection with stub provider
        test_resp = c.post("/api/v1/settings/test", json={"provider_mode": "stub"})
        assert test_resp.status_code == 200
        tjson = test_resp.json()
        assert tjson["ok"] is True
        assert tjson["capabilities"]["structured_output"] == "supported"
        assert secret not in test_resp.text

        # Clear key
        clr = c.put("/api/v1/settings", json={"clear_key": True})
        assert clr.status_code == 200
        assert clr.json()["key_configured"] is False

    # Restart app on same data_dir -> verify DB survives restart
    app2 = create_app(temp_config)
    with TestClient(app2, base_url="http://127.0.0.1:8000") as c2:
        get_resp = c2.get("/api/v1/settings")
        assert get_resp.status_code == 200
        assert get_resp.json()["model"] == "stub-v2"
        assert get_resp.json()["provider_mode"] == "stub"
        assert get_resp.json()["key_configured"] is False


def test_host_and_origin_guards(client: TestClient) -> None:
    r_bad_host = client.get("/api/v1/health", headers={"Host": "evil.example.com:8000"})
    assert r_bad_host.status_code == 403
    assert r_bad_host.json()["error"]["code"] == "FORBIDDEN_HOST"

    r_bad_origin = client.put(
        "/api/v1/settings",
        headers={"Origin": "https://evil.example.com"},
        json={"model": "hacked"},
    )
    assert r_bad_origin.status_code == 403
    assert r_bad_origin.json()["error"]["code"] == "FORBIDDEN_ORIGIN"


def test_orphan_operation_recovery_on_startup(temp_config: AppConfig) -> None:
    app = create_app(temp_config)
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        db: Database = app.state.db
        op_repo = OperationRepository(db)
        op = op_repo.create(action="question_generation", phase="calling_llm")
        assert op.status == "pending"

    # Restart server -> orphan pending operation becomes failed + retryable
    app2 = create_app(temp_config)
    with TestClient(app2, base_url="http://127.0.0.1:8000") as c2:
        resp = c2.get(f"/api/v1/operations/{op.id}")
        assert resp.status_code == 200
        recovered = resp.json()
        assert recovered["status"] == "failed"
        assert recovered["error"]["code"] == "SERVER_RESTARTED"
        assert recovered["error"]["retryable"] is True
