"""Canonical 3 xv6 labs and 12 topics catalog (sleep omitted per user decision)."""

from __future__ import annotations

import json
from dataclasses import dataclass

from app.storage.db import Database


@dataclass(frozen=True, slots=True)
class LabDef:
    id: str
    title: str
    description: str


@dataclass(frozen=True, slots=True)
class TopicDef:
    id: str
    lab_id: str
    slug: str
    title: str
    display_order: int
    anchors: tuple[str, ...]
    path_hints: tuple[str, ...]


CANONICAL_LABS: tuple[LabDef, ...] = (
    LabDef(
        id="lab01",
        title="Lab 01 — xv6 User Programs & File System",
        description="Chương trình user space dùng pipe, fork, file system và thư mục trong xv6.",
    ),
    LabDef(
        id="lab02",
        title="Lab 02 — System Call",
        description="Thêm và mở rộng cơ chế system call trong kernel và user space xv6 (trace, sysinfo, ptree).",
    ),
    LabDef(
        id="lab03",
        title="Lab 03 — Page Table",
        description="Cơ chế bảng trang RISC-V Sv39, USYSCALL mapping, vmprint và pgaccess.",
    ),
)

CANONICAL_TOPICS: tuple[TopicDef, ...] = (
    # Lab 01 (6 topics)
    TopicDef(
        id="lab01:pingpong",
        lab_id="lab01",
        slug="pingpong",
        title="pingpong (Pipe & Fork)",
        display_order=1,
        anchors=("pingpong", "pipe", "fork", "read", "write", "getpid", "received ping", "received pong"),
        path_hints=("user/pingpong.c", "Makefile"),
    ),
    TopicDef(
        id="lab01:primes",
        lab_id="lab01",
        slug="primes",
        title="primes (Concurrent Sieve)",
        display_order=2,
        anchors=("primes", "sieve", "pipe", "fork", "wait", "eof", "noreturn", "close"),
        path_hints=("user/primes.c", "Makefile"),
    ),
    TopicDef(
        id="lab01:cp",
        lab_id="lab01",
        slug="cp",
        title="cp (File Copy)",
        display_order=3,
        anchors=("cp", "o_rdonly", "o_wronly", "o_create", "o_trunc", "buffer", "open", "read", "write"),
        path_hints=("user/cp.c", "kernel/fcntl.h", "Makefile"),
    ),
    TopicDef(
        id="lab01:tree",
        lab_id="lab01",
        slug="tree",
        title="tree (Directory Traversal)",
        display_order=4,
        anchors=("tree", "dirent", "fstat", "t_dir", "t_file", "depth", "maxdepth", "dirsiz"),
        path_hints=("user/tree.c", "Makefile"),
    ),
    TopicDef(
        id="lab01:du",
        lab_id="lab01",
        slug="du",
        title="du (Disk Usage)",
        display_order=5,
        anchors=("du", "fstat", "st.size", "size", "dirent", "t_dir", "summary"),
        path_hints=("user/du.c", "Makefile"),
    ),
    TopicDef(
        id="lab01:diff",
        lab_id="lab01",
        slug="diff",
        title="diff (Line Comparison)",
        display_order=6,
        anchors=("diff", "readline", "strcmp", "eof", "files differ", "quiet"),
        path_hints=("user/diff.c", "Makefile"),
    ),
    # Lab 02 (3 topics)
    TopicDef(
        id="lab02:trace",
        lab_id="lab02",
        slug="trace",
        title="trace (Syscall Tracing)",
        display_order=7,
        anchors=("trace", "sys_trace", "trace_mask", "syscall_names", "syscall", "argint", "fork"),
        path_hints=("user/trace.c", "kernel/syscall.c", "kernel/syscall.h", "kernel/sysproc.c", "kernel/proc.c", "kernel/proc.h", "user/usys.pl"),
    ),
    TopicDef(
        id="lab02:sysinfo",
        lab_id="lab02",
        slug="sysinfo",
        title="sysinfo (Free Memory & Procs)",
        display_order=8,
        anchors=("sysinfo", "sys_sysinfo", "freemem", "kfreemem", "nproc", "copyout", "struct sysinfo"),
        path_hints=("kernel/sysinfo.h", "kernel/kalloc.c", "kernel/proc.c", "kernel/sysproc.c", "user/sysinfotest.c", "user/usys.pl"),
    ),
    TopicDef(
        id="lab02:ptree",
        lab_id="lab02",
        slug="ptree",
        title="ptree / pstree (Process Tree)",
        display_order=9,
        anchors=("ptree", "pstree", "sys_ptree", "proc_info", "ptree_info", "ppid", "memsize", "copyout"),
        path_hints=("kernel/ptree.h", "user/pstree.c", "kernel/proc.c", "kernel/sysproc.c", "user/usys.pl"),
    ),
    # Lab 03 (3 topics)
    TopicDef(
        id="lab03:ugetpid",
        lab_id="lab03",
        slug="ugetpid",
        title="ugetpid (USYSCALL Page)",
        display_order=10,
        anchors=("ugetpid", "usyscall", "proc_pagetable", "proc_freepagetable", "pte_u", "pte_r", "mappages"),
        path_hints=("kernel/usyscall.h", "kernel/memlayout.h", "kernel/proc.c", "kernel/proc.h", "user/ulib.c", "user/ugetpidtest.c"),
    ),
    TopicDef(
        id="lab03:vmprint",
        lab_id="lab03",
        slug="vmprint",
        title="vmprint (Page Table Dump)",
        display_order=11,
        anchors=("vmprint", "vmprint_walk", "pagetable_t", "pte_v", "pte_r", "pte_w", "pte_x", "pte2pa", "exec"),
        path_hints=("kernel/vm.c", "kernel/exec.c", "kernel/defs.h", "user/pgtbltest.c"),
    ),
    TopicDef(
        id="lab03:pgaccess",
        lab_id="lab03",
        slug="pgaccess",
        title="pgaccess (Accessed Bit Detection)",
        display_order=12,
        anchors=("pgaccess", "sys_pgaccess", "pte_a", "walk", "sfence_vma", "copyout", "bitmask", "pgaccesstest"),
        path_hints=("kernel/sysproc.c", "kernel/riscv.h", "kernel/vm.c", "user/pgaccesstest.c", "user/usys.pl"),
    ),
)

TOPICS_BY_ID: dict[str, TopicDef] = {t.id: t for t in CANONICAL_TOPICS}
LABS_BY_ID: dict[str, LabDef] = {l.id: l for l in CANONICAL_LABS}


def seed_catalog(db: Database) -> None:
    """Idempotently ensure canonical 3 labs and 12 topics exist in SQLite."""
    with db.transaction() as conn:
        for lab in CANONICAL_LABS:
            conn.execute(
                """
                INSERT INTO labs (id, title, description)
                VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  title = excluded.title,
                  description = excluded.description
                """,
                (lab.id, lab.title, lab.description),
            )
        # Remove obsolete topic lab01:sleep if present and unreferenced
        conn.execute("DELETE FROM topics WHERE id = 'lab01:sleep'")
        for topic in CANONICAL_TOPICS:
            conn.execute(
                """
                INSERT INTO topics (id, lab_id, slug, title, display_order, anchors_json)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  title = excluded.title,
                  display_order = excluded.display_order,
                  anchors_json = excluded.anchors_json
                """,
                (
                    topic.id,
                    topic.lab_id,
                    topic.slug,
                    topic.title,
                    topic.display_order,
                    json.dumps(list(topic.anchors)),
                ),
            )
