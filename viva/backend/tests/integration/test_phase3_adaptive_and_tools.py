"""Phase 3 integration tests: follow-up cap, progressive hints, assistance tracking, skip, explain, deeper, tool loop & fallback."""

from __future__ import annotations

import io
import json
import time
import zipfile
from fastapi.testclient import TestClient

from app.config import AppConfig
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


def _import_lab03(client: TestClient) -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "kernel/vm.c",
            "void vmprint_walk(pagetable_t pt, int depth) {\n"
            "  if (depth > 2) return;\n"
            "  for (int i = 0; i < 512; i++) {\n"
            "    pte_t pte = pt[i];\n"
            "    if (pte & PTE_V) { vmprint_walk(pt, depth + 1); }\n"
            "  }\n"
            "}\n"
            "void vmprint(pagetable_t pt) {\n"
            "  vmprint_walk(pt, 0);\n"
            "}\n",
        )
    op = client.post(
        "/api/v1/labs/import",
        data={"lab_id": "lab03"},
        files={
            "specs": ("lab03.txt", b"vmprint traverses multilevel page table PTE entries; pgaccess checks PTE_A; ugetpid maps USYSCALL.", "text/plain"),
            "source_zip": ("src.zip", buf.getvalue(), "application/zip"),
        },
    )
    res = _poll_op(client, op.json()["id"])
    assert res["status"] == "succeeded"
    return res["result"]["snapshot"]["id"]


def test_followup_cap_hints_assistance_explain_deeper_and_skip(temp_config: AppConfig) -> None:
    app = create_app(temp_config)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        client.put("/api/v1/settings", json={"provider_mode": "stub", "model": "stub-local"})
        _import_lab03(client)

        sv = client.post(
            "/api/v1/sessions",
            json={
                "mode": "practice",
                "scope": {"lab_ids": ["lab03"], "topic_ids": ["lab03:vmprint"]},
                "client_action_id": "s-p3-1",
            },
        ).json()
        sid = sv["id"]

        # 1. Start primary question
        op_n = client.post(
            f"/api/v1/sessions/{sid}/next",
            json={"client_action_id": "n-p3-1", "expected_state_version": sv["state_version"]},
        ).json()
        sv = _poll_op(client, op_n["id"])["result"]["session"]
        qid = sv["active_question"]["id"]

        # 2. Request Hint 1, 2, 3 -> 4th must fail with 409
        for lvl in (1, 2, 3):
            op_h = client.post(
                f"/api/v1/sessions/{sid}/hint",
                json={"client_action_id": f"h-{lvl}", "expected_state_version": sv["state_version"]},
            )
            assert op_h.status_code == 202
            sv = _poll_op(client, op_h.json()["id"])["result"]["session"]
            assert len(sv["revealed_hints"]) == lvl
        assert sv["revealed_hints"][0]["evidence_refs"] == []  # Level 1 doesn't leak source refs
        r_h4 = client.post(
            f"/api/v1/sessions/{sid}/hint",
            json={"client_action_id": "h-4", "expected_state_version": sv["state_version"]},
        )
        assert r_h4.status_code == 409

        # Record source assistance before submitting
        sv = client.post(
            f"/api/v1/sessions/{sid}/assistance",
            json={"client_action_id": "assist-src", "expected_state_version": sv["state_version"], "kind": "source"},
        ).json()
        assert sv["assistance_active"]["source"] is True

        # 3. Partial answers -> follow_up 1 -> follow_up 2 -> 3rd partial consolidates to review (cap=2!)
        for turn in (1, 2, 3):
            op_a = client.post(
                f"/api/v1/sessions/{sid}/answer",
                json={
                    "client_action_id": f"partial-{turn}",
                    "expected_state_version": sv["state_version"],
                    "question_id": qid,
                    "prompt_id": sv["active_question"]["prompt_id"],
                    "answer": "Duyệt bảng trang nhiều cấp.",
                },
            ).json()
            sv = _poll_op(client, op_a["id"])["result"]["session"]
            if turn < 3:
                assert sv["state"] == "awaiting_answer"
                assert sv["active_question"]["kind"] == "follow_up"
                assert sv["follow_up_count"] == turn
            else:
                assert sv["state"] == "review"
                assert sv["follow_up_count"] == 2
        assert sv["visible_turns"][0]["assistance_used"] is True

        # 4. Reload recovery matches exact state
        reloaded = client.get(f"/api/v1/sessions/{sid}").json()
        assert reloaded["state"] == "review"
        assert len(reloaded["visible_turns"]) == 3

        # 5. Request layered explanation -> 6 parts populated
        op_exp = client.post(
            f"/api/v1/sessions/{sid}/explain",
            json={"client_action_id": "exp-1", "expected_state_version": sv["state_version"]},
        ).json()
        sv = _poll_op(client, op_exp["id"])["result"]["session"]
        rev = client.get(f"/api/v1/sessions/{sid}/review").json()
        exp = rev["entries"][0]["explanation"]
        assert exp is not None
        assert exp["direct_answer"] and exp["viva_ready_response"]

        # 6. Ask deeper up to 3, 4th rejected
        for d in (1, 2, 3):
            op_d = client.post(
                f"/api/v1/sessions/{sid}/deeper",
                json={"client_action_id": f"deep-{d}", "expected_state_version": sv["state_version"], "focus": f"edge {d}"},
            )
            assert op_d.status_code == 202
            sv = _poll_op(client, op_d.json()["id"])["result"]["session"]
            assert sv["state"] == "awaiting_answer"
            # Submit correct answer to return to review
            op_ans = client.post(
                f"/api/v1/sessions/{sid}/answer",
                json={
                    "client_action_id": f"deep-ans-{d}",
                    "expected_state_version": sv["state_version"],
                    "question_id": qid,
                    "prompt_id": sv["active_question"]["prompt_id"],
                    "answer": "Đầy đủ cơ chế kiểm soát biên depth <= 2 và tránh tràn kernel stack 4KB.",
                },
            ).json()
            sv = _poll_op(client, op_ans["id"])["result"]["session"]
            assert sv["state"] == "review"

        r_d4 = client.post(
            f"/api/v1/sessions/{sid}/deeper",
            json={"client_action_id": "deep-4", "expected_state_version": sv["state_version"]},
        )
        assert r_d4.status_code == 409

        # 7. Next primary question -> unclear clarification -> skip (not_attempted)
        op_n2 = client.post(
            f"/api/v1/sessions/{sid}/next",
            json={"client_action_id": "n-p3-2", "expected_state_version": sv["state_version"]},
        ).json()
        sv = _poll_op(client, op_n2["id"])["result"]["session"]

        op_unc = client.post(
            f"/api/v1/sessions/{sid}/answer",
            json={
                "client_action_id": "unc-1",
                "expected_state_version": sv["state_version"],
                "question_id": sv["active_question"]["id"],
                "prompt_id": sv["active_question"]["prompt_id"],
                "answer": "không chắc",
            },
        ).json()
        sv = _poll_op(client, op_unc["id"])["result"]["session"]
        assert sv["state"] == "awaiting_answer"
        assert sv["active_question"]["kind"] == "clarification"

        sv_skipped = client.post(
            f"/api/v1/sessions/{sid}/skip",
            json={"client_action_id": "skip-2", "expected_state_version": sv["state_version"]},
        ).json()
        assert sv_skipped["state"] == "review"
        assert sv_skipped["visible_turns"][-1]["attempt_status"] == "skipped"


