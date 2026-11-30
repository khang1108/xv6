"""Safe archive extraction, zip-bomb/symlink/traversal guards, and nested submission bundle inspection."""

from __future__ import annotations

import io
import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from app.config import AppConfig
from app.errors import AppError

_TEXT_EXTENSIONS = {
    ".c",
    ".h",
    ".s",
    ".pl",
    ".py",
    ".sh",
    ".md",
    ".txt",
    ".ld",
    ".asm",
    ".in",
    ".patch",
    ".diff",
}
_SPECIAL_FILENAMES = {"Makefile", "LICENSE", "README"}


def is_supported_source_file(relpath: str) -> bool:
    name = PurePosixPath(relpath).name
    if name in _SPECIAL_FILENAMES:
        return True
    suffix = PurePosixPath(relpath).suffix.lower()
    if suffix == ".s" or relpath.endswith(".S"):
        return True
    return suffix in _TEXT_EXTENSIONS


def is_report_artifact(relpath: str) -> bool:
    low = relpath.lower()
    name = PurePosixPath(low).name
    if "/report/" in f"/{low}/" or low.startswith("report/") or "report" in name:
        return PurePosixPath(low).suffix in {".pdf", ".docx", ".doc", ".tex", ".aux", ".log", ".bbl", ".blg"}
    return False


def _validate_member_path(raw_name: str) -> str:
    if "\x00" in raw_name:
        raise AppError("UNSAFE_ARCHIVE", "Tên tệp trong ZIP chứa ký tự NULL không hợp lệ.", http_status=422)
    unix = raw_name.replace("\\", "/")
    if unix.startswith("/") or (len(unix) >= 2 and unix[1] == ":"):
        raise AppError("UNSAFE_ARCHIVE", f"Phát hiện đường dẫn tuyệt đối trong ZIP: {raw_name}", http_status=422)
    parts: list[str] = []
    for part in PurePosixPath(unix).parts:
        if part in ("", "."):
            continue
        if part == "..":
            raise AppError("UNSAFE_ARCHIVE", f"Phát hiện path traversal trong ZIP: {raw_name}", http_status=422)
        parts.append(part)
    return "/".join(parts)


def _strip_common_root_prefix(paths: dict[str, bytes]) -> dict[str, bytes]:
    """If every file inside an archive shares a single top directory (e.g. xv6-labs-2024/Makefile), strip it."""
    if not paths:
        return paths
    first_segments = {p.split("/", 1)[0] for p in paths if "/" in p}
    has_root_file = any("/" not in p for p in paths)
    if not has_root_file and len(first_segments) == 1:
        prefix = next(iter(first_segments)) + "/"
        if any(
            p[len(prefix) :].startswith(("kernel/", "user/", "mkfs/", "Makefile"))
            for p in paths
        ):
            return {p[len(prefix) :]: data for p, data in paths.items()}
    return paths


