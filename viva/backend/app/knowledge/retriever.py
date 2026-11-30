"""Diff-aware lexical ContextBuilder and 8 bounded read-only snapshot-scoped AI tools."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.config import AppConfig
from app.errors import AppError
from app.knowledge.catalog import TOPICS_BY_ID
from app.security import normalize_snapshot_relpath
from app.storage.db import Database
from app.storage.repositories.knowledge_repo import KnowledgeRepository


@dataclass(slots=True)
class RetrievedContext:
    snapshot_id: str
    lab_id: str
    topic_id: str
    rendered_text: str
    evidence_ids: list[str] = field(default_factory=list)
    source_evidence_ids: list[str] = field(default_factory=list)
    spec_evidence_ids: list[str] = field(default_factory=list)
    has_source_evidence: bool = False
    has_spec_evidence: bool = False
    primary_symbol_name: str | None = None
    primary_file_path: str | None = None


class SnapshotToolExecutor:
    """
    Executes the 8 bounded read-only tools strictly scoped to backend-injected (lab_id, snapshot_id).
    Tracks call count, rounds, output bytes, and duplicate-call guards.
    """

    TOOL_SPECS: list[dict[str, Any]] = [
        {
            "type": "function",
            "function": {
                "name": "get_lab_spec",
                "description": "Retrieve lab assignment specification excerpts for the target topic.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "topic_id": {"type": "string"},
                        "query": {"type": "string"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_files",
                "description": "List files and change/provenance status inside the active snapshot.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "prefix": {"type": "string"},
                        "limit": {"type": "integer"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_source",
                "description": "Search text and symbols inside the active snapshot.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "path_prefix": {"type": "string"},
                        "limit": {"type": "integer"},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_file",
                "description": "Read numbered lines from a file inside the active snapshot.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "start_line": {"type": "integer"},
                        "end_line": {"type": "integer"},
                    },
                    "required": ["path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_symbol",
                "description": "Get symbol definition and source evidence ID by symbol name.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "path": {"type": "string"},
                    },
                    "required": ["name"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_diff",
                "description": "Get unified diff hunks for a path or symbol inside the active snapshot.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "symbol": {"type": "string"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "find_references",
                "description": "Find candidate call/use sites of a symbol inside the active snapshot.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "path": {"type": "string"},
                    },
                    "required": ["symbol"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_dependencies",
                "description": "Get direct callees/callers for a symbol (bounded depth 1-2).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string"},
                        "depth": {"type": "integer"},
                    },
                    "required": ["symbol"],
                },
            },
        },
    ]

    def __init__(
        self,
        db: Database,
        cfg: AppConfig,
        knowledge_repo: KnowledgeRepository,
        *,
        lab_id: str,
        snapshot_id: str,
    ) -> None:
        self._db = db
        self._cfg = cfg
        self._repo = knowledge_repo
        self._lab_id = lab_id
        self._snapshot_id = snapshot_id
        self.calls_made = 0
        self.bytes_emitted = 0
        self._seen_calls: set[str] = set()
        self.tool_trace: list[dict[str, Any]] = []

    def execute(self, tool_name: str, raw_args: dict[str, Any]) -> dict[str, Any]:
        # Enforce call budget and duplicate-call guard
        if self.calls_made >= self._cfg.max_tool_calls:
            return {"error": "TOOL_CALL_BUDGET_EXHAUSTED", "truncated": True}
        sig = f"{tool_name}:{json.dumps(raw_args, sort_keys=True)}"
        if sig in self._seen_calls:
            return {"error": "DUPLICATE_TOOL_CALL", "message": "Gọi lặp lại cùng tham số."}
        self._seen_calls.add(sig)
        self.calls_made += 1

        try:
            result = self._dispatch(tool_name, raw_args)
        except AppError as exc:
            result = {"error": exc.code, "message": exc.message}

        serialized = json.dumps(result, ensure_ascii=False)
        remaining = max(0, self._cfg.max_tool_output_bytes - self.bytes_emitted)
        if len(serialized.encode("utf-8")) > remaining:
            result = {
                "truncated": True,
                "error": "TOOL_OUTPUT_BUDGET_EXHAUSTED",
                "preview": serialized[: min(len(serialized), max(256, remaining))],
            }
            serialized = json.dumps(result, ensure_ascii=False)
        self.bytes_emitted += len(serialized.encode("utf-8"))
        self.tool_trace.append({"tool": tool_name, "bytes": len(serialized.encode("utf-8"))})
        return result

    def _dispatch(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "get_lab_spec":
            topic_id = str(args.get("topic_id") or "")
            q = str(args.get("query") or "").strip().lower()
            with self._db.read() as conn:
                if topic_id:
                    rows = conn.execute(
                        """
                        SELECT DISTINCT e.id, e.path, e.locator, d.extracted_text_json, e.document_id
                        FROM topic_links tl
                        JOIN evidence e ON e.document_id = tl.document_id AND e.locator = tl.spec_locator
                        JOIN documents d ON d.id = e.document_id
                        WHERE tl.snapshot_id = ? AND tl.topic_id = ? AND e.kind = 'spec'
                        LIMIT 6
                        """,
                        (self._snapshot_id, topic_id),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT e.id, e.path, e.locator, d.extracted_text_json, e.document_id
                        FROM evidence e
                        JOIN documents d ON d.id = e.document_id
                        WHERE e.snapshot_id = ? AND e.kind = 'spec'
                        LIMIT 8
                        """,
                        (self._snapshot_id,),
                    ).fetchall()
            excerpts = []
            for r in rows:
                txt = ""
                for sec in json.loads(r["extracted_text_json"] or "[]"):
                    if sec["locator"] == r["locator"]:
                        txt = sec["text"]
                        break
                if q and q not in txt.lower():
                    continue
                excerpts.append({"evidence_id": r["id"], "doc": r["path"], "locator": r["locator"], "text": txt[:1400]})
            return {"excerpts": excerpts[:5], "snapshot_id": self._snapshot_id}

        if tool_name == "list_files":
            prefix = args.get("prefix")
            limit = min(int(args.get("limit") or 50), 100)
            files = self._repo.list_files(
                self._lab_id, snapshot_id=self._snapshot_id, prefix=prefix, limit=limit
            )
            return {
                "snapshot_id": self._snapshot_id,
                "files": [
                    {
                        "path": f.path,
                        "side": f.side,
                        "change_type": f.change_type,
                        "provenance_status": f.provenance_status,
                    }
                    for f in files
                ],
            }

        if tool_name == "search_source":
            query = str(args.get("query") or "")
            prefix = args.get("path_prefix")
            limit = min(int(args.get("limit") or 12), 25)
            matches = self._repo.search(
                self._lab_id, query, snapshot_id=self._snapshot_id, path_prefix=prefix, limit=limit
            )
            return {
                "snapshot_id": self._snapshot_id,
                "matches": [m.model_dump(mode="json") for m in matches],
            }

        if tool_name == "read_file":
            path = str(args.get("path") or "")
            s_ln = int(args.get("start_line") or 1)
            e_ln = int(args.get("end_line") or (s_ln + 120))
            if e_ln - s_ln > 160:
                e_ln = s_ln + 159
            src = self._repo.get_source(
                self._lab_id, path, snapshot_id=self._snapshot_id, start_line=s_ln, end_line=e_ln
            )
            return {
                "snapshot_id": self._snapshot_id,
                "path": src.path,
                "provenance_status": src.provenance_status,
                "change_type": src.change_type,
                "truncated": src.truncated,
                "lines": [{"n": l.line_no, "ct": l.change_type, "t": l.text} for l in src.lines],
            }

        if tool_name == "get_symbol":
            sym_name = str(args.get("name") or "").strip()
            path_filter = normalize_snapshot_relpath(str(args["path"])) if args.get("path") else None
            with self._db.read() as conn:
                sql = """
                    SELECT s.id AS symbol_id, s.name, s.kind, s.start_line, s.end_line,
                           s.change_type, s.provenance_status, sf.path, sf.side, e.id AS evidence_id
                    FROM symbols s
                    JOIN source_files sf ON sf.id = s.source_file_id
                    LEFT JOIN evidence e ON e.symbol_id = s.id AND e.snapshot_id = s.snapshot_id
                    WHERE s.snapshot_id = ? AND s.name = ? AND sf.side = 'current'
                """
                params: list[Any] = [self._snapshot_id, sym_name]
                if path_filter:
                    sql += " AND sf.path = ?"
                    params.append(path_filter)
                rows = conn.execute(sql, params).fetchall()
            candidates = []
            for r in rows[:6]:
                src = self._repo.get_source(
                    self._lab_id,
                    r["path"],
                    snapshot_id=self._snapshot_id,
                    start_line=r["start_line"],
                    end_line=min(r["end_line"], r["start_line"] + 100),
                )
                candidates.append(
                    {
                        "evidence_id": r["evidence_id"],
                        "name": r["name"],
                        "kind": r["kind"],
                        "path": r["path"],
                        "start_line": r["start_line"],
                        "end_line": r["end_line"],
                        "change_type": r["change_type"],
                        "provenance_status": r["provenance_status"],
                        "code": "\n".join(f"{l.line_no}: {l.text}" for l in src.lines),
                    }
                )
            return {"snapshot_id": self._snapshot_id, "candidates": candidates}

        if tool_name == "get_diff":
            path = str(args.get("path")) if args.get("path") else None
            diff = self._repo.get_diff(self._lab_id, snapshot_id=self._snapshot_id, path=path)
            sym_filter = str(args.get("symbol") or "").lower().strip()
            files_data = []
            for f in diff.files[:8]:
                hunks = f.hunks
                if sym_filter:
                    hunks = [h for h in hunks if sym_filter in h.text.lower()]
                if hunks or not sym_filter:
                    files_data.append(
                        {
                            "path": f.path,
                            "change_type": f.change_type,
                            "provenance_status": f.provenance_status,
                            "hunks": [h.text[:1500] for h in hunks[:4]],
                        }
                    )
            return {"snapshot_id": self._snapshot_id, "notice": diff.provenance_notice, "files": files_data}

        if tool_name == "find_references":
            sym = str(args.get("symbol") or "").strip()
            path_filter = normalize_snapshot_relpath(str(args["path"])) if args.get("path") else None
            with self._db.read() as conn:
                rows = conn.execute(
                    """
                    SELECT sr.target_name, sr.confidence, s.name AS caller_name, sf.path, s.start_line, sr.evidence_id
                    FROM symbol_relations sr
                    JOIN symbols s ON s.id = sr.from_symbol_id
                    JOIN source_files sf ON sf.id = s.source_file_id
                    WHERE sr.snapshot_id = ? AND sr.target_name = ?
                    LIMIT 15
                    """,
                    (self._snapshot_id, sym),
                ).fetchall()
            refs = [
                {
                    "caller": r["caller_name"],
                    "path": r["path"],
                    "line": r["start_line"],
                    "evidence_id": r["evidence_id"],
                    "confidence": r["confidence"],
                }
                for r in rows
                if not path_filter or r["path"] == path_filter
            ]
            return {"snapshot_id": self._snapshot_id, "references": refs}

        if tool_name == "get_dependencies":
            sym = str(args.get("symbol") or "").strip()
            depth = max(1, min(int(args.get("depth") or 1), 2))
            with self._db.read() as conn:
                edges = conn.execute(
                    """
                    SELECT s.name AS caller, sr.target_name AS callee, sf.path, sr.confidence, sr.evidence_id
                    FROM symbol_relations sr
                    JOIN symbols s ON s.id = sr.from_symbol_id
                    JOIN source_files sf ON sf.id = s.source_file_id
                    WHERE sr.snapshot_id = ? AND (s.name = ? OR sr.target_name = ?)
                    LIMIT 25
                    """,
                    (self._snapshot_id, sym, sym),
                ).fetchall()
                if depth == 2 and edges:
                    next_names = list({e["callee"] for e in edges} | {e["caller"] for e in edges})[:6]
                    placeholders = ",".join("?" for _ in next_names)
                    more = conn.execute(
                        f"""
                        SELECT s.name AS caller, sr.target_name AS callee, sf.path, sr.confidence, sr.evidence_id
                        FROM symbol_relations sr
                        JOIN symbols s ON s.id = sr.from_symbol_id
                        JOIN source_files sf ON sf.id = s.source_file_id
                        WHERE sr.snapshot_id = ? AND s.name IN ({placeholders})
                        LIMIT 20
                        """,
                        (self._snapshot_id, *next_names),
                    ).fetchall()
                    edges = list(edges) + list(more)
            return {
                "snapshot_id": self._snapshot_id,
                "edges": [
                    {
                        "from": e["caller"],
                        "to": e["callee"],
                        "path": e["path"],
                        "confidence": e["confidence"],
                        "evidence_id": e["evidence_id"],
                    }
                    for e in edges[:30]
                ],
            }

        return {"error": "UNKNOWN_TOOL", "message": f"Công cụ không được hỗ trợ: {tool_name}"}


