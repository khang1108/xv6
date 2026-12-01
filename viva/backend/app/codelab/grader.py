"""Automated headless QEMU grader for all 12 xv6 Code Lab exercises."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import time
import uuid

from app.codelab.exercises import ExerciseDef, get_exercise_or_404
from app.codelab.qemu_manager import QEMU_BASE_CMD, kill_process_group, run_make_build
from app.codelab.workspace_manager import WorkspaceManager, is_build_artifact
from app.config import AppConfig
from app.schemas.codelab import SubmitGradeResponse, TestCaseResult
from app.storage.db import utc_now_iso

_SOURCE_ITEMS = ("kernel", "user", "mkfs", "Makefile", "README", ".gdbinit.tmpl-riscv")

_PRIMES_UP_TO_280: list[int] = [
    2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59, 61, 67, 71,
    73, 79, 83, 89, 97, 101, 103, 107, 109, 113, 127, 131, 137, 139, 149, 151,
    157, 163, 167, 173, 179, 181, 191, 193, 197, 199, 211, 223, 227, 229, 233,
    239, 241, 251, 257, 263, 269, 271, 277,
]

# ---------- Injected tamper-proof C test harnesses (all names <= 12 chars for xv6 DIRSIZ=14) ----------

_HARNESS_TRFORK_C = r"""#include "kernel/types.h"
#include "user/user.h"

int main(void) {
  int pid = fork();
  if (pid < 0)
    exit(1);
  if (pid == 0) {
    printf("CHILD_PID=%d\n", getpid());
    exit(0);
  }
  wait(0);
  printf("PARENT_PID=%d\n", getpid());
  exit(0);
}
"""

_HARNESS_SYSINFO_C = r"""#include "kernel/types.h"
#include "kernel/riscv.h"
#include "kernel/sysinfo.h"
#include "user/user.h"

static void sinfo_or_die(struct sysinfo *info, const char *tc) {
  if (sysinfo(info) < 0) {
    printf("[FAIL] %s: sysinfo() returned < 0\n", tc);
    exit(1);
  }
}

static uint64 countfree(void) {
  uint64 sz0 = (uint64)sbrk(0);
  struct sysinfo info;
  uint64 n = 0;
  while (1) {
    if ((uint64)sbrk(PGSIZE) == 0xffffffffffffffffULL)
      break;
    n += PGSIZE;
  }
  sinfo_or_die(&info, "TC2_MEM");
  if (info.freemem != 0) {
    printf("[FAIL] TC2_MEM: expected freemem=0 when exhausted, got %ld\n", info.freemem);
    exit(1);
  }
  sbrk(-((int)((uint64)sbrk(0) - sz0)));
  return n;
}

int main(void) {
  struct sysinfo info;

  // TC1: valid call + invalid pointer rejected
  if (sysinfo(&info) < 0) {
    printf("[FAIL] TC1_CALL: valid sysinfo failed\n");
    exit(1);
  }
  if (sysinfo((struct sysinfo *)0xeaeb0b5b00002f5eULL) >= 0) {
    printf("[FAIL] TC1_CALL: bad pointer did not fail\n");
    exit(1);
  }
  printf("[PASS] TC1_CALL\n");

  // TC2: exact freemem accounting
  uint64 n = countfree();
  sinfo_or_die(&info, "TC2_MEM");
  if (info.freemem != n) {
    printf("[FAIL] TC2_MEM: freemem=%ld expected=%ld\n", info.freemem, n);
    exit(1);
  }
  if ((uint64)sbrk(PGSIZE) == 0xffffffffffffffffULL) {
    printf("[FAIL] TC2_MEM: sbrk(+PGSIZE) failed\n");
    exit(1);
  }
  sinfo_or_die(&info, "TC2_MEM");
  if (info.freemem != n - PGSIZE) {
    printf("[FAIL] TC2_MEM: after +PGSIZE freemem=%ld expected=%ld\n", info.freemem, n - PGSIZE);
    exit(1);
  }
  if ((uint64)sbrk(-PGSIZE) == 0xffffffffffffffffULL) {
    printf("[FAIL] TC2_MEM: sbrk(-PGSIZE) failed\n");
    exit(1);
  }
  sinfo_or_die(&info, "TC2_MEM");
  if (info.freemem != n) {
    printf("[FAIL] TC2_MEM: after -PGSIZE freemem=%ld expected=%ld\n", info.freemem, n);
    exit(1);
  }
  printf("[PASS] TC2_MEM\n");

  // TC3: exact active nproc accounting
  sinfo_or_die(&info, "TC3_PROC");
  uint64 base_nproc = info.nproc;
  int pid = fork();
  if (pid < 0) {
    printf("[FAIL] TC3_PROC: fork failed\n");
    exit(1);
  }
  if (pid == 0) {
    sinfo_or_die(&info, "TC3_PROC");
    if (info.nproc != base_nproc + 1) {
      printf("[FAIL] TC3_PROC: child saw nproc=%ld expected=%ld\n", info.nproc, base_nproc + 1);
      exit(1);
    }
    exit(0);
  }
  int status = -1;
  wait(&status);
  if (status != 0) {
    printf("[FAIL] TC3_PROC: child failed status=%d\n", status);
    exit(1);
  }
  sinfo_or_die(&info, "TC3_PROC");
  if (info.nproc != base_nproc) {
    printf("[FAIL] TC3_PROC: after wait nproc=%ld expected=%ld\n", info.nproc, base_nproc);
    exit(1);
  }
  printf("[PASS] TC3_PROC\n");
  exit(0);
}
"""

_HARNESS_PTREE_C = r"""#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/ptree.h"
#include "user/user.h"

int main(void) {
  static struct ptreeinfo procs[NPROC];
  int mypid = getpid();

  // TC1: basic listing includes init and self
  int n = ptree(procs, NPROC);
  if (n < 3) {
    printf("[FAIL] TC1_BASIC: expected >=3 procs, got %d\n", n);
    exit(1);
  }
  int found_init = 0, found_self = 0;
  for (int i = 0; i < n; i++) {
    if (procs[i].pid == 1 && strcmp(procs[i].name, "init") == 0)
      found_init = 1;
    if (procs[i].pid == mypid && procs[i].memsize > 0)
      found_self = 1;
  }
  if (!found_init || !found_self) {
    printf("[FAIL] TC1_BASIC: init=%d self=%d\n", found_init, found_self);
    exit(1);
  }
  printf("[PASS] TC1_BASIC count=%d\n", n);

  // TC2: parent-child ppid link across fork
  int pfd[2];
  if (pipe(pfd) < 0)
    exit(1);
  int cpid = fork();
  if (cpid < 0)
    exit(1);
  if (cpid == 0) {
    close(pfd[1]);
    char ch;
    read(pfd[0], &ch, 1);
    close(pfd[0]);
    exit(0);
  }
  close(pfd[0]);
  int n2 = ptree(procs, NPROC);
  int found_child = 0;
  for (int i = 0; i < n2; i++) {
    if (procs[i].pid == cpid && procs[i].ppid == mypid)
      found_child = 1;
  }
  write(pfd[1], "x", 1);
  close(pfd[1]);
  wait(0);
  if (!found_child) {
    printf("[FAIL] TC2_PPID: child %d with ppid %d not found\n", cpid, mypid);
    exit(1);
  }
  printf("[PASS] TC2_PPID\n");

  // TC3: max limit and invalid pointer handling
  struct ptreeinfo single[1];
  int n1 = ptree(single, 1);
  if (n1 != 1) {
    printf("[FAIL] TC3_BOUNDS: max=1 returned %d\n", n1);
    exit(1);
  }
  if (ptree((struct ptreeinfo *)0xdeadbeefdeadbeefULL, 8) >= 0) {
    printf("[FAIL] TC3_BOUNDS: bad pointer did not fail\n");
    exit(1);
  }
  if (ptree(single, 0) >= 0 || ptree(single, -5) >= 0) {
    printf("[FAIL] TC3_BOUNDS: non-positive max did not fail\n");
    exit(1);
  }
  printf("[PASS] TC3_BOUNDS\n");
  exit(0);
}
"""

_HARNESS_UGETPID_C = r"""#include "kernel/types.h"
#include "kernel/riscv.h"
#include "kernel/memlayout.h"
#include "kernel/usyscall.h"
#include "kernel/sysinfo.h"
#include "user/user.h"

