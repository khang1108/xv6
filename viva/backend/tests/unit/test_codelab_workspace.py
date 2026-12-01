"""Unit tests for Code Lab 12-exercise workspace stripping, file CRUD, and security boundaries."""

from __future__ import annotations

from starlette.websockets import WebSocketDisconnect

from app.codelab.exercises import EXERCISES


def test_all_12_exercises_stripped_cleanly_and_isolated(client, temp_config):
    resp = client.get("/api/v1/codelab/exercises")
    assert resp.status_code == 200
    items = resp.json()
    assert len(items) == 12
    assert all(e["status"] == "todo" for e in items)

    # Check representative stripping invariants across all 3 labs
    for ex in EXERCISES:
        tree_resp = client.post(f"/api/v1/codelab/workspaces/{ex.slug}/init")
        assert tree_resp.status_code == 200
        entries = tree_resp.json()["entries"]
        paths = {e["path"] for e in entries if not e["is_dir"]}
        assert "Makefile" in paths
        assert "kernel/proc.c" in paths

        # Target Lab 01 programs must be stripped from disk AND Makefile UPROGS
        if ex.lab_id == "lab01":
            assert f"user/{ex.slug}.c" not in paths
            mk = client.get(
                f"/api/v1/codelab/workspaces/{ex.slug}/file",
                params={"path": "Makefile"},
            ).json()["content"]
            assert f"$U/_{ex.slug}" not in mk

    # Lab 02 stripping checks
    trace_paths = {
        e["path"]
        for e in client.get("/api/v1/codelab/workspaces/trace/tree").json()["entries"]
        if not e["is_dir"]
    }
    assert "user/trace.c" not in trace_paths
    syscall_h = client.get(
        "/api/v1/codelab/workspaces/trace/file",
        params={"path": "kernel/syscall.h"},
    ).json()["content"]
    assert "SYS_trace" not in syscall_h

    sysinfo_paths = {
        e["path"]
        for e in client.get("/api/v1/codelab/workspaces/sysinfo/tree").json()["entries"]
        if not e["is_dir"]
    }
    assert "kernel/sysinfo.h" in sysinfo_paths
    assert "user/sysinfotest.c" in sysinfo_paths
    assert "SYS_sysinfo" not in syscall_h

    ptree_paths = {
        e["path"]
        for e in client.get("/api/v1/codelab/workspaces/ptree/tree").json()["entries"]
        if not e["is_dir"]
    }
    assert "kernel/ptree.h" in ptree_paths
    assert "user/pstree.c" not in ptree_paths

    # Lab 03 stripping checks
    memlayout = client.get(
        "/api/v1/codelab/workspaces/ugetpid/file",
        params={"path": "kernel/memlayout.h"},
    ).json()["content"]
    assert "USYSCALL" not in memlayout

    vm_c = client.get(
        "/api/v1/codelab/workspaces/vmprint/file",
        params={"path": "kernel/vm.c"},
    ).json()["content"]
    assert "vmprint" not in vm_c

    riscv_h = client.get(
        "/api/v1/codelab/workspaces/pgaccess/file",
        params={"path": "kernel/riscv.h"},
    ).json()["content"]
    assert "PTE_A" not in riscv_h

    # Ensure root repo was never touched
    assert (temp_config.repo_root / "user" / "pingpong.c").is_file()


def test_workspace_file_crud_diff_revert_reset_and_security(client, temp_config):
    client.post("/api/v1/codelab/workspaces/pingpong/init")

    # 1. Create folder + new user file
    r_dir = client.post(
        "/api/v1/codelab/workspaces/pingpong/file",
        json={"path": "user/helpers", "content": "", "is_dir": True},
    )
    assert r_dir.status_code == 200

    r_create = client.post(
        "/api/v1/codelab/workspaces/pingpong/file",
        json={"path": "user/helpers/helper.c", "content": "int helper(void) { return 42; }\n", "is_dir": False},
    )
    assert r_create.status_code == 200
    assert any(
        e["path"] == "user/helpers/helper.c" and e["status"] == "added"
        for e in r_create.json()["entries"]
    )

    # Duplicate create fails with 409
    r_dup = client.post(
        "/api/v1/codelab/workspaces/pingpong/file",
        json={"path": "user/helpers/helper.c", "content": "x", "is_dir": False},
    )
    assert r_dup.status_code == 409

    # 2. Rename file
    r_ren = client.post(
        "/api/v1/codelab/workspaces/pingpong/rename",
        json={"old_path": "user/helpers/helper.c", "new_path": "user/pingpong.c"},
    )
    assert r_ren.status_code == 200
    assert any(e["path"] == "user/pingpong.c" for e in r_ren.json()["entries"])

    # 3. Modify existing file (Makefile) & verify modified badge + revert
    mk_before = client.get(
        "/api/v1/codelab/workspaces/pingpong/file",
        params={"path": "Makefile"},
    ).json()["content"]
    r_put = client.put(
        "/api/v1/codelab/workspaces/pingpong/file",
        json={"path": "Makefile", "content": mk_before + "\n# custom edit\n"},
    )
    assert r_put.status_code == 200
    assert r_put.json()["status"] == "modified"
    assert r_put.json()["baseline_content"] == mk_before

    r_rev = client.post(
        "/api/v1/codelab/workspaces/pingpong/revert",
        params={"path": "Makefile"},
    )
    assert r_rev.status_code == 200
    assert (
        client.get("/api/v1/codelab/workspaces/pingpong/file", params={"path": "Makefile"}).json()["status"]
        == "unchanged"
    )

    # 4. Delete directory + Reset wipes back to clean stripped state
    r_del = client.delete(
        "/api/v1/codelab/workspaces/pingpong/file",
        params={"path": "user/helpers"},
    )
    assert r_del.status_code == 200

    r_reset = client.post("/api/v1/codelab/workspaces/pingpong/reset")
    assert r_reset.status_code == 200
    assert not any(e["path"] == "user/pingpong.c" for e in r_reset.json()["entries"])

    # 5. Path traversal and forbidden paths rejected cleanly
    for bad_path in ("../secret.txt", "/etc/passwd", ".git/config", ".base/Makefile", "conf/lab.mk"):
        res_r = client.get("/api/v1/codelab/workspaces/pingpong/file", params={"path": bad_path})
        assert res_r.status_code == 400
        res_w = client.put(
            "/api/v1/codelab/workspaces/pingpong/file",
            json={"path": bad_path, "content": "nope"},
        )
        assert res_w.status_code == 400

    # 6. Symlink rejection
    evil_link = temp_config.workspaces_dir / "pingpong" / "current" / "user" / "evil_link.c"
    evil_link.symlink_to("/etc/passwd")
    r_sym = client.get("/api/v1/codelab/workspaces/pingpong/file", params={"path": "user/evil_link.c"})
    assert r_sym.status_code == 400

    # 7. Non-loopback Origin rejected on HTTP & WebSocket
    r_http_origin = client.post(
        "/api/v1/codelab/workspaces/pingpong/build",
        headers={"Origin": "https://evil.example.com"},
    )
    assert r_http_origin.status_code == 403

    try:
        with client.websocket_connect(
            "/api/v1/codelab/ws/qemu/pingpong",
            headers={"Origin": "https://evil.example.com"},
        ):
            raise AssertionError("WebSocket should reject non-loopback origin")
    except WebSocketDisconnect:
        pass
