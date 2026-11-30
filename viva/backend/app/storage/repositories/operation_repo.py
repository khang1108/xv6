"""Repository for async Operation lifecycle, idempotency, and crash recovery."""

from __future__ import annotations

import json
import uuid
from typing import Any

from app.schemas.common import ErrorDetail, OperationView
from app.storage.db import Database, utc_now_iso


class OperationRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    @staticmethod
    def _row_to_view(row) -> OperationView:
        result = json.loads(row["result_json"]) if row["result_json"] else None
        error_dict = json.loads(row["error_json"]) if row["error_json"] else None
        error = ErrorDetail(**error_dict) if error_dict else None
        return OperationView(
            id=row["id"],
            session_id=row["session_id"],
            action=row["action"],
            status=row["status"],
            phase=row["phase"],
            result_pointer=row["result_pointer"],
            result=result,
            error=error,
            retry_count=row["retry_count"],
            created_at=row["created_at"],
            completed_at=row["completed_at"],
        )

    def get(self, op_id: str) -> OperationView | None:
        with self._db.read() as conn:
            row = conn.execute("SELECT * FROM operations WHERE id = ?", (op_id,)).fetchone()
        return self._row_to_view(row) if row else None

    def get_raw(self, op_id: str) -> dict[str, Any] | None:
        with self._db.read() as conn:
            row = conn.execute("SELECT * FROM operations WHERE id = ?", (op_id,)).fetchone()
        return dict(row) if row else None

    def find_by_session_action(self, session_id: str, client_action_id: str) -> dict[str, Any] | None:
        with self._db.read() as conn:
            row = conn.execute(
                "SELECT * FROM operations WHERE session_id = ? AND client_action_id = ?",
                (session_id, client_action_id),
            ).fetchone()
        return dict(row) if row else None

    def create(
        self,
        action: str,
        session_id: str | None = None,
        client_action_id: str | None = None,
        request_hash: str | None = None,
        state_version: int | None = None,
        phase: str | None = "queued",
        retry_count: int = 0,
    ) -> OperationView:
        op_id = f"op_{uuid.uuid4().hex[:16]}"
        now = utc_now_iso()
        with self._db.transaction() as conn:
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
                    request_hash,
                    state_version,
                    phase,
                    retry_count,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM operations WHERE id = ?", (op_id,)).fetchone()
        return self._row_to_view(row)

    def update_phase(self, op_id: str, phase: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE operations SET phase = ? WHERE id = ? AND status = 'pending'",
                (phase, op_id),
            )

    def complete_success(
        self,
        op_id: str,
        result: dict[str, Any] | None = None,
        result_pointer: str | None = None,
        phase: str = "completed",
    ) -> None:
        now = utc_now_iso()
        with self._db.transaction() as conn:
            conn.execute(
                """
                UPDATE operations
                SET status = 'succeeded',
                    phase = ?,
                    result_pointer = ?,
                    result_json = ?,
                    completed_at = ?
                WHERE id = ? AND status = 'pending'
                """,
                (
                    phase,
                    result_pointer,
                    json.dumps(result) if result is not None else None,
                    now,
                    op_id,
                ),
            )

    def complete_failed(
        self,
        op_id: str,
        error: ErrorDetail,
        phase: str = "failed",
    ) -> None:
        now = utc_now_iso()
        err_with_op = error.model_copy(update={"operation_id": error.operation_id or op_id})
        with self._db.transaction() as conn:
            conn.execute(
                """
                UPDATE operations
                SET status = 'failed',
                    phase = ?,
                    error_json = ?,
                    completed_at = ?
                WHERE id = ? AND status = 'pending'
                """,
                (phase, err_with_op.model_dump_json(), now, op_id),
            )

    def cancel(self, op_id: str) -> None:
        now = utc_now_iso()
        with self._db.transaction() as conn:
            conn.execute(
                """
                UPDATE operations
                SET status = 'canceled', phase = 'canceled', completed_at = ?
                WHERE id = ? AND status = 'pending'
                """,
                (now, op_id),
            )

    def recover_orphaned_pending_operations(self) -> int:
        """On server startup, transition abandoned pending operations to recoverable failed state."""
        now = utc_now_iso()
        recovered = 0
        with self._db.transaction() as conn:
            pending_rows = conn.execute(
                "SELECT id, session_id, action FROM operations WHERE status = 'pending'"
            ).fetchall()
            for row in pending_rows:
                err = ErrorDetail(
                    code="SERVER_RESTARTED",
                    message="Ứng dụng đã khởi động lại trong lúc xử lý yêu cầu. Bạn có thể thử lại thao tác này.",
                    retryable=True,
                    operation_id=row["id"],
                )
                conn.execute(
                    """
                    UPDATE operations
                    SET status = 'failed', phase = 'interrupted', error_json = ?, completed_at = ?
                    WHERE id = ?
                    """,
                    (err.model_dump_json(), now, row["id"]),
                )
                if row["session_id"]:
                    conn.execute(
                        """
                        UPDATE sessions
                        SET state = CASE WHEN state IN ('generating', 'evaluating', 'hinting') THEN 'error' ELSE state END,
                            active_operation_id = NULL,
                            last_error_json = ?
                        WHERE id = ? AND active_operation_id = ?
                        """,
                        (err.model_dump_json(), row["session_id"], row["id"]),
                    )
                recovered += 1
        return recovered
