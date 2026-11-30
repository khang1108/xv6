"""Repository for derived mastery progress matrix and paginated session history."""

from __future__ import annotations

import json
from typing import Any

from app.learning.mastery import POLICY_VERSION, SKILLS
from app.schemas.progress import (
    CoverageSummary,
    HistoryListResponse,
    ProgressView,
    SessionHistoryItem,
    SkillCell,
    TopicProgressRow,
)
from app.storage.db import Database
from app.storage.repositories.knowledge_repo import KnowledgeRepository


class ProgressRepository:
    def __init__(self, db: Database, krepo: KnowledgeRepository) -> None:
        self._db = db
        self._krepo = krepo

    def get_progress(self, lab_id: str | None = None) -> ProgressView:
        labs = self._krepo.list_labs()
        if lab_id:
            labs = [l for l in labs if l.id == lab_id]

        with self._db.read() as conn:
            mastery_rows = conn.execute("SELECT * FROM mastery").fetchall()

        mastery_map = {
            (r["topic_id"], r["snapshot_id"], r["skill"]): dict(r)
            for r in mastery_rows
        }

        rows: list[TopicProgressRow] = []
        eligible_cells = 0
        practiced_cells = 0

        for lab in labs:
            snap_id = lab.active_snapshot.id if lab.active_snapshot else None
            topics = self._krepo.list_topics(lab.id, snapshot_id=snap_id)
            for t in topics:
                elig_cats = set(t.eligible_categories)
                skill_elig = {
                    "theory": "theory" in elig_cats,
                    "implementation": "implementation" in elig_cats,
                    "workflow": "implementation" in elig_cats,
                    "scenario": "scenario" in elig_cats,
                }
                cells: dict[str, SkillCell] = {}
                for sk in SKILLS:
                    is_elig = skill_elig[sk]
                    if is_elig:
                        eligible_cells += 1
                    m = mastery_map.get((t.id, snap_id, sk)) if snap_id else None
                    if m:
                        if is_elig and (m["independent_count"] + m["assisted_count"]) > 0:
                            practiced_cells += 1
                        cells[sk] = SkillCell(
                            skill=sk,  # type: ignore[arg-type]
                            level=m["level"],
                            eligible=is_elig,
                            independent_count=m["independent_count"],
                            assisted_count=m["assisted_count"],
                            distinct_independent_correct=m["distinct_independent_correct"],
                            last_practiced_at=m["last_practiced_at"],
                            unresolved_gaps=json.loads(m["unresolved_gaps_json"] or "[]"),
                        )
                    else:
                        cells[sk] = SkillCell(skill=sk, eligible=is_elig)  # type: ignore[arg-type]

                rows.append(
                    TopicProgressRow(
                        topic_id=t.id,
                        lab_id=lab.id,
                        slug=t.slug,
                        title=t.title,
                        snapshot_id=snap_id,
                        cells=cells,  # type: ignore[arg-type]
                    )
                )

        return ProgressView(
            policy_version=POLICY_VERSION,
            coverage=CoverageSummary(
                practiced_cells=practiced_cells,
                eligible_cells=eligible_cells,
            ),
            rows=rows,
        )

    def list_history(
        self,
        *,
        mode: str | None = None,
        lab_id: str | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> HistoryListResponse:
        offset = 0
        if cursor and cursor.isdigit():
            offset = int(cursor)

        sql = "SELECT * FROM sessions WHERE 1=1"
        params: list[Any] = []
        if mode in {"practice", "mock"}:
            sql += " AND mode = ?"
            params.append(mode)
        if lab_id:
            sql += " AND id IN (SELECT session_id FROM session_snapshots WHERE lab_id = ?)"
            params.append(lab_id)
        sql += " ORDER BY started_at DESC, id DESC LIMIT ? OFFSET ?"
        params.extend([limit + 1, offset])

        with self._db.read() as conn:
            sess_rows = conn.execute(sql, params).fetchall()
            has_more = len(sess_rows) > limit
            page_rows = sess_rows[:limit]
            items: list[SessionHistoryItem] = []
            for s in page_rows:
                snaps = conn.execute(
                    "SELECT lab_id FROM session_snapshots WHERE session_id = ? ORDER BY lab_id",
                    (s["id"],),
                ).fetchall()
                q_topics = conn.execute(
                    "SELECT DISTINCT topic_id FROM questions WHERE session_id = ? ORDER BY created_at",
                    (s["id"],),
                ).fetchall()
                items.append(
                    SessionHistoryItem(
                        id=s["id"],
                        mode=s["mode"],
                        state=s["state"],
                        primary_count=s["primary_count"],
                        completion_reason=s["completion_reason"],
                        started_at=s["started_at"],
                        ended_at=s["ended_at"],
                        labs=[r["lab_id"] for r in snaps],
                        topics=[r["topic_id"] for r in q_topics],
                    )
                )

        next_cursor = str(offset + limit) if has_more else None
        return HistoryListResponse(items=items, next_cursor=next_cursor)
