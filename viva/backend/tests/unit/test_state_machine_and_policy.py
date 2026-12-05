"""Unit tests for session state machine policy, fingerprints, and bounded read-only SnapshotToolExecutor."""

from __future__ import annotations

import io
import zipfile

from pathlib import Path

from app.config import AppConfig
from app.knowledge.importer import ImportBundleInput, execute_snapshot_import
from app.knowledge.retriever import SnapshotToolExecutor
from app.learning.policy import COMPREHENSION_STRATEGIES, compute_allowed_actions, compute_question_fingerprint
from app.storage.db import Database
from app.storage.repositories.knowledge_repo import KnowledgeRepository


def test_allowed_actions_matrix() -> None:
    assert compute_allowed_actions(mode="practice", state="ready", revealed_hint_levels=[]) == ["next", "end"]
    assert compute_allowed_actions(mode="practice", state="generating", revealed_hint_levels=[]) == ["poll", "end"]

    aa_practice = compute_allowed_actions(mode="practice", state="awaiting_answer", revealed_hint_levels=[1, 2])
    assert {"answer", "hint", "assistance", "explain", "skip", "end"} == set(aa_practice)

    aa_hint_max = compute_allowed_actions(mode="practice", state="awaiting_answer", revealed_hint_levels=[1, 2, 3])
    assert "hint" not in aa_hint_max

    aa_mock = compute_allowed_actions(mode="mock", state="awaiting_answer", revealed_hint_levels=[])
    assert set(aa_mock) == {"answer", "skip", "end"}

    rev_practice = compute_allowed_actions(
        mode="practice", state="review", revealed_hint_levels=[], deeper_count=2, max_deeper=3, has_active_question=True
    )
    assert "deeper" in rev_practice
    rev_max_deeper = compute_allowed_actions(
        mode="practice", state="review", revealed_hint_levels=[], deeper_count=3, max_deeper=3, has_active_question=True
    )
    assert "deeper" not in rev_max_deeper


def test_question_fingerprint_normalization() -> None:
    fp1 = compute_question_fingerprint("lab01:pingpong", "code_explanation", "[Lượt 1] Hàm main() tạo pipe thế nào?")
    fp2 = compute_question_fingerprint("lab01:pingpong", "code_explanation", "[Lượt 2]   hàm  main tạo  pipe thế nào ")
    assert fp1 == fp2


def test_all_eight_readonly_tools_and_guards(tmp_path) -> None:
    cfg = AppConfig.from_env(data_dir=tmp_path / "data")
    cfg.max_tool_calls = 9
    cfg.max_tool_output_bytes = 20000
    cfg.ensure_dirs()
    db = Database(cfg.db_path)
    db.apply_migrations()
    from app.knowledge.catalog import seed_catalog
    seed_catalog(db)
    krepo = KnowledgeRepository(db, cfg)

    snap = execute_snapshot_import(
        db,
        cfg,
        ImportBundleInput(
            lab_id="lab02",
            spec_files=[("lab02.txt", b"trace sysinfo ptree system calls in xv6")],
            source_files={
                "kernel/sysproc.c": "int helper_fn(void) { return 42; }\nint sys_trace(void) { return helper_fn(); }\n",
                "user/trace.c": "int main(void) { return 0; }\n",
            },
            patch_text=(
                "diff --git a/kernel/sysproc.c b/kernel/sysproc.c\n"
                "--- a/kernel/sysproc.c\n"
                "+++ b/kernel/sysproc.c\n"
                "@@ -1,2 +1,2 @@\n"
                " int helper_fn(void) { return 42; }\n"
                "+int sys_trace(void) { return helper_fn(); }\n"
            ),
        ),
    )

    ex = SnapshotToolExecutor(db, cfg, krepo, lab_id="lab02", snapshot_id=snap.id)
    assert len(ex.execute("get_lab_spec", {"topic_id": "lab02:trace"})["excerpts"]) >= 1
    assert len(ex.execute("list_files", {"prefix": "kernel"})["files"]) == 1
    assert len(ex.execute("search_source", {"query": "sys_trace"})["matches"]) >= 1
    assert len(ex.execute("read_file", {"path": "kernel/sysproc.c", "start_line": 1, "end_line": 2})["lines"]) == 2
    assert len(ex.execute("get_symbol", {"name": "sys_trace"})["candidates"]) == 1
    assert len(ex.execute("get_diff", {"path": "kernel/sysproc.c"})["files"]) == 1
    assert len(ex.execute("find_references", {"symbol": "helper_fn"})["references"]) == 1
    assert len(ex.execute("get_dependencies", {"symbol": "sys_trace", "depth": 1})["edges"]) >= 1

    # Duplicate call blocked
    dup = ex.execute("list_files", {"prefix": "kernel"})
    assert dup["error"] == "DUPLICATE_TOOL_CALL"

    # Path traversal blocked inside snapshot tool
    trav = ex.execute("read_file", {"path": "../../etc/passwd"})
    assert trav["error"] == "PATH_TRAVERSAL"

    # Call budget enforced (calls_made already 10)
    over = ex.execute("list_files", {"prefix": "user"})
    assert over["error"] == "TOOL_CALL_BUDGET_EXHAUSTED"


def test_comprehension_first_strategies_and_prompts() -> None:
    impl = COMPREHENSION_STRATEGIES["implementation"]
    scen = COMPREHENSION_STRATEGIES["scenario"]
    assert "code_fill_blank" in impl
    assert "design_rationale" in impl
    assert "execution_tracing" in impl
    assert "code_location" not in impl
    assert scen[0] == "output_prediction"

    q_prompt = (
        Path(__file__).resolve().parents[2] / "app" / "prompts" / "v1" / "question_generation.md"
    ).read_text(encoding="utf-8")
    assert "code_fill_blank" in q_prompt
    assert "output_prediction" in q_prompt
    assert "read-only IDE code explorer" in q_prompt
