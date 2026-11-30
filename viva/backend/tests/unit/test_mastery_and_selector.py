"""Unit tests for rebuildable mastery heuristics and C/G/R/D adaptive target selector."""

from __future__ import annotations

import json
import random

from app.config import AppConfig
from app.knowledge.catalog import seed_catalog
from app.knowledge.importer import ImportBundleInput, execute_snapshot_import
from app.learning.mastery import rebuild_mastery
from app.learning.selector import TargetSelector
from app.storage.db import Database, utc_now_iso
from app.storage.repositories.knowledge_repo import KnowledgeRepository


def _setup_db_and_lab(tmp_path):
    cfg = AppConfig.from_env(data_dir=tmp_path / "data")
    cfg.ensure_dirs()
    db = Database(cfg.db_path)
    db.apply_migrations()
    seed_catalog(db)
    krepo = KnowledgeRepository(db, cfg)
    snap = execute_snapshot_import(
        db,
        cfg,
        ImportBundleInput(
            lab_id="lab01",
            spec_files=[("s.txt", b"pingpong pipe fork; primes sieve; cp copy")],
            source_files={
                "user/pingpong.c": "int main(void) { return 0; }\n",
                "user/primes.c": "void primes(int p) {}\n",
                "user/cp.c": "int main(void) { return 0; }\n",
            },
        ),
    )
    return db, krepo, snap.id


