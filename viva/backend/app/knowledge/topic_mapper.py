"""Deterministic topic mapper linking spec sections, source files, symbols, and diff hunks to 12 topics."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.knowledge.catalog import CANONICAL_TOPICS, TopicDef


@dataclass(slots=True)
class TopicLinkCandidate:
    topic_id: str
    source_file_id: str | None = None
    symbol_id: str | None = None
    diff_hunk_id: str | None = None
    document_id: str | None = None
    spec_locator: str | None = None
    confidence: float = 0.5
    origin: str = "deterministic"


def _token_match(text_lower: str, term: str) -> bool:
    t = term.lower()
    if len(t) <= 3 and t.isalnum():
        return re.search(rf"\b{re.escape(t)}\b", text_lower) is not None
    return t in text_lower


def map_snapshot_to_topics(
    lab_id: str,
    *,
    source_files: list[dict],
    symbols: list[dict],
    hunks: list[dict],
    doc_sections: list[dict],
) -> list[TopicLinkCandidate]:
    """Build validated deterministic links between a lab snapshot's artifacts and its canonical topics."""
    lab_topics: list[TopicDef] = [t for t in CANONICAL_TOPICS if t.lab_id == lab_id]
    links: list[TopicLinkCandidate] = []

    for topic in lab_topics:
        slug_lower = topic.slug.lower()

        # 1. Source files matching path hints or changed content
        for sf in source_files:
            if sf["side"] != "current":
                continue
            path_l = sf["path"].lower()
            score = 0.0
            if any(sf["path"] == hint or sf["path"].endswith("/" + hint) for hint in topic.path_hints):
                score += 0.65
            if f"/{slug_lower}." in f"/{path_l}" or slug_lower in path_l:
                score += 0.85
            if sf["change_type"] in {"added", "modified"}:
                content_l = sf["content"].lower()
                anchor_hits = sum(1 for a in topic.anchors if _token_match(content_l, a))
                if anchor_hits >= 2:
                    score += min(0.45, 0.12 * anchor_hits)
            if score >= 0.6:
                links.append(
                    TopicLinkCandidate(
                        topic_id=topic.id,
                        source_file_id=sf["id"],
                        confidence=min(1.0, round(score, 2)),
                        origin="path_and_content",
                    )
                )

        # 2. Symbols matching topic anchors or located in strongly linked files
        for sym in symbols:
            if sym["side"] != "current":
                continue
            sym_l = sym["name"].lower()
            path_l = sym["path"].lower()
            score = 0.0
            if slug_lower in sym_l or any(_token_match(sym_l, a) for a in topic.anchors[:3]):
                score += 0.85
            elif slug_lower in path_l and sym["kind"] == "function":
                score += 0.75
            elif slug_lower in path_l and sym["change_type"] in {"added", "modified"}:
                score += 0.70
            elif sym["change_type"] in {"added", "modified"} and any(
                sym["path"] == hint for hint in topic.path_hints
            ):
                if any(_token_match(sym_l, a) for a in topic.anchors):
                    score += 0.80
                elif sym["kind"] == "function":
                    score += 0.55

            if score >= 0.55:
                links.append(
                    TopicLinkCandidate(
                        topic_id=topic.id,
                        source_file_id=sym["source_file_id"],
                        symbol_id=sym["id"],
                        confidence=min(1.0, round(score, 2)),
                        origin="symbol_match",
                    )
                )

        # 3. Diff hunks matching topic path hints or anchors in hunk text
        for hunk in hunks:
            hp = (hunk["new_path"] or hunk["old_path"]).lower()
            htext = hunk["text"].lower()
            score = 0.0
            if slug_lower in hp or any(hunk["new_path"] == hint or hunk["old_path"] == hint for hint in topic.path_hints):
                score += 0.55
            if any(_token_match(htext, a) for a in topic.anchors[:4]):
                score += 0.35
            if score >= 0.75:
                links.append(
                    TopicLinkCandidate(
                        topic_id=topic.id,
                        diff_hunk_id=hunk["id"],
                        source_file_id=hunk.get("source_file_id"),
                        confidence=min(1.0, round(score, 2)),
                        origin="diff_hunk_match",
                    )
                )

        # 4. Specification / guideline sections matching topic anchors
        for sec in doc_sections:
            txt_l = sec["text"].lower()
            hits = sum(1 for a in topic.anchors if _token_match(txt_l, a))
            if _token_match(txt_l, slug_lower) or hits >= 2:
                conf = min(1.0, 0.5 + 0.15 * hits)
                links.append(
                    TopicLinkCandidate(
                        topic_id=topic.id,
                        document_id=sec["document_id"],
                        spec_locator=sec["locator"],
                        confidence=round(conf, 2),
                        origin="spec_match",
                    )
                )

    return links
