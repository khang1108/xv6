"""Rebuildable Mastery heuristic engine (policy v1)."""

from __future__ import annotations

import json
from typing import Any

from app.storage.db import Database

POLICY_VERSION = "mastery_v1"
SKILLS: tuple[str, ...] = ("theory", "implementation", "workflow", "scenario")


def rebuild_mastery(db: Database) -> None:
    """
    Recompute the entire `mastery` table deterministically from persisted questions,
    prompts, attempts, and evaluations. Snapshot-scoped so new snapshots start clean
    implementation evidence rather than silently inheriting mastery of changed code.
    """
    with db.transaction() as conn:
        conn.execute("DELETE FROM mastery")

        rows = conn.execute(
            """
            SELECT q.id AS question_id,
                   q.topic_id,
                   q.snapshot_id,
                   q.category,
                   q.strategy,
                   q.fingerprint,
                   q.valid_status,
                   a.id AS attempt_id,
                   a.status AS attempt_status,
                   a.assistance_json,
                   a.submitted_at,
                   e.result_status,
                   e.missing_concepts_json,
                   e.misconceptions_json,
                   e.skills_json,
                   e.created_at AS eval_created_at
            FROM evaluations e
            JOIN attempts a ON a.id = e.attempt_id
            JOIN prompts p ON p.id = a.prompt_id
            JOIN questions q ON q.id = p.question_id
            ORDER BY e.created_at ASC
            """
        ).fetchall()

        # Group by (topic_id, snapshot_id, skill)
        buckets: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
        for r in rows:
            if r["valid_status"] != "valid":
                continue
            if r["attempt_status"] != "evaluated":
                continue
            if r["result_status"] == "insufficient_evidence":
                continue

            skills = json.loads(r["skills_json"] or "[]")
            if not skills:
                skills = [r["category"]]
            for sk in skills:
                if sk not in SKILLS:
                    continue
                buckets.setdefault((r["topic_id"], r["snapshot_id"], sk), []).append(dict(r))

        for (topic_id, snapshot_id, skill), events in buckets.items():
            independent_count = 0
            assisted_count = 0
            distinct_indep_variants: set[str] = set()
            last_practiced: str | None = None
            last_indep_correct: str | None = None
            unresolved_gaps: list[str] = []
            has_recent_serious_misconception = False
            indep_correct_count = 0
            assisted_correct_count = 0
            negative_count = 0

            for ev in events:
                assist_raw = json.loads(ev["assistance_json"] or "{}")
                is_assisted = any(bool(v) for v in assist_raw.values())
                ts = ev["eval_created_at"] or ev["submitted_at"]
                last_practiced = ts
                status = ev["result_status"]

                if status == "unclear":
                    # Ambiguous/unclear answers do not count as negative failure
                    continue

                if is_assisted:
                    assisted_count += 1
                    if status == "correct":
                        assisted_correct_count += 1
                else:
                    independent_count += 1
                    if status == "correct":
                        indep_correct_count += 1
                        last_indep_correct = ts
                        distinct_indep_variants.add(f"{ev['strategy']}:{ev['fingerprint']}")
                        unresolved_gaps = []
                        has_recent_serious_misconception = False

                if status in {"partial", "incorrect"}:
                    negative_count += 1
                    for g in json.loads(ev["missing_concepts_json"] or "[]"):
                        if g not in unresolved_gaps:
                            unresolved_gaps.append(g)
                    misc = json.loads(ev["misconceptions_json"] or "[]")
                    if misc or status == "incorrect":
                        has_recent_serious_misconception = True

            total_eligible = independent_count + assisted_count
            if total_eligible == 0:
                level = "unpracticed"
            elif (
                len(distinct_indep_variants) >= 2
                and not has_recent_serious_misconception
                and not unresolved_gaps
            ):
                level = "solid"
            elif indep_correct_count >= 1 or assisted_correct_count >= 1:
                if has_recent_serious_misconception and indep_correct_count == 0:
                    level = "needs_review"
                else:
                    level = "developing"
            elif negative_count > 0:
                level = "needs_review"
            else:
                level = "developing"

            conn.execute(
                """
                INSERT INTO mastery (
                  topic_id, snapshot_id, skill, level, independent_count, assisted_count,
                  distinct_independent_correct, last_practiced_at, last_independent_correct_at,
                  unresolved_gaps_json, policy_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    topic_id,
                    snapshot_id,
                    skill,
                    level,
                    independent_count,
                    assisted_count,
                    len(distinct_indep_variants),
                    last_practiced,
                    last_indep_correct,
                    json.dumps(unresolved_gaps),
                    POLICY_VERSION,
                ),
            )
