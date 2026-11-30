"""Unit tests for WorkflowGraphDraft validation, XSS/directive sanitization, and deterministic Mermaid output."""

from __future__ import annotations

from app.config import AppConfig
from app.knowledge.importer import ImportBundleInput, execute_snapshot_import
from app.learning.mermaid_compiler import compile_validated_workflow, sanitize_mermaid_label
from app.schemas.llm_outputs import WorkflowEdgeDraft, WorkflowGraphDraft, WorkflowNodeDraft
from app.storage.db import Database
from app.storage.repositories.knowledge_repo import KnowledgeRepository


def test_mermaid_sanitizer_strips_xss_directives_and_click_handlers(tmp_path) -> None:
    cfg = AppConfig.from_env(data_dir=tmp_path / "data")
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
            lab_id="lab03",
            spec_files=[("s.txt", b"vmprint")],
            source_files={"kernel/vm.c": "void vmprint(void) {}\n"},
        ),
    )
    with db.read() as conn:
        ev = conn.execute("SELECT id FROM evidence WHERE snapshot_id = ? AND kind = 'source' LIMIT 1", (snap.id,)).fetchone()
    valid_ev = ev["id"]

    draft = WorkflowGraphDraft(
        title='Walk <script>alert(1)</script> %%{init:{"theme":"dark"}}%%',
        diagram_type="flowchart",
        nodes=[
            WorkflowNodeDraft(
                id="n1;click n1 alert",
                label='<img src=x onerror=alert(1)> Entry; click n1 "https://evil.com"',
                kind="entry",
                evidence_ids=[valid_ev, "ev_bogus_123"],
            ),
            WorkflowNodeDraft(
                id="n2",
                label="vmprint()`\nnewline",
                kind="process",
                evidence_ids=[valid_ev],
            ),
        ],
        edges=[
            WorkflowEdgeDraft(**{"from": "n1;click n1 alert", "to": "n2", "label": "<b>calls</b>", "relation": "calls", "evidence_ids": [valid_ev], "assumption": False}),
            # Invalid endpoint -> must be rejected cleanly with assumption note!
            WorkflowEdgeDraft(**{"from": "n1;click n1 alert", "to": "ghost_node", "label": "bad", "relation": "calls", "evidence_ids": [], "assumption": False}),
            # Valid endpoint with no evidence -> marked assumption=True
            WorkflowEdgeDraft(**{"from": "n2", "to": "n1;click n1 alert", "label": "loop", "relation": "branch", "evidence_ids": [], "assumption": False}),
        ],
        assumptions=["%%{init:evil}%% <script>x</script> Check depth"],
    )

    wf = compile_validated_workflow(db, krepo, snapshot_id=snap.id, topic_id="lab03:vmprint", draft=draft)
    assert "<script" not in wf.mermaid_code.lower()
    assert "<img" not in wf.mermaid_code.lower()
    assert "onerror" not in wf.mermaid_code.lower()
    assert "%%{" not in wf.mermaid_code
    assert "click " not in wf.mermaid_code.lower()
    assert len(wf.edges) == 2
    assert any("loại bỏ cạnh không hợp lệ" in a for a in wf.assumptions)
    assert wf.edges[1].assumption is True
    assert "[giả định]" in wf.edges[1].label
    assert wf.nodes[0].evidence_refs[0]["id"] == valid_ev
    assert "không phải runtime trace" in wf.static_analysis_notice
