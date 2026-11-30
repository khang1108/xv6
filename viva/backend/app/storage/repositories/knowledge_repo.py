"""Repository for labs, topics, snapshots, files, symbols, diffs, and evidence resolution."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from app.config import AppConfig
from app.errors import AppError
from app.knowledge.catalog import LABS_BY_ID
from app.schemas.common import SourceRef, SpecRef
from app.schemas.knowledge import (
    DiffFileView,
    DiffHunkView,
    DiffResponse,
    EvidenceDetail,
    FileEntry,
    LabSummary,
    SearchMatch,
    SnapshotSummary,
    SourceLine,
    SourceResponse,
    SymbolEntry,
    TopicSummary,
)
from app.security import normalize_snapshot_relpath
from app.storage.db import Database


class KnowledgeRepository:
    def __init__(self, db: Database, cfg: AppConfig) -> None:
        self._db = db
        self._cfg = cfg

    @staticmethod
    def _row_to_snapshot(row, active_id: str | None) -> SnapshotSummary:
        return SnapshotSummary(
            id=row["id"],
            lab_id=row["lab_id"],
            content_hash=row["content_hash"],
            baseline_commit=row["baseline_commit"],
            readiness=row["readiness"],
            provenance_status=row["provenance_status"],
            validation=json.loads(row["validation_json"] or "{}"),
            warnings=json.loads(row["warnings_json"] or "[]"),
            index_version=row["index_version"],
            created_at=row["created_at"],
            is_active=(row["id"] == active_id),
        )

    def list_labs(self) -> list[LabSummary]:
        with self._db.read() as conn:
            lab_rows = conn.execute("SELECT * FROM labs ORDER BY id").fetchall()
            out: list[LabSummary] = []
            for lab in lab_rows:
                topic_count = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM topics WHERE lab_id = ?", (lab["id"],)
                ).fetchone()["cnt"]
                snap_row = None
                if lab["active_snapshot_id"]:
                    snap_row = conn.execute(
                        "SELECT * FROM snapshots WHERE id = ?", (lab["active_snapshot_id"],)
                    ).fetchone()
                snap = self._row_to_snapshot(snap_row, lab["active_snapshot_id"]) if snap_row else None
                out.append(
                    LabSummary(
                        id=lab["id"],
                        title=lab["title"],
                        description=lab["description"],
                        topic_count=topic_count,
                        readiness=snap.readiness if snap else "missing",
                        provenance_status=snap.provenance_status if snap else "unknown",
                        active_snapshot=snap,
                        warnings=snap.warnings if snap else [],
                    )
                )
        return out

    def get_lab_or_404(self, lab_id: str) -> dict[str, Any]:
        if lab_id not in LABS_BY_ID:
            raise AppError("LAB_NOT_FOUND", f"Không tìm thấy lab '{lab_id}'.", http_status=404)
        with self._db.read() as conn:
            row = conn.execute("SELECT * FROM labs WHERE id = ?", (lab_id,)).fetchone()
        if not row:
            raise AppError("LAB_NOT_FOUND", f"Không tìm thấy lab '{lab_id}'.", http_status=404)
        return dict(row)

    def get_snapshot_or_404(self, lab_id: str, snapshot_id: str | None = None) -> dict[str, Any]:
        lab = self.get_lab_or_404(lab_id)
        target_id = snapshot_id or lab["active_snapshot_id"]
        if not target_id:
            raise AppError(
                "SNAPSHOT_NOT_FOUND",
                f"Lab {lab_id} chưa được import snapshot nào.",
                http_status=404,
            )
        with self._db.read() as conn:
            row = conn.execute(
                "SELECT * FROM snapshots WHERE id = ? AND lab_id = ?",
                (target_id, lab_id),
            ).fetchone()
        if not row:
            raise AppError(
                "SNAPSHOT_NOT_FOUND",
                f"Snapshot '{target_id}' không tồn tại hoặc không thuộc {lab_id}.",
                http_status=404,
            )
        return dict(row)

    def list_snapshots(self, lab_id: str) -> list[SnapshotSummary]:
        lab = self.get_lab_or_404(lab_id)
        with self._db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM snapshots WHERE lab_id = ? ORDER BY created_at DESC",
                (lab_id,),
            ).fetchall()
        return [self._row_to_snapshot(r, lab["active_snapshot_id"]) for r in rows]

    def list_topics(self, lab_id: str, snapshot_id: str | None = None) -> list[TopicSummary]:
        lab = self.get_lab_or_404(lab_id)
        snap_id = snapshot_id or lab["active_snapshot_id"]
        with self._db.read() as conn:
            topic_rows = conn.execute(
                "SELECT * FROM topics WHERE lab_id = ? ORDER BY display_order",
                (lab_id,),
            ).fetchall()
            snap_row = (
                conn.execute("SELECT * FROM snapshots WHERE id = ? AND lab_id = ?", (snap_id, lab_id)).fetchone()
                if snap_id
                else None
            )
            has_docs = False
            has_source = False
            if snap_row:
                has_docs = (
                    conn.execute("SELECT 1 FROM documents WHERE snapshot_id = ? LIMIT 1", (snap_id,)).fetchone()
                    is not None
                )
                has_source = (
                    conn.execute(
                        "SELECT 1 FROM source_files WHERE snapshot_id = ? AND side = 'current' LIMIT 1",
                        (snap_id,),
                    ).fetchone()
                    is not None
                )

            out: list[TopicSummary] = []
            for t in topic_rows:
                eligible: list[str] = []
                link_count = 0
                if snap_row and snap_row["readiness"] != "failed":
                    links = conn.execute(
                        """
                        SELECT source_file_id, symbol_id, diff_hunk_id, document_id
                        FROM topic_links
                        WHERE snapshot_id = ? AND topic_id = ?
                        """,
                        (snap_id, t["id"]),
                    ).fetchall()
                    link_count = len(links)
                    has_topic_doc = any(l["document_id"] is not None for l in links)
                    has_topic_code = any(
                        l["source_file_id"] is not None or l["symbol_id"] is not None or l["diff_hunk_id"] is not None
                        for l in links
                    )
                    if has_docs and (has_topic_doc or snap_row["readiness"] in {"ready", "partial"}):
                        eligible.append("theory")
                    if has_source and has_topic_code:
                        eligible.extend(["implementation", "scenario"])
                out.append(
                    TopicSummary(
                        id=t["id"],
                        lab_id=t["lab_id"],
                        slug=t["slug"],
                        title=t["title"],
                        display_order=t["display_order"],
                        eligible_categories=eligible,  # type: ignore[arg-type]
                        link_count=link_count,
                        anchors=json.loads(t["anchors_json"] or "[]"),
                    )
                )
        return out

    def list_files(
        self,
        lab_id: str,
        snapshot_id: str | None = None,
        prefix: str | None = None,
        side: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[FileEntry]:
        snap = self.get_snapshot_or_404(lab_id, snapshot_id)
        params: list[Any] = [snap["id"]]
        sql = """
            SELECT sf.*, COUNT(sym.id) AS symbol_count
            FROM source_files sf
            LEFT JOIN symbols sym ON sym.source_file_id = sf.id
            WHERE sf.snapshot_id = ?
        """
        if side in {"current", "baseline"}:
            sql += " AND sf.side = ?"
            params.append(side)
        else:
            sql += " AND (sf.side = 'current' OR sf.change_type = 'removed')"
        if prefix:
            norm_prefix = normalize_snapshot_relpath(prefix)
            sql += " AND sf.path LIKE ?"
            params.append(f"{norm_prefix}%")
        sql += " GROUP BY sf.id ORDER BY sf.path ASC, sf.side ASC LIMIT ? OFFSET ?"
        params.extend([max(1, min(limit, 500)), max(0, offset)])

        with self._db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            FileEntry(
                path=r["path"],
                side=r["side"],
                line_count=r["line_count"],
                change_type=r["change_type"],
                provenance_status=r["provenance_status"],
                symbol_count=r["symbol_count"],
            )
            for r in rows
        ]

    def _read_snapshot_file_text(self, storage_key: str, side: str, relpath: str) -> str:
        snap_root = (self._cfg.data_dir / storage_key).resolve()
        sub = "source" if side == "current" else "baseline"
        file_path = (snap_root / sub / relpath).resolve()
        base_sub = (snap_root / sub).resolve()
        if not str(file_path).startswith(str(base_sub) + "/") or not file_path.is_file():
            raise AppError(
                "SOURCE_FILE_NOT_FOUND",
                f"Không tìm thấy tệp '{relpath}' ({side}) trong snapshot.",
                http_status=404,
            )
        return file_path.read_text(encoding="utf-8", errors="replace")

    def get_source(
        self,
        lab_id: str,
        path: str,
        *,
        snapshot_id: str | None = None,
        side: str = "current",
        start_line: int | None = None,
        end_line: int | None = None,
    ) -> SourceResponse:
        if side not in {"current", "baseline"}:
            raise AppError("INVALID_SIDE", "Tham số side phải là 'current' hoặc 'baseline'.", http_status=400)
        rel = normalize_snapshot_relpath(path)
        snap = self.get_snapshot_or_404(lab_id, snapshot_id)
        with self._db.read() as conn:
            sf = conn.execute(
                "SELECT * FROM source_files WHERE snapshot_id = ? AND path = ? AND side = ?",
                (snap["id"], rel, side),
            ).fetchone()
            if not sf:
                raise AppError(
                    "SOURCE_FILE_NOT_FOUND",
                    f"Không có tệp '{rel}' ở side '{side}' trong snapshot {snap['id']}.",
                    http_status=404,
                )
            sym_rows = conn.execute(
                "SELECT * FROM symbols WHERE source_file_id = ? ORDER BY start_line ASC",
                (sf["id"],),
            ).fetchall()

        text = self._read_snapshot_file_text(snap["storage_key"], side, rel)
        raw_lines = text.splitlines()
        total = len(raw_lines)
        lp_raw = json.loads(sf["line_provenance_json"] or "[]")
        lp_map = {int(item["line_no"]): (item["change_type"], item["provenance_status"]) for item in lp_raw}

        s_line = max(1, start_line or 1)
        if total == 0:
            return SourceResponse(
                snapshot_id=snap["id"],
                path=rel,
                side=side,  # type: ignore[arg-type]
                start_line=1,
                end_line=1,
                total_lines=0,
                change_type=sf["change_type"],
                provenance_status=sf["provenance_status"],
                lines=[],
                symbols=[],
                truncated=False,
            )

        requested_end = min(total, end_line if end_line is not None else total)
        if requested_end < s_line:
            requested_end = s_line
        truncated = False
        if (requested_end - s_line + 1) > self._cfg.max_source_read_lines:
            requested_end = s_line + self._cfg.max_source_read_lines - 1
            truncated = True

        lines_out: list[SourceLine] = []
        for ln in range(s_line, requested_end + 1):
            ct, ps = lp_map.get(ln, (sf["change_type"] if sf["change_type"] in {"added", "removed"} else "unchanged", sf["provenance_status"]))
            lines_out.append(
                SourceLine(
                    line_no=ln,
                    text=raw_lines[ln - 1],
                    change_type=ct,  # type: ignore[arg-type]
                    provenance_status=ps,  # type: ignore[arg-type]
                )
            )

        symbols_out = [
            SymbolEntry(
                id=s["id"],
                name=s["name"],
                kind=s["kind"],
                start_line=s["start_line"],
                end_line=s["end_line"],
                change_type=s["change_type"],
                provenance_status=s["provenance_status"],
            )
            for s in sym_rows
        ]
        return SourceResponse(
            snapshot_id=snap["id"],
            path=rel,
            side=side,  # type: ignore[arg-type]
            start_line=s_line,
            end_line=requested_end,
            total_lines=total,
            change_type=sf["change_type"],
            provenance_status=sf["provenance_status"],
            lines=lines_out,
            symbols=symbols_out,
            truncated=truncated,
        )

    def get_diff(
        self,
        lab_id: str,
        *,
        snapshot_id: str | None = None,
        path: str | None = None,
    ) -> DiffResponse:
        snap = self.get_snapshot_or_404(lab_id, snapshot_id)
        rel_filter = normalize_snapshot_relpath(path) if path else None
        with self._db.read() as conn:
            hunk_rows = conn.execute(
                "SELECT * FROM diff_hunks WHERE snapshot_id = ? ORDER BY new_path ASC, new_start ASC",
                (snap["id"],),
            ).fetchall()
            sf_rows = conn.execute(
                "SELECT * FROM source_files WHERE snapshot_id = ?",
                (snap["id"],),
            ).fetchall()

        sf_by_key = {(r["path"], r["side"]): dict(r) for r in sf_rows}
        hunks_by_path: dict[str, list[DiffHunkView]] = {}
        for h in hunk_rows:
            p = h["new_path"] if h["new_path"] != "/dev/null" else h["old_path"]
            if rel_filter and p != rel_filter:
                continue
            hunks_by_path.setdefault(p, []).append(
                DiffHunkView(
                    id=h["id"],
                    old_path=h["old_path"],
                    new_path=h["new_path"],
                    old_start=h["old_start"],
                    old_count=h["old_count"],
                    new_start=h["new_start"],
                    new_count=h["new_count"],
                    text=h["text"],
                    validation_status=h["validation_status"],
                )
            )

        candidate_paths = set(hunks_by_path.keys())
        for (p, side), sf in sf_by_key.items():
            if rel_filter and p != rel_filter:
                continue
            if sf["change_type"] != "unchanged":
                candidate_paths.add(p)
        if rel_filter and rel_filter not in candidate_paths:
            if (rel_filter, "current") in sf_by_key or (rel_filter, "baseline") in sf_by_key:
                candidate_paths.add(rel_filter)

        files_out: list[DiffFileView] = []
        for p in sorted(candidate_paths):
            cur_sf = sf_by_key.get((p, "current"))
            base_sf = sf_by_key.get((p, "baseline"))
            cur_txt = None
            base_txt = None
            if cur_sf:
                try:
                    cur_txt = self._read_snapshot_file_text(snap["storage_key"], "current", p)
                except AppError:
                    cur_txt = None
            if base_sf:
                try:
                    base_txt = self._read_snapshot_file_text(snap["storage_key"], "baseline", p)
                except AppError:
                    base_txt = None
            ref_sf = cur_sf or base_sf
            files_out.append(
                DiffFileView(
                    path=p,
                    change_type=ref_sf["change_type"] if ref_sf else "modified",
                    provenance_status=ref_sf["provenance_status"] if ref_sf else "unknown",
                    has_baseline=base_txt is not None,
                    current_text=cur_txt,
                    baseline_text=base_txt,
                    hunks=hunks_by_path.get(p, []),
                )
            )

        if snap["provenance_status"] == "verified_baseline":
            notice = "Đã đối chiếu chính xác với baseline gốc."
        elif snap["provenance_status"] == "patch_supported":
            notice = "Diff dựa trên tệp patch đã cung cấp; các dòng ngoài hunk chưa có baseline để khẳng định unchanged."
        else:
            notice = "Chưa có baseline hoặc patch khớp hoàn toàn; nguồn gốc thay đổi được đánh dấu là unknown."

        return DiffResponse(snapshot_id=snap["id"], files=files_out, provenance_notice=notice)

    def search(
        self,
        lab_id: str,
        q: str,
        *,
        snapshot_id: str | None = None,
        path_prefix: str | None = None,
        limit: int = 20,
    ) -> list[SearchMatch]:
        snap = self.get_snapshot_or_404(lab_id, snapshot_id)
        query = q.strip().lower()
        if not query:
            return []
        norm_prefix = normalize_snapshot_relpath(path_prefix) if path_prefix else None
        limit = max(1, min(limit, 50))
        matches: list[SearchMatch] = []

        with self._db.read() as conn:
            ev_rows = conn.execute(
                """
                SELECT * FROM evidence
                WHERE snapshot_id = ?
                ORDER BY CASE change_type WHEN 'added' THEN 0 WHEN 'modified' THEN 1 WHEN 'removed' THEN 2 ELSE 3 END
                """,
                (snap["id"],),
            ).fetchall()
            doc_rows = conn.execute(
                "SELECT id, name, extracted_text_json FROM documents WHERE snapshot_id = ?",
                (snap["id"],),
            ).fetchall()

        doc_sections_map: dict[tuple[str, str], str] = {}
        for d in doc_rows:
            for sec in json.loads(d["extracted_text_json"] or "[]"):
                doc_sections_map[(d["id"], sec["locator"])] = sec["text"]

        file_cache: dict[tuple[str, str], list[str]] = {}
        for ev in ev_rows:
            if norm_prefix and not ev["path"].startswith(norm_prefix):
                continue
            if ev["kind"] == "spec":
                txt = doc_sections_map.get((ev["document_id"], ev["locator"]), "")
                if query in txt.lower() or query in ev["path"].lower():
                    idx = txt.lower().find(query)
                    start = max(0, idx - 60)
                    snippet = txt[start : start + 220].replace("\n", " ")
                    matches.append(
                        SearchMatch(
                            kind="spec",
                            evidence_id=ev["id"],
                            path=ev["path"],
                            locator=ev["locator"],
                            snippet=snippet,
                            change_type="unchanged",
                            provenance_status="verified_baseline",
                        )
                    )
            else:
                key = (ev["path"], ev["side"])
                if key not in file_cache:
                    try:
                        file_cache[key] = self._read_snapshot_file_text(snap["storage_key"], ev["side"], ev["path"]).splitlines()
                    except AppError:
                        file_cache[key] = []
                lines = file_cache[key]
                s_ln = ev["start_line"] or 1
                e_ln = ev["end_line"] or min(len(lines), s_ln + 15)
                excerpt = "\n".join(lines[max(0, s_ln - 1) : min(len(lines), e_ln)])
                sym_match = ev["symbol_name"] and query in ev["symbol_name"].lower()
                if sym_match or query in excerpt.lower() or query in ev["path"].lower():
                    matches.append(
                        SearchMatch(
                            kind=ev["kind"],
                            evidence_id=ev["id"],
                            path=ev["path"],
                            symbol=ev["symbol_name"],
                            side=ev["side"],
                            start_line=s_ln,
                            end_line=e_ln,
                            snippet=excerpt[:320],
                            change_type=ev["change_type"],
                            provenance_status=ev["provenance_status"],
                        )
                    )
            if len(matches) >= limit:
                break

        return matches

    def resolve_evidence(self, evidence_id: str, expected_snapshot_id: str | None = None) -> EvidenceDetail:
        with self._db.read() as conn:
            ev = conn.execute("SELECT * FROM evidence WHERE id = ?", (evidence_id,)).fetchone()
            if not ev:
                raise AppError("EVIDENCE_NOT_FOUND", f"Không tìm thấy bằng chứng '{evidence_id}'.", http_status=404)
            if expected_snapshot_id and ev["snapshot_id"] != expected_snapshot_id:
                raise AppError(
                    "CROSS_SNAPSHOT_EVIDENCE",
                    "Bằng chứng không thuộc snapshot của phiên hiện tại.",
                    http_status=422,
                )
            snap = conn.execute("SELECT * FROM snapshots WHERE id = ?", (ev["snapshot_id"],)).fetchone()
            if not snap:
                raise AppError("SNAPSHOT_NOT_FOUND", "Snapshot của bằng chứng không còn tồn tại.", http_status=404)

            excerpt = ""
            if ev["kind"] == "spec":
                doc = conn.execute("SELECT extracted_text_json FROM documents WHERE id = ?", (ev["document_id"],)).fetchone()
                if doc:
                    for sec in json.loads(doc["extracted_text_json"] or "[]"):
                        if sec["locator"] == ev["locator"]:
                            excerpt = sec["text"]
                            break
            else:
                try:
                    lines = self._read_snapshot_file_text(snap["storage_key"], ev["side"], ev["path"]).splitlines()
                    s_ln = ev["start_line"] or 1
                    e_ln = ev["end_line"] or s_ln
                    excerpt = "\n".join(lines[max(0, s_ln - 1) : min(len(lines), e_ln)])
                except AppError:
                    if ev["diff_hunk_id"]:
                        h = conn.execute("SELECT text FROM diff_hunks WHERE id = ?", (ev["diff_hunk_id"],)).fetchone()
                        excerpt = h["text"] if h else ""

        return EvidenceDetail(
            id=ev["id"],
            snapshot_id=ev["snapshot_id"],
            kind=ev["kind"],
            path=ev["path"],
            symbol=ev["symbol_name"],
            side=ev["side"],
            start_line=ev["start_line"],
            end_line=ev["end_line"],
            locator=ev["locator"],
            change_type=ev["change_type"],
            provenance_status=ev["provenance_status"],
            excerpt=excerpt,
        )

    def resolve_source_refs(self, snapshot_id: str, evidence_ids: list[str]) -> list[SourceRef]:
        if not evidence_ids:
            return []
        refs: list[SourceRef] = []
        seen: set[str] = set()
        with self._db.read() as conn:
            for eid in evidence_ids:
                if eid in seen:
                    continue
                ev = conn.execute(
                    "SELECT * FROM evidence WHERE id = ? AND snapshot_id = ?",
                    (eid, snapshot_id),
                ).fetchone()
                if not ev or ev["kind"] == "spec":
                    continue
                seen.add(eid)
                s_ln = max(1, int(ev["start_line"] or 1))
                e_ln = max(s_ln, int(ev["end_line"] or s_ln))
                refs.append(
                    SourceRef(
                        id=ev["id"],
                        snapshot_id=ev["snapshot_id"],
                        path=ev["path"],
                        symbol=ev["symbol_name"],
                        side=ev["side"],
                        start_line=s_ln,
                        end_line=e_ln,
                        change_type=ev["change_type"],
                        provenance_status=ev["provenance_status"],
                    )
                )
        return refs

    def resolve_spec_refs(self, snapshot_id: str, evidence_ids: list[str]) -> list[SpecRef]:
        if not evidence_ids:
            return []
        refs: list[SpecRef] = []
        seen: set[str] = set()
        with self._db.read() as conn:
            for eid in evidence_ids:
                if eid in seen:
                    continue
                ev = conn.execute(
                    """
                    SELECT e.*, d.name AS doc_name, d.role AS doc_role
                    FROM evidence e
                    JOIN documents d ON d.id = e.document_id
                    WHERE e.id = ? AND e.snapshot_id = ? AND e.kind = 'spec'
                    """,
                    (eid, snapshot_id),
                ).fetchone()
                if not ev:
                    continue
                seen.add(eid)
                refs.append(
                    SpecRef(
                        id=ev["id"],
                        document_id=ev["document_id"],
                        snapshot_id=ev["snapshot_id"],
                        document_name=ev["doc_name"],
                        role=ev["doc_role"],
                        locator=ev["locator"] or "",
                    )
                )
        return refs

    def delete_snapshot(self, lab_id: str, snapshot_id: str, *, cascade: bool = False) -> None:
        snap = self.get_snapshot_or_404(lab_id, snapshot_id)
        with self._db.read() as conn:
            ref_sess = conn.execute(
                "SELECT 1 FROM session_snapshots WHERE snapshot_id = ? LIMIT 1", (snapshot_id,)
            ).fetchone()
            ref_q = conn.execute(
                "SELECT 1 FROM questions WHERE snapshot_id = ? LIMIT 1", (snapshot_id,)
            ).fetchone()
            ref_m = conn.execute(
                "SELECT 1 FROM mastery WHERE snapshot_id = ? LIMIT 1", (snapshot_id,)
            ).fetchone()
        if (ref_sess or ref_q or ref_m) and not cascade:
            raise AppError(
                "SNAPSHOT_IN_USE",
                "Snapshot này đang được tham chiếu bởi lịch sử phiên học hoặc mastery. Truyền cascade=true nếu chắc chắn muốn xóa.",
                http_status=409,
            )
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE labs SET active_snapshot_id = NULL WHERE id = ? AND active_snapshot_id = ?",
                (lab_id, snapshot_id),
            )
            if cascade:
                conn.execute("DELETE FROM questions WHERE snapshot_id = ?", (snapshot_id,))
                conn.execute("DELETE FROM session_snapshots WHERE snapshot_id = ?", (snapshot_id,))
                conn.execute("DELETE FROM mastery WHERE snapshot_id = ?", (snapshot_id,))
            conn.execute("DELETE FROM snapshots WHERE id = ?", (snapshot_id,))

        snap_dir = (self._cfg.data_dir / snap["storage_key"]).resolve()
        if snap_dir.exists() and str(snap_dir).startswith(str(self._cfg.labs_dir.resolve())):
            shutil.rmtree(snap_dir, ignore_errors=True)
