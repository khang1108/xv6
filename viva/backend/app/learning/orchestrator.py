"""Learning Orchestrator: manages session lifecycle, state machine transitions, and async LLM tasks."""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from typing import Any

from fastapi import Request

from app.config import AppConfig, CredentialStore
from app.errors import AppError
from app.knowledge.catalog import TOPICS_BY_ID
from app.knowledge.retriever import ContextBuilder, SnapshotToolExecutor
from app.learning.mastery import rebuild_mastery
from app.learning.mermaid_compiler import compile_validated_workflow
from app.learning.policy import CATEGORY_STRATEGIES, compute_allowed_actions
from app.learning.selector import TargetSelector
from app.learning.validator import (
    filter_snapshot_evidence_ids,
    validate_evaluation_draft,
    validate_question_draft,
)
from app.llm.capabilities import build_provider_from_settings
from app.llm.gateway import LLMProvider
from app.llm.structured_runner import PROMPT_VERSION, run_structured_task
from app.schemas.common import ErrorDetail, OperationView
from app.schemas.knowledge import WorkflowResponse
from app.schemas.learning import (
    AnswerRequest,
    AssistanceRequest,
    CreateSessionRequest,
    DeeperRequest,
    RetryRequest,
    SessionView,
    SessionWorkflowRequest,
)
from app.schemas.llm_outputs import (
    EvaluationDraft,
    ExplanationDraft,
    FollowUpDraft,
    HintDraft,
    QuestionDraft,
    WorkflowGraphDraft,
)
from app.storage.db import Database, utc_now_iso
from app.storage.repositories.knowledge_repo import KnowledgeRepository
from app.storage.repositories.operation_repo import OperationRepository
from app.storage.repositories.session_repo import SessionRepository
from app.storage.repositories.settings_repo import SettingsRepository


def _hash_payload(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:24]


