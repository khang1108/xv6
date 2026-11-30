"""Phase 5 integration tests: Progress coverage/matrix, history filters, snapshot isolation, restart persistence."""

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


def _import_lab01(client: TestClient, code_version: str) -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("user/pingpong.c", f"// {code_version}\nint main(void) {{ return 0; }}\n")
    op = client.post(
        "/api/v1/labs/import",
        data={"lab_id": "lab01"},
        files={
            "specs": ("s1.txt", b"pingpong pipe fork", "text/plain"),
            "source_zip": ("src.zip", buf.getvalue(), "application/zip"),
        },
    ).json()
    return _poll_op(client, op["id"])["result"]["snapshot"]["id"]


def test_progress_history_and_new_snapshot_mastery_isolation(temp_config: AppConfig) -> None:
    app = create_app(temp_config)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        client.put("/api/v1/settings", json={"provider_mode": "stub", "model": "stub-local"})
        snap1 = _import_lab01(client, "v1")

        # Complete an independent correct practice question on snap1
        sv = client.post(
            "/api/v1/sessions",
            json={
                "mode": "practice",
                "scope": {"lab_ids": ["lab01"], "topic_ids": ["lab01:pingpong"]},
                "client_action_id": "s-prog-1",
            },
        ).json()
        sid = sv["id"]
        op_n = client.post(
            f"/api/v1/sessions/{sid}/next",
            json={"client_action_id": "n-prog-1", "expected_state_version": sv["state_version"]},
        ).json()
        sv = _poll_op(client, op_n["id"])["result"]["session"]
        op_a = client.post(
            f"/api/v1/sessions/{sid}/answer",
            json={
                "client_action_id": "a-prog-1",
                "expected_state_version": sv["state_version"],
                "question_id": sv["active_question"]["id"],
                "prompt_id": sv["active_question"]["prompt_id"],
                "answer": "Equivalent answer: cơ chế pipe truyền byte qua file descriptor và kiểm soát biên đóng tài nguyên.",
            },
        ).json()
        sv = _poll_op(client, op_a["id"])["result"]["session"]
        client.post(
            f"/api/v1/sessions/{sid}/end",
            json={"client_action_id": "e-prog-1", "expected_state_version": sv["state_version"]},
        )

        prog1 = client.get("/api/v1/progress", params={"lab_id": "lab01"}).json()
        assert prog1["coverage"]["practiced_cells"] >= 1
        assert prog1["coverage"]["eligible_cells"] >= 4
        pingpong_row = next(r for r in prog1["rows"] if r["topic_id"] == "lab01:pingpong")
        # At least one cell is developing/practiced on snap1
        assert any(cell["independent_count"] >= 1 for cell in pingpong_row["cells"].values())

        # History lists the session and allows inspecting it against snap1
        hist = client.get("/api/v1/history", params={"mode": "practice", "lab_id": "lab01"}).json()
        assert len(hist["items"]) == 1
        assert hist["items"][0]["id"] == sid
        h_detail = client.get(f"/api/v1/history/{sid}").json()
        assert h_detail["entries"][0]["snapshot_id"] == snap1

        # Import new snapshot snap2 -> progress for active snapshot starts fresh (not silently transferred!)
        snap2 = _import_lab01(client, "v2")
        assert snap2 != snap1
        prog2 = client.get("/api/v1/progress", params={"lab_id": "lab01"}).json()
        assert prog2["coverage"]["practiced_cells"] == 0

    # Restart server -> historical session and progress still intact
    app2 = create_app(temp_config)
    with TestClient(app2, base_url="http://127.0.0.1:8000") as c2:
        hist2 = c2.get("/api/v1/history").json()
        assert len(hist2["items"]) == 1
        h2_detail = c2.get(f"/api/v1/history/{sid}").json()
        assert h2_detail["entries"][0]["snapshot_id"] == snap1
