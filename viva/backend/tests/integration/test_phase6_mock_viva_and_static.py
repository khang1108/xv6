"""Phase 6 integration tests: 9-slot Mock Viva invariants, hidden DTO guards, retry safety, early incomplete end, weak-topic handoff."""

from __future__ import annotations

import json
import time
from pathlib import Path
from fastapi.testclient import TestClient

from app.config import AppConfig
from app.errors import AppError
from app.knowledge.git_importer import DEFAULT_WORKSPACE_LAB_PRESETS
from app.llm.gateway import StubLLMProvider
from app.main import create_app


def _poll_op(client: TestClient, op_id: str) -> dict:
    for _ in range(150):
        r = client.get(f"/api/v1/operations/{op_id}")
        assert r.status_code == 200
        d = r.json()
        if d["status"] != "pending":
            return d
        time.sleep(0.03)
    raise AssertionError(f"Operation {op_id} timed out")


def _import_all_three_labs(client: TestClient) -> None:
    repo_root = Path(__file__).resolve().parents[4]
    assert (repo_root / ".git").exists()
    for lab_id, preset in DEFAULT_WORKSPACE_LAB_PRESETS.items():
        op = client.post(
            "/api/v1/labs/import-git",
            json={
                "lab_id": lab_id,
                "baseline_ref": preset["baseline_ref"],
                "target_ref": preset["target_ref"],
                "spec_paths": preset["spec_paths"],
                "guideline_paths": preset["guideline_paths"],
            },
        ).json()
        res = _poll_op(client, op["id"])
        assert res["status"] == "succeeded", res


