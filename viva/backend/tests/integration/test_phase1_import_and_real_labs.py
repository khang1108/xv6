"""Phase 1 integration tests: multipart import, failed reimport rollback, snapshot protection, and real 3-lab Git import."""

from __future__ import annotations

import io
import time
import zipfile
from pathlib import Path
from fastapi.testclient import TestClient

from app.config import AppConfig
from app.knowledge.git_importer import DEFAULT_WORKSPACE_LAB_PRESETS
from app.main import create_app


def _poll_op(client: TestClient, op_id: str) -> dict:
    for _ in range(100):
        res = client.get(f"/api/v1/operations/{op_id}")
        assert res.status_code == 200
        data = res.json()
        if data["status"] != "pending":
            return data
        time.sleep(0.05)
    raise AssertionError(f"Operation {op_id} did not finish in time")


def _zip_bytes(entries: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for k, v in entries.items():
            zf.writestr(k, v)
    return buf.getvalue()


def test_multipart_import_partial_and_failed_reimport_preserves_prior_snapshot(client: TestClient) -> None:
    # 1. Spec-only import -> partial readiness
    op_resp = client.post(
        "/api/v1/labs/import",
        data={"lab_id": "lab01"},
        files={"specs": ("spec.txt", b"pingpong pipe fork primes cp tree du diff", "text/plain")},
    )
    assert op_resp.status_code == 202
    op_done = _poll_op(client, op_resp.json()["id"])
    assert op_done["status"] == "succeeded"
    snap1 = op_done["result"]["snapshot"]
    assert snap1["readiness"] == "partial"

    topics = client.get("/api/v1/labs/lab01/topics").json()
    pingpong = next(t for t in topics if t["id"] == "lab01:pingpong")
    assert "theory" in pingpong["eligible_categories"]
    assert "implementation" not in pingpong["eligible_categories"]

    # 2. Failed reimport (malicious traversal zip) -> preserves snap1 as active
    bad_zip = _zip_bytes({"../escape.c": "bad"})
    op_fail_resp = client.post(
        "/api/v1/labs/import",
        data={"lab_id": "lab01"},
        files={"source_zip": ("bad.zip", bad_zip, "application/zip")},
    )
    assert op_fail_resp.status_code == 202
    op_fail = _poll_op(client, op_fail_resp.json()["id"])
    assert op_fail["status"] == "failed"
    assert op_fail["error"]["code"] == "UNSAFE_ARCHIVE"

    labs = client.get("/api/v1/labs").json()
    lab01 = next(l for l in labs if l["id"] == "lab01")
    assert lab01["active_snapshot"]["id"] == snap1["id"]
    assert lab01["readiness"] == "partial"


def test_real_workspace_git_import_all_three_labs(client: TestClient) -> None:
    repo_root = Path(__file__).resolve().parents[4]
    if not (repo_root / ".git").exists():
        return

    for lab_id, preset in DEFAULT_WORKSPACE_LAB_PRESETS.items():
        resp = client.post(
            "/api/v1/labs/import-git",
            json={
                "lab_id": lab_id,
                "baseline_ref": preset["baseline_ref"],
                "target_ref": preset["target_ref"],
                "spec_paths": preset["spec_paths"],
                "guideline_paths": preset["guideline_paths"],
            },
        )
        assert resp.status_code == 202
        done = _poll_op(client, resp.json()["id"])
        assert done["status"] == "succeeded", f"Import {lab_id} failed: {done}"
        snap = done["result"]["snapshot"]
        assert snap["readiness"] == "ready"
        assert snap["provenance_status"] == "verified_baseline"

        # Every canonical topic in the lab must have theory, implementation, and scenario eligible
        topics = client.get(f"/api/v1/labs/{lab_id}/topics").json()
        for t in topics:
            assert set(t["eligible_categories"]) == {"theory", "implementation", "scenario"}, (
                f"Topic {t['id']} missing eligible categories: {t}"
            )

    # Verify health now reports all 3 labs ready & mock_viva_ready=True
    health = client.get("/api/v1/health").json()
    assert health["readiness"]["ready_labs"] == 3
    assert health["readiness"]["mock_viva_ready"] is True

    # Verify source, diff, search, and evidence resolution for Lab 03 vmprint / pgaccess
    diff_resp = client.get("/api/v1/labs/lab03/diff", params={"path": "kernel/vm.c"})
    assert diff_resp.status_code == 200
    diff_data = diff_resp.json()
    assert len(diff_data["files"]) == 1
    assert diff_data["files"][0]["provenance_status"] == "verified_baseline"
    assert diff_data["files"][0]["has_baseline"] is True

    search_resp = client.get("/api/v1/labs/lab03/search", params={"q": "vmprint"})
    assert search_resp.status_code == 200
    matches = search_resp.json()
    assert len(matches) > 0
    ev_id = matches[0]["evidence_id"]

    ev_resp = client.get(f"/api/v1/evidence/{ev_id}")
    assert ev_resp.status_code == 200
    assert "vmprint" in ev_resp.json()["excerpt"].lower()

    # Cross-lab snapshot rejection check
    lab01_snap = client.get("/api/v1/labs/lab01/snapshots").json()[0]["id"]
    bad_src = client.get(
        "/api/v1/labs/lab03/source",
        params={"snapshot_id": lab01_snap, "path": "kernel/vm.c"},
    )
    assert bad_src.status_code == 404

    # Path traversal rejection check
    bad_path = client.get("/api/v1/labs/lab03/source", params={"path": "../etc/passwd"})
    assert bad_path.status_code == 400
