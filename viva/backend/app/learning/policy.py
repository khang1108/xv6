"""Learning policy, taxonomy strategies, state machine rules, and Mock Viva 9-slot fixed plan."""

from __future__ import annotations

import hashlib
import re
from typing import Literal

CATEGORY_STRATEGIES: dict[str, tuple[str, ...]] = {
    "theory": ("mechanism", "conceptual", "comparison", "misconception"),
    "implementation": ("code_fill_blank", "design_rationale", "execution_tracing", "code_explanation", "code_location"),
    "scenario": ("output_prediction", "what_if", "edge_case", "debugging", "extension"),
}

# Active viva questioning aligns with practical laptop-based OS exams:
# direct when/why understanding, concrete parameter output_prediction, and 1-2 line code_fill_blank.
COMPREHENSION_STRATEGIES: dict[str, tuple[str, ...]] = {
    "theory": ("mechanism", "conceptual", "comparison", "misconception"),
    "implementation": ("code_fill_blank", "design_rationale", "execution_tracing", "code_explanation"),
    "scenario": ("output_prediction", "what_if", "edge_case", "debugging", "extension"),
}

ALL_STRATEGIES: tuple[str, ...] = tuple(
    s for items in CATEGORY_STRATEGIES.values() for s in items
)

WORKFLOW_STRATEGIES: tuple[str, ...] = ("execution_tracing", "mechanism", "what_if", "output_prediction")

DIFFICULTY_LEVELS: tuple[str, ...] = ("basic", "intermediate", "advanced")

MOCK_SLOT_PLAN: tuple[tuple[int, str, Literal["theory", "implementation", "scenario"]], ...] = (
    (1, "lab01", "theory"),
    (2, "lab01", "implementation"),
    (3, "lab01", "scenario"),
    (4, "lab02", "theory"),
    (5, "lab02", "implementation"),
    (6, "lab02", "scenario"),
    (7, "lab03", "theory"),
    (8, "lab03", "implementation"),
    (9, "lab03", "scenario"),
)


def compute_question_fingerprint(topic_id: str, strategy: str, question_text: str) -> str:
    norm = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", question_text.lower())).strip()
    # Strip synthetic turn prefix like "[Lượt 1]" if present
    norm = re.sub(r"^lượt \d+\s*", "", norm)
    raw = f"{topic_id}|{strategy}|{norm[:180]}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def compute_allowed_actions(
    *,
    mode: str,
    state: str,
    revealed_hint_levels: list[int],
    follow_up_count: int = 0,
    deeper_count: int = 0,
    max_deeper: int = 3,
    has_active_question: bool = False,
) -> list[str]:
    if state == "ready":
        return ["next", "end"]
    if state in {"generating", "evaluating", "hinting"}:
        return ["poll", "end"]
    if state == "awaiting_answer":
        if mode == "mock":
            return ["answer", "skip", "end"]
        actions = ["answer", "assistance", "explain", "skip", "end"]
        if len(revealed_hint_levels) < 3:
            actions.append("hint")
        return actions
    if state == "review":
        if mode == "mock":
            return ["next", "end"]
        actions = ["explain", "workflow", "next", "end"]
        if deeper_count < max_deeper and has_active_question:
            actions.append("deeper")
        return actions
    if state == "completed":
        return ["read_review"]
    if state == "error":
        return ["retry", "end"]
    return []