def test_tool_calling_loop_and_static_fallback_and_post_review_assistance_isolation(temp_config: AppConfig) -> None:
    tool_calls_seen = {"count": 0}
    base_stub = StubLLMProvider()

    def _tool_aware_handler(messages, tools):
        user0 = messages[1]["content"]
        if tools and len(messages) == 2 and "TASK: question_generation" in user0:
            tool_calls_seen["count"] += 1
            return LLMResponse(
                content="",
                tool_calls=[
                    {
                        "id": "tc_1",
                        "type": "function",
                        "function": {"name": "get_symbol", "arguments": '{"name": "vmprint"}'},
                    }
                ],
                model="stub-tools",
            )
        return None

    app = create_app(temp_config)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        _import_lab03(client)
        app.state.orchestrator._provider_override = StubLLMProvider(override_handler=_tool_aware_handler)
        client.put("/api/v1/settings", json={"provider_mode": "stub", "tool_calling_override": "supported"})

        sv = client.post(
            "/api/v1/sessions",
            json={"mode": "practice", "scope": {"lab_ids": ["lab03"], "topic_ids": ["lab03:vmprint"]}, "client_action_id": "s-tool-1"},
        ).json()
        op_n = client.post(
            f"/api/v1/sessions/{sv['id']}/next",
            json={"client_action_id": "n-tool-1", "expected_state_version": sv["state_version"]},
        ).json()
        sv = _poll_op(client, op_n["id"])["result"]["session"]
        assert tool_calls_seen["count"] == 1

        # Independent correct answer -> review
        op_a = client.post(
            f"/api/v1/sessions/{sv['id']}/answer",
            json={
                "client_action_id": "a-indep-1",
                "expected_state_version": sv["state_version"],
                "question_id": sv["active_question"]["id"],
                "prompt_id": sv["active_question"]["prompt_id"],
                "answer": "Equivalent answer: cơ chế duyệt bảng trang 3 mức và kiểm soát biên độ sâu đệ quy hợp lệ.",
            },
        ).json()
        sv = _poll_op(client, op_a["id"])["result"]["session"]
        assert sv["visible_turns"][0]["assistance_used"] is False

        # Viewing explanation AFTER review must NOT taint the already-evaluated independent attempt
        op_exp = client.post(
            f"/api/v1/sessions/{sv['id']}/explain",
            json={"client_action_id": "exp-post-rev", "expected_state_version": sv["state_version"]},
        ).json()
        sv = _poll_op(client, op_exp["id"])["result"]["session"]
        assert sv["visible_turns"][0]["assistance_used"] is False

        # Now disable tool calling -> static fallback works without calling tools
        client.put("/api/v1/settings", json={"tool_calling_override": "unsupported"})
        op_n2 = client.post(
            f"/api/v1/sessions/{sv['id']}/next",
            json={"client_action_id": "n-static-2", "expected_state_version": sv["state_version"]},
        ).json()
        sv2 = _poll_op(client, op_n2["id"])["result"]["session"]
        assert sv2["state"] == "awaiting_answer"
        assert tool_calls_seen["count"] == 1  # did NOT increment!