def test_mock_viva_requires_all_three_ready_labs(client: TestClient) -> None:
    client.put("/api/v1/settings", json={"provider_mode": "stub", "model": "stub-local"})
    resp = client.post(
        "/api/v1/sessions",
        json={"mode": "mock", "client_action_id": "mock-fail-missing"},
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "MOCK_LABS_NOT_READY"


def test_mock_viva_full_nine_slots_locks_retry_skip_and_early_incomplete(temp_config: AppConfig) -> None:
    fail_slot2 = {"active": True}

    def _slot2_timeout(messages, _tools):
        user0 = messages[1]["content"]
        if "TASK: answer_evaluation" in user0 and fail_slot2["active"] and "slot2_retry_trigger" in user0:
            raise AppError("PROVIDER_TIMEOUT", "Simulated mock timeout", http_status=504, retryable=True)
        return None

    app = create_app(temp_config)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        client.put("/api/v1/settings", json={"provider_mode": "stub", "model": "stub-local"})
        _import_all_three_labs(client)
        app.state.orchestrator._provider_override = StubLLMProvider(override_handler=_slot2_timeout)

        # Start full 9-slot Mock Viva
        sv = client.post(
            "/api/v1/sessions",
            json={"mode": "mock", "client_action_id": "mock-full-1"},
        ).json()
        sid = sv["id"]
        assert sv["mode"] == "mock"
        assert sv["state"] == "ready"
        assert sv["mock_progress"]["current_slot"] == 1
        assert sv["mock_progress"]["total_slots"] == 9

        expected_plan = [
            ("lab01", "theory"),
            ("lab01", "implementation"),
            ("lab01", "scenario"),
            ("lab02", "theory"),
            ("lab02", "implementation"),
            ("lab02", "scenario"),
            ("lab03", "theory"),
            ("lab03", "implementation"),
            ("lab03", "scenario"),
        ]

        for idx, (exp_lab, exp_cat) in enumerate(expected_plan, start=1):
            op_n = client.post(
                f"/api/v1/sessions/{sid}/next",
                json={"client_action_id": f"mock-n-{idx}", "expected_state_version": sv["state_version"]},
            ).json()
            sv = _poll_op(client, op_n["id"])["result"]["session"]
            assert sv["state"] == "awaiting_answer"
            q = sv["active_question"]
            assert q["lab_id"] == exp_lab
            assert q["category"] == exp_cat

            # Ensure NO hidden fields leaked in active Mock payload
            raw_sv = json.dumps(sv)
            assert "reference_answer" not in raw_sv
            assert "expected_concepts" not in raw_sv
            assert sv["feedback"] is None
            assert sv["revealed_hints"] == []
            assert sv["review_available"] is False

            # Blocked actions during active Mock
            if idx == 1:
                assert client.post(
                    f"/api/v1/sessions/{sid}/hint",
                    json={"client_action_id": "blk-h", "expected_state_version": sv["state_version"]},
                ).status_code == 409
                assert client.post(
                    f"/api/v1/sessions/{sid}/assistance",
                    json={"client_action_id": "blk-a", "expected_state_version": sv["state_version"], "kind": "source"},
                ).status_code == 409
                assert client.post(
                    f"/api/v1/sessions/{sid}/explain",
                    json={"client_action_id": "blk-e", "expected_state_version": sv["state_version"]},
                ).status_code == 409
                assert client.get(f"/api/v1/sessions/{sid}/review").status_code == 409
                assert client.post(
                    f"/api/v1/labs/lab01/workflow",
                    json={"topic_id": "lab01:pingpong"},
                ).status_code == 409

                # Check direct evidence endpoint locked for active mock question's evidence ID
                with app.state.db.read() as conn:
                    ev_ids = json.loads(
                        conn.execute("SELECT evidence_ids_json FROM questions WHERE id = ?", (q["id"],)).fetchone()["evidence_ids_json"]
                    )
                if ev_ids:
                    assert client.get(f"/api/v1/evidence/{ev_ids[0]}").status_code == 409

            if idx == 2:
                # Trigger timeout then retry -> must NOT double-advance slot or duplicate attempt!
                op_a2 = client.post(
                    f"/api/v1/sessions/{sid}/answer",
                    json={
                        "client_action_id": "mock-a-2",
                        "expected_state_version": sv["state_version"],
                        "question_id": q["id"],
                        "prompt_id": q["prompt_id"],
                        "answer": "slot2_retry_trigger câu trả lời chi tiết về cơ chế và điều kiện biên.",
                    },
                ).json()
                failed2 = _poll_op(client, op_a2["id"])
                assert failed2["status"] == "failed"
                sv_err = client.get(f"/api/v1/sessions/{sid}").json()
                assert sv_err["state"] == "error"
                assert sv_err["mock_progress"]["current_slot"] == 2

                fail_slot2["active"] = False
                op_r2 = client.post(
                    f"/api/v1/sessions/{sid}/retry",
                    json={
                        "client_action_id": "mock-r-2",
                        "expected_state_version": sv_err["state_version"],
                        "failed_operation_id": failed2["id"],
                    },
                ).json()
                sv = _poll_op(client, op_r2["id"])["result"]["session"]
                assert sv["state"] == "ready"
                assert sv["mock_progress"]["current_slot"] == 3
                assert sv["feedback"] is None
                assert sv["visible_turns"] == []
            elif idx == 3:
                # Skip slot 3
                sv = client.post(
                    f"/api/v1/sessions/{sid}/skip",
                    json={"client_action_id": "mock-skip-3", "expected_state_version": sv["state_version"]},
                ).json()
                assert sv["state"] == "ready"
                assert sv["mock_progress"]["current_slot"] == 4
            else:
                op_a = client.post(
                    f"/api/v1/sessions/{sid}/answer",
                    json={
                        "client_action_id": f"mock-a-{idx}",
                        "expected_state_version": sv["state_version"],
                        "question_id": q["id"],
                        "prompt_id": q["prompt_id"],
                        "answer": (
                            "Equivalent answer: cơ chế kiểm soát biên và giải phóng tài nguyên đúng chuẩn xv6."
                            if idx % 2 == 0
                            else "Ý ngắn chưa rõ tài nguyên."
                        ),
                    },
                ).json()
                sv = _poll_op(client, op_a["id"])["result"]["session"]
                if idx < 9:
                    assert sv["state"] == "ready"
                    assert sv["mock_progress"]["current_slot"] == idx + 1
                    assert sv["feedback"] is None
                else:
                    assert sv["state"] == "completed"
                    assert sv["completion_reason"] == "completed"

        # Review unlocked after slot 9
        rev_resp = client.get(f"/api/v1/sessions/{sid}/review")
        assert rev_resp.status_code == 200
        rev = rev_resp.json()
        assert rev["completion_reason"] == "completed"
        assert len(rev["entries"]) == 9
        assert rev["entries"][2]["slot_status"] == "skipped"
        assert len(rev["weak_topic_ids"]) >= 1

        # Verify weak topics can launch a Practice session cleanly after Mock Viva
        prac = client.post(
            "/api/v1/sessions",
            json={
                "mode": "practice",
                "scope": {"lab_ids": ["lab01", "lab02", "lab03"], "topic_ids": rev["weak_topic_ids"][:2]},
                "client_action_id": "prac-after-mock",
            },
        )
        assert prac.status_code == 200

        # Second Mock Viva ended early -> completion_reason == 'incomplete'
        sv_early = client.post(
            "/api/v1/sessions",
            json={"mode": "mock", "client_action_id": "mock-early-1"},
        ).json()
        op_e1 = client.post(
            f"/api/v1/sessions/{sv_early['id']}/next",
            json={"client_action_id": "early-n-1", "expected_state_version": sv_early["state_version"]},
        ).json()
        sv_early = _poll_op(client, op_e1["id"])["result"]["session"]
        ended = client.post(
            f"/api/v1/sessions/{sv_early['id']}/end",
            json={"client_action_id": "early-end-1", "expected_state_version": sv_early["state_version"]},
        ).json()
        assert ended["state"] == "completed"
        assert ended["completion_reason"] == "incomplete"
        rev_early = client.get(f"/api/v1/sessions/{sv_early['id']}/review").json()
        assert rev_early["completion_reason"] == "incomplete"