def _insert_eval_event(
    db: Database,
    *,
    session_id: str,
    topic_id: str,
    snapshot_id: str,
    strategy: str,
    fingerprint: str,
    valid_status: str,
    attempt_status: str,
    result_status: str,
    assistance: dict,
    missing: list[str] | None = None,
    misconceptions: list[dict] | None = None,
    ts: str,
) -> None:
    import uuid
    qid = f"q_{uuid.uuid4().hex[:10]}"
    pid = f"p_{uuid.uuid4().hex[:10]}"
    aid = f"a_{uuid.uuid4().hex[:10]}"
    eid = f"e_{uuid.uuid4().hex[:10]}"
    with db.transaction() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO sessions (id, mode, scope_json, policy_json, state, state_version, started_at)
            VALUES (?, 'practice', '{}', '{}', 'review', 1, ?)
            """,
            (session_id, ts),
        )
        conn.execute(
            """
            INSERT INTO questions (
              id, session_id, topic_id, snapshot_id, category, strategy, difficulty,
              text, objective, expected_concepts_json, reference_answer, fingerprint,
              model_id, prompt_version, valid_status, created_at
            ) VALUES (?, ?, ?, ?, 'implementation', ?, 'intermediate', 'Q?', 'Obj', '[]', 'Ref', ?, 'stub', 'v1', ?, ?)
            """,
            (qid, session_id, topic_id, snapshot_id, strategy, fingerprint, valid_status, ts),
        )
        conn.execute(
            "INSERT INTO prompts (id, question_id, kind, text, sequence_no, created_at) VALUES (?, ?, 'primary', 'Q?', 1, ?)",
            (pid, qid, ts),
        )
        conn.execute(
            """
            INSERT INTO attempts (id, prompt_id, session_id, answer, status, assistance_json, submitted_at, evaluation_id)
            VALUES (?, ?, ?, 'ans', ?, ?, ?, ?)
            """,
            (aid, pid, session_id, attempt_status, json.dumps(assistance), ts, eid if attempt_status == "evaluated" else None),
        )
        if attempt_status == "evaluated":
            conn.execute(
                """
                INSERT INTO evaluations (
                  id, attempt_id, result_status, correct_concepts_json, missing_concepts_json,
                  misconceptions_json, skills_json, feedback, evidence_ids_json,
                  suggested_action, model_id, prompt_version, created_at
                ) VALUES (?, ?, ?, '[]', ?, ?, '["implementation"]', 'fb', '[]', 'consolidate', 'stub', 'v1', ?)
                """,
                (eid, aid, result_status, json.dumps(missing or []), json.dumps(misconceptions or []), ts),
            )


def test_mastery_solid_requires_two_distinct_independent_correct_and_assisted_never_solid(tmp_path) -> None:
    db, _krepo, snap_id = _setup_db_and_lab(tmp_path)

    # 1. Three assisted correct attempts on pingpong -> still 'developing', NEVER 'solid'!
    for i in range(3):
        _insert_eval_event(
            db,
            session_id="s1",
            topic_id="lab01:pingpong",
            snapshot_id=snap_id,
            strategy=f"strat_{i}",
            fingerprint=f"fp_assist_{i}",
            valid_status="valid",
            attempt_status="evaluated",
            result_status="correct",
            assistance={"hint": True},
            ts=f"2026-11-30T10:0{i}:00Z",
        )
    rebuild_mastery(db)
    with db.read() as conn:
        m = conn.execute(
            "SELECT * FROM mastery WHERE topic_id = 'lab01:pingpong' AND snapshot_id = ? AND skill = 'implementation'",
            (snap_id,),
        ).fetchone()
    assert m["assisted_count"] == 3
    assert m["independent_count"] == 0
    assert m["level"] == "developing"

    # 2. Skipped, invalid, and insufficient_evidence on primes must NOT mark 'needs_review'
    _insert_eval_event(
        db,
        session_id="s1",
        topic_id="lab01:primes",
        snapshot_id=snap_id,
        strategy="code_explanation",
        fingerprint="fp_skip",
        valid_status="valid",
        attempt_status="skipped",
        result_status="incorrect",
        assistance={},
        ts="2026-11-30T10:04:00Z",
    )
    _insert_eval_event(
        db,
        session_id="s1",
        topic_id="lab01:primes",
        snapshot_id=snap_id,
        strategy="code_explanation",
        fingerprint="fp_insuff",
        valid_status="valid",
        attempt_status="evaluated",
        result_status="insufficient_evidence",
        assistance={},
        ts="2026-11-30T10:05:00Z",
    )
    _insert_eval_event(
        db,
        session_id="s1",
        topic_id="lab01:primes",
        snapshot_id=snap_id,
        strategy="code_explanation",
        fingerprint="fp_invalid_q",
        valid_status="invalid",
        attempt_status="evaluated",
        result_status="incorrect",
        assistance={},
        ts="2026-11-30T10:06:00Z",
    )
    rebuild_mastery(db)
    with db.read() as conn:
        m_primes = conn.execute(
            "SELECT * FROM mastery WHERE topic_id = 'lab01:primes' AND snapshot_id = ? AND skill = 'implementation'",
            (snap_id,),
        ).fetchone()
    assert m_primes is None  # remains unpracticed, zero penalty

    # 3. Same fingerprint independent correct twice on cp -> distinct_independent_correct == 1 -> still developing
    for i in range(2):
        _insert_eval_event(
            db,
            session_id="s1",
            topic_id="lab01:cp",
            snapshot_id=snap_id,
            strategy="code_explanation",
            fingerprint="fp_same",
            valid_status="valid",
            attempt_status="evaluated",
            result_status="correct",
            assistance={},
            ts=f"2026-11-30T10:1{i}:00Z",
        )
    rebuild_mastery(db)
    with db.read() as conn:
        m_cp = conn.execute(
            "SELECT * FROM mastery WHERE topic_id = 'lab01:cp' AND snapshot_id = ? AND skill = 'implementation'",
            (snap_id,),
        ).fetchone()
    assert m_cp["distinct_independent_correct"] == 1
    assert m_cp["level"] == "developing"

    # 4. Second DISTINCT variant on cp -> solid!
    _insert_eval_event(
        db,
        session_id="s1",
        topic_id="lab01:cp",
        snapshot_id=snap_id,
        strategy="execution_tracing",
        fingerprint="fp_variant_2",
        valid_status="valid",
        attempt_status="evaluated",
        result_status="correct",
        assistance={},
        ts="2026-11-30T10:15:00Z",
    )
    rebuild_mastery(db)
    with db.read() as conn:
        m_cp2 = conn.execute(
            "SELECT * FROM mastery WHERE topic_id = 'lab01:cp' AND snapshot_id = ? AND skill = 'implementation'",
            (snap_id,),
        ).fetchone()
    assert m_cp2["distinct_independent_correct"] == 2
    assert m_cp2["level"] == "solid"


def test_selector_prioritizes_unseen_and_avoids_repeated_recent_topic(tmp_path) -> None:
    db, krepo, snap_id = _setup_db_and_lab(tmp_path)
    # Mark pingpong and primes as solid; leave cp unseen
    for tid in ("lab01:pingpong", "lab01:primes"):
        for idx in range(2):
            _insert_eval_event(
                db,
                session_id="s_sel",
                topic_id=tid,
                snapshot_id=snap_id,
                strategy=f"s{idx}",
                fingerprint=f"fp_{tid}_{idx}",
                valid_status="valid",
                attempt_status="evaluated",
                result_status="correct",
                assistance={},
                ts="2026-11-30T10:00:00Z",
            )
    rebuild_mastery(db)

    selector = TargetSelector(db, krepo)
    target = selector.select_practice_target(
        session_id="s_new",
        pinned_snapshots={"lab01": snap_id},
        scope={"lab_ids": ["lab01"], "topic_ids": ["lab01:pingpong", "lab01:primes", "lab01:cp"]},
        strategy_mode="adaptive",
        difficulty_pref="auto",
        rng=random.Random(42),
    )
    assert target.topic_id == "lab01:cp"