def read_zip_safely(
    zip_bytes: bytes,
    cfg: AppConfig,
    *,
    allow_nested_archives: bool = False,
) -> dict[str, bytes]:
    """Read archive entries safely into memory map with strict expansion, symlink, and traversal limits."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise AppError("INVALID_ARCHIVE", "Tệp ZIP không hợp lệ hoặc bị hỏng.", http_status=422) from exc

    files: dict[str, bytes] = {}
    total_uncompressed = 0
    file_count = 0

    with zf:
        infos = zf.infolist()
        if len(infos) > cfg.max_zip_files:
            raise AppError(
                "UNSAFE_ARCHIVE",
                f"Archive vượt quá giới hạn số lượng tệp ({cfg.max_zip_files}).",
                http_status=422,
            )
        for info in infos:
            # Check symlink or special file bits in UNIX external_attr
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode != 0 and stat.S_ISLNK(unix_mode):
                raise AppError(
                    "UNSAFE_ARCHIVE",
                    f"Từ chối symbolic link trong archive: {info.filename}",
                    http_status=422,
                )
            if unix_mode != 0 and not (stat.S_ISREG(unix_mode) or stat.S_ISDIR(unix_mode)):
                raise AppError(
                    "UNSAFE_ARCHIVE",
                    f"Từ chối tệp đặc biệt trong archive: {info.filename}",
                    http_status=422,
                )

            rel = _validate_member_path(info.filename)
            if info.is_dir() or not rel:
                continue

            file_count += 1
            if file_count > cfg.max_zip_files:
                raise AppError("UNSAFE_ARCHIVE", "Số tệp vượt quá giới hạn an toàn.", http_status=422)
            if info.file_size > cfg.max_zip_single_file_bytes:
                raise AppError(
                    "UNSAFE_ARCHIVE",
                    f"Tệp {rel} vượt quá kích thước tối đa ({cfg.max_zip_single_file_bytes} bytes).",
                    http_status=422,
                )
            if info.compress_size > 0 and (info.file_size / info.compress_size) > cfg.max_zip_compression_ratio:
                if info.file_size > 1024 * 1024:
                    raise AppError(
                        "UNSAFE_ARCHIVE",
                        f"Tỷ lệ nén bất thường (nghi ngờ zip bomb) ở tệp {rel}.",
                        http_status=422,
                    )

            total_uncompressed += info.file_size
            if total_uncompressed > cfg.max_zip_total_bytes:
                raise AppError(
                    "UNSAFE_ARCHIVE",
                    f"Tổng kích thước giải nén vượt giới hạn ({cfg.max_zip_total_bytes} bytes).",
                    http_status=422,
                )

            # Read bounded bytes rather than trusting header size alone
            with zf.open(info, "r") as handle:
                chunks: list[bytes] = []
                read_bytes = 0
                while True:
                    chunk = handle.read(65536)
                    if not chunk:
                        break
                    read_bytes += len(chunk)
                    if read_bytes > cfg.max_zip_single_file_bytes:
                        raise AppError("UNSAFE_ARCHIVE", f"Tệp {rel} vượt kích thước khai báo.", http_status=422)
                    chunks.append(chunk)
                data = b"".join(chunks)

            if rel.lower().endswith(".zip") and not allow_nested_archives:
                continue
            files[rel] = data

    return files


@dataclass(slots=True)
class UnpackedSubmission:
    source_files: dict[str, str]
    patch_text: str | None
    warnings: list[str]
    selected_nested_source: str | None = None
    selected_nested_patch: str | None = None


def unpack_submission_zip(
    zip_bytes: bytes,
    cfg: AppConfig,
    *,
    selected_source_zip: str | None = None,
    selected_patch_path: str | None = None,
) -> UnpackedSubmission:
    """
    Safely extract a submitted source ZIP or nested submission bundle (containing Source.zip + .patch + ignored report).
    Raises AMBIGUOUS_ARCHIVE if multiple nested source ZIPs or patches exist without explicit selection.
    """
    warnings: list[str] = []
    entries = read_zip_safely(zip_bytes, cfg, allow_nested_archives=True)

    # Ignore report artifacts per KNOWLEDGE_ENGINE §1
    cleaned_entries: dict[str, bytes] = {}
    ignored_reports: list[str] = []
    for path, raw in entries.items():
        if is_report_artifact(path):
            ignored_reports.append(path)
            continue
        cleaned_entries[path] = raw
    if ignored_reports:
        warnings.append(f"Đã bỏ qua {len(ignored_reports)} tệp báo cáo trong gói nộp bài theo quy tắc hệ thống.")

    nested_zips = sorted(p for p in cleaned_entries if p.lower().endswith(".zip"))
    patch_candidates = sorted(p for p in cleaned_entries if p.lower().endswith((".patch", ".diff")))

    # Detect whether top-level archive already holds source tree directly
    has_direct_source = any(
        p.startswith(("kernel/", "user/")) or p.endswith("/Makefile") or p == "Makefile"
        for p in cleaned_entries
        if not p.lower().endswith(".zip")
    )

    chosen_patch_path: str | None = None
    patch_text: str | None = None
    if patch_candidates:
        if selected_patch_path:
            if selected_patch_path not in patch_candidates:
                raise AppError("ARCHIVE_SELECTION_NOT_FOUND", f"Không tìm thấy patch đã chọn: {selected_patch_path}", http_status=422)
            chosen_patch_path = selected_patch_path
        elif len(patch_candidates) == 1:
            chosen_patch_path = patch_candidates[0]
        else:
            raise AppError(
                "AMBIGUOUS_ARCHIVE",
                f"Phát hiện nhiều tệp patch/diff trong gói nộp bài: {', '.join(patch_candidates)}. Hãy chỉ định rõ tệp cần dùng.",
                http_status=422,
            )
        patch_text = cleaned_entries[chosen_patch_path].decode("utf-8", errors="replace")

    source_raw_map: dict[str, bytes]
    chosen_nested_zip: str | None = None
    if not has_direct_source and nested_zips:
        if selected_source_zip:
            if selected_source_zip not in nested_zips:
                raise AppError("ARCHIVE_SELECTION_NOT_FOUND", f"Không tìm thấy source ZIP lồng bên trong: {selected_source_zip}", http_status=422)
            chosen_nested_zip = selected_source_zip
        elif len(nested_zips) == 1:
            chosen_nested_zip = nested_zips[0]
        else:
            raise AppError(
                "AMBIGUOUS_ARCHIVE",
                f"Phát hiện nhiều tệp ZIP lồng bên trong: {', '.join(nested_zips)}. Hãy chọn chính xác archive chứa mã nguồn.",
                http_status=422,
            )
        source_raw_map = read_zip_safely(cleaned_entries[chosen_nested_zip], cfg, allow_nested_archives=False)
    else:
        source_raw_map = {
            p: data
            for p, data in cleaned_entries.items()
            if not p.lower().endswith((".zip", ".patch", ".diff"))
        }

    source_raw_map = _strip_common_root_prefix(source_raw_map)
    text_files: dict[str, str] = {}
    skipped_binary = 0
    for rel, raw in source_raw_map.items():
        if rel.startswith((".git/", ".cache/", "viva/", "docs/report/")):
            continue
        if not is_supported_source_file(rel):
            continue
        if b"\x00" in raw[:4096]:
            skipped_binary += 1
            continue
        text_files[rel] = raw.decode("utf-8", errors="replace")

    if skipped_binary:
        warnings.append(f"Đã bỏ qua {skipped_binary} tệp nhị phân trong mã nguồn.")
    if not text_files:
        warnings.append("Không tìm thấy tệp mã nguồn văn bản hợp lệ trong archive.")

    return UnpackedSubmission(
        source_files=text_files,
        patch_text=patch_text,
        warnings=warnings,
        selected_nested_source=chosen_nested_zip,
        selected_nested_patch=chosen_patch_path,
    )


def unpack_baseline_zip(zip_bytes: bytes, cfg: AppConfig) -> dict[str, str]:
    raw_map = read_zip_safely(zip_bytes, cfg, allow_nested_archives=False)
    raw_map = _strip_common_root_prefix(raw_map)
    out: dict[str, str] = {}
    for rel, raw in raw_map.items():
        if rel.startswith((".git/", ".cache/", "viva/", "docs/report/")):
            continue
        if not is_supported_source_file(rel):
            continue
        if b"\x00" in raw[:4096]:
            continue
        out[rel] = raw.decode("utf-8", errors="replace")
    return out


def safe_write_snapshot_files(snapshot_root: Path, subdir: str, files: dict[str, str]) -> None:
    base = (snapshot_root / subdir).resolve()
    base.mkdir(parents=True, exist_ok=True)
    for rel, content in files.items():
        target = (base / rel).resolve()
        if not str(target).startswith(str(base) + "/") and target != base:
            raise AppError("PATH_TRAVERSAL", f"Đường dẫn ghi snapshot không an toàn: {rel}", http_status=422)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
