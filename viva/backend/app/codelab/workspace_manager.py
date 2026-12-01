"""Safe VS Code-style file CRUD, diff status, and reset operations for Code Lab workspaces."""

from __future__ import annotations

import os
from pathlib import Path
import shutil

from app.codelab.exercises import ExerciseDef, get_exercise_or_404, initialize_stripped_workspace
from app.config import AppConfig
from app.errors import AppError
from app.schemas.codelab import (
    FileDiffStatus,
    WorkspaceFileContentResponse,
    WorkspaceFileEntry,
    WorkspaceTreeResponse,
)
from app.security import normalize_snapshot_relpath

_ALLOWED_TOP_LEVEL_FILES = frozenset({"Makefile", "README", ".gdbinit.tmpl-riscv"})
_ALLOWED_TOP_LEVEL_DIRS = frozenset({"kernel", "user", "mkfs"})
_MAX_WRITE_BYTES = 1_048_576
_BUILD_ARTIFACT_SUFFIXES = (".o", ".d", ".asm", ".sym")
_BUILD_ARTIFACT_EXACT = frozenset(
    {
        "fs.img",
        ".gdbinit",
        "kernel/kernel",
        "mkfs/mkfs",
        "user/initcode",
        "user/initcode.out",
        "user/usys.S",
    }
)


def is_build_artifact(rel_path: str) -> bool:
    if rel_path in _BUILD_ARTIFACT_EXACT:
        return True
    if rel_path.endswith(_BUILD_ARTIFACT_SUFFIXES):
        return True
    if rel_path.startswith("user/_"):
        return True
    if Path(rel_path).name.startswith(".viva_tmp_"):
        return True
    return False


def validate_workspace_relpath(raw_path: str) -> str:
    """Strictly validate and normalize relative paths inside an xv6 workspace."""
    rel = normalize_snapshot_relpath(raw_path)
    parts = rel.split("/")
    for part in parts:
        if part in (".git", ".base", "__pycache__"):
            raise AppError("FORBIDDEN_PATH", "Không được phép truy cập đường dẫn hệ thống này.", http_status=400)

    top = parts[0]
    if len(parts) == 1:
        if top not in _ALLOWED_TOP_LEVEL_FILES and top not in _ALLOWED_TOP_LEVEL_DIRS:
            raise AppError(
                "FORBIDDEN_PATH",
                "Chỉ được phép chỉnh sửa Makefile, README hoặc tệp trong kernel/, user/, mkfs/.",
                http_status=400,
            )
    else:
        if top not in _ALLOWED_TOP_LEVEL_DIRS:
            raise AppError(
                "FORBIDDEN_PATH",
                "Thư mục gốc chỉ hỗ trợ kernel/, user/ và mkfs/.",
                http_status=400,
            )
    return rel


