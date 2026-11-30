"""Atomic lab snapshot import pipeline (staging, parsing, diff/provenance, symbol indexing, topic links, activation)."""

from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from app.config import AppConfig
from app.errors import AppError
from app.knowledge.archive_safety import (
    safe_write_snapshot_files,
    unpack_baseline_zip,
    unpack_submission_zip,
)
from app.knowledge.catalog import LABS_BY_ID
from app.knowledge.c_indexer import INDEX_VERSION, IndexedSymbol, index_source_file
from app.knowledge.diff_engine import ProvenanceStatus, analyze_diff_and_provenance
from app.knowledge.doc_parser import ParsedDocument, parse_document_bytes
from app.knowledge.topic_mapper import map_snapshot_to_topics
from app.schemas.knowledge import SnapshotSummary
from app.storage.db import Database, utc_now_iso


@dataclass(slots=True)
class ImportBundleInput:
    lab_id: str
    spec_files: list[tuple[str, bytes]] = field(default_factory=list)
    guideline_files: list[tuple[str, bytes]] = field(default_factory=list)
    source_zip_bytes: bytes | None = None
    source_files: dict[str, str] | None = None
    patch_text: str | None = None
    baseline_zip_bytes: bytes | None = None
    baseline_files: dict[str, str] | None = None
    baseline_commit: str | None = None
    selected_source_zip: str | None = None
    selected_patch_path: str | None = None


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def execute_snapshot_import(db: Database, cfg: AppConfig, bundle: ImportBundleInput) -> SnapshotSummary:
    """
    Import a lab package into an immutable snapshot atomically.
    If validation or parsing fails, any staged directory is cleaned up and the prior active snapshot remains intact.
    """
    if bundle.lab_id not in LABS_BY_ID:
        raise AppError("LAB_NOT_FOUND", f"Lab không hợp lệ: {bundle.lab_id}", http_status=404)

    staging_id = f"stg_{uuid.uuid4().hex[:14]}"
    staging_path = (cfg.staging_dir / staging_id).resolve()
    staging_path.mkdir(parents=True, exist_ok=True)
    snapshot_id = f"snap_{bundle.lab_id}_{uuid.uuid4().hex[:12]}"
    storage_key = f"labs/{bundle.lab_id}/snapshots/{snapshot_id}"
    final_snapshot_dir = (cfg.data_dir / storage_key).resolve()

    try:
        warnings: list[str] = []

        # 1. Parse specs & optional guidelines
        parsed_docs: list[tuple[ParsedDocument, bytes]] = []
        for name, raw in bundle.spec_files:
            doc = parse_document_bytes(name, raw, role="spec")
            warnings.extend(doc.warnings)
            parsed_docs.append((doc, raw))
        for name, raw in bundle.guideline_files:
            doc = parse_document_bytes(name, raw, role="guideline")
            warnings.extend(doc.warnings)
            parsed_docs.append((doc, raw))

        # 2. Extract submitted source & optional nested patch
        current_files: dict[str, str] = {}
        patch_text = bundle.patch_text
        if bundle.source_zip_bytes is not None:
            unpacked = unpack_submission_zip(
                bundle.source_zip_bytes,
                cfg,
                selected_source_zip=bundle.selected_source_zip,
                selected_patch_path=bundle.selected_patch_path,
            )
            current_files = unpacked.source_files
            warnings.extend(unpacked.warnings)
            if not patch_text and unpacked.patch_text:
                patch_text = unpacked.patch_text
        elif bundle.source_files is not None:
            current_files = dict(bundle.source_files)

        # 3. Extract optional baseline
        baseline_files: dict[str, str] | None = None
        if bundle.baseline_zip_bytes is not None:
            baseline_files = unpack_baseline_zip(bundle.baseline_zip_bytes, cfg)
        elif bundle.baseline_files is not None:
            baseline_files = dict(bundle.baseline_files)

        has_spec_text = any(bool(doc.sections) for doc, _ in parsed_docs)
        has_source_files = len(current_files) > 0
        if not has_spec_text and not has_source_files:
            raise AppError(
                "EMPTY_IMPORT",
                "Gói import không chứa tài liệu đề bài hoặc mã nguồn hợp lệ nào.",
                http_status=422,
            )

        # 4. Diff & provenance analysis
        diff_res = analyze_diff_and_provenance(
            current_files,
            patch_text=patch_text,
            baseline_files=baseline_files,
        )
        warnings.extend(diff_res.warnings)

        # 5. Readiness determination
        if not has_spec_text:
            warnings.append("Thiếu tài liệu đề bài (spec); chỉ có thể duyệt mã nguồn và cần bổ sung spec để luyện đầy đủ.")
        if not has_source_files:
            warnings.append("Thiếu mã nguồn; chỉ hỗ trợ câu hỏi lý thuyết từ đề bài (không hỗ trợ câu code/Mock Viva).")

        mismatches = int(diff_res.validation.get("patch_hunks_mismatched", 0) or 0)
        missing_files = int(diff_res.validation.get("patch_hunks_missing_file", 0) or 0)
        patch_unreliable = (not baseline_files) and (mismatches > 0 or missing_files > 0)

        if has_spec_text and has_source_files and not patch_unreliable:
            readiness = "ready"
        else:
            readiness = "partial"

        overall_prov: ProvenanceStatus = diff_res.overall_provenance

        # 6. Write immutable files into staging directory first
        for doc, raw in parsed_docs:
            safe_doc_name = Path(doc.name).name
            target_doc = staging_path / "spec" / safe_doc_name
            target_doc.parent.mkdir(parents=True, exist_ok=True)
            target_doc.write_bytes(raw)

        current_disk_files = {
            f.path: f.content for f in diff_res.files.values() if f.side == "current"
        }
        baseline_disk_files = {
            f.path: f.content for f in diff_res.files.values() if f.side == "baseline"
        }
        safe_write_snapshot_files(staging_path, "source", current_disk_files)
        if baseline_disk_files:
            safe_write_snapshot_files(staging_path, "baseline", baseline_disk_files)
        if patch_text:
            patch_dir = staging_path / "patch"
            patch_dir.mkdir(parents=True, exist_ok=True)
            (patch_dir / "changes.patch").write_text(patch_text, encoding="utf-8")

        # 7. Content hash across all inputs
        hasher = hashlib.sha256()
        hasher.update(bundle.lab_id.encode("utf-8"))
        for doc, raw in sorted(parsed_docs, key=lambda x: x[0].name):
            hasher.update(doc.name.encode("utf-8"))
            hasher.update(raw)
        for p in sorted(current_disk_files):
            hasher.update(p.encode("utf-8"))
            hasher.update(current_disk_files[p].encode("utf-8", errors="replace"))
        if patch_text:
            hasher.update(patch_text.encode("utf-8", errors="replace"))
        if bundle.baseline_commit:
            hasher.update(bundle.baseline_commit.encode("utf-8"))
        content_hash = hasher.hexdigest()[:24]

        # 8. Index symbols for current and baseline files
        sf_records: list[dict] = []
        sym_records: list[dict] = []
        indexed_symbols_by_file: dict[str, list[IndexedSymbol]] = {}

        for (path, side), af in sorted(diff_res.files.items()):
            sf_id = f"sf_{uuid.uuid4().hex[:14]}"
            sf_rec = {
                "id": sf_id,
                "path": path,
                "side": side,
                "content": af.content,
                "hash": _sha256_text(af.content),
                "line_count": af.line_count,
                "change_type": af.change_type,
                "provenance_status": af.provenance_status,
                "line_provenance_json": json.dumps(af.line_provenance),
            }
            sf_records.append(sf_rec)

            # Index symbols for current files and removed baseline files (for deletion navigation)
            if side == "current" or af.change_type == "removed":
                syms = index_source_file(
                    path,
                    side,  # type: ignore[arg-type]
                    af.content,
                    af.change_type,
                    af.provenance_status,
                    af.line_provenance,
                )
                indexed_symbols_by_file[sf_id] = syms
                for sym in syms:
                    sym_id = f"sym_{uuid.uuid4().hex[:14]}"
                    sym_records.append(
                        {
                            "id": sym_id,
                            "source_file_id": sf_id,
                            "path": path,
                            "side": side,
                            "name": sym.name,
                            "kind": sym.kind,
                            "start_line": sym.start_line,
                            "end_line": sym.end_line,
                            "change_type": sym.change_type,
                            "provenance_status": sym.provenance_status,
                            "calls": sym.calls,
                        }
                    )

        sf_id_by_path_side = {(r["path"], r["side"]): r["id"] for r in sf_records}
        hunk_records: list[dict] = []
        for h in diff_res.hunks:
            hunk_id = f"hunk_{uuid.uuid4().hex[:14]}"
            target_sf_id = (
                sf_id_by_path_side.get((h.old_path, "baseline"))
                if h.is_deleted_file
                else sf_id_by_path_side.get((h.new_path, "current"))
            )
            hunk_records.append(
                {
                    "id": hunk_id,
                    "old_path": h.old_path,
                    "new_path": h.new_path,
                    "old_start": h.old_start,
                    "old_count": h.old_count,
                    "new_start": h.new_start,
                    "new_count": h.new_count,
                    "text": h.text,
                    "validation_status": h.validation_status,
                    "source_file_id": target_sf_id,
                    "is_deleted_file": h.is_deleted_file,
                    "is_new_file": h.is_new_file,
                }
            )

        doc_records: list[dict] = []
        doc_section_records: list[dict] = []
        for doc, raw in parsed_docs:
            doc_id = f"doc_{uuid.uuid4().hex[:14]}"
            sec_list = [{"locator": s.locator, "text": s.text} for s in doc.sections]
            doc_records.append(
                {
                    "id": doc_id,
                    "role": doc.role,
                    "name": Path(doc.name).name,
                    "path": f"spec/{Path(doc.name).name}",
                    "hash": _sha256_bytes(raw),
                    "extracted_text_json": json.dumps(sec_list, ensure_ascii=False),
                }
            )
            for s in doc.sections:
                doc_section_records.append(
                    {
                        "document_id": doc_id,
                        "doc_name": Path(doc.name).name,
                        "locator": s.locator,
                        "text": s.text,
                    }
                )

        # 9. Build evidence records
        evidence_records: list[dict] = []
        evidence_id_by_symbol_id: dict[str, str] = {}

        # Spec evidences
        for sec in doc_section_records:
            evidence_records.append(
                {
                    "id": f"ev_{uuid.uuid4().hex[:14]}",
                    "kind": "spec",
                    "source_file_id": None,
                    "symbol_id": None,
                    "document_id": sec["document_id"],
                    "diff_hunk_id": None,
                    "path": sec["doc_name"],
                    "symbol_name": None,
                    "side": "current",
                    "start_line": None,
                    "end_line": None,
                    "locator": sec["locator"],
                    "change_type": "unchanged",
                    "provenance_status": "verified_baseline",
                    "excerpt_hash": _sha256_text(sec["text"]),
                }
            )

        # Symbol source evidences
        for sym in sym_records:
            ev_id = f"ev_{uuid.uuid4().hex[:14]}"
            evidence_id_by_symbol_id[sym["id"]] = ev_id
            evidence_records.append(
                {
                    "id": ev_id,
                    "kind": "source",
                    "source_file_id": sym["source_file_id"],
                    "symbol_id": sym["id"],
                    "document_id": None,
                    "diff_hunk_id": None,
                    "path": sym["path"],
                    "symbol_name": sym["name"],
                    "side": sym["side"],
                    "start_line": sym["start_line"],
                    "end_line": sym["end_line"],
                    "locator": None,
                    "change_type": sym["change_type"],
                    "provenance_status": sym["provenance_status"],
                    "excerpt_hash": _sha256_text(f"{sym['path']}:{sym['start_line']}-{sym['end_line']}"),
                }
            )

        # Diff hunk evidences
        for h in hunk_records:
            if h["validation_status"] == "binary_or_meta":
                continue
            side = "baseline" if h["is_deleted_file"] else "current"
            path = h["old_path"] if h["is_deleted_file"] else h["new_path"]
            s_ln = max(1, h["old_start"] if h["is_deleted_file"] else h["new_start"])
            cnt = max(1, h["old_count"] if h["is_deleted_file"] else h["new_count"])
            sf_match = next((sf for sf in sf_records if sf["id"] == h["source_file_id"]), None)
            ct = "removed" if h["is_deleted_file"] else ("added" if h["is_new_file"] else "modified")
            ps = sf_match["provenance_status"] if sf_match else ("patch_supported" if h["validation_status"] == "matched" else "unknown")
            evidence_records.append(
                {
                    "id": f"ev_{uuid.uuid4().hex[:14]}",
                    "kind": "diff",
                    "source_file_id": h["source_file_id"],
                    "symbol_id": None,
                    "document_id": None,
                    "diff_hunk_id": h["id"],
                    "path": path,
                    "symbol_name": None,
                    "side": side,
                    "start_line": s_ln,
                    "end_line": s_ln + cnt - 1,
                    "locator": None,
                    "change_type": ct,
                    "provenance_status": ps,
                    "excerpt_hash": _sha256_text(h["text"]),
                }
            )

        # 10. Symbol call relations (same-side current preferred)
        current_syms_by_name: dict[str, list[dict]] = {}
        for s in sym_records:
            if s["side"] == "current":
                current_syms_by_name.setdefault(s["name"], []).append(s)

        relation_records: list[dict] = []
        for s in sym_records:
            if s["side"] != "current":
                continue
            for callee in s["calls"]:
                targets = current_syms_by_name.get(callee, [])
                if len(targets) == 1:
                    to_id = targets[0]["id"]
                    conf = 0.9
                elif len(targets) > 1:
                    same_file = [t for t in targets if t["path"] == s["path"]]
                    to_id = same_file[0]["id"] if len(same_file) == 1 else targets[0]["id"]
                    conf = 0.7 if same_file else 0.45
                else:
                    to_id = None
                    conf = 0.35
                relation_records.append(
                    {
                        "id": f"rel_{uuid.uuid4().hex[:14]}",
                        "from_symbol_id": s["id"],
                        "to_symbol_id": to_id,
                        "target_name": callee,
                        "relation": "calls",
                        "evidence_id": evidence_id_by_symbol_id.get(s["id"]),
                        "confidence": conf,
                    }
                )

        # 11. Topic links
        topic_links = map_snapshot_to_topics(
            bundle.lab_id,
            source_files=sf_records,
            symbols=sym_records,
            hunks=hunk_records,
            doc_sections=doc_section_records,
        )

        # Move staging into immutable snapshot directory before DB activation
        final_snapshot_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staging_path), str(final_snapshot_dir))

        created_at = utc_now_iso()
        try:
            with db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO snapshots (
                      id, lab_id, content_hash, baseline_commit, readiness, provenance_status,
                      validation_json, warnings_json, index_version, created_at, storage_key
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        snapshot_id,
                        bundle.lab_id,
                        content_hash,
                        bundle.baseline_commit,
                        readiness,
                        overall_prov,
                        json.dumps(diff_res.validation, ensure_ascii=False),
                        json.dumps(warnings, ensure_ascii=False),
                        INDEX_VERSION,
                        created_at,
                        storage_key,
                    ),
                )
                for d in doc_records:
                    conn.execute(
                        """
                        INSERT INTO documents (id, snapshot_id, role, name, path, hash, extracted_text_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (d["id"], snapshot_id, d["role"], d["name"], d["path"], d["hash"], d["extracted_text_json"]),
                    )
                for sf in sf_records:
                    conn.execute(
                        """
                        INSERT INTO source_files (
                          id, snapshot_id, path, side, hash, line_count, change_type, provenance_status, line_provenance_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            sf["id"],
                            snapshot_id,
                            sf["path"],
                            sf["side"],
                            sf["hash"],
                            sf["line_count"],
                            sf["change_type"],
                            sf["provenance_status"],
                            sf["line_provenance_json"],
                        ),
                    )
                for h in hunk_records:
                    conn.execute(
                        """
                        INSERT INTO diff_hunks (
                          id, snapshot_id, old_path, new_path, old_start, old_count, new_start, new_count,
                          text, validation_status, source_file_id
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            h["id"],
                            snapshot_id,
                            h["old_path"],
                            h["new_path"],
                            h["old_start"],
                            h["old_count"],
                            h["new_start"],
                            h["new_count"],
                            h["text"],
                            h["validation_status"],
                            h["source_file_id"],
                        ),
                    )
                for s in sym_records:
                    conn.execute(
                        """
                        INSERT INTO symbols (
                          id, source_file_id, snapshot_id, name, kind, start_line, end_line, change_type, provenance_status
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            s["id"],
                            s["source_file_id"],
                            snapshot_id,
                            s["name"],
                            s["kind"],
                            s["start_line"],
                            s["end_line"],
                            s["change_type"],
                            s["provenance_status"],
                        ),
                    )
                for ev in evidence_records:
                    conn.execute(
                        """
                        INSERT INTO evidence (
                          id, snapshot_id, kind, source_file_id, symbol_id, document_id, diff_hunk_id,
                          path, symbol_name, side, start_line, end_line, locator, change_type, provenance_status, excerpt_hash
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            ev["id"],
                            snapshot_id,
                            ev["kind"],
                            ev["source_file_id"],
                            ev["symbol_id"],
                            ev["document_id"],
                            ev["diff_hunk_id"],
                            ev["path"],
                            ev["symbol_name"],
                            ev["side"],
                            ev["start_line"],
                            ev["end_line"],
                            ev["locator"],
                            ev["change_type"],
                            ev["provenance_status"],
                            ev["excerpt_hash"],
                        ),
                    )
                for rel in relation_records:
                    conn.execute(
                        """
                        INSERT INTO symbol_relations (
                          id, snapshot_id, from_symbol_id, to_symbol_id, target_name, relation, evidence_id, confidence
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            rel["id"],
                            snapshot_id,
                            rel["from_symbol_id"],
                            rel["to_symbol_id"],
                            rel["target_name"],
                            rel["relation"],
                            rel["evidence_id"],
                            rel["confidence"],
                        ),
                    )
                for tl in topic_links:
                    conn.execute(
                        """
                        INSERT INTO topic_links (
                          id, snapshot_id, topic_id, source_file_id, symbol_id, diff_hunk_id, document_id,
                          spec_locator, confidence, origin
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            f"tl_{uuid.uuid4().hex[:14]}",
                            snapshot_id,
                            tl.topic_id,
                            tl.source_file_id,
                            tl.symbol_id,
                            tl.diff_hunk_id,
                            tl.document_id,
                            tl.spec_locator,
                            tl.confidence,
                            tl.origin,
                        ),
                    )
                # Activate snapshot transactionally at the very end
                conn.execute(
                    "UPDATE labs SET active_snapshot_id = ? WHERE id = ?",
                    (snapshot_id, bundle.lab_id),
                )
        except Exception:
            if final_snapshot_dir.exists():
                shutil.rmtree(final_snapshot_dir, ignore_errors=True)
            raise

        return SnapshotSummary(
            id=snapshot_id,
            lab_id=bundle.lab_id,
            content_hash=content_hash,
            baseline_commit=bundle.baseline_commit,
            readiness=readiness,
            provenance_status=overall_prov,
            validation=diff_res.validation,
            warnings=warnings,
            index_version=INDEX_VERSION,
            created_at=created_at,
            is_active=True,
        )
    finally:
        if staging_path.exists():
            shutil.rmtree(staging_path, ignore_errors=True)