class ContextBuilder:
    """Builds bounded, diff-aware static context with stable DB evidence IDs."""

    def __init__(self, db: Database, cfg: AppConfig, knowledge_repo: KnowledgeRepository) -> None:
        self._db = db
        self._cfg = cfg
        self._repo = knowledge_repo

    def build_context(
        self,
        *,
        lab_id: str,
        snapshot_id: str,
        topic_id: str,
        category: str,
        strategy: str,
        recent_questions: list[str] | None = None,
        extra_budget_multiplier: float = 1.0,
    ) -> RetrievedContext:
        topic = TOPICS_BY_ID.get(topic_id)
        topic_title = topic.title if topic else topic_id
        budget = int(self._cfg.max_context_chars * extra_budget_multiplier)

        sections: list[str] = [
            f"LAB: {lab_id} | SNAPSHOT: {snapshot_id} | TOPIC: {topic_id} ({topic_title})",
            f"TARGET: category={category}, strategy={strategy}",
        ]
        if recent_questions:
            recent_lines = "\n".join(f"- {q[:120]}" for q in recent_questions[:5])
            sections.append(f"RECENT QUESTIONS TO AVOID DUPLICATING:\n{recent_lines}")

        evidence_ids: list[str] = []
        source_ev_ids: list[str] = []
        spec_ev_ids: list[str] = []
        primary_symbol_name: str | None = None
        primary_file_path: str | None = None

        with self._db.read() as conn:
            # 1. Spec sections linked to topic (or general lab spec fallback)
            spec_rows = conn.execute(
                """
                SELECT DISTINCT e.id, e.path, e.locator, d.extracted_text_json, tl.confidence
                FROM evidence e
                JOIN documents d ON d.id = e.document_id
                LEFT JOIN topic_links tl
                  ON tl.document_id = e.document_id
                 AND tl.spec_locator = e.locator
                 AND tl.snapshot_id = e.snapshot_id
                 AND tl.topic_id = ?
                WHERE e.snapshot_id = ? AND e.kind = 'spec'
                ORDER BY COALESCE(tl.confidence, 0.0) DESC, e.id ASC
                LIMIT 4
                """,
                (topic_id, snapshot_id),
            ).fetchall()

            for sr in spec_rows:
                txt = ""
                for item in json.loads(sr["extracted_text_json"] or "[]"):
                    if item["locator"] == sr["locator"]:
                        txt = item["text"]
                        break
                if not txt:
                    continue
                snippet = txt[:1500]
                spec_ev_ids.append(sr["id"])
                evidence_ids.append(sr["id"])
                sections.append(
                    f"[EVIDENCE id={sr['id']} kind=spec path={sr['path']} locator=\"{sr['locator']}\"]\n{snippet}"
                )

            # 2. Linked symbols (prioritize changed/added functions)
            sym_rows = conn.execute(
                """
                SELECT DISTINCT s.id AS symbol_id, s.name, s.kind, s.start_line, s.end_line,
                       s.change_type, s.provenance_status, sf.path, sf.side,
                       e.id AS evidence_id, COALESCE(tl.confidence, 0.4) AS conf
                FROM topic_links tl
                JOIN symbols s ON s.id = tl.symbol_id
                JOIN source_files sf ON sf.id = s.source_file_id
                JOIN evidence e ON e.symbol_id = s.id AND e.snapshot_id = tl.snapshot_id
                WHERE tl.snapshot_id = ? AND tl.topic_id = ? AND sf.side = 'current'
                ORDER BY
                  CASE s.change_type WHEN 'added' THEN 0 WHEN 'modified' THEN 1 ELSE 2 END,
                  CASE s.kind WHEN 'function' THEN 0 WHEN 'struct' THEN 1 ELSE 2 END,
                  conf DESC
                LIMIT 6
                """,
                (snapshot_id, topic_id),
            ).fetchall()

            # Fallback to linked files' symbols if direct symbol links sparse
            if not sym_rows:
                sym_rows = conn.execute(
                    """
                    SELECT DISTINCT s.id AS symbol_id, s.name, s.kind, s.start_line, s.end_line,
                           s.change_type, s.provenance_status, sf.path, sf.side,
                           e.id AS evidence_id, COALESCE(tl.confidence, 0.4) AS conf
                    FROM topic_links tl
                    JOIN source_files sf ON sf.id = tl.source_file_id
                    JOIN symbols s ON s.source_file_id = sf.id
                    JOIN evidence e ON e.symbol_id = s.id AND e.snapshot_id = tl.snapshot_id
                    WHERE tl.snapshot_id = ? AND tl.topic_id = ? AND sf.side = 'current'
                    ORDER BY
                      CASE s.change_type WHEN 'added' THEN 0 WHEN 'modified' THEN 1 ELSE 2 END,
                      s.start_line ASC
                    LIMIT 6
                    """,
                    (snapshot_id, topic_id),
                ).fetchall()

            seen_sym_ids: set[str] = set()
            for r in sym_rows:
                seen_sym_ids.add(r["symbol_id"])
                if primary_symbol_name is None:
                    primary_symbol_name = r["name"]
                if primary_file_path is None:
                    primary_file_path = r["path"]
                s_ln = r["start_line"]
                e_ln = r["end_line"]
                # Cut large functions cleanly with explicit omitted range
                max_fn_lines = 75
                truncated_note = ""
                read_end = e_ln
                if (e_ln - s_ln + 1) > max_fn_lines:
                    read_end = s_ln + max_fn_lines - 1
                    truncated_note = f"\n/* ... omitted lines {read_end + 1}-{e_ln} ... */"
                try:
                    src = self._repo.get_source(
                        lab_id,
                        r["path"],
                        snapshot_id=snapshot_id,
                        side=r["side"],
                        start_line=s_ln,
                        end_line=read_end,
                    )
                    code_txt = "\n".join(f"{l.line_no}: {l.text}" for l in src.lines) + truncated_note
                except AppError:
                    continue
                source_ev_ids.append(r["evidence_id"])
                evidence_ids.append(r["evidence_id"])
                sections.append(
                    f"[EVIDENCE id={r['evidence_id']} kind=source path={r['path']} symbol={r['name']} "
                    f"side={r['side']} lines={s_ln}-{e_ln} change={r['change_type']} provenance={r['provenance_status']}]\n"
                    f"{code_txt}"
                )

            # 3. Linked source files without symbols (e.g. header/Makefile/usys) or whole small changed files
            file_rows = conn.execute(
                """
                SELECT DISTINCT sf.id, sf.path, sf.side, sf.change_type, sf.provenance_status, sf.line_count
                FROM topic_links tl
                JOIN source_files sf ON sf.id = tl.source_file_id
                WHERE tl.snapshot_id = ? AND tl.topic_id = ? AND sf.side = 'current'
                ORDER BY CASE sf.change_type WHEN 'added' THEN 0 WHEN 'modified' THEN 1 ELSE 2 END
                LIMIT 4
                """,
                (snapshot_id, topic_id),
            ).fetchall()
            for fr in file_rows:
                if primary_file_path is None:
                    primary_file_path = fr["path"]
                # Fetch up to 2 diff hunks for this file
                hunks = conn.execute(
                    """
                    SELECT dh.*, e.id AS evidence_id
                    FROM diff_hunks dh
                    JOIN evidence e ON e.diff_hunk_id = dh.id AND e.snapshot_id = dh.snapshot_id
                    WHERE dh.snapshot_id = ? AND dh.source_file_id = ?
                    LIMIT 3
                    """,
                    (snapshot_id, fr["id"]),
                ).fetchall()
                for h in hunks:
                    source_ev_ids.append(h["evidence_id"])
                    evidence_ids.append(h["evidence_id"])
                    sections.append(
                        f"[EVIDENCE id={h['evidence_id']} kind=diff path={h['new_path']} "
                        f"lines={h['new_start']}-{h['new_start'] + max(1, h['new_count']) - 1} status={h['validation_status']}]\n"
                        f"{h['text'][:1400]}"
                    )

            # 4. 1-hop related callees for enriched tracing context
            if seen_sym_ids:
                placeholders = ",".join("?" for _ in seen_sym_ids)
                rel_rows = conn.execute(
                    f"""
                    SELECT DISTINCT s2.id, s2.name, sf.path, sf.side, s2.start_line, s2.end_line,
                           s2.change_type, s2.provenance_status, e.id AS evidence_id
                    FROM symbol_relations sr
                    JOIN symbols s2 ON s2.id = sr.to_symbol_id
                    JOIN source_files sf ON sf.id = s2.source_file_id
                    JOIN evidence e ON e.symbol_id = s2.id AND e.snapshot_id = sr.snapshot_id
                    WHERE sr.snapshot_id = ? AND sr.from_symbol_id IN ({placeholders})
                    LIMIT 4
                    """,
                    (snapshot_id, *seen_sym_ids),
                ).fetchall()
                for rr in rel_rows:
                    if rr["id"] in seen_sym_ids:
                        continue
                    try:
                        src = self._repo.get_source(
                            lab_id,
                            rr["path"],
                            snapshot_id=snapshot_id,
                            side=rr["side"],
                            start_line=rr["start_line"],
                            end_line=min(rr["end_line"], rr["start_line"] + 40),
                        )
                        code_txt = "\n".join(f"{l.line_no}: {l.text}" for l in src.lines)
                    except AppError:
                        continue
                    source_ev_ids.append(rr["evidence_id"])
                    evidence_ids.append(rr["evidence_id"])
                    sections.append(
                        f"[EVIDENCE id={rr['evidence_id']} kind=source path={rr['path']} symbol={rr['name']} "
                        f"side={rr['side']} lines={rr['start_line']}-{rr['end_line']} relation=1hop_callee]\n"
                        f"{code_txt}"
                    )

        # Enforce total context budget gracefully while keeping primary header & primary evidence
        rendered_parts: list[str] = []
        used_chars = 0
        for sec in sections:
            if used_chars + len(sec) + 2 > budget and len(rendered_parts) >= 2:
                rendered_parts.append("[CONTEXT_TRUNCATED_TO_BUDGET]")
                break
            rendered_parts.append(sec)
            used_chars += len(sec) + 2

        return RetrievedContext(
            snapshot_id=snapshot_id,
            lab_id=lab_id,
            topic_id=topic_id,
            rendered_text="\n\n".join(rendered_parts),
            evidence_ids=list(dict.fromkeys(evidence_ids)),
            source_evidence_ids=list(dict.fromkeys(source_ev_ids)),
            spec_evidence_ids=list(dict.fromkeys(spec_ev_ids)),
            has_source_evidence=len(source_ev_ids) > 0,
            has_spec_evidence=len(spec_ev_ids) > 0,
            primary_symbol_name=primary_symbol_name,
            primary_file_path=primary_file_path,
        )