static void itoa_simple(int v, char *buf) {
  char tmp[16];
  int i = 0, j = 0;
  if (v == 0) {
    buf[0] = '0';
    buf[1] = 0;
    return;
  }
  while (v > 0) {
    tmp[i++] = '0' + (v % 10);
    v /= 10;
  }
  while (i > 0)
    buf[j++] = tmp[--i];
  buf[j] = 0;
}

int main(int argc, char *argv[]) {
  if (argc == 3 && strcmp(argv[1], "--exec-verify") == 0) {
    int expected = atoi(argv[2]);
    if (getpid() != expected || ugetpid() != expected)
      exit(1);
    exit(0);
  }

  // TC1: single process
  int gp = getpid();
  int up = ugetpid();
  if (gp <= 0 || up != gp) {
    printf("[FAIL] TC1_SINGLE: getpid=%d ugetpid=%d\n", gp, up);
    exit(1);
  }
  printf("[PASS] TC1_SINGLE\n");

  // TC2: concurrent fork isolation
  int barrier[2];
  if (pipe(barrier) < 0)
    exit(1);
  int N = 6;
  for (int i = 0; i < N; i++) {
    int pid = fork();
    if (pid < 0)
      exit(1);
    if (pid == 0) {
      close(barrier[1]);
      char c;
      read(barrier[0], &c, 1);
      close(barrier[0]);
      if (ugetpid() != getpid() || ugetpid() == gp)
        exit(2);
      exit(0);
    }
  }
  close(barrier[0]);
  for (int i = 0; i < N; i++)
    write(barrier[1], "x", 1);
  close(barrier[1]);
  for (int i = 0; i < N; i++) {
    int st = -1;
    if (wait(&st) < 0 || st != 0) {
      printf("[FAIL] TC2_FORK: child failed\n");
      exit(1);
    }
  }
  if (ugetpid() != gp) {
    printf("[FAIL] TC2_FORK: parent corrupted\n");
    exit(1);
  }
  printf("[PASS] TC2_FORK\n");

  // TC3: preserve across exec()
  int ep = fork();
  if (ep < 0)
    exit(1);
  if (ep == 0) {
    char expected_str[16];
    itoa_simple(getpid(), expected_str);
    char *nargv[] = {"vg_ugetpid", "--exec-verify", expected_str, 0};
    exec("vg_ugetpid", nargv);
    exit(3);
  }
  int est = -1;
  if (wait(&est) < 0 || est != 0) {
    printf("[FAIL] TC3_EXEC: status=%d\n", est);
    exit(1);
  }
  printf("[PASS] TC3_EXEC\n");

  // TC4: read-only guard (write to USYSCALL must trap & kill child)
  int wp = fork();
  if (wp < 0)
    exit(1);
  if (wp == 0) {
    volatile struct usyscall *u = (volatile struct usyscall *)USYSCALL;
    u->pid = 99999;
    exit(0);
  }
  int wst = 0;
  wait(&wst);
  if (wst != -1 || ugetpid() != gp) {
    printf("[FAIL] TC4_RO: write not trapped wst=%d\n", wst);
    exit(1);
  }
  printf("[PASS] TC4_RO\n");

  // TC5: leak check across 40 fork/exit cycles
  struct sysinfo before, after;
  sysinfo(&before);
  for (int i = 0; i < 40; i++) {
    int p = fork();
    if (p < 0)
      exit(1);
    if (p == 0) {
      if (ugetpid() != getpid())
        exit(1);
      exit(0);
    }
    int st = -1;
    if (wait(&st) < 0 || st != 0) {
      printf("[FAIL] TC5_LEAK: child failed\n");
      exit(1);
    }
  }
  sysinfo(&after);
  if (before.freemem != after.freemem) {
    printf("[FAIL] TC5_LEAK: before=%ld after=%ld\n", before.freemem, after.freemem);
    exit(1);
  }
  printf("[PASS] TC5_LEAK\n");
  exit(0);
}
"""

_HARNESS_PGACCESS_C = r"""#include "kernel/types.h"
#include "kernel/riscv.h"
#include "user/user.h"

static volatile char sink;

