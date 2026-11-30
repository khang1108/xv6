"""Phase 4 integration tests: lab workflow, session review workflow, historical snapshot pinning."""

from __future__ import annotations

import io
import time
import zipfile
from fastapi.testclient import TestClient

from app.config import AppConfig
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


def test_lab_and_session_workflow_and_snapshot_pinned_deletion_view(temp_config: AppConfig) -> None:
    app = create_app(temp_config)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        client.put("/api/v1/settings", json={"provider_mode": "stub", "model": "stub-local"})

        # Import snapshot v1 with a deleted file on baseline side
        buf1 = io.BytesIO()
        with zipfile.ZipFile(buf1, "w") as zf:
            zf.writestr("user/pingpong.c", "int main(void) { return 0; }\n")
        base1 = io.BytesIO()
        with zipfile.ZipFile(base1, "w") as zf:
            zf.writestr("user/pingpong.c", "int old_fn(void) { return 1; }\nint main(void) { return 0; }\n")
            zf.writestr("user/removed.c", "void deleted_fn(void) {}\n")

        op_imp = client.post(
            "/api/v1/labs/import",
            data={"lab_id": "lab01"},
            files={
                "specs": ("s1.txt", b"pingpong pipe fork", "text/plain"),
                "source_zip": ("src1.zip", buf1.getvalue(), "application/zip"),
                "baseline_zip": ("base1.zip", base1.getvalue(), "application/zip"),
            },
        ).json()
        snap1 = _poll_op(client, op_imp["id"])["result"]["snapshot"]["id"]

        # Deletion appears on baseline side
        del_src = client.get(
            "/api/v1/labs/lab01/source",
            params={"snapshot_id": snap1, "path": "user/removed.c", "side": "baseline"},
        )
        assert del_src.status_code == 200
        assert del_src.json()["change_type"] == "removed"
        assert "deleted_fn" in del_src.json()["lines"][0]["text"]

        # Lab-level workflow generation
        op_wf = client.post(
            "/api/v1/labs/lab01/workflow",
            json={"snapshot_id": snap1, "topic_id": "lab01:pingpong"},
        )
        assert op_wf.status_code == 202
        wf_done = _poll_op(client, op_wf.json()["id"])
        assert wf_done["status"] == "succeeded"
        wf = wf_done["result"]["workflow"]
        assert wf["snapshot_id"] == snap1
        assert "flowchart TD" in wf["mermaid_code"]
        assert len(wf["textual_steps"]) > 0

        # Start practice session pinned to snap1 -> complete one question -> generate session workflow
        sv = client.post(
            "/api/v1/sessions",
            json={"mode": "practice", "scope": {"lab_ids": ["lab01"], "topic_ids": ["lab01:pingpong"]}, "client_action_id": "s-p4-1"},
        ).json()
        op_n = client.post(
            f"/api/v1/sessions/{sv['id']}/next",
            json={"client_action_id": "n-p4-1", "expected_state_version": sv["state_version"]},
        ).json()
        sv = _poll_op(client, op_n["id"])["result"]["session"]
        sv_skip = client.post(
            f"/api/v1/sessions/{sv['id']}/skip",
            json={"client_action_id": "skip-p4", "expected_state_version": sv["state_version"]},
        ).json()
        op_swf = client.post(
            f"/api/v1/sessions/{sv['id']}/workflow",
            json={"client_action_id": "swf-1", "expected_state_version": sv_skip["state_version"]},
        ).json()
        sv_after = _poll_op(client, op_swf["id"])["result"]["session"]
        rev = client.get(f"/api/v1/sessions/{sv['id']}/review").json()
        assert rev["entries"][0]["graph"] is not None
        assert rev["entries"][0]["graph"]["snapshot_id"] == snap1

        # Re-import newer snap2 for lab01 -> session remains pinned to snap1 and cannot delete snap1 without cascade
        buf2 = io.BytesIO()
        with zipfile.ZipFile(buf2, "w") as zf:
            zf.writestr("user/pingpong.c", "int v2_main(void) { return 0; }\n")
        op_imp2 = client.post(
            "/api/v1/labs/import",
            data={"lab_id": "lab01"},
            files={"specs": ("s2.txt", b"pingpong", "text/plain"), "source_zip": ("src2.zip", buf2.getvalue(), "application/zip")},
        ).json()
        snap2 = _poll_op(client, op_imp2["id"])["result"]["snapshot"]["id"]
        assert snap2 != snap1

        sv_pinned = client.get(f"/api/v1/sessions/{sv['id']}").json()
        assert sv_pinned["pinned_snapshots"]["lab01"] == snap1

        del_protect = client.delete(f"/api/v1/labs/lab01/snapshots/{snap1}")
        assert del_protect.status_code == 409
        assert del_protect.json()["error"]["code"] == "SNAPSHOT_IN_USE"