class LearningOrchestrator:
    def __init__(
        self,
        *,
        db: Database,
        cfg: AppConfig,
        creds: CredentialStore,
        settings_repo: SettingsRepository,
        krepo: KnowledgeRepository,
        op_repo: OperationRepository,
        srepo: SessionRepository,
        provider_override: LLMProvider | None = None,
    ) -> None:
        self._db = db
        self._cfg = cfg
        self._creds = creds
        self._settings_repo = settings_repo
        self._krepo = krepo
        self._op_repo = op_repo
        self._srepo = srepo
        self._provider_override = provider_override
        self._context_builder = ContextBuilder(db, cfg, krepo)
        self._selector = TargetSelector(db, krepo)

    def _get_provider_and_caps(self) -> tuple[LLMProvider, str, str]:
        raw = self._settings_repo.get_raw_config()
        so_override = raw.get("structured_output_override", "auto")
        tc_override = raw.get("tool_calling_override", "auto")
        so_eff = raw.get("structured_output", "unknown") if so_override == "auto" else so_override
        tc_eff = raw.get("tool_calling", "unknown") if tc_override == "auto" else tc_override
        if self._provider_override is not None:
            return self._provider_override, so_eff, tc_eff
        provider, _ = build_provider_from_settings(self._cfg, self._creds, self._settings_repo)
        return provider, so_eff, tc_eff

    # ------------------------------------------------------------------
    # Synchronous session endpoints (create, assistance, skip, end)
    # ------------------------------------------------------------------
    def create_session(self, req: CreateSessionRequest) -> SessionView:
        existing_id = self._srepo.find_created_session_by_client_action(req.client_action_id)
        if existing_id:
            return self._srepo.build_session_view(existing_id)

        labs = self._krepo.list_labs()
        lab_map = {l.id: l for l in labs}

        if req.mode == "mock":
            # Mock requires ALL 3 labs active & ready with implementation evidence for every category
            for lid in ("lab01", "lab02", "lab03"):
                lab = lab_map.get(lid)
                if not lab or lab.readiness != "ready" or not lab.active_snapshot:
                    raise AppError(
                        "MOCK_LABS_NOT_READY",
                        f"Mock Viva yêu cầu cả 3 lab đều sẵn sàng (ready). Hiện tại {lid} chưa sẵn sàng.",
                        http_status=422,
                    )
                topics = self._krepo.list_topics(lid, snapshot_id=lab.active_snapshot.id)
                for cat in ("theory", "implementation", "scenario"):
                    if not any(cat in t.eligible_categories for t in topics):
                        raise AppError(
                            "MOCK_LABS_NOT_READY",
                            f"Lab {lid} thiếu bằng chứng hợp lệ cho nhóm câu {cat}.",
                            http_status=422,
                        )
            pinned = {lid: lab_map[lid].active_snapshot.id for lid in ("lab01", "lab02", "lab03")}  # type: ignore[union-attr]
            scope = {"lab_ids": ["lab01", "lab02", "lab03"], "topic_ids": []}
        else:
            pinned = {}
            requested_labs = req.scope.lab_ids or ["lab01", "lab02", "lab03"]
            for lid in requested_labs:
                lab = lab_map.get(lid)
                if lab and lab.active_snapshot and lab.readiness in {"ready", "partial"}:
                    topics = self._krepo.list_topics(lid, snapshot_id=lab.active_snapshot.id)
                    if req.scope.topic_ids:
                        topics = [t for t in topics if t.id in req.scope.topic_ids]
                    if any(len(t.eligible_categories) > 0 for t in topics):
                        pinned[lid] = lab.active_snapshot.id
            if not pinned:
                raise AppError(
                    "NO_ELIGIBLE_LABS",
                    "Chưa có lab nào phù hợp để luyện tập. Hãy import dữ liệu lab trong Knowledge.",
                    http_status=422,
                )
            scope = req.scope.model_dump(mode="json")

        # Validate provider readiness early so user gets crisp setup message before starting
        self._get_provider_and_caps()

        policy = {
            "strategy": req.strategy,
            "difficulty": req.difficulty,
            "pending_assistance": {
                "source": False,
                "diff": False,
                "flow": False,
                "hint": False,
                "explain": False,
            },
            "question_deeper_count": 0,
        }
        sess_id = self._srepo.create_session(
            mode=req.mode,
            scope=scope,
            policy=policy,
            pinned_snapshots=pinned,
            client_action_id=req.client_action_id,
        )
        return self._srepo.build_session_view(sess_id)

    def record_assistance(self, session_id: str, req: AssistanceRequest) -> SessionView:
        req_hash = _hash_payload({"action": "assistance", "kind": req.kind})
        existing_op = self._op_repo.find_by_session_action(session_id, req.client_action_id)
        if existing_op:
            if existing_op["request_hash"] != req_hash:
                raise AppError("IDEMPOTENCY_MISMATCH", "client_action_id trùng nhưng khác nội dung.", http_status=409)
            return self._srepo.build_session_view(session_id)

        with self._db.transaction() as conn:
            sess = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if not sess:
                raise AppError("SESSION_NOT_FOUND", "Không tìm thấy phiên học.", http_status=404)
            if sess["mode"] == "mock":
                raise AppError("FORBIDDEN_IN_MOCK", "Không được mở tài liệu hỗ trợ khi đang thi Mock Viva.", http_status=409)
            if sess["state_version"] != req.expected_state_version:
                raise AppError("STALE_STATE_VERSION", "Trạng thái phiên đã thay đổi, vui lòng tải lại.", http_status=409)
            if sess["state"] != "awaiting_answer":
                raise AppError("ILLEGAL_STATE", "Chỉ ghi nhận hỗ trợ trước khi nộp câu trả lời.", http_status=409)

            policy = json.loads(sess["policy_json"] or "{}")
            pa = policy.setdefault("pending_assistance", {})
            pa[req.kind] = True
            now = utc_now_iso()
            conn.execute(
                "UPDATE sessions SET policy_json = ?, state_version = state_version + 1 WHERE id = ?",
                (json.dumps(policy), session_id),
            )
            conn.execute(
                """
                INSERT INTO operations (id, session_id, action, client_action_id, request_hash, state_version, status, phase, created_at, completed_at)
                VALUES (?, ?, 'assistance', ?, ?, ?, 'succeeded', 'completed', ?, ?)
                """,
                (f"op_{uuid.uuid4().hex[:16]}", session_id, req.client_action_id, req_hash, req.expected_state_version, now, now),
            )
        return self._srepo.build_session_view(session_id)

    def skip_current(self, session_id: str, client_action_id: str, expected_state_version: int) -> SessionView:
        req_hash = _hash_payload({"action": "skip"})
        existing_op = self._op_repo.find_by_session_action(session_id, client_action_id)
        if existing_op:
            if existing_op["request_hash"] != req_hash:
                raise AppError("IDEMPOTENCY_MISMATCH", "client_action_id trùng nhưng khác nội dung.", http_status=409)
            return self._srepo.build_session_view(session_id)

        with self._db.transaction() as conn:
            sess = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if not sess:
                raise AppError("SESSION_NOT_FOUND", "Không tìm thấy phiên học.", http_status=404)
            if sess["state_version"] != expected_state_version:
                raise AppError("STALE_STATE_VERSION", "Phiên đã thay đổi phiên bản trạng thái.", http_status=409)
            if sess["state"] != "awaiting_answer" or not sess["active_prompt_id"]:
                raise AppError("ILLEGAL_STATE", "Không có câu hỏi đang chờ trả lời để bỏ qua.", http_status=409)

            now = utc_now_iso()
            att_id = f"att_{uuid.uuid4().hex[:14]}"
            conn.execute(
                """
                INSERT INTO attempts (id, prompt_id, session_id, answer, status, assistance_json, submitted_at, client_action_id)
                VALUES (?, ?, ?, '', 'skipped', '{}', ?, ?)
                """,
                (att_id, sess["active_prompt_id"], session_id, now, client_action_id),
            )
            policy = json.loads(sess["policy_json"] or "{}")
            if sess["mode"] == "mock":
                cur_slot = int(sess["current_slot"] or 1)
                conn.execute(
                    "UPDATE mock_slots SET status = 'skipped' WHERE session_id = ? AND ordinal = ?",
                    (session_id, cur_slot),
                )
                policy["mock_neutral_message"] = f"Đã bỏ qua câu {cur_slot}/9."
                if cur_slot >= 9:
                    conn.execute(
                        """
                        UPDATE sessions
                        SET state = 'completed', state_version = state_version + 1,
                            active_question_id = NULL, active_prompt_id = NULL,
                            policy_json = ?, ended_at = ?, completion_reason = 'completed'
                        WHERE id = ?
                        """,
                        (json.dumps(policy), now, session_id),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE sessions
                        SET state = 'ready', state_version = state_version + 1,
                            current_slot = ?, active_question_id = NULL, active_prompt_id = NULL,
                            policy_json = ?
                        WHERE id = ?
                        """,
                        (cur_slot + 1, json.dumps(policy), session_id),
                    )
            else:
                conn.execute(
                    "UPDATE sessions SET state = 'review', state_version = state_version + 1 WHERE id = ?",
                    (session_id,),
                )
            conn.execute(
                """
                INSERT INTO operations (id, session_id, action, client_action_id, request_hash, state_version, status, phase, created_at, completed_at)
                VALUES (?, ?, 'skip', ?, ?, ?, 'succeeded', 'completed', ?, ?)
                """,
                (f"op_{uuid.uuid4().hex[:16]}", session_id, client_action_id, req_hash, expected_state_version, now, now),
            )
        return self._srepo.build_session_view(session_id)

    def end_session(self, session_id: str, client_action_id: str, expected_state_version: int) -> SessionView:
        req_hash = _hash_payload({"action": "end"})
        existing_op = self._op_repo.find_by_session_action(session_id, client_action_id)
        if existing_op:
            if existing_op["request_hash"] != req_hash:
                raise AppError("IDEMPOTENCY_MISMATCH", "client_action_id trùng nhưng khác nội dung.", http_status=409)
            return self._srepo.build_session_view(session_id)

        with self._db.transaction() as conn:
            sess = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if not sess:
                raise AppError("SESSION_NOT_FOUND", "Không tìm thấy phiên học.", http_status=404)
            if sess["state"] == "completed":
                return self._srepo.build_session_view(session_id)
            if sess["state_version"] != expected_state_version:
                raise AppError("STALE_STATE_VERSION", "Phiên đã thay đổi phiên bản trạng thái.", http_status=409)

            now = utc_now_iso()
            if sess["active_operation_id"]:
                conn.execute(
                    "UPDATE operations SET status = 'canceled', phase = 'canceled', completed_at = ? WHERE id = ? AND status = 'pending'",
                    (now, sess["active_operation_id"]),
                )

            reason = "completed"
            if sess["mode"] == "mock":
                pending_slots = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM mock_slots WHERE session_id = ? AND status = 'pending'",
                    (session_id,),
                ).fetchone()["cnt"]
                if pending_slots > 0:
                    reason = "incomplete"

            conn.execute(
                """
                UPDATE sessions
                SET state = 'completed',
                    state_version = state_version + 1,
                    active_operation_id = NULL,
                    active_question_id = NULL,
                    active_prompt_id = NULL,
                    ended_at = ?,
                    completion_reason = ?
                WHERE id = ?
                """,
                (now, reason, session_id),
            )
            conn.execute(
                """
                INSERT INTO operations (id, session_id, action, client_action_id, request_hash, state_version, status, phase, created_at, completed_at)
                VALUES (?, ?, 'end', ?, ?, ?, 'succeeded', 'completed', ?, ?)
                """,
                (f"op_{uuid.uuid4().hex[:16]}", session_id, client_action_id, req_hash, expected_state_version, now, now),
            )
        return self._srepo.build_session_view(session_id)

    # ------------------------------------------------------------------
    # Asynchronous state-changing operations (202 Accepted + OperationView)
    # ------------------------------------------------------------------
    def _spawn_task(self, request: Request, coro) -> None:
        task = asyncio.create_task(coro)
        request.app.state.background_tasks.add(task)
        task.add_done_callback(request.app.state.background_tasks.discard)

    def _prepare_async_op(
        self,
        *,
        session_id: str,
        action: str,
        client_action_id: str,
        expected_state_version: int,
        payload_for_hash: dict[str, Any],
        allowed_states: tuple[str, ...],
        next_state: str,
        initial_phase: str,
        disallow_in_mock: bool = False,
        extra_tx_fn=None,
        retry_count: int = 0,
    ) -> tuple[OperationView, dict[str, Any]]:
        req_hash = _hash_payload({"action": action, **payload_for_hash})
        existing_op = self._op_repo.find_by_session_action(session_id, client_action_id)
        if existing_op:
            if existing_op["request_hash"] != req_hash:
                raise AppError(
                    "IDEMPOTENCY_MISMATCH",
                    "client_action_id đã tồn tại với nội dung yêu cầu khác.",
                    http_status=409,
                )
            view = self._op_repo.get(existing_op["id"])
            assert view is not None
            return view, {"idempotent_hit": True}

        op_id = f"op_{uuid.uuid4().hex[:16]}"
        now = utc_now_iso()
        ctx_bag: dict[str, Any] = {"idempotent_hit": False}

        with self._db.transaction() as conn:
            sess = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if not sess:
                raise AppError("SESSION_NOT_FOUND", "Không tìm thấy phiên học.", http_status=404)
            if disallow_in_mock and sess["mode"] == "mock":
                raise AppError("FORBIDDEN_IN_MOCK", "Thao tác này bị khóa trong lúc thi Mock Viva.", http_status=409)
            if sess["state_version"] != expected_state_version:
                raise AppError("STALE_STATE_VERSION", "Trạng thái phiên đã thay đổi, vui lòng tải lại.", http_status=409)
            if sess["active_operation_id"]:
                in_flight = conn.execute(
                    "SELECT status FROM operations WHERE id = ?", (sess["active_operation_id"],)
                ).fetchone()
                if in_flight and in_flight["status"] == "pending":
                    raise AppError("OPERATION_IN_PROGRESS", "Phiên đang xử lý một tác vụ khác.", http_status=409)
            if sess["state"] not in allowed_states:
                raise AppError(
                    "ILLEGAL_STATE",
                    f"Không thể thực hiện '{action}' khi phiên đang ở trạng thái '{sess['state']}'.",
                    http_status=409,
                )

            if extra_tx_fn is not None:
                extra_tx_fn(conn, dict(sess), op_id, now, ctx_bag)

            conn.execute(
                """
                INSERT INTO operations (
                  id, session_id, action, client_action_id, request_hash,
                  state_version, status, phase, retry_count, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
                """,
                (
                    op_id,
                    session_id,
                    action,
                    client_action_id,
                    req_hash,
                    expected_state_version,
                    initial_phase,
                    retry_count,
                    now,
                ),
            )
            conn.execute(
                """
                UPDATE sessions
                SET state = ?, state_version = state_version + 1, active_operation_id = ?, last_error_json = NULL
                WHERE id = ?
                """,
                (next_state, op_id, session_id),
            )

        op_view = self._op_repo.get(op_id)
        assert op_view is not None
        return op_view, ctx_bag

    def _fail_session_operation(self, session_id: str, op_id: str, err: ErrorDetail) -> None:
        now = utc_now_iso()
        err_bound = err.model_copy(update={"operation_id": op_id})
        with self._db.transaction() as conn:
            op = conn.execute("SELECT status FROM operations WHERE id = ?", (op_id,)).fetchone()
            if not op or op["status"] != "pending":
                return
            conn.execute(
                "UPDATE operations SET status = 'failed', phase = 'failed', error_json = ?, completed_at = ? WHERE id = ?",
                (err_bound.model_dump_json(), now, op_id),
            )
            conn.execute(
                """
                UPDATE sessions
                SET state = CASE WHEN state = 'completed' THEN 'completed' ELSE 'error' END,
                    state_version = state_version + 1,
                    active_operation_id = NULL,
                    last_error_json = ?
                WHERE id = ? AND active_operation_id = ?
                """,
                (err_bound.model_dump_json(), session_id, op_id),
            )

    def _succeed_session_operation(self, session_id: str, op_id: str) -> None:
        view = self._srepo.build_session_view(session_id)
        self._op_repo.complete_success(
            op_id,
            result={"session": view.model_dump(mode="json")},
            result_pointer=f"/api/v1/sessions/{session_id}",
            phase="completed",
        )

    # ---- NEXT QUESTION ----
    def start_next_question(
        self,
        request: Request,
        session_id: str,
        *,
        client_action_id: str,
        expected_state_version: int,
    ) -> OperationView:
        # Check provider configured upfront
        self._get_provider_and_caps()
        op_view, bag = self._prepare_async_op(
            session_id=session_id,
            action="next",
            client_action_id=client_action_id,
            expected_state_version=expected_state_version,
            payload_for_hash={},
            allowed_states=("ready", "review"),
            next_state="generating",
            initial_phase="selecting_target",
        )
        if not bag["idempotent_hit"]:
            self._spawn_task(request, self._exec_next_question(session_id, op_view.id))
        return op_view

    async def _exec_next_question(self, session_id: str, op_id: str) -> None:
        try:
            provider, so_cap, tc_cap = self._get_provider_and_caps()
            sess = self._srepo.get_session_row_or_404(session_id)
            pinned = self._srepo.get_pinned_snapshots(session_id)
            scope = json.loads(sess["scope_json"] or "{}")
            policy = json.loads(sess["policy_json"] or "{}")

            self._op_repo.update_phase(op_id, "retrieving_context")
            if sess["mode"] == "mock":
                cur_slot = int(sess["current_slot"] or 1)
                with self._db.read() as conn:
                    slot = conn.execute(
                        "SELECT * FROM mock_slots WHERE session_id = ? AND ordinal = ?",
                        (session_id, cur_slot),
                    ).fetchone()
                if not slot:
                    raise AppError("MOCK_SLOT_NOT_FOUND", "Không tìm thấy slot Mock Viva.", http_status=409)
                target = self._selector.select_mock_slot_target(
                    session_id=session_id,
                    pinned_snapshots=pinned,
                    lab_id=slot["lab_id"],
                    category=slot["category"],
                )
                mock_slot_num: int | None = cur_slot
            else:
                target = self._selector.select_practice_target(
                    session_id=session_id,
                    pinned_snapshots=pinned,
                    scope=scope,
                    strategy_mode=policy.get("strategy", "adaptive"),
                    difficulty_pref=policy.get("difficulty", "auto"),
                )
                mock_slot_num = None

            ctx = self._context_builder.build_context(
                lab_id=target.lab_id,
                snapshot_id=target.snapshot_id,
                topic_id=target.topic_id,
                category=target.category,
                strategy=target.strategy,
                recent_questions=target.recent_questions,
            )

            tool_exec = SnapshotToolExecutor(
                self._db, self._cfg, self._krepo, lab_id=target.lab_id, snapshot_id=target.snapshot_id
            )
            variant_seed = sess["primary_count"] + 1
            user_payload = (
                f"TASK: question_generation\n"
                f"TOPIC_ID: {target.topic_id}\n"
                f"CATEGORY: {target.category}\n"
                f"STRATEGY: {target.strategy}\n"
                f"DIFFICULTY: {target.difficulty}\n"
                f"VARIANT_SEED: {variant_seed}\n\n"
                f"RETRIEVED_CONTEXT:\n{ctx.rendered_text}"
            )

            self._op_repo.update_phase(op_id, "generating_question")
            draft, meta = await run_structured_task(
                provider=provider,
                cfg=self._cfg,
                template_name="question_generation",
                user_payload=user_payload,
                schema_cls=QuestionDraft,
                structured_output_supported=so_cap,
                tool_calling_supported=tc_cap,
                tool_executor=tool_exec,
            )

            validated = validate_question_draft(
                self._db,
                snapshot_id=target.snapshot_id,
                target_topic_id=target.topic_id,
                target_category=target.category,
                target_strategy=target.strategy,
                target_difficulty=target.difficulty,
                draft=draft,
                fallback_source_evidence_ids=ctx.source_evidence_ids,
                fallback_spec_evidence_ids=ctx.spec_evidence_ids,
            )

            # Bounded 1 regeneration if model hallucinated symbols or invalid evidence IDs
            if validated.needs_regeneration:
                expanded_ctx = self._context_builder.build_context(
                    lab_id=target.lab_id,
                    snapshot_id=target.snapshot_id,
                    topic_id=target.topic_id,
                    category=target.category,
                    strategy=target.strategy,
                    recent_questions=target.recent_questions,
                    extra_budget_multiplier=1.4,
                )
                repair_note = " ".join(validated.validation_notes)
                regen_payload = (
                    f"TASK: question_generation\n"
                    f"TOPIC_ID: {target.topic_id}\n"
                    f"CATEGORY: {target.category}\n"
                    f"STRATEGY: {target.strategy}\n"
                    f"DIFFICULTY: {target.difficulty}\n"
                    f"VARIANT_SEED: {variant_seed}\n"
                    f"VALIDATION_CORRECTION: Previous draft failed verification ({repair_note}). "
                    f"Cite ONLY verified evidence IDs and symbol names present in RETRIEVED_CONTEXT.\n\n"
                    f"RETRIEVED_CONTEXT:\n{expanded_ctx.rendered_text}"
                )
                draft2, meta2 = await run_structured_task(
                    provider=provider,
                    cfg=self._cfg,
                    template_name="question_generation",
                    user_payload=regen_payload,
                    schema_cls=QuestionDraft,
                    structured_output_supported=so_cap,
                    tool_calling_supported=tc_cap,
                    tool_executor=tool_exec,
                )
                validated2 = validate_question_draft(
                    self._db,
                    snapshot_id=target.snapshot_id,
                    target_topic_id=target.topic_id,
                    target_category=target.category,
                    target_strategy=target.strategy,
                    target_difficulty=target.difficulty,
                    draft=draft2,
                    fallback_source_evidence_ids=expanded_ctx.source_evidence_ids,
                    fallback_spec_evidence_ids=expanded_ctx.spec_evidence_ids,
                )
                if validated2.needs_regeneration:
                    # Explicit insufficient_evidence state instead of accepting bogus symbols
                    validated2.valid_status = "insufficient_evidence"
                    validated2.draft = validated2.draft.model_copy(
                        update={
                            "assumptions": [
                                *validated2.draft.assumptions,
                                *validated2.validation_notes,
                            ]
                        }
                    )
                validated = validated2
                meta = meta2

            # Attach an explicit read-only code snippet ONLY for code_explanation/code_location/tracing when explicitly safe (never leak answer)
            snippet_json = None
            if target.strategy in {"code_explanation", "execution_tracing"} and validated.valid_evidence_ids:
                refs = self._krepo.resolve_source_refs(target.snapshot_id, validated.valid_evidence_ids)
                if refs:
                    r0 = refs[0]
                    try:
                        src = self._krepo.get_source(
                            target.lab_id,
                            r0.path,
                            snapshot_id=target.snapshot_id,
                            side=r0.side,
                            start_line=r0.start_line,
                            end_line=min(r0.end_line, r0.start_line + 24),
                        )
                        snippet_json = json.dumps(
                            {
                                "path": src.path,
                                "side": src.side,
                                "start_line": src.start_line,
                                "end_line": src.end_line,
                                "code": "\n".join(f"{l.line_no}: {l.text}" for l in src.lines),
                            }
                        )
                    except AppError:
                        snippet_json = None

            q_id = f"q_{uuid.uuid4().hex[:14]}"
            p_id = f"p_{uuid.uuid4().hex[:14]}"
            now = utc_now_iso()

            with self._db.transaction() as conn:
                op_row = conn.execute("SELECT status FROM operations WHERE id = ?", (op_id,)).fetchone()
                sess_row = conn.execute("SELECT state, active_operation_id, policy_json FROM sessions WHERE id = ?", (session_id,)).fetchone()
                if not op_row or op_row["status"] != "pending" or not sess_row or sess_row["active_operation_id"] != op_id:
                    return

                conn.execute(
                    """
                    INSERT INTO questions (
                      id, session_id, topic_id, snapshot_id, mock_slot, category, strategy, difficulty,
                      text, objective, expected_concepts_json, reference_answer, misconceptions_json,
                      evidence_ids_json, assumptions_json, snippet_json, fingerprint, model_id,
                      prompt_version, valid_status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        q_id,
                        session_id,
                        target.topic_id,
                        target.snapshot_id,
                        mock_slot_num,
                        target.category,
                        validated.draft.strategy,
                        validated.draft.difficulty,
                        validated.draft.text,
                        validated.draft.objective,
                        json.dumps([c.model_dump() for c in validated.draft.expected_concepts], ensure_ascii=False),
                        validated.draft.reference_answer,
                        json.dumps(validated.draft.possible_misconceptions, ensure_ascii=False),
                        json.dumps(validated.valid_evidence_ids),
                        json.dumps(validated.draft.assumptions, ensure_ascii=False),
                        snippet_json,
                        validated.fingerprint,
                        meta["model"],
                        PROMPT_VERSION,
                        validated.valid_status,
                        now,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO prompts (
                      id, question_id, parent_prompt_id, kind, text, expected_subset_json, evidence_ids_json, sequence_no, created_at
                    ) VALUES (?, ?, NULL, 'primary', ?, ?, ?, 1, ?)
                    """,
                    (
                        p_id,
                        q_id,
                        validated.draft.text,
                        json.dumps([c.id for c in validated.draft.expected_concepts]),
                        json.dumps(validated.valid_evidence_ids),
                        now,
                    ),
                )
                if mock_slot_num is not None:
                    conn.execute(
                        "UPDATE mock_slots SET question_id = ? WHERE session_id = ? AND ordinal = ?",
                        (q_id, session_id, mock_slot_num),
                    )
                cur_policy = json.loads(sess_row["policy_json"] or "{}")
                cur_policy["pending_assistance"] = {
                    "source": False,
                    "diff": False,
                    "flow": False,
                    "hint": False,
                    "explain": False,
                }
                cur_policy["question_deeper_count"] = 0
                cur_policy["mock_neutral_message"] = None

                conn.execute(
                    """
                    UPDATE sessions
                    SET state = 'awaiting_answer',
                        state_version = state_version + 1,
                        active_question_id = ?,
                        active_prompt_id = ?,
                        active_operation_id = NULL,
                        primary_count = primary_count + 1,
                        policy_json = ?
                    WHERE id = ?
                    """,
                    (q_id, p_id, json.dumps(cur_policy), session_id),
                )

            self._succeed_session_operation(session_id, op_id)
        except AppError as exc:
            self._fail_session_operation(
                session_id,
                op_id,
                ErrorDetail(code=exc.code, message=exc.message, retryable=exc.retryable, operation_id=op_id),
            )
        except Exception:
            self._fail_session_operation(
                session_id,
                op_id,
                ErrorDetail(
                    code="GENERATION_FAILED",
                    message="Không thể sinh câu hỏi mới lúc này. Bạn có thể thử lại.",
                    retryable=True,
                    operation_id=op_id,
                ),
            )

    # ---- SUBMIT ANSWER ----
    def submit_answer(self, request: Request, session_id: str, req: AnswerRequest) -> OperationView:
        self._get_provider_and_caps()
        cleaned_answer = req.answer.strip()
        if not cleaned_answer:
            raise AppError("EMPTY_ANSWER", "Câu trả lời không được để trống.", http_status=400)

        def _persist_attempt(conn, sess: dict, op_id: str, now: str, bag: dict) -> None:
            if req.question_id and req.question_id != sess["active_question_id"]:
                raise AppError("PROMPT_MISMATCH", "Câu hỏi không khớp với câu hiện tại của phiên.", http_status=409)
            if req.prompt_id and req.prompt_id != sess["active_prompt_id"]:
                raise AppError("PROMPT_MISMATCH", "Lượt hỏi không khớp với lượt hiện tại.", http_status=409)
            if not sess["active_prompt_id"]:
                raise AppError("ILLEGAL_STATE", "Không có câu hỏi đang chờ trả lời.", http_status=409)

            policy = json.loads(sess["policy_json"] or "{}")
            assistance = policy.get("pending_assistance") or {}
            att_id = f"att_{uuid.uuid4().hex[:14]}"
            conn.execute(
                """
                INSERT INTO attempts (
                  id, prompt_id, session_id, answer, status, assistance_json, submitted_at, operation_id, client_action_id
                ) VALUES (?, ?, ?, ?, 'submitted', ?, ?, ?, ?)
                """,
                (
                    att_id,
                    sess["active_prompt_id"],
                    session_id,
                    cleaned_answer,
                    json.dumps(assistance),
                    now,
                    op_id,
                    req.client_action_id,
                ),
            )
            bag["attempt_id"] = att_id

        op_view, bag = self._prepare_async_op(
            session_id=session_id,
            action="answer",
            client_action_id=req.client_action_id,
            expected_state_version=req.expected_state_version,
            payload_for_hash={"answer": cleaned_answer, "prompt_id": req.prompt_id},
            allowed_states=("awaiting_answer",),
            next_state="evaluating",
            initial_phase="evaluating_answer",
            extra_tx_fn=_persist_attempt,
        )
        if not bag["idempotent_hit"]:
            self._spawn_task(
                request,
                self._exec_evaluate_answer(session_id, op_view.id, bag["attempt_id"]),
            )
        return op_view

    async def _exec_evaluate_answer(self, session_id: str, op_id: str, attempt_id: str) -> None:
        try:
            provider, so_cap, tc_cap = self._get_provider_and_caps()
            with self._db.read() as conn:
                att = conn.execute("SELECT * FROM attempts WHERE id = ?", (attempt_id,)).fetchone()
                if not att:
                    raise AppError("ATTEMPT_NOT_FOUND", "Không tìm thấy câu trả lời đã lưu.", http_status=404)
                pr = conn.execute("SELECT * FROM prompts WHERE id = ?", (att["prompt_id"],)).fetchone()
                q = conn.execute("SELECT * FROM questions WHERE id = ?", (pr["question_id"],)).fetchone()
                sess = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
                follow_up_count = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM prompts WHERE question_id = ? AND kind IN ('follow_up', 'clarification')",
                    (q["id"],),
                ).fetchone()["cnt"]
                prompt_attempt_count = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM attempts WHERE prompt_id = ? AND status = 'evaluated'",
                    (pr["id"],),
                ).fetchone()["cnt"]

            topic = TOPICS_BY_ID.get(q["topic_id"])
            lab_id = topic.lab_id if topic else q["topic_id"].split(":")[0]
            ctx = self._context_builder.build_context(
                lab_id=lab_id,
                snapshot_id=q["snapshot_id"],
                topic_id=q["topic_id"],
                category=q["category"],
                strategy=q["strategy"],
            )
            expected_concepts = json.loads(q["expected_concepts_json"] or "[]")
            expected_ids = [c["id"] for c in expected_concepts]

            user_payload = (
                f"TASK: answer_evaluation\n"
                f"TOPIC_ID: {q['topic_id']}\n"
                f"CATEGORY: {q['category']}\n"
                f"STRATEGY: {q['strategy']}\n"
                f"QUESTION_VALID_STATUS: {q['valid_status']}\n"
                f"QUESTION_TEXT: {pr['text']}\n"
                f"EXPECTED_CONCEPTS: {json.dumps(expected_concepts, ensure_ascii=False)}\n"
                f"REFERENCE_ANSWER: {q['reference_answer']}\n"
                f"LEARNER_ANSWER: {att['answer']}\n\n"
                f"RETRIEVED_CONTEXT:\n{ctx.rendered_text}"
            )

            tool_exec = SnapshotToolExecutor(
                self._db, self._cfg, self._krepo, lab_id=lab_id, snapshot_id=q["snapshot_id"]
            )
            eval_draft, meta = await run_structured_task(
                provider=provider,
                cfg=self._cfg,
                template_name="answer_evaluation",
                user_payload=user_payload,
                schema_cls=EvaluationDraft,
                structured_output_supported=so_cap,
                tool_calling_supported=tc_cap,
                tool_executor=tool_exec,
            )
            validated_eval = validate_evaluation_draft(
                self._db,
                snapshot_id=q["snapshot_id"],
                draft=eval_draft,
                expected_concept_ids=expected_ids,
                default_skills=[q["category"]],
            )

            # Decide follow-up / next state according to policy
            new_prompt_id: str | None = None
            new_prompt_kind: str | None = None
            new_prompt_text: str | None = None
            is_mock = sess["mode"] == "mock"

            if not is_mock:
                st = validated_eval.status
                if st in {"partial", "unclear"} and follow_up_count < self._cfg.max_follow_ups:
                    new_prompt_kind = "clarification" if st == "unclear" else "follow_up"
                    if validated_eval.follow_up_question and len(validated_eval.follow_up_question.strip()) >= 8:
                        new_prompt_text = validated_eval.follow_up_question.strip()
                    else:
                        fu_payload = (
                            f"TASK: follow_up\n"
                            f"TOPIC_ID: {q['topic_id']}\n"
                            f"FOLLOW_UP_TARGET: {validated_eval.follow_up_target or ','.join(validated_eval.missing_concept_ids) or 'c_boundary'}\n"
                            f"PRIOR_QUESTION: {pr['text']}\n"
                            f"LEARNER_ANSWER: {att['answer']}\n\n"
                            f"RETRIEVED_CONTEXT:\n{ctx.rendered_text}"
                        )
                        fu_draft, _ = await run_structured_task(
                            provider=provider,
                            cfg=self._cfg,
                            template_name="follow_up",
                            user_payload=fu_payload,
                            schema_cls=FollowUpDraft,
                            structured_output_supported=so_cap,
                            tool_calling_supported="unsupported",
                        )
                        new_prompt_text = fu_draft.question_text
                    new_prompt_id = f"p_{uuid.uuid4().hex[:14]}"

            ev_id = f"eval_{uuid.uuid4().hex[:14]}"
            now = utc_now_iso()

            with self._db.transaction() as conn:
                op_row = conn.execute("SELECT status FROM operations WHERE id = ?", (op_id,)).fetchone()
                sess_row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
                if not op_row or op_row["status"] != "pending" or not sess_row or sess_row["active_operation_id"] != op_id:
                    return

                conn.execute(
                    """
                    INSERT INTO evaluations (
                      id, attempt_id, result_status, correct_concepts_json, missing_concepts_json,
                      misconceptions_json, skills_json, feedback, evidence_ids_json,
                      suggested_action, confidence_note, model_id, prompt_version, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ev_id,
                        attempt_id,
                        validated_eval.status,
                        json.dumps(validated_eval.correct_concept_ids),
                        json.dumps(validated_eval.missing_concept_ids),
                        json.dumps([m.model_dump() for m in validated_eval.misconceptions], ensure_ascii=False),
                        json.dumps(validated_eval.skills_exercised),
                        validated_eval.short_feedback,
                        json.dumps(validated_eval.evidence_ids),
                        validated_eval.suggested_action,
                        validated_eval.confidence_note,
                        meta["model"],
                        PROMPT_VERSION,
                        now,
                    ),
                )
                conn.execute(
                    "UPDATE attempts SET status = 'evaluated', evaluation_id = ? WHERE id = ?",
                    (ev_id, attempt_id),
                )

                cur_policy = json.loads(sess_row["policy_json"] or "{}")
                if is_mock:
                    cur_slot = int(sess_row["current_slot"] or 1)
                    conn.execute(
                        "UPDATE mock_slots SET status = 'answered' WHERE session_id = ? AND ordinal = ?",
                        (session_id, cur_slot),
                    )
                    cur_policy["mock_neutral_message"] = f"Đã lưu câu trả lời cho câu {cur_slot}/9."
                    if cur_slot >= 9:
                        conn.execute(
                            """
                            UPDATE sessions
                            SET state = 'completed', state_version = state_version + 1,
                                active_question_id = NULL, active_prompt_id = NULL, active_operation_id = NULL,
                                policy_json = ?, ended_at = ?, completion_reason = 'completed'
                            WHERE id = ?
                            """,
                            (json.dumps(cur_policy), now, session_id),
                        )
                    else:
                        conn.execute(
                            """
                            UPDATE sessions
                            SET state = 'ready', state_version = state_version + 1,
                                current_slot = ?, active_question_id = NULL, active_prompt_id = NULL,
                                active_operation_id = NULL, policy_json = ?
                            WHERE id = ?
                            """,
                            (cur_slot + 1, json.dumps(cur_policy), session_id),
                        )
                else:
                    if new_prompt_id and new_prompt_text and new_prompt_kind:
                        max_seq = conn.execute(
                            "SELECT COALESCE(MAX(sequence_no), 1) AS mx FROM prompts WHERE question_id = ?",
                            (q["id"],),
                        ).fetchone()["mx"]
                        conn.execute(
                            """
                            INSERT INTO prompts (
                              id, question_id, parent_prompt_id, kind, text, expected_subset_json,
                              evidence_ids_json, sequence_no, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                new_prompt_id,
                                q["id"],
                                pr["id"],
                                new_prompt_kind,
                                new_prompt_text,
                                json.dumps(validated_eval.missing_concept_ids),
                                json.dumps(validated_eval.evidence_ids),
                                int(max_seq) + 1,
                                now,
                            ),
                        )
                        conn.execute(
                            """
                            UPDATE sessions
                            SET state = 'awaiting_answer', state_version = state_version + 1,
                                active_prompt_id = ?, active_operation_id = NULL
                            WHERE id = ?
                            """,
                            (new_prompt_id, session_id),
                        )
                    elif validated_eval.status == "incorrect" and validated_eval.suggested_action == "hint_or_retry" and prompt_attempt_count == 0 and follow_up_count < self._cfg.max_follow_ups:
                        # Allow immediate retry or hint on first incorrect attempt
                        conn.execute(
                            """
                            UPDATE sessions
                            SET state = 'awaiting_answer', state_version = state_version + 1,
                                active_operation_id = NULL
                            WHERE id = ?
                            """,
                            (session_id,),
                        )
                    else:
                        conn.execute(
                            """
                            UPDATE sessions
                            SET state = 'review', state_version = state_version + 1,
                                active_operation_id = NULL
                            WHERE id = ?
                            """,
                            (session_id,),
                        )

            # Rebuild derived mastery aggregates outside session commit
            rebuild_mastery(self._db)
            self._succeed_session_operation(session_id, op_id)
        except AppError as exc:
            self._fail_session_operation(
                session_id,
                op_id,
                ErrorDetail(code=exc.code, message=exc.message, retryable=exc.retryable, operation_id=op_id),
            )
        except Exception:
            self._fail_session_operation(
                session_id,
                op_id,
                ErrorDetail(
                    code="EVALUATION_FAILED",
                    message="Lỗi khi đánh giá câu trả lời. Câu trả lời của bạn đã được lưu an toàn để thử lại.",
                    retryable=True,
                    operation_id=op_id,
                ),
            )

    # ---- HINT (Practice only) ----
    def request_hint(
        self,
        request: Request,
        session_id: str,
        *,
        client_action_id: str,
        expected_state_version: int,
    ) -> OperationView:
        self._get_provider_and_caps()

        def _check_hint(conn, sess: dict, _op_id: str, _now: str, bag: dict) -> None:
            if not sess["active_prompt_id"]:
                raise AppError("ILLEGAL_STATE", "Không có câu hỏi đang hoạt động.", http_status=409)
            existing = conn.execute(
                "SELECT COALESCE(MAX(level), 0) AS mx FROM hints WHERE prompt_id = ?",
                (sess["active_prompt_id"],),
            ).fetchone()["mx"]
            if existing >= 3:
                raise AppError("HINT_LIMIT_REACHED", "Đã hiển thị đủ 3 mức gợi ý cho lượt này.", http_status=409)
            bag["next_level"] = int(existing) + 1
            bag["prompt_id"] = sess["active_prompt_id"]

        op_view, bag = self._prepare_async_op(
            session_id=session_id,
            action="hint",
            client_action_id=client_action_id,
            expected_state_version=expected_state_version,
            payload_for_hash={},
            allowed_states=("awaiting_answer",),
            next_state="hinting",
            initial_phase="generating_hint",
            disallow_in_mock=True,
            extra_tx_fn=_check_hint,
        )
        if not bag["idempotent_hit"]:
            self._spawn_task(
                request,
                self._exec_hint(session_id, op_view.id, bag["prompt_id"], bag["next_level"]),
            )
        return op_view

    async def _exec_hint(self, session_id: str, op_id: str, prompt_id: str, level: int) -> None:
        try:
            provider, so_cap, _ = self._get_provider_and_caps()
            with self._db.read() as conn:
                pr = conn.execute("SELECT * FROM prompts WHERE id = ?", (prompt_id,)).fetchone()
                q = conn.execute("SELECT * FROM questions WHERE id = ?", (pr["question_id"],)).fetchone()
                prior_hints = conn.execute(
                    "SELECT level, text FROM hints WHERE prompt_id = ? ORDER BY level ASC",
                    (prompt_id,),
                ).fetchall()
            topic = TOPICS_BY_ID.get(q["topic_id"])
            lab_id = topic.lab_id if topic else q["topic_id"].split(":")[0]
            ctx = self._context_builder.build_context(
                lab_id=lab_id,
                snapshot_id=q["snapshot_id"],
                topic_id=q["topic_id"],
                category=q["category"],
                strategy=q["strategy"],
            )
            prior_txt = "\n".join(f"Level {h['level']}: {h['text']}" for h in prior_hints) or "None"
            user_payload = (
                f"TASK: hint_generation\n"
                f"TOPIC_ID: {q['topic_id']}\n"
                f"HINT_LEVEL: {level}\n"
                f"QUESTION_TEXT: {pr['text']}\n"
                f"PRIOR_HINTS:\n{prior_txt}\n\n"
                f"RETRIEVED_CONTEXT:\n{ctx.rendered_text}"
            )
            hint_draft, _ = await run_structured_task(
                provider=provider,
                cfg=self._cfg,
                template_name="hint_generation",
                user_payload=user_payload,
                schema_cls=HintDraft,
                structured_output_supported=so_cap,
                tool_calling_supported="unsupported",
            )
            valid_evs = filter_snapshot_evidence_ids(self._db, q["snapshot_id"], hint_draft.evidence_ids)
            if level == 1:
                valid_evs = []  # Never leak exact source line ref on level 1 concept cue
            now = utc_now_iso()

            with self._db.transaction() as conn:
                op_row = conn.execute("SELECT status FROM operations WHERE id = ?", (op_id,)).fetchone()
                sess_row = conn.execute("SELECT active_operation_id, policy_json FROM sessions WHERE id = ?", (session_id,)).fetchone()
                if not op_row or op_row["status"] != "pending" or not sess_row or sess_row["active_operation_id"] != op_id:
                    return
                conn.execute(
                    """
                    INSERT INTO hints (id, prompt_id, level, text, evidence_ids_json, shown_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(prompt_id, level) DO NOTHING
                    """,
                    (f"hint_{uuid.uuid4().hex[:14]}", prompt_id, level, hint_draft.text, json.dumps(valid_evs), now),
                )
                cur_policy = json.loads(sess_row["policy_json"] or "{}")
                pa = cur_policy.setdefault("pending_assistance", {})
                pa["hint"] = True
                conn.execute(
                    """
                    UPDATE sessions
                    SET state = 'awaiting_answer', state_version = state_version + 1,
                        active_operation_id = NULL, policy_json = ?
                    WHERE id = ?
                    """,
                    (json.dumps(cur_policy), session_id),
                )
            self._succeed_session_operation(session_id, op_id)
        except AppError as exc:
            self._fail_session_operation(
                session_id,
                op_id,
                ErrorDetail(code=exc.code, message=exc.message, retryable=exc.retryable, operation_id=op_id),
            )
        except Exception:
            self._fail_session_operation(
                session_id,
                op_id,
                ErrorDetail(code="HINT_FAILED", message="Không tạo được gợi ý lúc này.", retryable=True, operation_id=op_id),
            )

    # ---- EXPLAIN / REVEAL ----
    def request_explain(
        self,
        request: Request,
        session_id: str,
        *,
        client_action_id: str,
        expected_state_version: int,
        question_id: str | None = None,
    ) -> OperationView:
        self._get_provider_and_caps()

        def _check_explain(conn, sess: dict, _op_id: str, _now: str, bag: dict) -> None:
            if sess["mode"] == "mock" and sess["state"] != "completed":
                raise AppError("FORBIDDEN_IN_MOCK", "Không được xem lời giải khi chưa kết thúc Mock Viva.", http_status=409)
            qid = question_id or sess["active_question_id"]
            if not qid:
                raise AppError("QUESTION_NOT_FOUND", "Không xác định được câu hỏi cần giải thích.", http_status=404)
            q_row = conn.execute("SELECT id FROM questions WHERE id = ? AND session_id = ?", (qid, session_id)).fetchone()
            if not q_row:
                raise AppError("QUESTION_NOT_FOUND", "Câu hỏi không thuộc phiên này.", http_status=404)
            bag["question_id"] = qid
            bag["prev_state"] = sess["state"]

        op_view, bag = self._prepare_async_op(
            session_id=session_id,
            action="explain",
            client_action_id=client_action_id,
            expected_state_version=expected_state_version,
            payload_for_hash={"question_id": question_id},
            allowed_states=("awaiting_answer", "review", "completed"),
            next_state="evaluating",
            initial_phase="building_explanation",
            extra_tx_fn=_check_explain,
        )
        if not bag["idempotent_hit"]:
            self._spawn_task(
                request,
                self._exec_explain(session_id, op_view.id, bag["question_id"], bag["prev_state"]),
            )
        return op_view

    async def _exec_explain(self, session_id: str, op_id: str, question_id: str, prev_state: str) -> None:
        try:
            with self._db.read() as conn:
                q = conn.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
                cached = conn.execute(
                    "SELECT * FROM reviews WHERE question_id = ? AND prompt_version = ? AND explanation_json IS NOT NULL ORDER BY created_at DESC LIMIT 1",
                    (question_id, PROMPT_VERSION),
                ).fetchone()
                latest_att = conn.execute(
                    """
                    SELECT a.id, a.answer
                    FROM attempts a
                    JOIN prompts p ON p.id = a.prompt_id
                    WHERE p.question_id = ?
                    ORDER BY a.submitted_at DESC LIMIT 1
                    """,
                    (question_id,),
                ).fetchone()

            if not cached:
                provider, so_cap, tc_cap = self._get_provider_and_caps()
                topic = TOPICS_BY_ID.get(q["topic_id"])
                lab_id = topic.lab_id if topic else q["topic_id"].split(":")[0]
                ctx = self._context_builder.build_context(
                    lab_id=lab_id,
                    snapshot_id=q["snapshot_id"],
                    topic_id=q["topic_id"],
                    category=q["category"],
                    strategy=q["strategy"],
                )
                user_payload = (
                    f"TASK: explanation\n"
                    f"TOPIC_ID: {q['topic_id']}\n"
                    f"CATEGORY: {q['category']}\n"
                    f"QUESTION_TEXT: {q['text']}\n"
                    f"REFERENCE_ANSWER: {q['reference_answer']}\n"
                    f"LEARNER_ANSWER: {latest_att['answer'] if latest_att else ''}\n\n"
                    f"RETRIEVED_CONTEXT:\n{ctx.rendered_text}"
                )
                tool_exec = SnapshotToolExecutor(
                    self._db, self._cfg, self._krepo, lab_id=lab_id, snapshot_id=q["snapshot_id"]
                )
                exp_draft, _ = await run_structured_task(
                    provider=provider,
                    cfg=self._cfg,
                    template_name="explanation",
                    user_payload=user_payload,
                    schema_cls=ExplanationDraft,
                    structured_output_supported=so_cap,
                    tool_calling_supported=tc_cap,
                    tool_executor=tool_exec,
                )
                valid_evs = filter_snapshot_evidence_ids(self._db, q["snapshot_id"], exp_draft.evidence_ids)
                if not valid_evs:
                    valid_evs = json.loads(q["evidence_ids_json"] or "[]")
                exp_payload = exp_draft.model_dump()
                exp_payload["evidence_ids"] = valid_evs
                exp_json_str = json.dumps(exp_payload, ensure_ascii=False)
                ev_ids_json_str = json.dumps(valid_evs)
            else:
                exp_json_str = cached["explanation_json"]
                ev_ids_json_str = cached["evidence_ids_json"]

            now = utc_now_iso()
            with self._db.transaction() as conn:
                op_row = conn.execute("SELECT status FROM operations WHERE id = ?", (op_id,)).fetchone()
                sess_row = conn.execute("SELECT active_operation_id, policy_json FROM sessions WHERE id = ?", (session_id,)).fetchone()
                if not op_row or op_row["status"] != "pending" or not sess_row or sess_row["active_operation_id"] != op_id:
                    return

                if not cached:
                    existing_rev = conn.execute("SELECT id FROM reviews WHERE question_id = ?", (question_id,)).fetchone()
                    if existing_rev:
                        conn.execute(
                            "UPDATE reviews SET explanation_json = ?, evidence_ids_json = ? WHERE id = ?",
                            (exp_json_str, ev_ids_json_str, existing_rev["id"]),
                        )
                    else:
                        conn.execute(
                            """
                            INSERT INTO reviews (id, question_id, attempt_id, explanation_json, graph_json, evidence_ids_json, prompt_version, created_at)
                            VALUES (?, ?, ?, ?, NULL, ?, ?, ?)
                            """,
                            (
                                f"rev_{uuid.uuid4().hex[:14]}",
                                question_id,
                                latest_att["id"] if latest_att else None,
                                exp_json_str,
                                ev_ids_json_str,
                                PROMPT_VERSION,
                                now,
                            ),
                        )

                cur_policy = json.loads(sess_row["policy_json"] or "{}")
                target_state = "completed" if prev_state == "completed" else "review"
                if prev_state == "awaiting_answer":
                    pa = cur_policy.setdefault("pending_assistance", {})
                    pa["explain"] = True

                conn.execute(
                    """
                    UPDATE sessions
                    SET state = ?, state_version = state_version + 1,
                        active_operation_id = NULL, policy_json = ?
                    WHERE id = ?
                    """,
                    (target_state, json.dumps(cur_policy), session_id),
                )
            self._succeed_session_operation(session_id, op_id)
        except AppError as exc:
            self._fail_session_operation(
                session_id,
                op_id,
                ErrorDetail(code=exc.code, message=exc.message, retryable=exc.retryable, operation_id=op_id),
            )
        except Exception:
            self._fail_session_operation(
                session_id,
                op_id,
                ErrorDetail(code="EXPLAIN_FAILED", message="Không thể tạo giải thích lúc này.", retryable=True, operation_id=op_id),
            )

    # ---- ASK DEEPER ----
    def request_deeper(self, request: Request, session_id: str, req: DeeperRequest) -> OperationView:
        self._get_provider_and_caps()

        def _check_deeper(conn, sess: dict, _op_id: str, _now: str, bag: dict) -> None:
            if not sess["active_question_id"]:
                raise AppError("ILLEGAL_STATE", "Không có câu hỏi để đào sâu thêm.", http_status=409)
            policy = json.loads(sess["policy_json"] or "{}")
            cnt = int(policy.get("question_deeper_count", 0))
            if cnt >= self._cfg.max_deeper_turns:
                raise AppError("DEEPER_LIMIT_REACHED", "Đã đạt giới hạn lượt hỏi sâu cho câu hỏi này.", http_status=409)
            bag["question_id"] = sess["active_question_id"]
            bag["focus"] = req.focus or ""

        op_view, bag = self._prepare_async_op(
            session_id=session_id,
            action="deeper",
            client_action_id=req.client_action_id,
            expected_state_version=req.expected_state_version,
            payload_for_hash={"focus": req.focus or ""},
            allowed_states=("review",),
            next_state="generating",
            initial_phase="generating_deeper_question",
            disallow_in_mock=True,
            extra_tx_fn=_check_deeper,
        )
        if not bag["idempotent_hit"]:
            self._spawn_task(
                request,
                self._exec_deeper(session_id, op_view.id, bag["question_id"], bag["focus"]),
            )
        return op_view

    async def _exec_deeper(self, session_id: str, op_id: str, question_id: str, focus: str) -> None:
        try:
            provider, so_cap, _ = self._get_provider_and_caps()
            with self._db.read() as conn:
                q = conn.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
                last_pr = conn.execute(
                    "SELECT * FROM prompts WHERE question_id = ? ORDER BY sequence_no DESC LIMIT 1",
                    (question_id,),
                ).fetchone()
            topic = TOPICS_BY_ID.get(q["topic_id"])
            lab_id = topic.lab_id if topic else q["topic_id"].split(":")[0]
            ctx = self._context_builder.build_context(
                lab_id=lab_id,
                snapshot_id=q["snapshot_id"],
                topic_id=q["topic_id"],
                category=q["category"],
                strategy=q["strategy"],
            )
            user_payload = (
                f"TASK: follow_up\n"
                f"TOPIC_ID: {q['topic_id']}\n"
                f"FOLLOW_UP_TARGET: {focus or 'deep_edge_case_and_tradeoff'}\n"
                f"PRIOR_QUESTION: {last_pr['text'] if last_pr else q['text']}\n\n"
                f"RETRIEVED_CONTEXT:\n{ctx.rendered_text}"
            )
            fu, _ = await run_structured_task(
                provider=provider,
                cfg=self._cfg,
                template_name="follow_up",
                user_payload=user_payload,
                schema_cls=FollowUpDraft,
                structured_output_supported=so_cap,
                tool_calling_supported="unsupported",
            )
            valid_evs = filter_snapshot_evidence_ids(self._db, q["snapshot_id"], fu.evidence_ids)
            new_pid = f"p_{uuid.uuid4().hex[:14]}"
            now = utc_now_iso()

            with self._db.transaction() as conn:
                op_row = conn.execute("SELECT status FROM operations WHERE id = ?", (op_id,)).fetchone()
                sess_row = conn.execute("SELECT active_operation_id, policy_json FROM sessions WHERE id = ?", (session_id,)).fetchone()
                if not op_row or op_row["status"] != "pending" or not sess_row or sess_row["active_operation_id"] != op_id:
                    return
                seq = int(last_pr["sequence_no"] if last_pr else 1) + 1
                conn.execute(
                    """
                    INSERT INTO prompts (
                      id, question_id, parent_prompt_id, kind, text, expected_subset_json, evidence_ids_json, sequence_no, created_at
                    ) VALUES (?, ?, ?, 'follow_up', ?, ?, ?, ?, ?)
                    """,
                    (
                        new_pid,
                        question_id,
                        last_pr["id"] if last_pr else None,
                        fu.question_text,
                        json.dumps(fu.target_concept_ids),
                        json.dumps(valid_evs),
                        seq,
                        now,
                    ),
                )
                cur_policy = json.loads(sess_row["policy_json"] or "{}")
                cur_policy["question_deeper_count"] = int(cur_policy.get("question_deeper_count", 0)) + 1
                conn.execute(
                    """
                    UPDATE sessions
                    SET state = 'awaiting_answer', state_version = state_version + 1,
                        active_prompt_id = ?, active_operation_id = NULL, policy_json = ?
                    WHERE id = ?
                    """,
                    (new_pid, json.dumps(cur_policy), session_id),
                )
            self._succeed_session_operation(session_id, op_id)
        except AppError as exc:
            self._fail_session_operation(
                session_id,
                op_id,
                ErrorDetail(code=exc.code, message=exc.message, retryable=exc.retryable, operation_id=op_id),
            )
        except Exception:
            self._fail_session_operation(
                session_id,
                op_id,
                ErrorDetail(code="DEEPER_FAILED", message="Không tạo được câu hỏi đào sâu.", retryable=True, operation_id=op_id),
            )

    # ---- WORKFLOW GENERATION (Knowledge + Session Review) ----
    def request_lab_workflow(
        self,
        request: Request,
        *,
        lab_id: str,
        snapshot_id: str | None,
        topic_id: str,
        symbol: str | None = None,
    ) -> OperationView:
        self._get_provider_and_caps()
        with self._db.read() as conn:
            active_mock = conn.execute(
                "SELECT 1 FROM sessions WHERE mode = 'mock' AND state != 'completed' LIMIT 1"
            ).fetchone()
        if active_mock:
            raise AppError(
                "FORBIDDEN_IN_MOCK",
                "Không được mở sơ đồ luồng khi đang có phiên Mock Viva chưa kết thúc.",
                http_status=409,
            )
        snap = self._krepo.get_snapshot_or_404(lab_id, snapshot_id)
        if topic_id not in TOPICS_BY_ID or TOPICS_BY_ID[topic_id].lab_id != lab_id:
            raise AppError("TOPIC_NOT_FOUND", f"Topic '{topic_id}' không thuộc {lab_id}.", http_status=404)
        op = self._op_repo.create(action="lab_workflow", phase="generating_workflow")

        async def _run() -> None:
            try:
                wf = await self._generate_workflow(
                    lab_id=lab_id,
                    snapshot_id=snap["id"],
                    topic_id=topic_id,
                    symbol=symbol,
                )
                self._op_repo.complete_success(
                    op.id,
                    result={"workflow": wf.model_dump(mode="json", by_alias=True)},
                    phase="completed",
                )
            except AppError as exc:
                self._op_repo.complete_failed(
                    op.id,
                    ErrorDetail(code=exc.code, message=exc.message, retryable=exc.retryable, operation_id=op.id),
                )
            except Exception:
                self._op_repo.complete_failed(
                    op.id,
                    ErrorDetail(code="WORKFLOW_FAILED", message="Không tạo được sơ đồ luồng.", retryable=True, operation_id=op.id),
                )

        self._spawn_task(request, _run())
        return op

    def request_session_workflow(
        self,
        request: Request,
        session_id: str,
        req: SessionWorkflowRequest,
    ) -> OperationView:
        self._get_provider_and_caps()

        def _check_wf(conn, sess: dict, _op_id: str, _now: str, bag: dict) -> None:
            if sess["mode"] == "mock" and sess["state"] != "completed":
                raise AppError("FORBIDDEN_IN_MOCK", "Không được mở sơ đồ luồng trong lúc thi Mock Viva.", http_status=409)
            qid = req.question_id or sess["active_question_id"]
            if not qid:
                raise AppError("QUESTION_NOT_FOUND", "Không xác định được câu hỏi để tạo sơ đồ.", http_status=404)
            bag["question_id"] = qid
            bag["prev_state"] = sess["state"]

        op_view, bag = self._prepare_async_op(
            session_id=session_id,
            action="workflow",
            client_action_id=req.client_action_id,
            expected_state_version=req.expected_state_version,
            payload_for_hash={"question_id": req.question_id, "symbol": req.symbol},
            allowed_states=("review", "completed"),
            next_state="evaluating",
            initial_phase="generating_workflow",
            extra_tx_fn=_check_wf,
        )
        if not bag["idempotent_hit"]:
            self._spawn_task(
                request,
                self._exec_session_workflow(session_id, op_view.id, bag["question_id"], bag["prev_state"], req.symbol),
            )
        return op_view

    async def _exec_session_workflow(
        self,
        session_id: str,
        op_id: str,
        question_id: str,
        prev_state: str,
        symbol: str | None,
    ) -> None:
        try:
            with self._db.read() as conn:
                q = conn.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
            topic = TOPICS_BY_ID.get(q["topic_id"])
            lab_id = topic.lab_id if topic else q["topic_id"].split(":")[0]
            wf = await self._generate_workflow(
                lab_id=lab_id,
                snapshot_id=q["snapshot_id"],
                topic_id=q["topic_id"],
                symbol=symbol,
            )
            wf_json = json.dumps(wf.model_dump(mode="json", by_alias=True), ensure_ascii=False)
            now = utc_now_iso()
            with self._db.transaction() as conn:
                op_row = conn.execute("SELECT status FROM operations WHERE id = ?", (op_id,)).fetchone()
                sess_row = conn.execute("SELECT active_operation_id FROM sessions WHERE id = ?", (session_id,)).fetchone()
                if not op_row or op_row["status"] != "pending" or not sess_row or sess_row["active_operation_id"] != op_id:
                    return
                rev = conn.execute("SELECT id FROM reviews WHERE question_id = ?", (question_id,)).fetchone()
                if rev:
                    conn.execute("UPDATE reviews SET graph_json = ? WHERE id = ?", (wf_json, rev["id"]))
                else:
                    conn.execute(
                        """
                        INSERT INTO reviews (id, question_id, attempt_id, explanation_json, graph_json, evidence_ids_json, prompt_version, created_at)
                        VALUES (?, ?, NULL, NULL, ?, ?, ?, ?)
                        """,
                        (f"rev_{uuid.uuid4().hex[:14]}", question_id, wf_json, "[]", PROMPT_VERSION, now),
                    )
                conn.execute(
                    "UPDATE sessions SET state = ?, state_version = state_version + 1, active_operation_id = NULL WHERE id = ?",
                    (prev_state, session_id),
                )
            self._succeed_session_operation(session_id, op_id)
        except AppError as exc:
            self._fail_session_operation(
                session_id,
                op_id,
                ErrorDetail(code=exc.code, message=exc.message, retryable=exc.retryable, operation_id=op_id),
            )
        except Exception:
            self._fail_session_operation(
                session_id,
                op_id,
                ErrorDetail(code="WORKFLOW_FAILED", message="Không tạo được sơ đồ luồng.", retryable=True, operation_id=op_id),
            )

    async def _generate_workflow(
        self,
        *,
        lab_id: str,
        snapshot_id: str,
        topic_id: str,
        symbol: str | None = None,
    ) -> WorkflowResponse:
        provider, so_cap, tc_cap = self._get_provider_and_caps()
        ctx = self._context_builder.build_context(
            lab_id=lab_id,
            snapshot_id=snapshot_id,
            topic_id=topic_id,
            category="implementation",
            strategy="execution_tracing",
        )
        user_payload = (
            f"TASK: workflow_generation\n"
            f"TOPIC_ID: {topic_id}\n"
            f"TARGET_SYMBOL: {symbol or ctx.primary_symbol_name or ''}\n\n"
            f"RETRIEVED_CONTEXT:\n{ctx.rendered_text}"
        )
        tool_exec = SnapshotToolExecutor(
            self._db, self._cfg, self._krepo, lab_id=lab_id, snapshot_id=snapshot_id
        )
        draft, _ = await run_structured_task(
            provider=provider,
            cfg=self._cfg,
            template_name="workflow_generation",
            user_payload=user_payload,
            schema_cls=WorkflowGraphDraft,
            structured_output_supported=so_cap,
            tool_calling_supported=tc_cap,
            tool_executor=tool_exec,
        )
        return compile_validated_workflow(
            self._db,
            self._krepo,
            snapshot_id=snapshot_id,
            topic_id=topic_id,
            draft=draft,
        )

    # ---- RETRY FAILED OPERATION ----
    def retry_failed(self, request: Request, session_id: str, req: RetryRequest) -> OperationView:
        self._get_provider_and_caps()

        def _locate_failed(conn, sess: dict, _op_id: str, _now: str, bag: dict) -> None:
            if req.failed_operation_id:
                failed = conn.execute(
                    "SELECT * FROM operations WHERE id = ? AND session_id = ?",
                    (req.failed_operation_id, session_id),
                ).fetchone()
            else:
                failed = conn.execute(
                    "SELECT * FROM operations WHERE session_id = ? AND status = 'failed' ORDER BY created_at DESC LIMIT 1",
                    (session_id,),
                ).fetchone()
            if not failed:
                raise AppError("FAILED_OP_NOT_FOUND", "Không tìm thấy tác vụ lỗi trước đó để thử lại.", http_status=404)

            action = failed["action"]
            bag["failed_action"] = action
            bag["failed_op_id"] = failed["id"]
            bag["retry_count"] = int(failed["retry_count"]) + 1
            if action == "answer":
                att = conn.execute(
                    "SELECT id FROM attempts WHERE operation_id = ? AND session_id = ?",
                    (failed["id"], session_id),
                ).fetchone()
                if not att:
                    att = conn.execute(
                        "SELECT id FROM attempts WHERE prompt_id = ? AND session_id = ? ORDER BY submitted_at DESC LIMIT 1",
                        (sess["active_prompt_id"], session_id),
                    ).fetchone()
                if not att:
                    raise AppError("ATTEMPT_NOT_FOUND", "Không tìm thấy câu trả lời để chấm lại.", http_status=404)
                bag["attempt_id"] = att["id"]
            elif action == "hint":
                existing = conn.execute(
                    "SELECT COALESCE(MAX(level), 0) AS mx FROM hints WHERE prompt_id = ?",
                    (sess["active_prompt_id"],),
                ).fetchone()["mx"]
                bag["prompt_id"] = sess["active_prompt_id"]
                bag["next_level"] = min(3, int(existing) + 1)
            elif action in {"explain", "deeper", "workflow"}:
                bag["question_id"] = sess["active_question_id"]
                if action == "explain":
                    if sess["ended_at"]:
                        bag["explain_prev_state"] = "completed"
                    else:
                        has_eval = conn.execute(
                            """
                            SELECT 1 FROM attempts a
                            JOIN prompts p ON p.id = a.prompt_id
                            WHERE p.question_id = ? AND a.status IN ('evaluated', 'skipped')
                            LIMIT 1
                            """,
                            (sess["active_question_id"],),
                        ).fetchone()
                        bag["explain_prev_state"] = "review" if has_eval else "awaiting_answer"

        # Pre-resolve target next_state based on action
        sess_peek = self._srepo.get_session_row_or_404(session_id)
        if sess_peek["state"] != "error":
            raise AppError("ILLEGAL_STATE", "Chỉ có thể retry khi phiên đang ở trạng thái error.", http_status=409)
        with self._db.read() as conn:
            f_row = (
                conn.execute("SELECT action, retry_count FROM operations WHERE id = ?", (req.failed_operation_id,)).fetchone()
                if req.failed_operation_id
                else conn.execute(
                    "SELECT action, retry_count FROM operations WHERE session_id = ? AND status = 'failed' ORDER BY created_at DESC LIMIT 1",
                    (session_id,),
                ).fetchone()
            )
        if not f_row:
            raise AppError("FAILED_OP_NOT_FOUND", "Không tìm thấy tác vụ lỗi để thử lại.", http_status=404)
        f_action = f_row["action"]
        next_state_map = {
            "next": "generating",
            "deeper": "generating",
            "answer": "evaluating",
            "explain": "evaluating",
            "workflow": "evaluating",
            "hint": "hinting",
        }
        op_view, bag = self._prepare_async_op(
            session_id=session_id,
            action=f_action,
            client_action_id=req.client_action_id,
            expected_state_version=req.expected_state_version,
            payload_for_hash={"retry_of": req.failed_operation_id or "latest"},
            allowed_states=("error",),
            next_state=next_state_map.get(f_action, "evaluating"),
            initial_phase=f"retrying_{f_action}",
            extra_tx_fn=_locate_failed,
            retry_count=int(f_row["retry_count"]) + 1,
        )
        if not bag["idempotent_hit"]:
            if f_action == "next":
                self._spawn_task(request, self._exec_next_question(session_id, op_view.id))
            elif f_action == "answer":
                self._spawn_task(request, self._exec_evaluate_answer(session_id, op_view.id, bag["attempt_id"]))
            elif f_action == "hint":
                self._spawn_task(request, self._exec_hint(session_id, op_view.id, bag["prompt_id"], bag["next_level"]))
            elif f_action == "explain":
                self._spawn_task(
                    request,
                    self._exec_explain(session_id, op_view.id, bag["question_id"], bag.get("explain_prev_state", "review")),
                )
            elif f_action == "deeper":
                self._spawn_task(request, self._exec_deeper(session_id, op_view.id, bag["question_id"], ""))
            elif f_action == "workflow":
                self._spawn_task(request, self._exec_session_workflow(session_id, op_view.id, bag["question_id"], "review", None))
        return op_view
