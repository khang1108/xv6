"""Safe read-only local Git repository importer for the parent xv6-labs-2024 workspace."""

from __future__ import annotations

import io
import re
import subprocess
import tarfile
from pathlib import Path

from app.config import AppConfig
from app.errors import AppError
from app.knowledge.archive_safety import is_supported_source_file
from app.knowledge.importer import ImportBundleInput

_SAFE_GIT_REF_RE = re.compile(r"^[A-Za-z0-9._/\-~^]+$")
_ALLOWED_TREE_PATHS = ("kernel", "user", "mkfs", "Makefile")

DEFAULT_WORKSPACE_LAB_PRESETS: dict[str, dict] = {
    "lab01": {
        "baseline_ref": "79e8024",
        "target_ref": "4e029f2",
        "spec_paths": ["docs/CQ_Lab01.docx"],
        "guideline_paths": [],
    },
    "lab02": {
        "baseline_ref": "4e029f2",
        "target_ref": "71ced26",
        "spec_paths": ["docs/Lab2_OS_System_Call.docx"],
        "guideline_paths": [],
    },
    "lab03": {
        "baseline_ref": "71ced26",
        "target_ref": "7a1d026",
        "spec_paths": ["docs/Lab3_OS_PageTable.pdf"],
        "guideline_paths": ["docs/Hướng dẫn project 3 - PageTable.pdf"],
    },
}


def _validate_git_ref(ref: str) -> str:
    cleaned = ref.strip()
    if not cleaned or cleaned.startswith("-") or not _SAFE_GIT_REF_RE.match(cleaned):
        raise AppError("INVALID_GIT_REF", f"Git ref không hợp lệ: {ref}", http_status=400)
    return cleaned


def _run_git(repo_root: Path, args: list[str]) -> bytes:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True,
        check=False,
        timeout=20,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise AppError("GIT_IMPORT_FAILED", f"Không đọc được git repository cục bộ: {err[:160]}", http_status=422)
    return proc.stdout


def _extract_tar_tree(tar_bytes: bytes) -> dict[str, str]:
    out: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            rel = member.name.lstrip("./")
            if not is_supported_source_file(rel):
                continue
            f = tf.extractfile(member)
            if f is None:
                continue
            raw = f.read()
            if b"\x00" in raw[:4096]:
                continue
            out[rel] = raw.decode("utf-8", errors="replace")
    return out


def _read_safe_doc_from_workspace(repo_root: Path, relpath: str) -> tuple[str, bytes]:
    cleaned = relpath.strip().lstrip("/")
    if ".." in cleaned.split("/") or cleaned.startswith("docs/report"):
        raise AppError("FORBIDDEN_DOC_PATH", f"Đường dẫn tài liệu không được phép: {relpath}", http_status=400)
    docs_root = (repo_root / "docs").resolve()
    target = (repo_root / cleaned).resolve()
    if not str(target).startswith(str(docs_root) + "/") or not target.is_file():
        raise AppError("DOC_NOT_FOUND", f"Không tìm thấy tài liệu đề bài trong workspace: {relpath}", http_status=404)
    return target.name, target.read_bytes()


def build_git_import_bundle(
    cfg: AppConfig,
    *,
    lab_id: str,
    baseline_ref: str,
    target_ref: str,
    spec_paths: list[str],
    guideline_paths: list[str],
) -> ImportBundleInput:
    repo_root = cfg.repo_root.resolve()
    if not (repo_root / ".git").exists():
        raise AppError("GIT_REPO_NOT_FOUND", "Không tìm thấy git repository cha để import.", http_status=404)

    base = _validate_git_ref(baseline_ref)
    target = _validate_git_ref(target_ref)

    base_sha = _run_git(repo_root, ["rev-parse", "--verify", f"{base}^{{commit}}"]).decode().strip()
    target_sha = _run_git(repo_root, ["rev-parse", "--verify", f"{target}^{{commit}}"]).decode().strip()

    base_tar = _run_git(repo_root, ["archive", "--format=tar", base_sha, "--", *_ALLOWED_TREE_PATHS])
    target_tar = _run_git(repo_root, ["archive", "--format=tar", target_sha, "--", *_ALLOWED_TREE_PATHS])
    patch_bytes = _run_git(repo_root, ["diff", base_sha, target_sha, "--", *_ALLOWED_TREE_PATHS])

    baseline_files = _extract_tar_tree(base_tar)
    current_files = _extract_tar_tree(target_tar)
    patch_text = patch_bytes.decode("utf-8", errors="replace")

    preset = DEFAULT_WORKSPACE_LAB_PRESETS.get(lab_id, {})
    eff_specs = spec_paths or preset.get("spec_paths", [])
    eff_guides = guideline_paths or preset.get("guideline_paths", [])

    spec_files = [_read_safe_doc_from_workspace(repo_root, p) for p in eff_specs]
    guide_files = [_read_safe_doc_from_workspace(repo_root, p) for p in eff_guides]

    return ImportBundleInput(
        lab_id=lab_id,
        spec_files=spec_files,
        guideline_files=guide_files,
        source_files=current_files,
        patch_text=patch_text,
        baseline_files=baseline_files,
        baseline_commit=base_sha[:12],
    )
