"""Phase 2 integration tests: dynamic QA vertical slice, repair, bogus symbol check, timeout/retry, idempotency."""

from __future__ import annotations

import io
import json
import time
import zipfile
from fastapi.testclient import TestClient

from app.config import AppConfig
from app.errors import AppError
from app.llm.gateway import LLMResponse, StubLLMProvider
from app.main import create_app


def _poll_op(client: TestClient, op_id: str) -> dict:
    for _ in range(120):
        r = client.get(f"/api/v1/operations/{op_id}")
        assert r.status_code == 200
        d = r.json()
        if d["status"] != "pending":
            return d
        time.sleep(0.03)
    raise AssertionError(f"Operation {op_id} timed out")


def _import_sample_lab01(client: TestClient) -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "user/pingpong.c",
            "int pingpong_exchange(int fd) {\n  char b = 'p';\n  write(fd, &b, 1);\n  return 0;\n}\n"
            "int main(void) {\n  int p[2];\n  pipe(p);\n  pingpong_exchange(p[1]);\n  return 0;\n}\n",
        )
    patch = (
        "diff --git a/user/pingpong.c b/user/pingpong.c\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/user/pingpong.c\n"
        "@@ -0,0 +1,10 @@\n"
        "+int pingpong_exchange(int fd) {\n"
        "+  char b = 'p';\n"
        "+  write(fd, &b, 1);\n"
        "+  return 0;\n"
        "+}\n"
        "+int main(void) {\n"
        "+  int p[2];\n"
        "+  pipe(p);\n"
        "+  pingpong_exchange(p[1]);\n"
        "+  return 0;\n"
        "+}\n"
    )
    op = client.post(
        "/api/v1/labs/import",
        data={"lab_id": "lab01"},
        files={
            "specs": ("lab01.txt", b"pingpong uses two pipes and fork to exchange 1 byte between parent and child.", "text/plain"),
            "source_zip": ("src.zip", buf.getvalue(), "application/zip"),
            "patch": ("fix.patch", patch.encode("utf-8"), "text/plain"),
        },
    )
    assert op.status_code == 202
    res = _poll_op(client, op.json()["id"])
    assert res["status"] == "succeeded"
    return res["result"]["snapshot"]["id"]


def test_core_qa_slice_grounding_equivalent_answer_and_idempotency(temp_config: AppConfig) -> None:
    app = create_app(temp_config)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        client.put("/api/v1/settings", json={"provider_mode": "stub", "model": "stub-local"})
        snap_id = _import_sample_lab01(client)

        # Create practice session
        sess = client.post(
            "/api/v1/sessions",
            json={
                "mode": "practice",
                "scope": {"lab_ids": ["lab01"], "topic_ids": ["lab01:pingpong"]},
                "strategy": "adaptive",
                "difficulty": "auto",
                "client_action_id": "sess-create-1",
            },
        )
        assert sess.status_code == 200
        sv = sess.json()
        sid = sv["id"]
        assert sv["pinned_snapshots"]["lab01"] == snap_id

        # Generate question
        op_next = client.post(
            f"/api/v1/sessions/{sid}/next",
            json={"client_action_id": "next-1", "expected_state_version": sv["state_version"]},
        )
        assert op_next.status_code == 202
        done_next = _poll_op(client, op_next.json()["id"])
        assert done_next["status"] == "succeeded"
        sv2 = done_next["result"]["session"]
        assert sv2["state"] == "awaiting_answer"
        q = sv2["active_question"]
        # Hidden fields must be absent in public DTO
        raw_q_str = json.dumps(sv2)
        assert "reference_answer" not in raw_q_str
        assert "expected_concepts" not in raw_q_str
        assert "possible_misconceptions" not in raw_q_str

        # Submit equivalent correct answer twice with SAME client_action_id (idempotent)
        ans_body = {
            "client_action_id": "ans-1",
            "expected_state_version": sv2["state_version"],
            "question_id": q["id"],
            "prompt_id": q["prompt_id"],
            "answer": "Equivalent answer: cơ chế pipe truyền 1 byte qua write/read giữa hai tiến trình và đóng biên tài nguyên đúng cách.",
        }
        op_ans1 = client.post(f"/api/v1/sessions/{sid}/answer", json=ans_body)
        assert op_ans1.status_code == 202
        op_ans2 = client.post(f"/api/v1/sessions/{sid}/answer", json=ans_body)
        assert op_ans2.status_code == 202
        assert op_ans1.json()["id"] == op_ans2.json()["id"]

        # Differing payload with same client_action_id -> 409 mismatch
        ans_conflict = {**ans_body, "answer": "Different answer text"}
        r_conflict = client.post(f"/api/v1/sessions/{sid}/answer", json=ans_conflict)
        assert r_conflict.status_code == 409
        assert r_conflict.json()["error"]["code"] == "IDEMPOTENCY_MISMATCH"

        done_ans = _poll_op(client, op_ans1.json()["id"])
        assert done_ans["status"] == "succeeded"
        sv3 = done_ans["result"]["session"]
        assert sv3["state"] == "review"
        assert sv3["feedback"]["status"] == "correct"
        assert len(sv3["feedback"]["evidence_refs"]) >= 1
        # Verify resolved ref matches exact snapshot
        ref0 = sv3["feedback"]["evidence_refs"][0]
        assert ref0["snapshot_id"] == snap_id
        ev_detail = client.get(f"/api/v1/evidence/{ref0['id']}", params={"snapshot_id": snap_id})
        assert ev_detail.status_code == 200
        assert "pingpong" in ev_detail.json()["excerpt"].lower()


