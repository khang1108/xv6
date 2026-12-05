"""Backend validation of LLM outputs, evidence ID verification, and public DTO projection."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.learning.policy import CATEGORY_STRATEGIES, DIFFICULTY_LEVELS, compute_question_fingerprint
from app.schemas.llm_outputs import EvaluationDraft, QuestionDraft
from app.storage.db import Database

_BACKTICK_CALL_RE = re.compile(r"`([A-Za-z_][A-Za-z0-9_]*)\(\)`")

_ALLOWED_STANDARD_CALLS = frozenset({
    "fork", "exit", "wait", "pipe", "read", "write", "close", "kill", "exec",
    "open", "mknod", "unlink", "fstat", "link", "mkdir", "chdir", "dup",
    "getpid", "sbrk", "sleep", "uptime", "trace", "sysinfo", "ptree", "pgaccess", "ugetpid",
    "printf", "fprintf", "malloc", "free", "strlen", "strcpy", "strcmp", "memmove",
    "memset", "memcpy", "atoi", "stat", "main", "copyout", "copyin", "walk", "mappages",
    "uvmunmap", "uvmalloc", "uvmdealloc", "kalloc", "kfree", "sfence_vma", "sfence_vma_va",
    "panic", "acquire", "release", "argint", "argaddr", "myproc", "safestrcpy",
})


@dataclass(slots=True)
class ValidatedQuestionResult:
    draft: QuestionDraft
    valid_evidence_ids: list[str]
    fingerprint: str
    valid_status: str  # valid | insufficient_evidence | invalid
    validation_notes: list[str]
    needs_regeneration: bool = False
    unresolved_symbols: list[str] = field(default_factory=list)


def filter_snapshot_evidence_ids(db: Database, snapshot_id: str, candidate_ids: list[str]) -> list[str]:
    """Keep ONLY evidence IDs that actually belong to the target snapshot."""
    if not candidate_ids:
        return []
    cleaned = [c.strip() for c in candidate_ids if isinstance(c, str) and c.strip()]
    if not cleaned:
        return []
    placeholders = ",".join("?" for _ in cleaned)
    with db.read() as conn:
        rows = conn.execute(
            f"SELECT id, kind FROM evidence WHERE snapshot_id = ? AND id IN ({placeholders})",
            (snapshot_id, *cleaned),
        ).fetchall()
    existing = {r["id"] for r in rows}
    return [cid for cid in dict.fromkeys(cleaned) if cid in existing]


def find_unverified_call_symbols(db: Database, snapshot_id: str, text: str) -> list[str]:
    """Check backticked function calls like `foo()` against indexed symbols in the snapshot."""
    calls = _BACKTICK_CALL_RE.findall(text or "")
    candidates = [c for c in dict.fromkeys(calls) if c not in _ALLOWED_STANDARD_CALLS]
    if not candidates:
        return []
    placeholders = ",".join("?" for _ in candidates)
    with db.read() as conn:
        rows = conn.execute(
            f"SELECT DISTINCT name FROM symbols WHERE snapshot_id = ? AND name IN ({placeholders})",
            (snapshot_id, *candidates),
        ).fetchall()
    found = {r["name"] for r in rows}
    return [c for c in candidates if c not in found]


def validate_question_draft(
    db: Database,
    *,
    snapshot_id: str,
    target_topic_id: str,
    target_category: str,
    target_strategy: str,
    target_difficulty: str,
    draft: QuestionDraft,
    fallback_source_evidence_ids: list[str],
    fallback_spec_evidence_ids: list[str],
) -> ValidatedQuestionResult:
    notes: list[str] = []
    needs_regen = False

    # Enforce backend-selected topic and category
    eff_strategy = draft.strategy if draft.strategy in CATEGORY_STRATEGIES.get(target_category, ()) else target_strategy
    eff_diff = draft.difficulty if draft.difficulty in DIFFICULTY_LEVELS else target_difficulty

    valid_evs = filter_snapshot_evidence_ids(db, snapshot_id, draft.evidence_ids)
    if draft.evidence_ids and not valid_evs:
        needs_regen = True
        notes.append("Tất cả evidence_id do model cung cấp đều không thuộc snapshot hiện tại.")
    elif len(valid_evs) < len(draft.evidence_ids):
        notes.append("Một số evidence_id do model đề xuất không tồn tại trong snapshot đã được loại bỏ.")

    unresolved_syms: list[str] = []
    if target_category == "implementation":
        unresolved_syms = find_unverified_call_symbols(db, snapshot_id, draft.text)
        if unresolved_syms:
            needs_regen = True
            notes.append(f"Câu hỏi nhắc tới hàm chưa tìm thấy trong snapshot: {', '.join(unresolved_syms)}.")

    with db.read() as conn:
        if valid_evs:
            ph = ",".join("?" for _ in valid_evs)
            ev_kinds = {
                r["id"]: r["kind"]
                for r in conn.execute(
                    f"SELECT id, kind FROM evidence WHERE snapshot_id = ? AND id IN ({ph})",
                    (snapshot_id, *valid_evs),
                ).fetchall()
            }
        else:
            ev_kinds = {}

    has_code_ev = any(ev_kinds.get(eid) in {"source", "diff"} for eid in valid_evs)
    valid_status = "valid"

    if target_category == "implementation" and not has_code_ev:
        if fallback_source_evidence_ids:
            valid_evs = list(dict.fromkeys([*valid_evs, fallback_source_evidence_ids[0]]))
            notes.append("Bổ sung evidence_id mã nguồn đã xác thực từ ngữ cảnh truy xuất.")
        else:
            valid_status = "insufficient_evidence"
            notes.append("Thiếu bằng chứng mã nguồn hợp lệ trong snapshot cho câu hỏi implementation.")
    elif not valid_evs:
        if target_category == "theory" and fallback_spec_evidence_ids:
            valid_evs = [fallback_spec_evidence_ids[0]]
        elif fallback_source_evidence_ids:
            valid_evs = [fallback_source_evidence_ids[0]]
        elif target_category == "scenario":
            valid_status = "insufficient_evidence"
            notes.append("Thiếu bằng chứng tham chiếu trong snapshot cho câu hỏi scenario.")

    sanitized_draft = draft.model_copy(
        update={
            "topic_id": target_topic_id,
            "category": target_category,
            "strategy": eff_strategy,
            "difficulty": eff_diff,
            "evidence_ids": valid_evs,
        }
    )
    fp = compute_question_fingerprint(target_topic_id, eff_strategy, sanitized_draft.text)
    return ValidatedQuestionResult(
        draft=sanitized_draft,
        valid_evidence_ids=valid_evs,
        fingerprint=fp,
        valid_status=valid_status,
        validation_notes=notes,
        needs_regeneration=needs_regen,
        unresolved_symbols=unresolved_syms,
    )


def validate_evaluation_draft(
    db: Database,
    *,
    snapshot_id: str,
    draft: EvaluationDraft,
    expected_concept_ids: list[str],
    default_skills: list[str],
) -> EvaluationDraft:
    valid_evs = filter_snapshot_evidence_ids(db, snapshot_id, draft.evidence_ids)
    expected_set = set(expected_concept_ids)
    correct_ids = [c for c in dict.fromkeys(draft.correct_concept_ids) if c in expected_set] if expected_set else draft.correct_concept_ids
    missing_ids = [c for c in dict.fromkeys(draft.missing_concept_ids) if c in expected_set and c not in correct_ids] if expected_set else draft.missing_concept_ids
    skills = [s for s in dict.fromkeys(draft.skills_exercised) if s in {"theory", "implementation", "workflow", "scenario"}]
    if not skills:
        skills = list(default_skills)

    cleaned_misconceptions = []
    for m in draft.misconceptions:
        m_evs = filter_snapshot_evidence_ids(db, snapshot_id, m.evidence_ids) or valid_evs[:1]
        cleaned_misconceptions.append(m.model_copy(update={"evidence_ids": m_evs}))

    return draft.model_copy(
        update={
            "correct_concept_ids": correct_ids,
            "missing_concept_ids": missing_ids,
            "misconceptions": cleaned_misconceptions,
            "skills_exercised": skills,
            "evidence_ids": valid_evs,
        }
    )
