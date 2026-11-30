"""Unified diff parser, patch validator, baseline comparator, and line-level provenance engine."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Literal

ChangeType = Literal["added", "modified", "removed", "unchanged"]
ProvenanceStatus = Literal["verified_baseline", "patch_supported", "unknown"]

_HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass(slots=True)
class ParsedHunk:
    old_path: str
    new_path: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    text: str
    body_lines: list[str]
    is_new_file: bool = False
    is_deleted_file: bool = False
    is_binary_or_meta: bool = False
    validation_status: str = "matched"


@dataclass(slots=True)
class LineProvenance:
    line_no: int
    change_type: ChangeType
    provenance_status: ProvenanceStatus


@dataclass(slots=True)
class AnalyzedFile:
    path: str
    side: Literal["current", "baseline"]
    content: str
    line_count: int
    change_type: ChangeType
    provenance_status: ProvenanceStatus
    line_provenance: list[dict[str, str | int]] = field(default_factory=list)


@dataclass(slots=True)
class DiffAnalysisResult:
    files: dict[tuple[str, str], AnalyzedFile]  # (path, side) -> AnalyzedFile
    hunks: list[ParsedHunk]
    overall_provenance: ProvenanceStatus
    validation: dict[str, object]
    warnings: list[str]


def _clean_diff_path(raw: str) -> str:
    s = raw.strip().split("\t", 1)[0]
    if s == "/dev/null":
        return "/dev/null"
    if s.startswith(("a/", "b/")):
        s = s[2:]
    return s


def parse_unified_diff(patch_text: str) -> list[ParsedHunk]:
    """Parse git diff / unified diff into structured hunks."""
    if not patch_text or not patch_text.strip():
        return []

    lines = patch_text.splitlines()
    hunks: list[ParsedHunk] = []
    old_path = ""
    new_path = ""
    is_new_file = False
    is_deleted_file = False
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        if line.startswith("diff --git "):
            parts = line.split()
            old_path = _clean_diff_path(parts[2]) if len(parts) >= 4 else ""
            new_path = _clean_diff_path(parts[3]) if len(parts) >= 4 else ""
            is_new_file = False
            is_deleted_file = False
            i += 1
            continue
        if line.startswith("new file mode "):
            is_new_file = True
            i += 1
            continue
        if line.startswith("deleted file mode "):
            is_deleted_file = True
            i += 1
            continue
        if line.startswith("Binary files ") or line.startswith("GIT binary patch"):
            hunks.append(
                ParsedHunk(
                    old_path=old_path or new_path,
                    new_path=new_path or old_path,
                    old_start=0,
                    old_count=0,
                    new_start=0,
                    new_count=0,
                    text=line,
                    body_lines=[],
                    is_new_file=is_new_file,
                    is_deleted_file=is_deleted_file,
                    is_binary_or_meta=True,
                    validation_status="binary_or_meta",
                )
            )
            i += 1
            continue
        if line.startswith("--- "):
            p = _clean_diff_path(line[4:])
            if p == "/dev/null":
                is_new_file = True
            else:
                old_path = p
            i += 1
            continue
        if line.startswith("+++ "):
            p = _clean_diff_path(line[4:])
            if p == "/dev/null":
                is_deleted_file = True
            else:
                new_path = p
            i += 1
            continue

        m = _HUNK_HEADER_RE.match(line)
        if m:
            old_start = int(m.group(1))
            old_count = int(m.group(2)) if m.group(2) is not None else 1
            new_start = int(m.group(3))
            new_count = int(m.group(4)) if m.group(4) is not None else 1
            hunk_lines = [line]
            body: list[str] = []
            i += 1
            while i < n:
                nxt = lines[i]
                if (
                    nxt.startswith("diff --git ")
                    or nxt.startswith("--- ")
                    or _HUNK_HEADER_RE.match(nxt)
                ):
                    break
                if nxt.startswith((" ", "+", "-", "\\")):
                    hunk_lines.append(nxt)
                    if not nxt.startswith("\\"):
                        body.append(nxt)
                    i += 1
                else:
                    break
            hunks.append(
                ParsedHunk(
                    old_path=old_path or new_path,
                    new_path=new_path or old_path,
                    old_start=old_start,
                    old_count=old_count,
                    new_start=new_start,
                    new_count=new_count,
                    text="\n".join(hunk_lines),
                    body_lines=body,
                    is_new_file=is_new_file,
                    is_deleted_file=is_deleted_file,
                )
            )
            continue
        i += 1

    return hunks


def _validate_hunk_against_current(
    hunk: ParsedHunk,
    current_lines_map: dict[str, list[str]],
    baseline_lines_map: dict[str, list[str]] | None = None,
) -> str:
    if hunk.is_binary_or_meta:
        return "binary_or_meta"

    if hunk.is_deleted_file:
        target = hunk.old_path
        if target in current_lines_map:
            return "mismatched"
        if baseline_lines_map is not None:
            b_lines = baseline_lines_map.get(target)
            if b_lines is None:
                return "missing_file"
            expected_old = [bl[1:] for bl in hunk.body_lines if bl.startswith((" ", "-"))]
            start_idx = max(0, hunk.old_start - 1)
            actual = b_lines[start_idx : start_idx + len(expected_old)]
            return "matched" if actual == expected_old else "mismatched"
        return "matched"

    target = hunk.new_path
    c_lines = current_lines_map.get(target)
    if c_lines is None:
        return "missing_file"

    expected_new = [bl[1:] for bl in hunk.body_lines if bl.startswith((" ", "+"))]
    if not expected_new:
        return "matched"
    start_idx = max(0, hunk.new_start - 1)
    actual = c_lines[start_idx : start_idx + len(expected_new)]
    if actual == expected_new:
        return "matched"
    return "mismatched"


def _compute_baseline_diff_hunks(
    baseline_files: dict[str, str],
    current_files: dict[str, str],
) -> list[ParsedHunk]:
    all_paths = sorted(set(baseline_files.keys()) | set(current_files.keys()))
    generated: list[ParsedHunk] = []
    for path in all_paths:
        old_txt = baseline_files.get(path)
        new_txt = current_files.get(path)
        if old_txt == new_txt:
            continue
        old_lines = old_txt.splitlines() if old_txt is not None else []
        new_lines = new_txt.splitlines() if new_txt is not None else []
        fromfile = "/dev/null" if old_txt is None else f"a/{path}"
        tofile = "/dev/null" if new_txt is None else f"b/{path}"
        udiff = "\n".join(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=fromfile,
                tofile=tofile,
                lineterm="",
                n=3,
            )
        )
        if udiff:
            parsed = parse_unified_diff(udiff)
            for h in parsed:
                h.old_path = path
                h.new_path = path
                h.is_new_file = old_txt is None
                h.is_deleted_file = new_txt is None
                h.validation_status = "matched"
            generated.extend(parsed)
    return generated


def analyze_diff_and_provenance(
    current_files: dict[str, str],
    *,
    patch_text: str | None = None,
    baseline_files: dict[str, str] | None = None,
) -> DiffAnalysisResult:
    """Compute per-file and per-line change_type and provenance_status."""
    warnings: list[str] = []
    current_lines_map = {p: txt.splitlines() for p, txt in current_files.items()}
    baseline_lines_map = (
        {p: txt.splitlines() for p, txt in baseline_files.items()}
        if baseline_files is not None
        else None
    )

    patch_hunks = parse_unified_diff(patch_text or "")
    matched_count = 0
    mismatched_count = 0
    missing_count = 0
    for h in patch_hunks:
        status = _validate_hunk_against_current(h, current_lines_map, baseline_lines_map)
        h.validation_status = status
        if status == "matched":
            matched_count += 1
        elif status == "mismatched":
            mismatched_count += 1
        elif status == "missing_file":
            missing_count += 1

    if mismatched_count:
        warnings.append(f"Phát hiện {mismatched_count} diff hunk không khớp với mã nguồn hiện tại.")
    if missing_count:
        warnings.append(f"Phát hiện {missing_count} diff hunk tham chiếu tệp không tồn tại trong mã nguồn.")

    analyzed: dict[tuple[str, str], AnalyzedFile] = {}

    if baseline_files is not None:
        # Ground-truth comparison against supplied exact baseline
        computed_hunks = _compute_baseline_diff_hunks(baseline_files, current_files)
        # Cross-check supplied patch against computed baseline diff if patch was provided
        patch_discrepancies: list[str] = []
        if patch_hunks:
            patch_changed_paths = {
                h.new_path if not h.is_deleted_file else h.old_path
                for h in patch_hunks
                if not h.is_binary_or_meta
            }
            computed_changed_paths = {h.new_path for h in computed_hunks}
            only_in_baseline_diff = sorted(computed_changed_paths - patch_changed_paths)
            only_in_patch = sorted(patch_changed_paths - computed_changed_paths)
            if only_in_baseline_diff:
                patch_discrepancies.append(
                    f"Các tệp thay đổi so với baseline nhưng thiếu trong patch: {', '.join(only_in_baseline_diff[:10])}"
                )
            if only_in_patch:
                patch_discrepancies.append(
                    f"Các tệp có trong patch nhưng không khác baseline: {', '.join(only_in_patch[:10])}"
                )
            if patch_discrepancies:
                warnings.extend(patch_discrepancies)

        # Prefer exact computed hunks for verified baseline diffs while preserving validation stats
        final_hunks = computed_hunks if computed_hunks else patch_hunks
        all_paths = sorted(set(current_files.keys()) | set(baseline_files.keys()))

        for path in all_paths:
            in_cur = path in current_files
            in_base = path in baseline_files
            if in_cur and not in_base:
                c_lines = current_lines_map[path]
                lp = [
                    {"line_no": idx + 1, "change_type": "added", "provenance_status": "verified_baseline"}
                    for idx in range(len(c_lines))
                ]
                analyzed[(path, "current")] = AnalyzedFile(
                    path=path,
                    side="current",
                    content=current_files[path],
                    line_count=len(c_lines),
                    change_type="added",
                    provenance_status="verified_baseline",
                    line_provenance=lp,
                )
            elif in_base and not in_cur:
                b_lines = baseline_lines_map[path]  # type: ignore[index]
                lp = [
                    {"line_no": idx + 1, "change_type": "removed", "provenance_status": "verified_baseline"}
                    for idx in range(len(b_lines))
                ]
                analyzed[(path, "baseline")] = AnalyzedFile(
                    path=path,
                    side="baseline",
                    content=baseline_files[path],
                    line_count=len(b_lines),
                    change_type="removed",
                    provenance_status="verified_baseline",
                    line_provenance=lp,
                )
            else:
                old_lines = baseline_lines_map[path]  # type: ignore[index]
                new_lines = current_lines_map[path]
                if old_lines == new_lines:
                    analyzed[(path, "current")] = AnalyzedFile(
                        path=path,
                        side="current",
                        content=current_files[path],
                        line_count=len(new_lines),
                        change_type="unchanged",
                        provenance_status="verified_baseline",
                        line_provenance=[],
                    )
                else:
                    sm = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
                    cur_lp: list[dict[str, str | int]] = []
                    base_lp: list[dict[str, str | int]] = []
                    for tag, i1, i2, j1, j2 in sm.get_opcodes():
                        if tag == "equal":
                            for ln in range(j1 + 1, j2 + 1):
                                cur_lp.append({"line_no": ln, "change_type": "unchanged", "provenance_status": "verified_baseline"})
                            for ln in range(i1 + 1, i2 + 1):
                                base_lp.append({"line_no": ln, "change_type": "unchanged", "provenance_status": "verified_baseline"})
                        elif tag == "insert":
                            for ln in range(j1 + 1, j2 + 1):
                                cur_lp.append({"line_no": ln, "change_type": "added", "provenance_status": "verified_baseline"})
                        elif tag == "delete":
                            for ln in range(i1 + 1, i2 + 1):
                                base_lp.append({"line_no": ln, "change_type": "removed", "provenance_status": "verified_baseline"})
                        elif tag == "replace":
                            for ln in range(j1 + 1, j2 + 1):
                                cur_lp.append({"line_no": ln, "change_type": "modified", "provenance_status": "verified_baseline"})
                            for ln in range(i1 + 1, i2 + 1):
                                base_lp.append({"line_no": ln, "change_type": "removed", "provenance_status": "verified_baseline"})

                    analyzed[(path, "current")] = AnalyzedFile(
                        path=path,
                        side="current",
                        content=current_files[path],
                        line_count=len(new_lines),
                        change_type="modified",
                        provenance_status="verified_baseline",
                        line_provenance=cur_lp,
                    )
                    analyzed[(path, "baseline")] = AnalyzedFile(
                        path=path,
                        side="baseline",
                        content=baseline_files[path],
                        line_count=len(old_lines),
                        change_type="modified",
                        provenance_status="verified_baseline",
                        line_provenance=base_lp,
                    )

        overall_prov: ProvenanceStatus = "verified_baseline"
        validation = {
            "baseline_supplied": True,
            "patch_supplied": bool(patch_hunks),
            "patch_hunks_total": len(patch_hunks),
            "patch_hunks_matched": matched_count,
            "patch_hunks_mismatched": mismatched_count,
            "patch_hunks_missing_file": missing_count,
            "computed_hunks_total": len(computed_hunks),
            "discrepancies": patch_discrepancies,
        }
        return DiffAnalysisResult(
            files=analyzed,
            hunks=final_hunks,
            overall_provenance=overall_prov,
            validation=validation,
            warnings=warnings,
        )

    # No baseline supplied: rely strictly on validated patch hunks; untouched files stay 'unknown'
    if not patch_hunks:
        warnings.append("Chưa cung cấp baseline và tệp patch/diff; nguồn gốc thay đổi được đánh dấu là unknown.")

    hunks_by_cur_path: dict[str, list[ParsedHunk]] = {}
    deleted_hunks_by_path: dict[str, list[ParsedHunk]] = {}
    for h in patch_hunks:
        if h.is_deleted_file:
            deleted_hunks_by_path.setdefault(h.old_path, []).append(h)
        elif not h.is_binary_or_meta:
            hunks_by_cur_path.setdefault(h.new_path, []).append(h)

    for path, content in sorted(current_files.items()):
        c_lines = current_lines_map[path]
        file_hunks = hunks_by_cur_path.get(path, [])
        matched_file_hunks = [h for h in file_hunks if h.validation_status == "matched"]

        if not file_hunks:
            analyzed[(path, "current")] = AnalyzedFile(
                path=path,
                side="current",
                content=content,
                line_count=len(c_lines),
                change_type="unchanged",
                provenance_status="unknown",
                line_provenance=[],
            )
            continue

        if not matched_file_hunks:
            analyzed[(path, "current")] = AnalyzedFile(
                path=path,
                side="current",
                content=content,
                line_count=len(c_lines),
                change_type="unchanged",
                provenance_status="unknown",
                line_provenance=[],
            )
            continue

        is_added_file = any(h.is_new_file for h in matched_file_hunks)
        line_map: dict[int, tuple[ChangeType, ProvenanceStatus]] = {}
        for h in matched_file_hunks:
            cur_ln = h.new_start
            for bl in h.body_lines:
                if bl.startswith(" "):
                    line_map[cur_ln] = ("unchanged", "patch_supported")
                    cur_ln += 1
                elif bl.startswith("+"):
                    line_map[cur_ln] = ("added", "patch_supported")
                    cur_ln += 1
        lp = []
        for ln in range(1, len(c_lines) + 1):
            ct, ps = line_map.get(ln, ("added" if is_added_file else "unchanged", "patch_supported" if is_added_file else "unknown"))
            lp.append({"line_no": ln, "change_type": ct, "provenance_status": ps})

        analyzed[(path, "current")] = AnalyzedFile(
            path=path,
            side="current",
            content=content,
            line_count=len(c_lines),
            change_type="added" if is_added_file else "modified",
            provenance_status="patch_supported",
            line_provenance=lp,
        )

    # Deleted files captured on baseline side from patch
    for del_path, dhunks in deleted_hunks_by_path.items():
        if del_path in current_files:
            continue
        del_lines: list[str] = []
        for h in dhunks:
            for bl in h.body_lines:
                if bl.startswith(("-", " ")):
                    del_lines.append(bl[1:])
        lp = [
            {"line_no": idx + 1, "change_type": "removed", "provenance_status": "patch_supported"}
            for idx in range(len(del_lines))
        ]
        analyzed[(del_path, "baseline")] = AnalyzedFile(
            path=del_path,
            side="baseline",
            content="\n".join(del_lines),
            line_count=len(del_lines),
            change_type="removed",
            provenance_status="patch_supported",
            line_provenance=lp,
        )

    overall_prov = "patch_supported" if matched_count > 0 else "unknown"
    validation = {
        "baseline_supplied": False,
        "patch_supplied": bool(patch_hunks),
        "patch_hunks_total": len(patch_hunks),
        "patch_hunks_matched": matched_count,
        "patch_hunks_mismatched": mismatched_count,
        "patch_hunks_missing_file": missing_count,
        "computed_hunks_total": 0,
        "discrepancies": [],
    }
    return DiffAnalysisResult(
        files=analyzed,
        hunks=patch_hunks,
        overall_provenance=overall_prov,
        validation=validation,
        warnings=warnings,
    )
