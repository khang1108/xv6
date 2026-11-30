"""PDF and DOCX specification/guideline parser with locator preservation."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path

import fitz  # PyMuPDF
from docx import Document as DocxDocument

from app.errors import AppError


@dataclass(slots=True)
class ExtractedSection:
    locator: str
    text: str


@dataclass(slots=True)
class ParsedDocument:
    name: str
    role: str
    sections: list[ExtractedSection] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def parse_document_bytes(name: str, data: bytes, role: str = "spec") -> ParsedDocument:
    ext = Path(name).suffix.lower()
    if ext == ".pdf":
        return _parse_pdf(name, data, role)
    if ext == ".docx":
        return _parse_docx(name, data, role)
    if ext in {".md", ".txt"}:
        text = data.decode("utf-8", errors="replace").strip()
        sections = [ExtractedSection(locator="line 1", text=text)] if text else []
        warnings = [] if text else [f"Tệp văn bản {name} rỗng."]
        return ParsedDocument(name=name, role=role, sections=sections, warnings=warnings)
    raise AppError(
        "UNSUPPORTED_SPEC_FORMAT",
        f"Định dạng tài liệu đề bài không được hỗ trợ ({name}). Chỉ hỗ trợ PDF, DOCX, MD, TXT.",
        http_status=422,
    )


def _parse_pdf(name: str, data: bytes, role: str) -> ParsedDocument:
    sections: list[ExtractedSection] = []
    warnings: list[str] = []
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise AppError("INVALID_PDF", f"Không đọc được PDF {name}.", http_status=422) from exc

    total_chars = 0
    empty_pages = 0
    with doc:
        page_count = doc.page_count
        for idx in range(page_count):
            page = doc.load_page(idx)
            txt = (page.get_text("text") or "").strip()
            total_chars += len(txt)
            if not txt:
                empty_pages += 1
                continue
            sections.append(ExtractedSection(locator=f"page {idx + 1}", text=txt))

    if total_chars < 40:
        warnings.append(
            f"PDF {name} trích xuất được rất ít văn bản ({total_chars} ký tự). Có thể là bản scan ảnh (chưa hỗ trợ OCR)."
        )
    elif empty_pages > 0:
        warnings.append(f"PDF {name} có {empty_pages}/{page_count} trang không trích xuất được text.")

    return ParsedDocument(name=name, role=role, sections=sections, warnings=warnings)


def _parse_docx(name: str, data: bytes, role: str) -> ParsedDocument:
    sections: list[ExtractedSection] = []
    warnings: list[str] = []
    try:
        doc = DocxDocument(io.BytesIO(data))
    except Exception as exc:
        raise AppError("INVALID_DOCX", f"Không đọc được DOCX {name}.", http_status=422) from exc

    current_heading = "Tổng quan"
    buffer: list[str] = []
    start_para = 1
    para_idx = 0

    def flush(end_para: int) -> None:
        nonlocal buffer, start_para
        body = "\n".join(buffer).strip()
        if body:
            sections.append(
                ExtractedSection(
                    locator=f"{current_heading} (para {start_para}-{end_para})",
                    text=body,
                )
            )
        buffer = []

    for para in doc.paragraphs:
        para_idx += 1
        text = (para.text or "").strip()
        if not text:
            continue
        style_name = (para.style.name if para.style else "") or ""
        if style_name.lower().startswith("heading"):
            flush(para_idx - 1)
            current_heading = text[:80]
            start_para = para_idx
        else:
            if not buffer:
                start_para = para_idx
            buffer.append(text)
    flush(para_idx)

    # Also capture table rows concisely because assignment rubrics often live in tables
    for t_idx, table in enumerate(doc.tables, start=1):
        rows_text = []
        for row in table.rows:
            cells = [c.text.strip().replace("\n", " ") for c in row.cells]
            line = " | ".join(c for c in cells if c)
            if line:
                rows_text.append(line)
        if rows_text:
            sections.append(
                ExtractedSection(locator=f"table {t_idx}", text="\n".join(rows_text))
            )

    if not sections:
        warnings.append(f"DOCX {name} không chứa đoạn văn bản đọc được.")

    return ParsedDocument(name=name, role=role, sections=sections, warnings=warnings)