class WorkspaceManager:
    """Manages isolated per-exercise xv6 coding workspaces under viva/data/workspaces/<slug>/."""

    def __init__(self, cfg: AppConfig) -> None:
        self._cfg = cfg

    def workspace_root(self, slug: str) -> Path:
        get_exercise_or_404(slug)
        return (self._cfg.workspaces_dir / slug).resolve()

    def base_dir(self, slug: str) -> Path:
        return self.workspace_root(slug) / ".base"

    def current_dir(self, slug: str) -> Path:
        return self.workspace_root(slug) / "current"

    def is_initialized(self, slug: str) -> bool:
        cur = self.current_dir(slug)
        base = self.base_dir(slug)
        return (cur / "Makefile").is_file() and (base / "Makefile").is_file()

    def ensure_initialized(self, slug: str) -> ExerciseDef:
        ex = get_exercise_or_404(slug)
        ws_root = self.workspace_root(slug)
        if not self.is_initialized(slug):
            ws_root.mkdir(parents=True, exist_ok=True)
            initialize_stripped_workspace(self._cfg.repo_root, ws_root, ex)
        return ex

    def reset_workspace(self, slug: str) -> WorkspaceTreeResponse:
        ex = get_exercise_or_404(slug)
        ws_root = self.workspace_root(slug)
        ws_root.mkdir(parents=True, exist_ok=True)
        initialize_stripped_workspace(self._cfg.repo_root, ws_root, ex)
        return self.get_tree(slug, qemu_running=False)

    def _resolve_in(self, root_dir: Path, rel_path: str) -> Path:
        root_resolved = root_dir.resolve()
        candidate = root_resolved / rel_path
        # Check non-symlink along every existing parent component
        probe = root_resolved
        for part in Path(rel_path).parts:
            probe = probe / part
            if probe.exists() and probe.is_symlink():
                raise AppError("SYMLINK_FORBIDDEN", "Không hỗ trợ symlink trong workspace.", http_status=400)
        resolved = candidate.resolve()
        try:
            resolved.relative_to(root_resolved)
        except ValueError as exc:
            raise AppError("PATH_TRAVERSAL", "Đường dẫn vượt phạm vi workspace.", http_status=400) from exc
        return resolved

    def _scan_source_files(self, root_dir: Path) -> tuple[set[str], dict[str, bytes]]:
        dirs: set[str] = set()
        files: dict[str, bytes] = {}
        if not root_dir.exists():
            return dirs, files

        for dirpath, dirnames, filenames in os.walk(root_dir, followlinks=False):
            rel_dir = Path(dirpath).resolve().relative_to(root_dir.resolve())
            # Keep only allowed source subtrees
            dirnames[:] = sorted(
                d
                for d in dirnames
                if not d.startswith(".") and (rel_dir != Path(".") or d in _ALLOWED_TOP_LEVEL_DIRS)
            )
            if rel_dir != Path("."):
                dirs.add(rel_dir.as_posix())
            for fname in sorted(filenames):
                if fname.startswith(".") and fname != ".gdbinit.tmpl-riscv":
                    continue
                rel_path = (rel_dir / fname).as_posix() if rel_dir != Path(".") else fname
                if rel_dir == Path(".") and rel_path not in _ALLOWED_TOP_LEVEL_FILES:
                    continue
                if is_build_artifact(rel_path):
                    continue
                full = Path(dirpath) / fname
                if full.is_symlink():
                    continue
                try:
                    files[rel_path] = full.read_bytes()
                except OSError:
                    continue
        return dirs, files

    def get_tree(self, slug: str, *, qemu_running: bool = False) -> WorkspaceTreeResponse:
        self.ensure_initialized(slug)
        cur_dirs, cur_files = self._scan_source_files(self.current_dir(slug))
        base_dirs, base_files = self._scan_source_files(self.base_dir(slug))

        entries: list[WorkspaceFileEntry] = []
        for d in sorted(cur_dirs):
            status: FileDiffStatus = "unchanged" if d in base_dirs else "added"
            entries.append(WorkspaceFileEntry(path=d, is_dir=True, size=0, status=status))

        all_files = sorted(set(cur_files.keys()) | set(base_files.keys()))
        for path in all_files:
            in_cur = path in cur_files
            in_base = path in base_files
            if in_cur and in_base:
                st: FileDiffStatus = "unchanged" if cur_files[path] == base_files[path] else "modified"
                size = len(cur_files[path])
            elif in_cur:
                st = "added"
                size = len(cur_files[path])
            else:
                st = "deleted"
                size = len(base_files[path])
            entries.append(WorkspaceFileEntry(path=path, is_dir=False, size=size, status=st))

        # Sort folders first by depth/name, keeping readable VS Code order (dirs alphabetically, root files Makefile/README first)
        entries.sort(key=lambda e: (e.path.count("/") == 0, not e.is_dir, e.path.lower()))
        return WorkspaceTreeResponse(
            slug=slug,
            initialized=True,
            qemu_running=qemu_running,
            entries=entries,
        )

    def read_file(self, slug: str, raw_path: str) -> WorkspaceFileContentResponse:
        self.ensure_initialized(slug)
        rel = validate_workspace_relpath(raw_path)
        cur_path = self._resolve_in(self.current_dir(slug), rel)
        base_path = self._resolve_in(self.base_dir(slug), rel)

        if not cur_path.is_file():
            raise AppError("FILE_NOT_FOUND", f"Không tìm thấy tệp '{rel}' trong workspace.", http_status=404)

        try:
            content = cur_path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise AppError("BINARY_FILE_UNSUPPORTED", f"Tệp '{rel}' không phải văn bản UTF-8.", http_status=400) from exc

        baseline_content: str | None = None
        if base_path.is_file():
            baseline_content = base_path.read_text(encoding="utf-8", errors="replace")
            status = "unchanged" if content == baseline_content else "modified"
        else:
            status = "added"

        return WorkspaceFileContentResponse(
            slug=slug,
            path=rel,
            content=content,
            baseline_content=baseline_content,
            status=status,
        )

    def write_file(self, slug: str, raw_path: str, content: str) -> WorkspaceFileContentResponse:
        self.ensure_initialized(slug)
        rel = validate_workspace_relpath(raw_path)
        if is_build_artifact(rel):
            raise AppError("FORBIDDEN_PATH", f"Không thể ghi đè tệp build '{rel}'.", http_status=400)
        encoded = content.encode("utf-8")
        if len(encoded) > _MAX_WRITE_BYTES:
            raise AppError("FILE_TOO_LARGE", "Kích thước tệp vượt quá giới hạn 1 MiB.", http_status=400)

        cur_path = self._resolve_in(self.current_dir(slug), rel)
        if cur_path.is_dir():
            raise AppError("PATH_IS_DIR", f"'{rel}' là một thư mục.", http_status=400)

        cur_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = cur_path.with_name(f".viva_tmp_{os.getpid()}_{cur_path.name}")
        tmp.write_bytes(encoded)
        os.replace(tmp, cur_path)
        return self.read_file(slug, rel)

    def create_entry(self, slug: str, raw_path: str, content: str = "", is_dir: bool = False) -> WorkspaceTreeResponse:
        self.ensure_initialized(slug)
        rel = validate_workspace_relpath(raw_path)
        if is_build_artifact(rel):
            raise AppError("FORBIDDEN_PATH", f"Không thể tạo tệp tên '{rel}'.", http_status=400)
        cur_path = self._resolve_in(self.current_dir(slug), rel)
        if cur_path.exists():
            raise AppError("FILE_ALREADY_EXISTS", f"'{rel}' đã tồn tại.", http_status=409)

        if is_dir:
            if "/" not in rel:
                raise AppError("FORBIDDEN_PATH", "Thư mục gốc đã cố định (kernel/, user/, mkfs/).", http_status=400)
            cur_path.mkdir(parents=True, exist_ok=True)
        else:
            encoded = content.encode("utf-8")
            if len(encoded) > _MAX_WRITE_BYTES:
                raise AppError("FILE_TOO_LARGE", "Kích thước tệp vượt quá giới hạn 1 MiB.", http_status=400)
            cur_path.parent.mkdir(parents=True, exist_ok=True)
            cur_path.write_bytes(encoded)
        return self.get_tree(slug)

    def rename_entry(self, slug: str, old_raw: str, new_raw: str) -> WorkspaceTreeResponse:
        self.ensure_initialized(slug)
        old_rel = validate_workspace_relpath(old_raw)
        new_rel = validate_workspace_relpath(new_raw)
        if old_rel == new_rel:
            return self.get_tree(slug)
        if old_rel in _ALLOWED_TOP_LEVEL_FILES or old_rel in _ALLOWED_TOP_LEVEL_DIRS:
            raise AppError("FORBIDDEN_PATH", f"Không thể đổi tên tệp/thư mục cốt lõi '{old_rel}'.", http_status=400)

        src = self._resolve_in(self.current_dir(slug), old_rel)
        dst = self._resolve_in(self.current_dir(slug), new_rel)
        if not src.exists():
            raise AppError("FILE_NOT_FOUND", f"Không tìm thấy '{old_rel}'.", http_status=404)
        if dst.exists():
            raise AppError("FILE_ALREADY_EXISTS", f"Đích '{new_rel}' đã tồn tại.", http_status=409)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return self.get_tree(slug)

    def delete_entry(self, slug: str, raw_path: str) -> WorkspaceTreeResponse:
        self.ensure_initialized(slug)
        rel = validate_workspace_relpath(raw_path)
        if rel in _ALLOWED_TOP_LEVEL_FILES or rel in _ALLOWED_TOP_LEVEL_DIRS:
            raise AppError("FORBIDDEN_PATH", f"Không thể xóa tệp/thư mục cốt lõi '{rel}'.", http_status=400)

        target = self._resolve_in(self.current_dir(slug), rel)
        if not target.exists():
            raise AppError("FILE_NOT_FOUND", f"Không tìm thấy '{rel}'.", http_status=404)
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        return self.get_tree(slug)

    def revert_file(self, slug: str, raw_path: str) -> WorkspaceTreeResponse:
        self.ensure_initialized(slug)
        rel = validate_workspace_relpath(raw_path)
        cur_path = self._resolve_in(self.current_dir(slug), rel)
        base_path = self._resolve_in(self.base_dir(slug), rel)

        if base_path.is_file():
            cur_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(base_path, cur_path)
        elif cur_path.is_file():
            cur_path.unlink()
        else:
            raise AppError("FILE_NOT_FOUND", f"Không tìm thấy '{rel}' để khôi phục.", http_status=404)
        return self.get_tree(slug)
