"""Adaptive target selector: 0.40*C + 0.35*G + 0.15*R + 0.10*D with repeat & lab-rotation penalties."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from datetime import datetime, timezone

from app.knowledge.catalog import TOPICS_BY_ID
from app.learning.policy import (
    CATEGORY_STRATEGIES,
    COMPREHENSION_STRATEGIES,
    DIFFICULTY_LEVELS,
    WORKFLOW_STRATEGIES,
)
from app.storage.db import Database
from app.storage.repositories.knowledge_repo import KnowledgeRepository


@dataclass(frozen=True, slots=True)
class SelectedTarget:
    lab_id: str
    snapshot_id: str
    topic_id: str
    category: str
    strategy: str
    difficulty: str
    recent_questions: list[str]
    recent_fingerprints: list[str]


def _days_since(iso_ts: str | None) -> float:
    if not iso_ts:
        return 30.0
    try:
        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        delta = datetime.now(timezone.utc) - dt
        return max(0.0, delta.total_seconds() / 86400.0)
    except Exception:
        return 14.0


class TargetSelector:
    def __init__(self, db: Database, krepo: KnowledgeRepository) -> None:
        self._db = db
        self._krepo = krepo

    def select_practice_target(
        self,
        *,
        session_id: str,
        pinned_snapshots: dict[str, str],
        scope: dict,
        strategy_mode: str,
        difficulty_pref: str,
        rng: random.Random | None = None,
    ) -> SelectedTarget:
        chooser = rng or random.Random()
        allowed_labs = set(scope.get("lab_ids") or pinned_snapshots.keys())
        allowed_topics = set(scope.get("topic_ids") or [])

        # Gather eligible (lab_id, snapshot_id, topic_id, category)
        pool: list[tuple[str, str, str, str]] = []
        for lab_id, snap_id in sorted(pinned_snapshots.items()):
            if lab_id not in allowed_labs:
                continue
            topics = self._krepo.list_topics(lab_id, snapshot_id=snap_id)
            for t in topics:
                if allowed_topics and t.id not in allowed_topics:
                    continue
                for cat in t.eligible_categories:
                    if strategy_mode == "workflow" and cat == "theory":
                        # Workflow prioritizes implementation/scenario, fallback theory only if nothing else
                        continue
                    pool.append((lab_id, snap_id, t.id, cat))

        if not pool and strategy_mode == "workflow":
            for lab_id, snap_id in sorted(pinned_snapshots.items()):
                if lab_id not in allowed_labs:
                    continue
                for t in self._krepo.list_topics(lab_id, snapshot_id=snap_id):
                    if allowed_topics and t.id not in allowed_topics:
                        continue
                    for cat in t.eligible_categories:
                        pool.append((lab_id, snap_id, t.id, cat))

        if not pool:
            from app.errors import AppError
            raise AppError(
                "NO_ELIGIBLE_TOPICS",
                "Không có chủ đề phù hợp với bộ lọc và dữ liệu đã import.",
                http_status=422,
            )

        with self._db.read() as conn:
            mastery_rows = conn.execute("SELECT * FROM mastery").fetchall()
            recent_q_rows = conn.execute(
                """
                SELECT q.topic_id, q.category, q.strategy, q.fingerprint, q.text, q.created_at
                FROM questions q
                ORDER BY q.created_at DESC
                LIMIT 24
                """
            ).fetchall()
            sess_q_rows = conn.execute(
                "SELECT topic_id, category, strategy FROM questions WHERE session_id = ? ORDER BY created_at DESC LIMIT 6",
                (session_id,),
            ).fetchall()

        mastery_map = {
            (r["topic_id"], r["snapshot_id"], r["skill"]): dict(r)
            for r in mastery_rows
        }
        practiced_topics = {
            r["topic_id"]
            for r in mastery_rows
            if (r["independent_count"] + r["assisted_count"]) > 0
        }

        strat_counts: dict[str, int] = {}
        for r in recent_q_rows:
            strat_counts[r["strategy"]] = strat_counts.get(r["strategy"], 0) + 1
        max_strat = max(strat_counts.values(), default=1)

        recent_topics_sess = [r["topic_id"] for r in sess_q_rows]
        last_lab = TOPICS_BY_ID[recent_topics_sess[0]].lab_id if recent_topics_sess and recent_topics_sess[0] in TOPICS_BY_ID else None
        recent_questions = [r["text"] for r in recent_q_rows[:6]]
        recent_fps = [r["fingerprint"] for r in recent_q_rows[:12]]

        if strategy_mode == "random":
            lab_id, snap_id, topic_id, cat = chooser.choice(pool)
            strat_choices = CATEGORY_STRATEGIES[cat]
            diff = difficulty_pref if difficulty_pref != "auto" else chooser.choice(DIFFICULTY_LEVELS)
            return SelectedTarget(
                lab_id=lab_id,
                snapshot_id=snap_id,
                topic_id=topic_id,
                category=cat,
                strategy=chooser.choice(strat_choices),
                difficulty=diff,
                recent_questions=recent_questions,
                recent_fingerprints=recent_fps,
            )

        scored: list[tuple[float, tuple[str, str, str, str, str]]] = []
        for lab_id, snap_id, topic_id, cat in pool:
            skill_key = "workflow" if strategy_mode == "workflow" else cat
            m = mastery_map.get((topic_id, snap_id, skill_key))
            if not m:
                c_score = 1.0  # unpracticed
                g_score = 0.0
                r_score = 0.6
            else:
                total_exp = m["independent_count"] + m["assisted_count"]
                c_score = max(0.0, 1.0 - min(1.0, total_exp / 4.0))
                gaps = json.loads(m.get("unresolved_gaps_json") or "[]")
                if m["level"] == "needs_review":
                    g_score = 1.0
                elif gaps:
                    g_score = min(1.0, 0.5 + 0.25 * len(gaps))
                elif m["level"] == "developing":
                    g_score = 0.45
                else:
                    g_score = 0.05
                r_score = min(1.0, _days_since(m.get("last_practiced_at")) / 7.0)

            pool_strats = COMPREHENSION_STRATEGIES.get(cat, CATEGORY_STRATEGIES[cat])
            cand_strategies = (
                tuple(s for s in pool_strats if s in WORKFLOW_STRATEGIES) or pool_strats
                if strategy_mode == "workflow"
                else pool_strats
            )
            # Pick least-used strategy within this category
            best_strat = min(cand_strategies, key=lambda s: strat_counts.get(s, 0))
            d_score = 1.0 - (strat_counts.get(best_strat, 0) / max(1, max_strat))

            if strategy_mode == "coverage":
                priority = 0.70 * c_score + 0.15 * d_score + 0.15 * r_score
            else:
                priority = 0.40 * c_score + 0.35 * g_score + 0.15 * r_score + 0.10 * d_score

            # Repeat topic penalty, unseen-topic boost, & lab rotation boost
            if topic_id not in practiced_topics:
                priority += 0.15
            if topic_id in recent_topics_sess[:2]:
                priority -= 0.35
            elif topic_id in recent_topics_sess:
                priority -= 0.15
            if last_lab and len({l for l, _, _, _ in pool}) > 1 and lab_id != last_lab:
                priority += 0.12

            scored.append((priority, (lab_id, snap_id, topic_id, cat, best_strat)))

        scored.sort(key=lambda item: item[0], reverse=True)
        top_k = scored[: min(3, len(scored))]
        # Deterministic pick of top candidate if gap is large, else sample top candidates
        if len(top_k) == 1 or (top_k[0][0] - top_k[1][0]) > 0.25:
            chosen = top_k[0][1]
        else:
            chosen = chooser.choice(top_k)[1]

        lab_id, snap_id, topic_id, cat, strategy = chosen
        if difficulty_pref != "auto":
            diff = difficulty_pref
        else:
            m = mastery_map.get((topic_id, snap_id, cat))
            if not m or m["level"] in {"unpracticed", "needs_review"}:
                diff = "basic"
            elif m["level"] == "developing":
                diff = "intermediate"
            else:
                diff = "advanced"

        return SelectedTarget(
            lab_id=lab_id,
            snapshot_id=snap_id,
            topic_id=topic_id,
            category=cat,
            strategy=strategy,
            difficulty=diff,
            recent_questions=recent_questions,
            recent_fingerprints=recent_fps,
        )

    def select_mock_slot_target(
        self,
        *,
        session_id: str,
        pinned_snapshots: dict[str, str],
        lab_id: str,
        category: str,
    ) -> SelectedTarget:
        snap_id = pinned_snapshots[lab_id]
        topics = [t for t in self._krepo.list_topics(lab_id, snapshot_id=snap_id) if category in t.eligible_categories]
        if not topics:
            from app.errors import AppError
            raise AppError(
                "MOCK_SLOT_INELIGIBLE",
                f"Lab {lab_id} thiếu dữ liệu hợp lệ cho nhóm câu {category}.",
                http_status=422,
            )

        with self._db.read() as conn:
            used_topics = {
                r["topic_id"]
                for r in conn.execute(
                    "SELECT topic_id FROM questions WHERE session_id = ?", (session_id,)
                ).fetchall()
            }
            recent_q_rows = conn.execute(
                "SELECT fingerprint, text FROM questions WHERE session_id = ? ORDER BY created_at DESC LIMIT 9",
                (session_id,),
            ).fetchall()

        unused = [t for t in topics if t.id not in used_topics]
        chosen_topic = unused[0] if unused else topics[0]
        strat_list = COMPREHENSION_STRATEGIES.get(category, CATEGORY_STRATEGIES[category])
        strategy = strat_list[len(used_topics) % len(strat_list)]

        return SelectedTarget(
            lab_id=lab_id,
            snapshot_id=snap_id,
            topic_id=chosen_topic.id,
            category=category,
            strategy=strategy,
            difficulty="intermediate",
            recent_questions=[r["text"] for r in recent_q_rows],
            recent_fingerprints=[r["fingerprint"] for r in recent_q_rows],
        )
