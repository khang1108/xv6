"""Unit tests for safe ZIP extraction, nested archive detection, unified diff validation, and provenance."""

from __future__ import annotations

import io
import zipfile
import pytest

from app.config import AppConfig
from app.errors import AppError
from app.knowledge.archive_safety import unpack_submission_zip
from app.knowledge.diff_engine import analyze_diff_and_provenance, parse_unified_diff


def _make_zip(entries: dict[str, bytes | str], *, symlink_name: str | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            raw = data.encode("utf-8") if isinstance(data, str) else data
            zf.writestr(name, raw)
        if symlink_name:
            info = zipfile.ZipInfo(symlink_name)
            info.create_system = 3  # Unix
            info.external_attr = (0o120777 << 16)
            zf.writestr(info, "/etc/passwd")
    return buf.getvalue()


def test_unsafe_zip_traversal_and_symlink_rejected() -> None:
    cfg = AppConfig.from_env()

    bad_traversal = _make_zip({"../evil.c": "int main() {}"})
    with pytest.raises(AppError) as exc1:
        unpack_submission_zip(bad_traversal, cfg)
    assert exc1.value.code == "UNSAFE_ARCHIVE"

    bad_abs = _make_zip({"/etc/passwd": "root:x:0:0"})
    with pytest.raises(AppError) as exc2:
        unpack_submission_zip(bad_abs, cfg)
    assert exc2.value.code == "UNSAFE_ARCHIVE"

    bad_symlink = _make_zip({"user/a.c": "int x;"}, symlink_name="user/link")
    with pytest.raises(AppError) as exc3:
        unpack_submission_zip(bad_symlink, cfg)
    assert exc3.value.code == "UNSAFE_ARCHIVE"


def test_nested_submission_zip_extracts_and_ignores_report() -> None:
    cfg = AppConfig.from_env()
    inner_src = _make_zip({
        "xv6/Makefile": "UPROGS=$U/_pingpong\n",
        "xv6/user/pingpong.c": "int main(void) { return 0; }\n",
    })
    patch_data = (
        "diff --git a/user/pingpong.c b/user/pingpong.c\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/user/pingpong.c\n"
        "@@ -0,0 +1,1 @@\n"
        "+int main(void) { return 0; }\n"
    )
    outer = _make_zip({
        "2312001_Report.pdf": b"%PDF-1.4 fake report ignored",
        "Source.zip": inner_src,
        "2312001.patch": patch_data,
    })

    res = unpack_submission_zip(outer, cfg)
    assert "user/pingpong.c" in res.source_files
    assert res.patch_text is not None
    assert any("báo cáo" in w for w in res.warnings)

    # Ambiguous nested zips must fail explicitly instead of silently picking one
    ambiguous = _make_zip({
        "SourceA.zip": inner_src,
        "SourceB.zip": inner_src,
    })
    with pytest.raises(AppError) as exc:
        unpack_submission_zip(ambiguous, cfg)
    assert exc.value.code == "AMBIGUOUS_ARCHIVE"

    # Explicit selection resolves ambiguity
    resolved = unpack_submission_zip(ambiguous, cfg, selected_source_zip="SourceB.zip")
    assert "user/pingpong.c" in resolved.source_files


def test_diff_and_provenance_classification_with_and_without_baseline() -> None:
    baseline = {
        "kernel/proc.c": "int a = 1;\nint b = 2;\nint c = 3;\n",
        "kernel/unchanged.c": "void keep(void) {}\n",
        "user/old.c": "void legacy(void) {}\n",
    }
    current = {
        "kernel/proc.c": "int a = 1;\nint b = 99;\nint c = 3;\n",
        "kernel/unchanged.c": "void keep(void) {}\n",
        "user/added.c": "int main(void) { return 0; }\n",
    }
    patch = (
        "diff --git a/kernel/proc.c b/kernel/proc.c\n"
        "--- a/kernel/proc.c\n"
        "+++ b/kernel/proc.c\n"
        "@@ -1,3 +1,3 @@\n"
        " int a = 1;\n"
        "-int b = 2;\n"
        "+int b = 99;\n"
        " int c = 3;\n"
        "diff --git a/user/added.c b/user/added.c\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/user/added.c\n"
        "@@ -0,0 +1,1 @@\n"
        "+int main(void) { return 0; }\n"
        "diff --git a/user/old.c b/user/old.c\n"
        "deleted file mode 100644\n"
        "--- a/user/old.c\n"
        "+++ /dev/null\n"
        "@@ -1,1 +0,0 @@\n"
        "-void legacy(void) {}\n"
    )

    # 1. With exact baseline
    res_base = analyze_diff_and_provenance(current, patch_text=patch, baseline_files=baseline)
    assert res_base.overall_provenance == "verified_baseline"
    assert res_base.files[("kernel/proc.c", "current")].change_type == "modified"
    assert res_base.files[("kernel/proc.c", "current")].provenance_status == "verified_baseline"
    lp_cur = {x["line_no"]: x["change_type"] for x in res_base.files[("kernel/proc.c", "current")].line_provenance}
    assert lp_cur == {1: "unchanged", 2: "modified", 3: "unchanged"}
    assert res_base.files[("kernel/unchanged.c", "current")].provenance_status == "verified_baseline"
    assert res_base.files[("user/added.c", "current")].change_type == "added"
    assert res_base.files[("user/old.c", "baseline")].change_type == "removed"

    # 2. Without baseline -> untouched file MUST be 'unknown', not 'verified_baseline'
    res_patch = analyze_diff_and_provenance(current, patch_text=patch, baseline_files=None)
    assert res_patch.overall_provenance == "patch_supported"
    assert res_patch.files[("kernel/unchanged.c", "current")].provenance_status == "unknown"
    assert res_patch.files[("kernel/proc.c", "current")].provenance_status == "patch_supported"
    assert res_patch.files[("user/old.c", "baseline")].change_type == "removed"

    # 3. Mismatched patch detected
    bad_patch = patch.replace("int b = 99;", "int b = 777;")
    res_bad = analyze_diff_and_provenance(current, patch_text=bad_patch, baseline_files=None)
    assert res_bad.validation["patch_hunks_mismatched"] >= 1
    assert any("không khớp" in w for w in res_bad.warnings)
