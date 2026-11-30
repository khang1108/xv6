"""Unit tests ensuring PublicQuestion and SessionView never leak hidden solutions or evaluation keys."""

from __future__ import annotations

from app.schemas.learning import PublicQuestion, SessionView


def test_public_question_and_session_view_forbid_hidden_fields() -> None:
    pq_fields = set(PublicQuestion.model_fields.keys())
    forbidden = {
        "reference_answer",
        "expected_concepts",
        "expected_concepts_json",
        "possible_misconceptions",
        "misconceptions_json",
        "objective",
        "rubric",
    }
    assert pq_fields.isdisjoint(forbidden)

    sv_fields = set(SessionView.model_fields.keys())
    assert sv_fields.isdisjoint(forbidden)

    pq = PublicQuestion(
        id="q_1",
        prompt_id="p_1",
        kind="primary",
        lab_id="lab01",
        topic_id="lab01:pingpong",
        topic_title="pingpong",
        category="implementation",
        strategy="code_explanation",
        difficulty="basic",
        text="Hàm main dùng pipe ra sao?",
    )
    dumped = pq.model_dump_json()
    for bad in ("reference_answer", "expected_concepts", "possible_misconceptions", "rubric"):
        assert bad not in dumped