int main(void) {
  char *raw = sbrk(33 * PGSIZE);
  if (raw == (char *)-1) {
    printf("[FAIL] INIT: sbrk failed\n");
    exit(1);
  }
  char *buf = (char *)PGROUNDUP((uint64)raw);
  uint abits = 0xffffffffU;

  // TC1: untouched pages -> mask == 0
  if (pgaccess(buf, 32, &abits) < 0 || abits != 0) {
    printf("[FAIL] TC1_EMPTY: abits=0x%x\n", abits);
    exit(1);
  }
  printf("[PASS] TC1_EMPTY\n");

  // TC2: read & write detection
  sink = buf[1 * PGSIZE + 16];
  buf[4 * PGSIZE + 8] = 0x42;
  sink = buf[15 * PGSIZE];
  uint expected = (1U << 1) | (1U << 4) | (1U << 15);
  if (pgaccess(buf, 32, &abits) < 0 || abits != expected) {
    printf("[FAIL] TC2_RW: got=0x%x expected=0x%x\n", abits, expected);
    exit(1);
  }
  printf("[PASS] TC2_RW\n");

  // TC3: PTE_A cleared + TLB flushed so immediate re-query is 0 and re-access is detected
  if (pgaccess(buf, 32, &abits) < 0 || abits != 0) {
    printf("[FAIL] TC3_CLEAR: not cleared got=0x%x\n", abits);
    exit(1);
  }
  sink = buf[4 * PGSIZE + 8];
  if (pgaccess(buf, 32, &abits) < 0 || abits != (1U << 4)) {
    printf("[FAIL] TC3_CLEAR: re-access not detected (missing TLB flush?) got=0x%x\n", abits);
    exit(1);
  }
  printf("[PASS] TC3_CLEAR\n");

  // TC4: boundary bits 0 & 31 + invalid args
  buf[0] = 1;
  buf[31 * PGSIZE + 4095] = 2;
  if (pgaccess(buf, 32, &abits) < 0 || abits != ((1U << 0) | (1U << 31))) {
    printf("[FAIL] TC4_BOUNDS: boundary got=0x%x\n", abits);
    exit(1);
  }
  if (pgaccess(buf, -1, &abits) >= 0) {
    printf("[FAIL] TC4_BOUNDS: len=-1 allowed\n");
    exit(1);
  }
  if (pgaccess(buf, 33, &abits) >= 0) {
    printf("[FAIL] TC4_BOUNDS: len=33 allowed\n");
    exit(1);
  }
  if (pgaccess(buf, 4, (void *)0xdeadbeefdeadbeefULL) >= 0) {
    printf("[FAIL] TC4_BOUNDS: bad mask ptr allowed\n");
    exit(1);
  }
  printf("[PASS] TC4_BOUNDS\n");
  (void)sink;
  exit(0);
}
"""


@dataclass(slots=True)
class CommandRun:
    output: str
    timed_out: bool
    panicked: bool
    duration_ms: int


class QemuScriptRunner:
    """Boots headless xv6 in QEMU once and runs short scripted shell commands sequentially."""

    def __init__(self, work_dir: Path) -> None:
        self._work_dir = work_dir
        self._proc: subprocess.Popen[bytes] | None = None
        self._fd: int = -1
        self._buf: str = ""

    def start_and_wait_boot(self, timeout_sec: float = 12.0) -> tuple[str, bool, bool]:
        self._proc = subprocess.Popen(
            list(QEMU_BASE_CMD),
            cwd=self._work_dir,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        assert self._proc.stdout is not None
        self._fd = self._proc.stdout.fileno()
        os.set_blocking(self._fd, False)

        deadline = time.monotonic() + timeout_sec
        panicked = False
        while time.monotonic() < deadline:
            self._drain_once(min(0.15, max(0.01, deadline - time.monotonic())))
            if "panic:" in self._buf:
                panicked = True
                break
            if "init: starting sh" in self._buf and self._buf.endswith("$ "):
                boot_log = self._buf
                self._buf = ""
                return boot_log, False, False
            if self._proc.poll() is not None:
                break
        return self._buf, True, panicked

    def _drain_once(self, wait_sec: float) -> None:
        if self._fd < 0:
            return
        rlist, _, _ = select.select([self._fd], [], [], wait_sec)
        if not rlist:
            return
        try:
            while True:
                chunk = os.read(self._fd, 4096)
                if not chunk:
                    break
                self._buf += chunk.decode("utf-8", errors="replace").replace("\r", "")
        except BlockingIOError:
            pass
        except OSError:
            pass

    def run_cmd(self, cmd: str, timeout_sec: float = 15.0) -> CommandRun:
        t0 = time.monotonic()
        if self._proc is None or self._proc.stdin is None or self._proc.poll() is not None:
            return CommandRun(output="QEMU không còn chạy.", timed_out=False, panicked=True, duration_ms=0)

        self._buf = ""
        try:
            self._proc.stdin.write((cmd + "\n").encode("utf-8"))
            self._proc.stdin.flush()
        except OSError as exc:
            return CommandRun(output=f"Lỗi ghi lệnh vào QEMU: {exc}", timed_out=False, panicked=True, duration_ms=0)

        deadline = time.monotonic() + timeout_sec
        timed_out = True
        panicked = False
        while time.monotonic() < deadline:
            self._drain_once(min(0.1, max(0.01, deadline - time.monotonic())))
            if "panic:" in self._buf:
                panicked = True
                timed_out = False
                break
            if "\n" in self._buf and self._buf.endswith("$ "):
                timed_out = False
                break
            if self._proc.poll() is not None:
                timed_out = False
                break

        raw = self._buf
        self._buf = ""
        cleaned = self._strip_echo_and_prompt(raw, cmd)
        return CommandRun(
            output=cleaned,
            timed_out=timed_out,
            panicked=panicked,
            duration_ms=int((time.monotonic() - t0) * 1000),
        )

    @staticmethod
    def _strip_echo_and_prompt(raw: str, cmd: str) -> str:
        text = raw
        if "\n" in text:
            first, rest = text.split("\n", 1)
            if first.strip() == cmd.strip():
                text = rest
        if text.endswith("$ "):
            text = text[:-2]
        return text.strip("\n")

    def close(self) -> None:
        kill_process_group(self._proc)
        self._proc = None
        self._fd = -1


def _copy_sources_for_grading(src_dir: Path, dst_dir: Path) -> None:
    dst_dir.mkdir(parents=True, exist_ok=True)
    for item in _SOURCE_ITEMS:
        src = src_dir / item
        dst = dst_dir / item
        if not src.exists():
            continue
        if src.is_dir():
            def _ignore(dirpath: str, names: list[str]) -> list[str]:
                rel_dir = Path(dirpath).resolve().relative_to(src_dir.resolve())
                ignored: list[str] = []
                for n in names:
                    rel = (rel_dir / n).as_posix()
                    if is_build_artifact(rel) or n.startswith(".viva_tmp_"):
                        ignored.append(n)
                return ignored

            shutil.copytree(src, dst, ignore=_ignore, symlinks=False)
        else:
            shutil.copy2(src, dst)


def _inject_harness(grade_dir: Path, prog_name: str, c_source: str) -> None:
    """Write user/<prog_name>.c and add $U/_<prog_name> to Makefile UPROGS."""
    assert len(prog_name) <= 12, f"xv6 DIRSIZ=14 limit exceeded for {prog_name}"
    (grade_dir / "user" / f"{prog_name}.c").write_text(c_source, encoding="utf-8")
    mk_path = grade_dir / "Makefile"
    mk_text = mk_path.read_text(encoding="utf-8", errors="replace")
    entry = f"\t$U/_{prog_name}\\"
    if f"$U/_{prog_name}" not in mk_text:
        mk_text = re.sub(
            r"(UPROGS\s*=\\[^\n]*\n)",
            rf"\1{entry}\n",
            mk_text,
            count=1,
        )
        mk_path.write_text(mk_text, encoding="utf-8")


def _truncate(text: str, limit: int = 1200) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n... (đã rút gọn)"


def _grade_pingpong(grade_dir: Path) -> list[TestCaseResult]:
    results: list[TestCaseResult] = []
    has_bin = (grade_dir / "user" / "_pingpong").is_file()
    results.append(
        TestCaseResult(
            id="tc1_binary",
            name="Biên dịch & đăng ký $U/_pingpong trong Makefile",
            passed=has_bin,
            expected="Tệp thực thi user/_pingpong tồn tại trong fs.img",
            actual="Đã tìm thấy user/_pingpong" if has_bin else "Không tìm thấy user/_pingpong (chưa tạo user/pingpong.c hoặc chưa thêm vào UPROGS)",
        )
    )
    if not has_bin:
        return results

    runner = QemuScriptRunner(grade_dir)
    try:
        boot, boot_to, boot_panic = runner.start_and_wait_boot()
        if boot_to or boot_panic:
            results.append(
                TestCaseResult(
                    id="tc2_exchange",
                    name="Trao đổi 1 byte ping-pong qua pipe",
                    passed=False,
                    expected="xv6 khởi động và in ping/pong",
                    actual=_truncate(boot),
                    detail="Kernel panic hoặc timeout khi khởi động xv6.",
                )
            )
            return results

        r1 = runner.run_cmd("pingpong", timeout_sec=10.0)
        m_ping = re.search(r"(\d+):\s*received ping", r1.output)
        m_pong = re.search(r"(\d+):\s*received pong", r1.output)
        ok_order = (
            not r1.timed_out
            and not r1.panicked
            and m_ping is not None
            and m_pong is not None
            and m_ping.start() < m_pong.start()
            and m_ping.group(1) != m_pong.group(1)
        )
        results.append(
            TestCaseResult(
                id="tc2_exchange",
                name="Trao đổi 1 byte ping-pong qua pipe",
                passed=ok_order,
                expected="<child_pid>: received ping rồi <parent_pid>: received pong (2 PID khác nhau)",
                actual=_truncate(r1.output or ("<timeout>" if r1.timed_out else "<trống>")),
                detail="Tiến trình bị treo (kiểm tra đóng pipe / wait)." if r1.timed_out else "",
                duration_ms=r1.duration_ms,
            )
        )

        r2 = runner.run_cmd("pingpong; pingpong; echo PONG_OK", timeout_sec=12.0)
        pings = re.findall(r"(\d+):\s*received ping", r2.output)
        pongs = re.findall(r"(\d+):\s*received pong", r2.output)
        ok_clean = not r2.timed_out and not r2.panicked and len(pings) >= 2 and len(pongs) >= 2 and "PONG_OK" in r2.output
        results.append(
            TestCaseResult(
                id="tc3_repeat",
                name="Chạy liên tiếp & giải phóng tài nguyên sạch",
                passed=ok_clean,
                expected="2 cặp ping/pong liên tiếp + PONG_OK",
                actual=_truncate(r2.output or "<timeout>"),
                duration_ms=r2.duration_ms,
            )
        )
    finally:
        runner.close()
    return results


def _grade_primes(grade_dir: Path) -> list[TestCaseResult]:
    results: list[TestCaseResult] = []
    has_bin = (grade_dir / "user" / "_primes").is_file()
    results.append(
        TestCaseResult(
            id="tc1_binary",
            name="Biên dịch & đăng ký $U/_primes trong Makefile",
            passed=has_bin,
            expected="Tệp thực thi user/_primes tồn tại",
            actual="Đã tìm thấy user/_primes" if has_bin else "Chưa tìm thấy user/_primes trong Makefile/user/",
        )
    )
    if not has_bin:
        return results

    runner = QemuScriptRunner(grade_dir)
    try:
        _, boot_to, boot_panic = runner.start_and_wait_boot()
        if boot_to or boot_panic:
            results.append(TestCaseResult(id="tc2_primes", name="Sàng số nguyên tố 2..280", passed=False, expected="59 số nguyên tố", actual="Boot QEMU thất bại"))
            return results

        r1 = runner.run_cmd("primes", timeout_sec=15.0)
        found = [int(x) for x in re.findall(r"^prime\s+(\d+)\s*$", r1.output, re.MULTILINE)]
        ok_seq = not r1.timed_out and not r1.panicked and found == _PRIMES_UP_TO_280
        results.append(
            TestCaseResult(
                id="tc2_primes",
                name="Sàng đúng 59 số nguyên tố từ 2 đến 277",
                passed=ok_seq,
                expected="59 dòng: prime 2, prime 3, ..., prime 277",
                actual=f"Nhận được {len(found)} số: {found[:8]} ... {found[-5:]}" if found else _truncate(r1.output or "<timeout>"),
                detail="Bị treo (kiểm tra đóng pipe không dùng và wait)." if r1.timed_out else "",
                duration_ms=r1.duration_ms,
            )
        )

        r2 = runner.run_cmd("primes; echo PRIMES_OK", timeout_sec=15.0)
        ok_rep = not r2.timed_out and not r2.panicked and "prime 277" in r2.output and "PRIMES_OK" in r2.output
        results.append(
            TestCaseResult(
                id="tc3_repeat",
                name="Chạy lại lần 2 không rò rỉ FD/process",
                passed=ok_rep,
                expected="Hoàn tất lần chạy thứ 2 và in PRIMES_OK",
                actual="Hoàn tất + PRIMES_OK" if ok_rep else _truncate(r2.output or "<timeout>"),
                duration_ms=r2.duration_ms,
            )
        )
    finally:
        runner.close()
    return results


def _grade_cp(grade_dir: Path) -> list[TestCaseResult]:
    results: list[TestCaseResult] = []
    if not (grade_dir / "user" / "_cp").is_file():
        return [
            TestCaseResult(
                id="tc1_binary",
                name="Biên dịch & đăng ký $U/_cp trong Makefile",
                passed=False,
                expected="Tệp user/_cp tồn tại",
                actual="Chưa tìm thấy user/_cp",
            )
        ]

    runner = QemuScriptRunner(grade_dir)
    try:
        _, boot_to, boot_panic = runner.start_and_wait_boot()
        if boot_to or boot_panic:
            return [TestCaseResult(id="tc1_boot", name="Khởi động xv6", passed=False, expected="Boot OK", actual="Boot failed")]

        runner.run_cmd("echo hello_xv6 > src1")
        runner.run_cmd("cp src1 dst1")
        r1 = runner.run_cmd("cat dst1")
        results.append(
            TestCaseResult(
                id="tc1_basic",
                name="Sao chép tệp văn bản cơ bản",
                passed=(not r1.timed_out and r1.output.strip() == "hello_xv6"),
                expected="hello_xv6",
                actual=_truncate(r1.output),
                duration_ms=r1.duration_ms,
            )
        )

        runner.run_cmd("cp README dst_rm")
        r2 = runner.run_cmd("wc README dst_rm")
        wc_lines = [ln.strip() for ln in r2.output.splitlines() if ln.strip()]
        ok_multi = False
        if len(wc_lines) >= 2:
            p1 = wc_lines[0].split()[:3]
            p2 = wc_lines[1].split()[:3]
            ok_multi = len(p1) == 3 and p1 == p2 and int(p1[2]) > 500
        results.append(
            TestCaseResult(
                id="tc2_multiblock",
                name="Sao chép tệp nhiều khối (README)",
                passed=ok_multi,
                expected="Số dòng/từ/byte của README và dst_rm khớp hoàn toàn",
                actual=_truncate(r2.output),
                duration_ms=r2.duration_ms,
            )
        )

        runner.run_cmd("cp README over")
        runner.run_cmd("echo short > s1")
        runner.run_cmd("cp s1 over")
        r3 = runner.run_cmd("wc over")
        parts3 = r3.output.strip().split()
        ok_trunc = len(parts3) >= 3 and parts3[0] == "1" and parts3[1] == "1" and parts3[2] == "6"
        results.append(
            TestCaseResult(
                id="tc3_trunc",
                name="Ghi đè tệp đích ngắn hơn (cờ O_TRUNC)",
                passed=ok_trunc,
                expected="1 1 6 over (6 bytes, không còn nội dung thừa của README)",
                actual=_truncate(r3.output),
                duration_ms=r3.duration_ms,
            )
        )

        r4 = runner.run_cmd("cp; cp no_such_file out2; echo CP_ERR_OK")
        ok_err = not r4.timed_out and not r4.panicked and "CP_ERR_OK" in r4.output and len(r4.output.strip().splitlines()) >= 2
        results.append(
            TestCaseResult(
                id="tc4_errors",
                name="Bắt lỗi thiếu tham số & nguồn không tồn tại",
                passed=ok_err,
                expected="In thông báo lỗi và thoát an toàn tới CP_ERR_OK",
                actual=_truncate(r4.output),
                duration_ms=r4.duration_ms,
            )
        )
    finally:
        runner.close()
    return results


def _grade_tree(grade_dir: Path) -> list[TestCaseResult]:
    if not (grade_dir / "user" / "_tree").is_file():
        return [
            TestCaseResult(
                id="tc1_binary",
                name="Biên dịch & đăng ký $U/_tree trong Makefile",
                passed=False,
                expected="Tệp user/_tree tồn tại",
                actual="Chưa tìm thấy user/_tree",
            )
        ]

    results: list[TestCaseResult] = []
    runner = QemuScriptRunner(grade_dir)
    try:
        _, boot_to, boot_panic = runner.start_and_wait_boot()
        if boot_to or boot_panic:
            return [TestCaseResult(id="tc1_boot", name="Khởi động xv6", passed=False, expected="Boot OK", actual="Boot failed")]

        for cmd in (
            "mkdir td",
            "mkdir td/a",
            "mkdir td/b",
            "mkdir td/a/sub",
            "echo hi > td/f.txt",
            "echo deep > td/a/sub/g.txt",
        ):
            runner.run_cmd(cmd)

        r1 = runner.run_cmd("tree td")
        has_all = all(tok in r1.output for tok in ("td", "a", "b", "sub", "f.txt", "g.txt"))
        has_dot_bug = bool(re.search(r"(?:├──|└──|--|\s)\.\.?\s*$", r1.output, re.MULTILINE))
        results.append(
            TestCaseResult(
                id="tc1_full",
                name="Duyệt đầy đủ cây thư mục & bỏ qua . / ..",
                passed=(not r1.timed_out and has_all and not has_dot_bug),
                expected="Chứa td, a, b, sub, f.txt, g.txt và không liệt kê . hoặc ..",
                actual=_truncate(r1.output),
                duration_ms=r1.duration_ms,
            )
        )

        r2 = runner.run_cmd("tree td -L 1")
        ok_depth = (
            not r2.timed_out
            and all(tok in r2.output for tok in ("a", "b", "f.txt"))
            and ("sub" not in r2.output and "g.txt" not in r2.output)
        )
        results.append(
            TestCaseResult(
                id="tc2_depth",
                name="Giới hạn độ sâu (-L 1)",
                passed=ok_depth,
                expected="Hiển thị tầng 1 (a, b, f.txt), ẩn sub và g.txt",
                actual=_truncate(r2.output),
                duration_ms=r2.duration_ms,
            )
        )

        r3 = runner.run_cmd("tree td -d")
        ok_dir = (
            not r3.timed_out
            and all(tok in r3.output for tok in ("a", "b", "sub"))
            and ("f.txt" not in r3.output and "g.txt" not in r3.output)
        )
        results.append(
            TestCaseResult(
                id="tc3_dir_only",
                name="Chỉ hiển thị thư mục (-d)",
                passed=ok_dir,
                expected="Hiển thị a, b, sub; không hiển thị f.txt, g.txt",
                actual=_truncate(r3.output),
                duration_ms=r3.duration_ms,
            )
        )

        r4 = runner.run_cmd("tree no_such_dir; echo TREE_OK")
        results.append(
            TestCaseResult(
                id="tc4_error",
                name="Xử lý đường dẫn không tồn tại",
                passed=(not r4.timed_out and not r4.panicked and "TREE_OK" in r4.output and len(r4.output.strip().splitlines()) >= 2),
                expected="Báo lỗi lên stderr và thoát sạch tới TREE_OK",
                actual=_truncate(r4.output),
                duration_ms=r4.duration_ms,
            )
        )
    finally:
        runner.close()
    return results


def _grade_du(grade_dir: Path) -> list[TestCaseResult]:
    if not (grade_dir / "user" / "_du").is_file():
        return [
            TestCaseResult(
                id="tc1_binary",
                name="Biên dịch & đăng ký $U/_du trong Makefile",
                passed=False,
                expected="Tệp user/_du tồn tại",
                actual="Chưa tìm thấy user/_du",
            )
        ]

    results: list[TestCaseResult] = []
    runner = QemuScriptRunner(grade_dir)
    try:
        _, boot_to, boot_panic = runner.start_and_wait_boot()
        if boot_to or boot_panic:
            return [TestCaseResult(id="tc1_boot", name="Khởi động xv6", passed=False, expected="Boot OK", actual="Boot failed")]

        for cmd in (
            "mkdir dd",
            "mkdir dd/sub",
            "mkdir dd/empty",
            "echo 12345 > dd/a.txt",
            "echo 123456789 > dd/sub/b.txt",
        ):
            runner.run_cmd(cmd)

        r1 = runner.run_cmd("du dd")
        ok_default = (
            not r1.timed_out
            and bool(re.search(r"10\s+dd/sub", r1.output))
            and bool(re.search(r"0\s+dd/empty", r1.output))
            and bool(re.search(r"16\s+dd\b", r1.output))
            and "a.txt" not in r1.output
        )
        results.append(
            TestCaseResult(
                id="tc1_default",
                name="Cộng dồn dung lượng thư mục mặc định",
                passed=ok_default,
                expected="10\\tdd/sub, 0\\tdd/empty, 16\\tdd (không in file lẻ)",
                actual=_truncate(r1.output),
                duration_ms=r1.duration_ms,
            )
        )

        r2 = runner.run_cmd("du dd -s")
        lines2 = [ln.strip() for ln in r2.output.splitlines() if ln.strip()]
        ok_s = not r2.timed_out and len(lines2) == 1 and bool(re.search(r"16\s+dd\b", lines2[0]))
        results.append(
            TestCaseResult(
                id="tc2_summary",
                name="Cờ tóm tắt (-s)",
                passed=ok_s,
                expected="Đúng 1 dòng: 16\\tdd",
                actual=_truncate(r2.output),
                duration_ms=r2.duration_ms,
            )
        )

        r3 = runner.run_cmd("du dd -a")
        ok_a = (
            not r3.timed_out
            and bool(re.search(r"6\s+dd/a\.txt", r3.output))
            and bool(re.search(r"10\s+dd/sub/b\.txt", r3.output))
            and bool(re.search(r"16\s+dd\b", r3.output))
        )
        results.append(
            TestCaseResult(
                id="tc3_all",
                name="Cờ liệt kê cả tệp (-a)",
                passed=ok_a,
                expected="Bao gồm 6\\tdd/a.txt, 10\\tdd/sub/b.txt và tổng 16\\tdd",
                actual=_truncate(r3.output),
                duration_ms=r3.duration_ms,
            )
        )

        r4 = runner.run_cmd("du no_such_path; echo DU_OK")
        results.append(
            TestCaseResult(
                id="tc4_error",
                name="Báo lỗi đường dẫn không tồn tại",
                passed=(not r4.timed_out and not r4.panicked and "DU_OK" in r4.output and len(r4.output.strip().splitlines()) >= 2),
                expected="Báo lỗi và thoát sạch tới DU_OK",
                actual=_truncate(r4.output),
                duration_ms=r4.duration_ms,
            )
        )
    finally:
        runner.close()
    return results


def _grade_diff(grade_dir: Path) -> list[TestCaseResult]:
    if not (grade_dir / "user" / "_diff").is_file():
        return [
            TestCaseResult(
                id="tc1_binary",
                name="Biên dịch & đăng ký $U/_diff trong Makefile",
                passed=False,
                expected="Tệp user/_diff tồn tại",
                actual="Chưa tìm thấy user/_diff",
            )
        ]

    results: list[TestCaseResult] = []
    runner = QemuScriptRunner(grade_dir)
    try:
        _, boot_to, boot_panic = runner.start_and_wait_boot()
        if boot_to or boot_panic:
            return [TestCaseResult(id="tc1_boot", name="Khởi động xv6", passed=False, expected="Boot OK", actual="Boot failed")]

        for cmd in (
            "(echo alpha; echo beta) > f1",
            "(echo alpha; echo beta) > f2",
            "(echo alpha; echo gamma) > f3",
            "echo alpha > f4",
        ):
            runner.run_cmd(cmd)

        r1 = runner.run_cmd("diff f1 f2")
        results.append(
            TestCaseResult(
                id="tc1_identical",
                name="Hai tệp giống nhau hoàn toàn",
                passed=(not r1.timed_out and r1.output.strip() == ""),
                expected="Không có đầu ra (trống)",
                actual=_truncate(r1.output or "<trống>"),
                duration_ms=r1.duration_ms,
            )
        )

        r2 = runner.run_cmd("diff f1 f3")
        ok_diff = not r2.timed_out and "<" in r2.output and ">" in r2.output and "beta" in r2.output and "gamma" in r2.output
        results.append(
            TestCaseResult(
                id="tc2_differ",
                name="Phát hiện dòng khác nhau (< và >)",
                passed=ok_diff,
                expected="Hiển thị dòng 2 khác nhau giữa beta (<) và gamma (>)",
                actual=_truncate(r2.output),
                duration_ms=r2.duration_ms,
            )
        )

        r3 = runner.run_cmd("diff f1 f4")
        ok_eof = not r3.timed_out and "beta" in r3.output and "EOF" in r3.output
        results.append(
            TestCaseResult(
                id="tc3_eof",
                name="Hai tệp lệch số dòng (báo EOF)",
                passed=ok_eof,
                expected="Hiển thị dòng thừa beta và báo EOF cho tệp ngắn hơn",
                actual=_truncate(r3.output),
                duration_ms=r3.duration_ms,
            )
        )

        r4 = runner.run_cmd("diff f1 f3 -q")
        r5 = runner.run_cmd("diff no_file f1; echo DIFF_OK")
        ok_q = (
            not r4.timed_out
            and "differ" in r4.output.lower()
            and not r5.timed_out
            and "DIFF_OK" in r5.output
        )
        results.append(
            TestCaseResult(
                id="tc4_quiet_and_err",
                name="Cờ im lặng (-q) & báo lỗi tệp không tồn tại",
                passed=ok_q,
                expected="In 'diff: files differ' với -q và bắt lỗi thiếu tệp sạch",
                actual=_truncate(f"[-q]: {r4.output}\n[err]: {r5.output}"),
                duration_ms=r4.duration_ms + r5.duration_ms,
            )
        )
    finally:
        runner.close()
    return results


def _grade_trace(grade_dir: Path) -> list[TestCaseResult]:
    if not (grade_dir / "user" / "_trace").is_file():
        return [
            TestCaseResult(
                id="tc1_binary",
                name="Biên dịch & đăng ký $U/_trace trong Makefile",
                passed=False,
                expected="Tệp user/_trace tồn tại",
                actual="Chưa tìm thấy user/_trace",
            )
        ]

    _inject_harness(grade_dir, "vg_trfork", _HARNESS_TRFORK_C)
    build2 = run_make_build(grade_dir, timeout_sec=60.0)
    if not build2.ok:
        return [
            TestCaseResult(
                id="tc1_harness",
                name="Biên dịch harness kiểm thử fork()",
                passed=False,
                expected="Biên dịch thành công",
                actual=_truncate(build2.output),
            )
        ]

    results: list[TestCaseResult] = []
    runner = QemuScriptRunner(grade_dir)
    try:
        _, boot_to, boot_panic = runner.start_and_wait_boot()
        if boot_to or boot_panic:
            return [TestCaseResult(id="tc1_boot", name="Khởi động xv6", passed=False, expected="Boot OK", actual="Boot failed")]

        # SYS_read = 5 => mask = 1 << 5 = 32
        r1 = runner.run_cmd("trace 32 grep hello README")
        read_lines = re.findall(r"^\d+:\s*syscall\s+read\s*->\s*-?\d+", r1.output, re.MULTILINE)
        wrong_lines = re.findall(r"^\d+:\s*syscall\s+(?!read\b)\w+\s*->", r1.output, re.MULTILINE)
        results.append(
            TestCaseResult(
                id="tc1_mask",
                name="Trace theo mặt nạ bit (mask=32 cho SYS_read)",
                passed=(not r1.timed_out and len(read_lines) >= 1 and len(wrong_lines) == 0),
                expected="In '<pid>: syscall read -> <ret>' và không in syscall khác",
                actual=_truncate(r1.output),
                duration_ms=r1.duration_ms,
            )
        )

        r2 = runner.run_cmd("grep hello README")
        leaked = re.findall(r"^\d+:\s*syscall\s+\w+\s*->", r2.output, re.MULTILINE)
        results.append(
            TestCaseResult(
                id="tc2_isolation",
                name="Cô lập: lệnh không trace không bị in log",
                passed=(not r2.timed_out and len(leaked) == 0),
                expected="0 dòng trace khi chạy grep thông thường",
                actual=f"Phát hiện {len(leaked)} dòng trace rò rỉ" if leaked else "Sạch (0 dòng trace)",
                duration_ms=r2.duration_ms,
            )
        )

        # (1 << SYS_fork) | (1 << SYS_getpid) = 2 + 2048 = 2050
        r3 = runner.run_cmd("trace 2050 vg_trfork")
        m_child = re.search(r"CHILD_PID=(\d+)", r3.output)
        m_parent = re.search(r"PARENT_PID=(\d+)", r3.output)
        ok_fork = False
        if not r3.timed_out and m_child and m_parent:
            cpid, ppid = m_child.group(1), m_parent.group(1)
            has_child_trace = bool(re.search(rf"^{cpid}:\s*syscall\s+getpid\s*->\s*{cpid}", r3.output, re.MULTILINE))
            has_parent_trace = bool(re.search(rf"^{ppid}:\s*syscall\s+(?:fork|getpid)\s*->", r3.output, re.MULTILINE))
            ok_fork = has_child_trace and has_parent_trace
        results.append(
            TestCaseResult(
                id="tc3_fork_inherit",
                name="Kế thừa trace_mask sang tiến trình con qua fork()",
                passed=ok_fork,
                expected="Cả tiến trình cha và tiến trình con đều in trace syscall getpid/fork",
                actual=_truncate(r3.output),
                duration_ms=r3.duration_ms,
            )
        )

        r4 = runner.run_cmd("trace; trace 32 no_such_cmd; echo TRACE_OK")
        results.append(
            TestCaseResult(
                id="tc4_error",
                name="Xử lý lỗi đối số thiếu & lệnh không tồn tại",
                passed=(not r4.timed_out and not r4.panicked and "TRACE_OK" in r4.output),
                expected="Báo lỗi hợp lệ và thoát an toàn tới TRACE_OK",
                actual=_truncate(r4.output),
                duration_ms=r4.duration_ms,
            )
        )
    finally:
        runner.close()
    return results


def _grade_harness_suite(
    grade_dir: Path,
    prog_name: str,
    c_source: str,
    checks: list[tuple[str, str, str, str]],
    timeout_sec: float = 20.0,
    extra_cmd: tuple[str, str, str] | None = None,
) -> list[TestCaseResult]:
    """Injects an official C test harness, builds it, executes it in QEMU, and scores PASS markers."""
    _inject_harness(grade_dir, prog_name, c_source)
    build2 = run_make_build(grade_dir, timeout_sec=60.0)
    if not build2.ok:
        return [
            TestCaseResult(
                id="tc_contract_compile",
                name=f"Kiểm tra giao diện syscall/header với harness ({prog_name})",
                passed=False,
                expected="Khai báo đúng prototype trong user/user.h, user/usys.pl và kernel headers",
                actual=_truncate(build2.output),
                detail="Harness chuẩn không biên dịch được với mã hiện tại (kiểm tra tên hàm/struct/syscall).",
            )
        ]

    results: list[TestCaseResult] = []
    runner = QemuScriptRunner(grade_dir)
    try:
        boot, boot_to, boot_panic = runner.start_and_wait_boot()
        if boot_to or boot_panic:
            return [
                TestCaseResult(
                    id="tc_boot",
                    name="Khởi động kernel xv6 trong QEMU",
                    passed=False,
                    expected="xv6 boot tới init: starting sh",
                    actual=_truncate(boot),
                    detail="Kernel panic hoặc treo lúc khởi động!",
                )
            ]

        r = runner.run_cmd(prog_name, timeout_sec=timeout_sec)
        for tc_id, tc_name, marker, expected_desc in checks:
            passed = not r.timed_out and not r.panicked and marker in r.output
            fail_lines = [ln for ln in r.output.splitlines() if "[FAIL]" in ln or "panic:" in ln]
            actual_str = f"Đạt ({marker})" if passed else _truncate("\n".join(fail_lines) or r.output or "<timeout>")
            results.append(
                TestCaseResult(
                    id=tc_id,
                    name=tc_name,
                    passed=passed,
                    expected=expected_desc,
                    actual=actual_str,
                    detail="Kernel panic trong lúc chạy test!" if r.panicked else ("Timeout!" if r.timed_out else ""),
                    duration_ms=r.duration_ms,
                )
            )

        if extra_cmd is not None:
            cmd, tc_id, tc_name = extra_cmd
            if not (grade_dir / "user" / f"_{cmd}").is_file():
                results.append(
                    TestCaseResult(
                        id=tc_id,
                        name=tc_name,
                        passed=False,
                        expected=f"user/_{cmd} tồn tại và hiển thị cây tiến trình",
                        actual=f"Chưa tìm thấy user/_{cmd} trong Makefile/user/",
                    )
                )
            else:
                re2 = runner.run_cmd(cmd, timeout_sec=10.0)
                ok_pstree = (
                    not re2.timed_out
                    and not re2.panicked
                    and "init" in re2.output
                    and "sh" in re2.output
                    and "1 " in re2.output
                )
                results.append(
                    TestCaseResult(
                        id=tc_id,
                        name=tc_name,
                        passed=ok_pstree,
                        expected="Hiển thị cây tiến trình có init (PID 1) và sh thụt lề",
                        actual=_truncate(re2.output),
                        duration_ms=re2.duration_ms,
                    )
                )
    finally:
        runner.close()
    return results


def _grade_vmprint(grade_dir: Path) -> list[TestCaseResult]:
    results: list[TestCaseResult] = []
    runner = QemuScriptRunner(grade_dir)
    try:
        boot, boot_to, boot_panic = runner.start_and_wait_boot(timeout_sec=15.0)
        if boot_to or boot_panic:
            return [
                TestCaseResult(
                    id="tc1_boot",
                    name="Khởi động kernel xv6 & in vmprint()",
                    passed=False,
                    expected="Boot xv6 tới init: starting sh",
                    actual=_truncate(boot),
                    detail="Kernel panic hoặc timeout khi boot (kiểm tra đệ quy vmprint!).",
                )
            ]

        pre_sh = boot.split("init: starting sh", 1)[0]
        has_header = bool(re.search(r"page table 0x[0-9a-fA-F]+", pre_sh))
        results.append(
            TestCaseResult(
                id="tc1_header",
                name="In tiêu đề 'page table 0x...' cho pid == 1 lúc boot",
                passed=has_header,
                expected="Dòng 'page table 0x...' trước 'init: starting sh'",
                actual=_truncate(pre_sh[-600:]),
            )
        )

        has_l1 = bool(re.search(r"^\.\.\d+:\s*pte 0x[0-9a-fA-F]+ pa 0x[0-9a-fA-F]+", pre_sh, re.MULTILINE))
        has_l2 = bool(re.search(r"^\.\. \.\.\d+:\s*pte 0x[0-9a-fA-F]+ pa 0x[0-9a-fA-F]+", pre_sh, re.MULTILINE))
        has_l3 = bool(re.search(r"^\.\. \.\. \.\.\d+:\s*pte 0x[0-9a-fA-F]+ pa 0x[0-9a-fA-F]+", pre_sh, re.MULTILINE))
        has_high = bool(re.search(r"^\.\.255:\s*pte 0x[0-9a-fA-F]+", pre_sh, re.MULTILINE))
        results.append(
            TestCaseResult(
                id="tc2_tree",
                name="Đúng cấu trúc cây Sv39 3 cấp (.., .. .., .. .. ..) & vùng cao (..255)",
                passed=(has_l1 and has_l2 and has_l3 and has_high),
                expected="Có đủ cấp 1 (..), cấp 2 (.. ..), cấp 3 (.. .. ..) và mục ..255 (TRAMPOLINE/TRAPFRAME)",
                actual=f"L1={has_l1}, L2={has_l2}, L3={has_l3}, high(..255)={has_high}",
            )
        )

        r_sh = runner.run_cmd("echo VMPRINT_OK")
        no_extra_dump = not r_sh.timed_out and "VMPRINT_OK" in r_sh.output and "page table 0x" not in r_sh.output
        results.append(
            TestCaseResult(
                id="tc3_pid1_only",
                name="Chỉ in cho tiến trình đầu tiên (p->pid == 1)",
                passed=no_extra_dump,
                expected="Chạy lệnh khác (echo) không in lại page table",
                actual=_truncate(r_sh.output),
                duration_ms=r_sh.duration_ms,
            )
        )
    finally:
        runner.close()
    return results


def grade_exercise(cfg: AppConfig, ws_manager: WorkspaceManager, slug: str) -> SubmitGradeResponse:
    """Compile and grade a learner's isolated xv6 workspace against the official multi-case test suite."""
    ex: ExerciseDef = get_exercise_or_404(slug)
    ws_manager.ensure_initialized(slug)
    t0 = time.monotonic()

    grade_dir = cfg.staging_dir / f"grade_{slug}_{uuid.uuid4().hex[:8]}"
    submission_id = f"sub_{uuid.uuid4().hex[:12]}"
    created_at = utc_now_iso()

    try:
        _copy_sources_for_grading(ws_manager.current_dir(slug), grade_dir)

        # Stage 1: compile learner's own code cleanly
        build_res = run_make_build(grade_dir, timeout_sec=60.0)
        if not build_res.ok:
            total_ms = int((time.monotonic() - t0) * 1000)
            return SubmitGradeResponse(
                submission_id=submission_id,
                topic_id=ex.topic_id,
                slug=slug,
                compile_ok=False,
                compile_output=build_res.output,
                diagnostics=build_res.diagnostics,
                passed_all=False,
                passed_count=0,
                total_count=1,
                results=[
                    TestCaseResult(
                        id="tc_compile",
                        name="Biên dịch mã nguồn xv6 (make kernel/kernel fs.img)",
                        passed=False,
                        expected="Biên dịch thành công (exit code 0, không lỗi -Werror)",
                        actual=_truncate(build_res.output),
                    )
                ],
                total_duration_ms=total_ms,
                created_at=created_at,
            )

        # Stage 2: run exercise-specific headless QEMU test suite
        if slug == "pingpong":
            results = _grade_pingpong(grade_dir)
        elif slug == "primes":
            results = _grade_primes(grade_dir)
        elif slug == "cp":
            results = _grade_cp(grade_dir)
        elif slug == "tree":
            results = _grade_tree(grade_dir)
        elif slug == "du":
            results = _grade_du(grade_dir)
        elif slug == "diff":
            results = _grade_diff(grade_dir)
        elif slug == "trace":
            results = _grade_trace(grade_dir)
        elif slug == "sysinfo":
            results = _grade_harness_suite(
                grade_dir,
                "vg_sysinfo",
                _HARNESS_SYSINFO_C,
                [
                    ("tc1_call", "Gọi sysinfo() hợp lệ & từ chối con trỏ lỗi", "[PASS] TC1_CALL", "sysinfo(&info)==0 và con trỏ lỗi trả <0"),
                    ("tc2_mem", "Đếm chính xác byte RAM trống (freemem)", "[PASS] TC2_MEM", "Khớp countfree() và biến thiên ±PGSIZE theo sbrk()"),
                    ("tc3_proc", "Đếm chính xác số tiến trình hoạt động (nproc)", "[PASS] TC3_PROC", "Tăng +1 khi fork() và khôi phục sau wait()"),
                ],
                timeout_sec=25.0,
            )
        elif slug == "ptree":
            results = _grade_harness_suite(
                grade_dir,
                "vg_ptree",
                _HARNESS_PTREE_C,
                [
                    ("tc1_basic", "Syscall ptree() liệt kê init, sh và tiến trình hiện tại", "[PASS] TC1_BASIC", "Tìm thấy init (PID 1) và tiến trình gọi với memsize > 0"),
                    ("tc2_ppid", "Quan hệ cha-con (ppid) chính xác khi fork()", "[PASS] TC2_PPID", "Tiến trình con mang ppid == pid cha"),
                    ("tc3_bounds", "Kiểm soát giới hạn max & từ chối con trỏ không hợp lệ", "[PASS] TC3_BOUNDS", "max=1 trả về 1; max<=0 hoặc con trỏ lỗi trả <0"),
                ],
                timeout_sec=20.0,
                extra_cmd=("pstree", "tc4_pstree", "Chương trình user pstree hiển thị cây tiến trình"),
            )
        elif slug == "ugetpid":
            results = _grade_harness_suite(
                grade_dir,
                "vg_ugetpid",
                _HARNESS_UGETPID_C,
                [
                    ("tc1_single", "Đơn tiến trình: ugetpid() == getpid()", "[PASS] TC1_SINGLE", "ugetpid() trả đúng PID hiện tại"),
                    ("tc2_fork", "Cô lập trang USYSCALL giữa các tiến trình fork() song song", "[PASS] TC2_FORK", "Mọi tiến trình con đọc đúng PID riêng"),
                    ("tc3_exec", "Bảo toàn ánh xạ USYSCALL sau khi exec()", "[PASS] TC3_EXEC", "Giữ nguyên PID qua bảng trang mới của exec()"),
                    ("tc4_ro", "Bảo vệ chỉ đọc (PTE_R | PTE_U, không PTE_W)", "[PASS] TC4_RO", "Ghi vào USYSCALL gây page fault và bị kernel kill (-1)"),
                    ("tc5_leak", "Chống rò rỉ trang vật lý qua 40 chu kỳ fork/exit", "[PASS] TC5_LEAK", "freemem trước và sau 40 fork() bằng nhau"),
                ],
                timeout_sec=25.0,
            )
        elif slug == "vmprint":
            results = _grade_vmprint(grade_dir)
        elif slug == "pgaccess":
            results = _grade_harness_suite(
                grade_dir,
                "vg_pgaccess",
                _HARNESS_PGACCESS_C,
                [
                    ("tc1_empty", "Trang mới cấp phát chưa truy cập có mask == 0", "[PASS] TC1_EMPTY", "abits == 0"),
                    ("tc2_rw", "Phát hiện chính xác bitmask trang đọc & ghi (PTE_A)", "[PASS] TC2_RW", "Khớp đúng bit các trang 1, 4, 15"),
                    ("tc3_clear", "Xóa bit PTE_A & làm tươi TLB (sfence.vma) sau khi kiểm tra", "[PASS] TC3_CLEAR", "Gọi lại trả 0 và phát hiện lại ngay khi truy cập lần 2"),
                    ("tc4_bounds", "Biên 32 trang (bit 0 & 31) và từ chối tham số lỗi", "[PASS] TC4_BOUNDS", "len<0, len>32, bad ptr trả <0"),
                ],
                timeout_sec=20.0,
            )
        else:
            results = [
                TestCaseResult(
                    id="tc_unsupported",
                    name="Chấm bài",
                    passed=False,
                    expected="Bài tập hợp lệ",
                    actual=f"Không hỗ trợ slug '{slug}'",
                )
            ]

        passed_count = sum(1 for r in results if r.passed)
        total_count = len(results)
        passed_all = total_count > 0 and passed_count == total_count
        total_ms = int((time.monotonic() - t0) * 1000)
        return SubmitGradeResponse(
            submission_id=submission_id,
            topic_id=ex.topic_id,
            slug=slug,
            compile_ok=True,
            compile_output=build_res.output,
            diagnostics=build_res.diagnostics,
            passed_all=passed_all,
            passed_count=passed_count,
            total_count=total_count,
            results=results,
            total_duration_ms=total_ms,
            created_at=created_at,
        )
    finally:
        shutil.rmtree(grade_dir, ignore_errors=True)
