"""Real toolchain + QEMU integration tests for Code Lab build, interactive PTY WS, and automated grading."""

from __future__ import annotations

import os
import re
import time


def test_pingpong_stripped_fails_then_coded_passes_build_ws_qemu_and_submit(client):
    # 1. Initialize pingpong -> stripped workspace compiles cleanly, but Submit fails TC1 (_pingpong missing)
    r_init = client.post("/api/v1/codelab/workspaces/pingpong/init")
    assert r_init.status_code == 200

    r_sub_fail = client.post("/api/v1/codelab/workspaces/pingpong/submit")
    assert r_sub_fail.status_code == 200
    g_fail = r_sub_fail.json()
    assert g_fail["compile_ok"] is True
    assert g_fail["passed_all"] is False
    assert g_fail["results"][0]["passed"] is False

    # 2. User writes user/pingpong.c and registers $U/_pingpong\ in Makefile
    pingpong_c = """#include "kernel/types.h"
#include "user/user.h"

int main(void) {
  int p2c[2], c2p[2];
  if (pipe(p2c) < 0 || pipe(c2p) < 0)
    exit(1);
  int pid = fork();
  if (pid < 0)
    exit(1);
  if (pid == 0) {
    close(p2c[1]);
    close(c2p[0]);
    char b = 0;
    if (read(p2c[0], &b, 1) != 1)
      exit(1);
    close(p2c[0]);
    printf("%d: received ping\\n", getpid());
    if (write(c2p[1], &b, 1) != 1)
      exit(1);
    close(c2p[1]);
    exit(0);
  }
  close(p2c[0]);
  close(c2p[1]);
  char b = 'x';
  if (write(p2c[1], &b, 1) != 1)
    exit(1);
  close(p2c[1]);
  if (read(c2p[0], &b, 1) != 1)
    exit(1);
  close(c2p[0]);
  printf("%d: received pong\\n", getpid());
  wait(0);
  exit(0);
}
"""
    r_c = client.post(
        "/api/v1/codelab/workspaces/pingpong/file",
        json={"path": "user/pingpong.c", "content": pingpong_c, "is_dir": False},
    )
    assert r_c.status_code == 200

    mk_orig = client.get(
        "/api/v1/codelab/workspaces/pingpong/file",
        params={"path": "Makefile"},
    ).json()["content"]
    mk_updated = mk_orig.replace("$U/_cp\\", "$U/_cp\\\n\t$U/_pingpong\\", 1)
    assert "$U/_pingpong" in mk_updated
    r_mk = client.put(
        "/api/v1/codelab/workspaces/pingpong/file",
        json={"path": "Makefile", "content": mk_updated},
    )
    assert r_mk.status_code == 200

    # 3. Verify manual build passes
    r_build = client.post("/api/v1/codelab/workspaces/pingpong/build")
    assert r_build.status_code == 200
    assert r_build.json()["ok"] is True

    # 4. Interactive make qemu over WebSocket PTY -> run pingpong interactively -> disconnect cleans up
    collected = ""
    with client.websocket_connect("/api/v1/codelab/ws/qemu/pingpong") as ws:
        deadline = time.monotonic() + 20.0
        sent_cmd = False
        while time.monotonic() < deadline:
            msg = ws.receive_json()
            if msg.get("type") == "output":
                collected += msg.get("data", "")
                if not sent_cmd and "init: starting sh" in collected and "$ " in collected:
                    ws.send_json({"type": "input", "data": "pingpong\n"})
                    sent_cmd = True
                if sent_cmd and "received ping" in collected and "received pong" in collected:
                    ws.send_json({"type": "stop"})
                    break
            elif msg.get("type") == "build_failed":
                raise AssertionError(f"QEMU build failed unexpectedly: {msg}")
        assert "received ping" in collected
        assert "received pong" in collected

    # 5. Automated Submit passes all 3 pingpong testcases & records solved status
    r_sub_ok = client.post("/api/v1/codelab/workspaces/pingpong/submit")
    assert r_sub_ok.status_code == 200
    g_ok = r_sub_ok.json()
    assert g_ok["compile_ok"] is True
    assert g_ok["passed_all"] is True
    assert g_ok["passed_count"] == g_ok["total_count"] == 3

    subs = client.get("/api/v1/codelab/workspaces/pingpong/submissions").json()
    assert len(subs) == 2
    assert subs[0]["passed_all"] is True

    exercises = client.get("/api/v1/codelab/exercises").json()
    pp = next(e for e in exercises if e["slug"] == "pingpong")
    assert pp["status"] == "solved"


def test_vmprint_multi_file_kernel_stripped_fails_then_implemented_passes(client):
    client.post("/api/v1/codelab/workspaces/vmprint/init")

    # Stripped vmprint boots cleanly without printing page table -> fails grader
    g_fail = client.post("/api/v1/codelab/workspaces/vmprint/submit").json()
    assert g_fail["compile_ok"] is True
    assert g_fail["passed_all"] is False

    # Implement vmprint across kernel/defs.h, kernel/vm.c, kernel/exec.c
    defs_h = client.get("/api/v1/codelab/workspaces/vmprint/file", params={"path": "kernel/defs.h"}).json()["content"]
    defs_h = defs_h.replace("// vm.c\n", "// vm.c\nvoid            vmprint(pagetable_t);\n", 1)
    assert client.put("/api/v1/codelab/workspaces/vmprint/file", json={"path": "kernel/defs.h", "content": defs_h}).status_code == 200

    vm_c = client.get("/api/v1/codelab/workspaces/vmprint/file", params={"path": "kernel/vm.c"}).json()["content"]
    vmprint_code = """
static void
vmprintwalk(pagetable_t pagetable, int depth)
{
  if(depth > 3)
    return;
  for(int i = 0; i < 512; i++){
    pte_t pte = pagetable[i];
    if((pte & PTE_V) == 0)
      continue;
    uint64 pa = PTE2PA(pte);
    printf("..");
    for(int j = 1; j < depth; j++)
      printf(" ..");
    printf("%d: pte %p pa %p\\n", i, (void*)pte, (void*)pa);
    if((pte & (PTE_R|PTE_W|PTE_X)) == 0)
      vmprintwalk((pagetable_t)pa, depth + 1);
  }
}

void
vmprint(pagetable_t pagetable)
{
  printf("page table %p\\n", (void*)pagetable);
  vmprintwalk(pagetable, 1);
}
"""
    vm_c = vm_c.replace("\nvoid\nfreewalk(", vmprint_code + "\nvoid\nfreewalk(", 1)
    assert "void\nvmprint(" in vm_c
    assert client.put("/api/v1/codelab/workspaces/vmprint/file", json={"path": "kernel/vm.c", "content": vm_c}).status_code == 200

    exec_c = client.get("/api/v1/codelab/workspaces/vmprint/file", params={"path": "kernel/exec.c"}).json()["content"]
    exec_c = exec_c.replace(
        "  return argc; // this ends up in a0",
        "  if(p->pid == 1)\n    vmprint(p->pagetable);\n\n  return argc; // this ends up in a0",
        1,
    )
    assert client.put("/api/v1/codelab/workspaces/vmprint/file", json={"path": "kernel/exec.c", "content": exec_c}).status_code == 200

    g_pass = client.post("/api/v1/codelab/workspaces/vmprint/submit").json()
    assert g_pass["compile_ok"] is True, g_pass["compile_output"]
    assert g_pass["passed_all"] is True
    assert g_pass["passed_count"] == g_pass["total_count"] == 3
    assert not any("zombie" in str(r) for r in g_pass["results"])
    assert os.path.exists("/proc")
