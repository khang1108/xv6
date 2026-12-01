"""Repository for Code Lab automated submission results."""

from __future__ import annotations

import json

from app.schemas.codelab import SubmissionSummary, SubmitGradeResponse
from app.storage.db import Database


class CodelabRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def save_submission(self, grade: SubmitGradeResponse) -> None:
        results_json = json.dumps([r.model_dump(mode="json") for r in grade.results], ensure_ascii=False)
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO codelab_submissions (
                  id, topic_id, slug, compile_ok, passed_all, passed_count, total_count,
                  compile_output, results_json, duration_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    grade.submission_id,
                    grade.topic_id,
                    grade.slug,
                    1 if grade.compile_ok else 0,
                    1 if grade.passed_all else 0,
                    grade.passed_count,
                    grade.total_count,
                    grade.compile_output[:60_000],
                    results_json,
                    grade.total_duration_ms,
                    grade.created_at,
                ),
            )

    def list_submissions(self, slug: str, limit: int = 20) -> list[SubmissionSummary]:
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT id, passed_all, passed_count, total_count, compile_ok, duration_ms, created_at
                FROM codelab_submissions
                WHERE slug = ?
                ORDER BY created_at DESC, rowid DESC
                LIMIT ?
                """,
                (slug, limit),
            ).fetchall()
        return [
            SubmissionSummary(
                id=row["id"],
                passed_all=bool(row["passed_all"]),
                passed_count=int(row["passed_count"]),
                total_count=int(row["total_count"]),
                compile_ok=bool(row["compile_ok"]),
                duration_ms=int(row["duration_ms"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def get_status_by_slug(self) -> dict[str, tuple[str, SubmissionSummary]]:
        """Return latest status ('solved' | 'attempted') and last submission per exercise slug."""
        with self._db.read() as conn:
            rows = conn.execute(
                """
                SELECT id, slug, passed_all, passed_count, total_count, compile_ok, duration_ms, created_at
                FROM codelab_submissions
                ORDER BY created_at DESC, rowid DESC
                """
            ).fetchall()
        solved_slugs: set[str] = {row["slug"] for row in rows if bool(row["passed_all"])}
        latest: dict[str, tuple[str, SubmissionSummary]] = {}
        for row in rows:
            slug = row["slug"]
            if slug in latest:
                continue
            status = "solved" if slug in solved_slugs else "attempted"
            latest[slug] = (
                status,
                SubmissionSummary(
                    id=row["id"],
                    passed_all=bool(row["passed_all"]),
                    passed_count=int(row["passed_count"]),
                    total_count=int(row["total_count"]),
                    compile_ok=bool(row["compile_ok"]),
                    duration_ms=int(row["duration_ms"]),
                    created_at=row["created_at"],
                ),
            )
        return latest
