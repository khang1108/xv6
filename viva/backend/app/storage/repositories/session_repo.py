"""Repository for sessions, pinned snapshots, mock slots, questions, prompts, attempts, evaluations, hints, and reviews."""

from __future__ import annotations

import json
import uuid
from typing import Any

from app.errors import AppError
from app.knowledge.catalog import TOPICS_BY_ID
from app.learning.policy import MOCK_SLOT_PLAN, compute_allowed_actions
from app.schemas.common import ErrorDetail, OperationView
from app.schemas.learning import (
    LayeredExplanation,
    MockProgress,
    PublicFeedback,
    PublicMisconception,
    PublicQuestion,
    QuestionSnippet,
    RevealedHint,
    ReviewEntry,
    ReviewView,
    SessionView,
    VisibleTurn,
)
from app.storage.db import Database, utc_now_iso
from app.storage.repositories.knowledge_repo import KnowledgeRepository
from app.storage.repositories.operation_repo import OperationRepository


class SessionRepository:
    def __init__(
        self,
        db: Database,
        knowledge_repo: KnowledgeRepository,
        operation_repo: OperationRepository,
    ) -> None:
        self._db = db
        self._krepo = knowledge_repo
        self._op_repo = operation_repo

    def get_session_row_or_404(self, session_id: str) -> dict[str, Any]:
        with self._db.read() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            raise AppError("SESSION_NOT_FOUND", f"Không tìm thấy phiên học '{session_id}'.", http_status=404)
        return dict(row)

    def create_session(
        self,
        *,
        mode: str,
        scope: dict[str, Any],
        policy: dict[str, Any],
        pinned_snapshots: dict[str, str],
        client_action_id: str,
    ) -> str:
        # Check idempotent creation by client_action_id stored in operations
        existing = self._op_repo.find_by_session_action("__create__", client_action_id)
        if existing and existing.get("result_pointer"):
            return existing["result_pointer"]

        session_id = f"sess_{uuid.uuid4().hex[:14]}"
        now = utc_now_iso()
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO sessions (
                  id, mode, scope_json, policy_json, state, state_version,
                  primary_count, current_slot, started_at
                ) VALUES (?, ?, ?, ?, 'ready', 1, 0, ?, ?)
                """,
                (
                    session_id,
                    mode,
                    json.dumps(scope),
                    json.dumps(policy),
                    1 if mode == "mock" else None,
                    now,
                ),
            )
            for lab_id, snap_id in pinned_snapshots.items():
                conn.execute(
                    "INSERT INTO session_snapshots (session_id, lab_id, snapshot_id) VALUES (?, ?, ?)",
                    (session_id, lab_id, snap_id),
                )
            if mode == "mock":
                for ordinal, lab_id, cat in MOCK_SLOT_PLAN:
                    conn.execute(
                        """
                        INSERT INTO mock_slots (id, session_id, ordinal, lab_id, category, status)
                        VALUES (?, ?, ?, ?, ?, 'pending')
                        """,
                        (f"slot_{uuid.uuid4().hex[:12]}", session_id, ordinal, lab_id, cat),
                    )
            # Record create idempotency operation
            conn.execute(
                """
                INSERT INTO operations (
                  id, session_id, action, client_action_id, status, phase, result_pointer, created_at, completed_at
                ) VALUES (?, ?, 'create_session', ?, 'succeeded', 'completed', ?, ?, ?)
                """,
                (f"op_{uuid.uuid4().hex[:16]}", session_id, client_action_id, session_id, now, now),
            )
        return session_id

    def find_created_session_by_client_action(self, client_action_id: str) -> str | None:
        with self._db.read() as conn:
            row = conn.execute(
                "SELECT result_pointer FROM operations WHERE action = 'create_session' AND client_action_id = ?",
                (client_action_id,),
            ).fetchone()
        return row["result_pointer"] if row else None

    def get_pinned_snapshots(self, session_id: str) -> dict[str, str]:
        with self._db.read() as conn:
            rows = conn.execute(
                "SELECT lab_id, snapshot_id FROM session_snapshots WHERE session_id = ? ORDER BY lab_id",
                (session_id,),
            ).fetchall()
        return {r["lab_id"]: r["snapshot_id"] for r in rows}

    def build_session_view(self, session_id: str) -> SessionView:
        sess = self.get_session_row_or_404(session_id)
        pinned = self.get_pinned_snapshots(session_id)
        scope = json.loads(sess["scope_json"] or "{}")
        policy = json.loads(sess["policy_json"] or "{}")
        mode = sess["mode"]
        state = sess["state"]

        with self._db.read() as conn:
            q_row = (
                conn.execute("SELECT * FROM questions WHERE id = ?", (sess["active_question_id"],)).fetchone()
                if sess["active_question_id"]
                else None
            )
            p_row = (
                conn.execute("SELECT * FROM prompts WHERE id = ?", (sess["active_prompt_id"],)).fetchone()
                if sess["active_prompt_id"]
                else None
            )

            active_question: PublicQuestion | None = None
            visible_turns: list[VisibleTurn] = []
            revealed_hints: list[RevealedHint] = []
            feedback: PublicFeedback | None = None
            follow_up_count = 0
            deeper_count = 0
            revealed_hint_levels: list[int] = []
            assistance_active = policy.get("pending_assistance") or {
                "source": False,
                "diff": False,
                "flow": False,
                "hint": False,
                "explain": False,
            }

            if q_row and p_row:
                topic = TOPICS_BY_ID.get(q_row["topic_id"])
                lab_id = topic.lab_id if topic else q_row["topic_id"].split(":")[0]
                snippet = (
                    QuestionSnippet(**json.loads(q_row["snippet_json"]))
                    if q_row["snippet_json"]
                    else None
                )
                active_question = PublicQuestion(
                    id=q_row["id"],
                    prompt_id=p_row["id"],
                    kind=p_row["kind"],
                    lab_id=lab_id,
                    topic_id=q_row["topic_id"],
                    topic_title=topic.title if topic else q_row["topic_id"],
                    category=q_row["category"],
                    strategy=q_row["strategy"],
                    difficulty=q_row["difficulty"],
                    text=p_row["text"],
                    snippet=snippet,
                )

                # Load turns for this primary question
                prompt_rows = conn.execute(
                    "SELECT * FROM prompts WHERE question_id = ? ORDER BY sequence_no ASC",
                    (q_row["id"],),
                ).fetchall()
                for pr in prompt_rows:
                    if pr["kind"] == "follow_up":
                        follow_up_count += 1
                    elif pr["kind"] == "clarification":
                        pass
                    if pr["sequence_no"] > 1 and pr["kind"] == "follow_up" and pr["parent_prompt_id"] is not None:
                        pass

                    att = conn.execute(
                        "SELECT * FROM attempts WHERE prompt_id = ? ORDER BY submitted_at DESC LIMIT 1",
                        (pr["id"],),
                    ).fetchone()
                    ev_row = (
                        conn.execute("SELECT * FROM evaluations WHERE attempt_id = ?", (att["id"],)).fetchone()
                        if att
                        else None
                    )
                    att_assist = json.loads(att["assistance_json"] or "{}") if att else {}
                    used_assist = any(bool(v) for v in att_assist.values())
                    # In active mock viva, hide evaluation verdict & feedback completely!
                    hide_eval = mode == "mock" and state != "completed"
                    visible_turns.append(
                        VisibleTurn(
                            prompt_id=pr["id"],
                            kind=pr["kind"],
                            prompt_text=pr["text"],
                            answer=att["answer"] if att else None,
                            attempt_status=att["status"] if att else None,
                            feedback=None if hide_eval else (ev_row["feedback"] if ev_row else None),
                            evaluation_status=None if hide_eval else (ev_row["result_status"] if ev_row else None),
                            assistance_used=used_assist,
                            created_at=pr["created_at"],
                        )
                    )

                    if mode == "practice":
                        hint_rows = conn.execute(
                            "SELECT * FROM hints WHERE prompt_id = ? ORDER BY level ASC",
                            (pr["id"],),
                        ).fetchall()
                        for hr in hint_rows:
                            revealed_hint_levels.append(int(hr["level"]))
                            ev_ids = json.loads(hr["evidence_ids_json"] or "[]")
                            revealed_hints.append(
                                RevealedHint(
                                    level=hr["level"],
                                    text=hr["text"],
                                    evidence_refs=self._krepo.resolve_source_refs(q_row["snapshot_id"], ev_ids),
                                    shown_at=hr["shown_at"],
                                )
                            )

                # Latest feedback when allowed (never during active mock!)
                if mode == "practice" and state in {"awaiting_answer", "review", "completed"}:
                    latest_ev = conn.execute(
                        """
                        SELECT e.*
                        FROM evaluations e
                        JOIN attempts a ON a.id = e.attempt_id
                        JOIN prompts p ON p.id = a.prompt_id
                        WHERE p.question_id = ?
                        ORDER BY e.created_at DESC
                        LIMIT 1
                        """,
                        (q_row["id"],),
                    ).fetchone()
                    if latest_ev:
                        ev_ids = json.loads(latest_ev["evidence_ids_json"] or "[]")
                        show_refs = state in {"review", "completed"}
                        misc_items = []
                        for m in json.loads(latest_ev["misconceptions_json"] or "[]"):
                            m_refs = (
                                self._krepo.resolve_source_refs(q_row["snapshot_id"], m.get("evidence_ids", []))
                                if show_refs
                                else []
                            )
                            misc_items.append(
                                PublicMisconception(
                                    claim=m.get("claim", ""),
                                    correction=m.get("correction", ""),
                                    evidence_refs=m_refs,
                                )
                            )
                        feedback = PublicFeedback(
                            status=latest_ev["result_status"],
                            feedback=latest_ev["feedback"],
                            correct_concept_ids=json.loads(latest_ev["correct_concepts_json"] or "[]"),
                            missing_concept_ids=json.loads(latest_ev["missing_concepts_json"] or "[]"),
                            misconceptions=misc_items,
                            suggested_action=latest_ev["suggested_action"],
                            confidence_note=latest_ev["confidence_note"],
                            evidence_refs=self._krepo.resolve_source_refs(q_row["snapshot_id"], ev_ids) if show_refs else [],
                            spec_refs=self._krepo.resolve_spec_refs(q_row["snapshot_id"], ev_ids) if show_refs else [],
                        )

            deeper_count = int(policy.get("question_deeper_count", 0))
            mock_progress: MockProgress | None = None
            if mode == "mock":
                slots = conn.execute(
                    "SELECT lab_id, status FROM mock_slots WHERE session_id = ? ORDER BY ordinal",
                    (session_id,),
                ).fetchall()
                per_lab: dict[str, dict[str, int]] = {
                    lid: {"done": 0, "skipped": 0, "total": 3} for lid in ("lab01", "lab02", "lab03")
                }
                for s in slots:
                    if s["status"] == "answered":
                        per_lab[s["lab_id"]]["done"] += 1
                    elif s["status"] == "skipped":
                        per_lab[s["lab_id"]]["done"] += 1
                        per_lab[s["lab_id"]]["skipped"] += 1
                mock_progress = MockProgress(
                    current_slot=int(sess["current_slot"] or 1),
                    total_slots=9,
                    per_lab=per_lab,
                    neutral_confirmation=policy.get("mock_neutral_message"),
                )

        active_op: OperationView | None = None
        if sess["active_operation_id"]:
            active_op = self._op_repo.get(sess["active_operation_id"])
            if active_op and active_op.status != "pending":
                active_op = None

        last_error = (
            ErrorDetail(**json.loads(sess["last_error_json"]))
            if sess["last_error_json"]
            else None
        )
        allowed_actions = compute_allowed_actions(
            mode=mode,
            state=state,
            revealed_hint_levels=revealed_hint_levels,
            follow_up_count=follow_up_count,
            deeper_count=deeper_count,
            has_active_question=active_question is not None,
        )
        review_available = (mode == "practice" and state in {"review", "completed"}) or (
            mode == "mock" and state == "completed"
        )

        return SessionView(
            id=sess["id"],
            mode=mode,
            state=state,
            state_version=sess["state_version"],
            pinned_snapshots=pinned,
            scope=scope,
            active_question=active_question,
            allowed_actions=allowed_actions,
            primary_count=sess["primary_count"],
            follow_up_count=follow_up_count,
            deeper_count=deeper_count,
            assistance_active=assistance_active,
            mock_progress=mock_progress,
            visible_turns=visible_turns,
            revealed_hints=revealed_hints,
            feedback=feedback,
            review_available=review_available,
            last_error=last_error,
            active_operation=active_op,
            completion_reason=sess["completion_reason"],
        )

    def build_review_view(self, session_id: str) -> ReviewView:
        sess = self.get_session_row_or_404(session_id)
        if sess["mode"] == "mock" and sess["state"] != "completed":
            raise AppError(
                "REVIEW_LOCKED_IN_MOCK",
                "Không thể xem đáp án và nhận xét khi phiên Mock Viva chưa kết thúc.",
                http_status=409,
            )

        with self._db.read() as conn:
            q_rows = conn.execute(
                "SELECT * FROM questions WHERE session_id = ? ORDER BY created_at ASC",
                (session_id,),
            ).fetchall()
            slots = conn.execute(
                "SELECT * FROM mock_slots WHERE session_id = ? ORDER BY ordinal ASC",
                (session_id,),
            ).fetchall()
            slot_by_qid = {s["question_id"]: dict(s) for s in slots if s["question_id"]}

            entries: list[ReviewEntry] = []
            understood: list[str] = []
            missing: list[str] = []
            weak_topics: set[str] = set()

            for q in q_rows:
                topic = TOPICS_BY_ID.get(q["topic_id"])
                lab_id = topic.lab_id if topic else q["topic_id"].split(":")[0]
                expected_concepts = json.loads(q["expected_concepts_json"] or "[]")
                concept_desc_map = {c["id"]: c["description"] for c in expected_concepts if "id" in c}

                prompt_rows = conn.execute(
                    "SELECT * FROM prompts WHERE question_id = ? ORDER BY sequence_no ASC",
                    (q["id"],),
                ).fetchall()
                turns: list[VisibleTurn] = []
                latest_eval_fb: PublicFeedback | None = None
                for pr in prompt_rows:
                    att = conn.execute(
                        "SELECT * FROM attempts WHERE prompt_id = ? ORDER BY submitted_at DESC LIMIT 1",
                        (pr["id"],),
                    ).fetchone()
                    ev = (
                        conn.execute("SELECT * FROM evaluations WHERE attempt_id = ?", (att["id"],)).fetchone()
                        if att
                        else None
                    )
                    att_assist = json.loads(att["assistance_json"] or "{}") if att else {}
                    turns.append(
                        VisibleTurn(
                            prompt_id=pr["id"],
                            kind=pr["kind"],
                            prompt_text=pr["text"],
                            answer=att["answer"] if att else None,
                            attempt_status=att["status"] if att else None,
                            feedback=ev["feedback"] if ev else None,
                            evaluation_status=ev["result_status"] if ev else None,
                            assistance_used=any(bool(v) for v in att_assist.values()),
                            created_at=pr["created_at"],
                        )
                    )
                    if ev:
                        ev_ids = json.loads(ev["evidence_ids_json"] or "[]")
                        for cid in json.loads(ev["correct_concepts_json"] or "[]"):
                            desc = concept_desc_map.get(cid, cid)
                            if desc not in understood:
                                understood.append(desc)
                        for cid in json.loads(ev["missing_concepts_json"] or "[]"):
                            desc = concept_desc_map.get(cid, cid)
                            if desc not in missing:
                                missing.append(desc)
                        if ev["result_status"] in {"partial", "incorrect", "unclear"}:
                            weak_topics.add(q["topic_id"])

                        misc_items = [
                            PublicMisconception(
                                claim=m.get("claim", ""),
                                correction=m.get("correction", ""),
                                evidence_refs=self._krepo.resolve_source_refs(q["snapshot_id"], m.get("evidence_ids", [])),
                            )
                            for m in json.loads(ev["misconceptions_json"] or "[]")
                        ]
                        latest_eval_fb = PublicFeedback(
                            status=ev["result_status"],
                            feedback=ev["feedback"],
                            correct_concept_ids=json.loads(ev["correct_concepts_json"] or "[]"),
                            missing_concept_ids=json.loads(ev["missing_concepts_json"] or "[]"),
                            misconceptions=misc_items,
                            suggested_action=ev["suggested_action"],
                            confidence_note=ev["confidence_note"],
                            evidence_refs=self._krepo.resolve_source_refs(q["snapshot_id"], ev_ids),
                            spec_refs=self._krepo.resolve_spec_refs(q["snapshot_id"], ev_ids),
                        )

                rev_row = conn.execute(
                    "SELECT * FROM reviews WHERE question_id = ? ORDER BY created_at DESC LIMIT 1",
                    (q["id"],),
                ).fetchone()
                explanation = None
                graph = None
                if rev_row and rev_row["explanation_json"]:
                    exp_data = json.loads(rev_row["explanation_json"])
                    exp_ev_ids = exp_data.pop("evidence_ids", [])
                    explanation = LayeredExplanation(
                        **exp_data,
                        source_refs=self._krepo.resolve_source_refs(q["snapshot_id"], exp_ev_ids),
                        spec_refs=self._krepo.resolve_spec_refs(q["snapshot_id"], exp_ev_ids),
                    )
                if rev_row and rev_row["graph_json"]:
                    from app.schemas.knowledge import WorkflowResponse
                    graph = WorkflowResponse(**json.loads(rev_row["graph_json"]))

                q_ev_ids = json.loads(q["evidence_ids_json"] or "[]")
                slot_info = slot_by_qid.get(q["id"])
                if slot_info and slot_info["status"] == "skipped":
                    weak_topics.add(q["topic_id"])

                entries.append(
                    ReviewEntry(
                        question_id=q["id"],
                        mock_slot=q["mock_slot"],
                        lab_id=lab_id,
                        topic_id=q["topic_id"],
                        topic_title=topic.title if topic else q["topic_id"],
                        snapshot_id=q["snapshot_id"],
                        category=q["category"],
                        strategy=q["strategy"],
                        difficulty=q["difficulty"],
                        question_text=q["text"],
                        objective=q["objective"],
                        valid_status=q["valid_status"],
                        reference_answer=q["reference_answer"],
                        expected_concepts=expected_concepts,
                        turns=turns,
                        evaluation=latest_eval_fb,
                        explanation=explanation,
                        graph=graph,
                        source_refs=self._krepo.resolve_source_refs(q["snapshot_id"], q_ev_ids),
                        spec_refs=self._krepo.resolve_spec_refs(q["snapshot_id"], q_ev_ids),
                        slot_status=slot_info["status"] if slot_info else None,
                    )
                )

            # Include skipped mock slots without a generated question? (skipped slots always generated a question first, but handle gracefully)
            for s in slots:
                if s["status"] == "skipped" and s["question_id"] is None:
                    # find any topic for that lab
                    t_any = next((t.id for t in TOPICS_BY_ID.values() if t.lab_id == s["lab_id"]), None)
                    if t_any:
                        weak_topics.add(t_any)

        recs = []
        if weak_topics:
            names = [TOPICS_BY_ID[tid].slug for tid in sorted(weak_topics) if tid in TOPICS_BY_ID]
            recs.append(f"Nên luyện tập lại các chủ đề còn lỗ hổng hoặc đã bỏ qua: {', '.join(names)}.")
        else:
            recs.append("Kết quả rất tốt! Bạn có thể tiếp tục thử mức độ advanced hoặc bài mới.")

        return ReviewView(
            session_id=session_id,
            mode=sess["mode"],
            completion_reason=sess["completion_reason"],
            entries=entries,
            understood_concepts=understood,
            missing_concepts=missing,
            weak_topic_ids=sorted(weak_topics),
            recommendations=recs,
        )