def test_malformed_json_repair_and_bogus_symbol_handling(temp_config: AppConfig) -> None:
    calls = {"n": 0}
    base_stub = StubLLMProvider()

    def _custom_handler(messages, _tools):
        calls["n"] += 1
        user0 = messages[1]["content"]
        if "TASK: question_generation" in user0:
            # First turn: emit malformed JSON, repaired on second turn inside structured_runner
            if len(messages) == 2 and "VALIDATION_CORRECTION" not in user0:
                return LLMResponse(content="{not valid json at all", model="stub-bad")
            # Second turn (repair) -> emit valid JSON, but with bogus symbol and bogus evidence_id!
            if "VALIDATION_CORRECTION" not in user0:
                return LLMResponse(
                    content=json.dumps({
                        "topic_id": "lab01:pingpong",
                        "category": "implementation",
                        "strategy": "code_explanation",
                        "difficulty": "basic",
                        "text": "Hàm `nonexistent_ghost_fn()` hoạt động thế nào?",
                        "objective": "Check bogus symbol guard",
                        "expected_concepts": [{"id": "c1", "description": "Pipe exchange", "essential": True}],
                        "reference_answer": "Uses pipe and write.",
                        "possible_misconceptions": [],
                        "evidence_ids": ["ev_fake_999999"],
                        "assumptions": [],
                    }),
                    model="stub-bad",
                )
        return None

    app = create_app(temp_config)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        _import_sample_lab01(client)
        app.state.orchestrator._provider_override = StubLLMProvider(override_handler=_custom_handler)
        client.put("/api/v1/settings", json={"provider_mode": "stub"})

        sv = client.post(
            "/api/v1/sessions",
            json={
                "mode": "practice",
                "scope": {"lab_ids": ["lab01"], "topic_ids": ["lab01:pingpong"]},
                "client_action_id": "s-repair-1",
            },
        ).json()
        op = client.post(
            f"/api/v1/sessions/{sv['id']}/next",
            json={"client_action_id": "n-repair-1", "expected_state_version": sv["state_version"]},
        ).json()
        done = _poll_op(client, op["id"])
        assert done["status"] == "succeeded"
        # Regeneration ran after bogus symbol & fake evidence_id, replacing with real snapshot evidence!
        sv2 = done["result"]["session"]
        assert "nonexistent_ghost_fn" not in sv2["active_question"]["text"]
        assert calls["n"] >= 3


def test_timeout_preserves_attempt_and_retry_succeeds_without_duplicate(temp_config: AppConfig) -> None:
    state = {"fail_eval": True}

    def _timeout_on_eval(messages, _tools):
        user0 = messages[1]["content"]
        if "TASK: answer_evaluation" in user0 and state["fail_eval"]:
            raise AppError("PROVIDER_TIMEOUT", "Timeout giả lập", http_status=504, retryable=True)
        return None

    app = create_app(temp_config)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        _import_sample_lab01(client)
        app.state.orchestrator._provider_override = StubLLMProvider(override_handler=_timeout_on_eval)
        client.put("/api/v1/settings", json={"provider_mode": "stub"})

        sv = client.post(
            "/api/v1/sessions",
            json={
                "mode": "practice",
                "scope": {"lab_ids": ["lab01"], "topic_ids": ["lab01:pingpong"]},
                "client_action_id": "s-timeout-1",
            },
        ).json()
        op_n = client.post(
            f"/api/v1/sessions/{sv['id']}/next",
            json={"client_action_id": "n-to-1", "expected_state_version": sv["state_version"]},
        ).json()
        sv2 = _poll_op(client, op_n["id"])["result"]["session"]

        op_a = client.post(
            f"/api/v1/sessions/{sv['id']}/answer",
            json={
                "client_action_id": "a-to-1",
                "expected_state_version": sv2["state_version"],
                "question_id": sv2["active_question"]["id"],
                "prompt_id": sv2["active_question"]["prompt_id"],
                "answer": "Đây là câu trả lời dài đầy đủ về cơ chế pipe và đóng biên tài nguyên đúng cách.",
            },
        ).json()
        failed = _poll_op(client, op_a["id"])
        assert failed["status"] == "failed"
        assert failed["error"]["code"] == "PROVIDER_TIMEOUT"

        sv_err = client.get(f"/api/v1/sessions/{sv['id']}").json()
        assert sv_err["state"] == "error"
        assert "retry" in sv_err["allowed_actions"]
        # Submitted attempt must be preserved in visible_turns!
        assert sv_err["visible_turns"][0]["answer"].startswith("Đây là câu trả lời")

        # Now recover provider and call /retry
        state["fail_eval"] = False
        op_retry = client.post(
            f"/api/v1/sessions/{sv['id']}/retry",
            json={
                "client_action_id": "retry-to-1",
                "expected_state_version": sv_err["state_version"],
                "failed_operation_id": failed["id"],
            },
        ).json()
        done_retry = _poll_op(client, op_retry["id"])
        assert done_retry["status"] == "succeeded"
        sv_done = done_retry["result"]["session"]
        assert sv_done["state"] == "review"
        assert sv_done["feedback"]["status"] == "correct"

        # Verify only ONE attempt exists in SQLite for this prompt
        with app.state.db.read() as conn:
            cnt = conn.execute(
                "SELECT COUNT(*) AS c FROM attempts WHERE session_id = ?", (sv["id"],)
            ).fetchone()["c"]
        assert cnt == 1
