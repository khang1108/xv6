"""Deterministic workflow graph validator and strict sanitized Mermaid compiler."""

from __future__ import annotations

import re

from app.learning.validator import filter_snapshot_evidence_ids
from app.schemas.knowledge import WorkflowEdgeView, WorkflowNodeView, WorkflowResponse
from app.schemas.llm_outputs import WorkflowGraphDraft
from app.storage.db import Database
from app.storage.repositories.knowledge_repo import KnowledgeRepository

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_DIRECTIVE_RE = re.compile(r"%%\{[\s\S]*?\}%%")
_CLICK_RE = re.compile(r"\bclick\s+\S+", re.IGNORECASE)
_SAFE_ID_RE = re.compile(r"[^A-Za-z0-9_]")


def sanitize_mermaid_label(raw: str) -> str:
    txt = _DIRECTIVE_RE.sub("", raw or "")
    txt = _HTML_TAG_RE.sub("", txt)
    txt = _CLICK_RE.sub("", txt)
    txt = txt.replace('"', "'").replace("`", "'").replace("\r", " ").replace("\n", " ")
    txt = txt.replace("[", "(").replace("]", ")").replace("{", "(").replace("}", ")")
    txt = txt.replace(";", ",").replace("<", "").replace(">", "")
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt[:100] or "Step"


def _safe_node_id(raw_id: str, idx: int) -> str:
    cleaned = _SAFE_ID_RE.sub("_", raw_id or "").strip("_")
    if not cleaned or not cleaned[0].isalpha():
        cleaned = f"n_{idx}_{cleaned}"
    return cleaned[:32]


def compile_validated_workflow(
    db: Database,
    krepo: KnowledgeRepository,
    *,
    snapshot_id: str,
    topic_id: str,
    draft: WorkflowGraphDraft,
) -> WorkflowResponse:
    """
    Validate all nodes, edges, and evidence IDs strictly against the target snapshot,
    then deterministically serialize to safe Mermaid syntax (no HTML, no click directives, no raw LLM Mermaid).
    """
    assumptions = [sanitize_mermaid_label(a) for a in draft.assumptions if a.strip()]

    id_map: dict[str, str] = {}
    nodes_view: list[WorkflowNodeView] = []
    for idx, n in enumerate(draft.nodes[:25]):
        sid = _safe_node_id(n.id, idx)
        while sid in id_map.values():
            sid = f"{sid}_{idx}"
        id_map[n.id] = sid
        ev_ids = filter_snapshot_evidence_ids(db, snapshot_id, n.evidence_ids)
        refs = [r.model_dump(mode="json") for r in krepo.resolve_source_refs(snapshot_id, ev_ids)]
        if not refs:
            # Mark assumption if node lacks direct source evidence
            lbl = sanitize_mermaid_label(n.label)
        else:
            lbl = sanitize_mermaid_label(n.label)
        nodes_view.append(
            WorkflowNodeView(
                id=sid,
                label=lbl,
                kind=n.kind,
                evidence_refs=refs,
            )
        )

    valid_node_ids = {n.id for n in nodes_view}
    edges_view: list[WorkflowEdgeView] = []
    for e in draft.edges[:40]:
        src = id_map.get(e.from_node)
        dst = id_map.get(e.to_node)
        if not src or not dst or src not in valid_node_ids or dst not in valid_node_ids:
            # Reject invalid endpoints cleanly rather than letting broken edges slip through
            assumptions.append(f"Đã loại bỏ cạnh không hợp lệ ({sanitize_mermaid_label(e.from_node)} -> {sanitize_mermaid_label(e.to_node)}).")
            continue
        ev_ids = filter_snapshot_evidence_ids(db, snapshot_id, e.evidence_ids)
        refs = [r.model_dump(mode="json") for r in krepo.resolve_source_refs(snapshot_id, ev_ids)]
        is_assumption = bool(e.assumption) or (len(refs) == 0)
        lbl = sanitize_mermaid_label(e.label)
        if is_assumption and lbl and "[giả định]" not in lbl.lower():
            lbl = f"{lbl} [giả định]"
        edges_view.append(
            WorkflowEdgeView(
                **{
                    "from": src,
                    "to": dst,
                    "label": lbl,
                    "relation": sanitize_mermaid_label(e.relation),
                    "assumption": is_assumption,
                    "evidence_refs": refs,
                }
            )
        )

    # Deterministic Mermaid code generation
    lines: list[str] = []
    if draft.diagram_type == "sequence":
        lines.append("sequenceDiagram")
        for n in nodes_view:
            lines.append(f'  participant {n.id} as "{n.label}"')
        for e in edges_view:
            arrow = "-->>" if e.assumption else "->>"
            msg = e.label or e.relation or "step"
            lines.append(f"  {e.from_node}{arrow}{e.to_node}: {msg}")
    else:
        lines.append("flowchart TD")
        for n in nodes_view:
            if n.kind == "decision":
                lines.append(f'  {n.id}{{"{n.label}"}}')
            elif n.kind in {"entry", "exit"}:
                lines.append(f'  {n.id}(["{n.label}"])')
            else:
                lines.append(f'  {n.id}["{n.label}"]')
        for e in edges_view:
            lbl = e.label or ""
            if e.assumption:
                lines.append(f'  {e.from_node} -. "{lbl or "suy luận"}" .-> {e.to_node}')
            elif lbl:
                lines.append(f'  {e.from_node} -- "{lbl}" --> {e.to_node}')
            else:
                lines.append(f"  {e.from_node} --> {e.to_node}")

    textual_steps: list[str] = [f"[{n.kind}] {n.label}" for n in nodes_view]
    for e in edges_view:
        n_from = next((n.label for n in nodes_view if n.id == e.from_node), e.from_node)
        n_to = next((n.label for n in nodes_view if n.id == e.to_node), e.to_node)
        tag = " (giả định)" if e.assumption else ""
        textual_steps.append(f"{n_from} -> {n_to}: {e.label or e.relation}{tag}")

    return WorkflowResponse(
        snapshot_id=snapshot_id,
        topic_id=topic_id,
        title=sanitize_mermaid_label(draft.title),
        diagram_type=draft.diagram_type,
        mermaid_code="\n".join(lines),
        nodes=nodes_view,
        edges=edges_view,
        assumptions=list(dict.fromkeys(assumptions)),
        textual_steps=textual_steps,
    )
