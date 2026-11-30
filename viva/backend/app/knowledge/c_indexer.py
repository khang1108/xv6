"""Tree-sitter C symbol & call-relation indexer with regex fallbacks for non-C xv6 files."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Literal

import tree_sitter_c
from tree_sitter import Language, Node, Parser

from app.knowledge.diff_engine import ChangeType, ProvenanceStatus

INDEX_VERSION = "c_ts_v1"

_C_LANGUAGE = Language(tree_sitter_c.language())

_ASM_LABEL_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(?:#.*)?$")
_USYS_ENTRY_RE = re.compile(r'entry\(\s*"([A-Za-z_][A-Za-z0-9_]*)"\s*\)')
_MAKEFILE_UPROG_RE = re.compile(r"\$U/_([A-Za-z0-9_]+)")


@dataclass(slots=True)
class IndexedSymbol:
    path: str
    side: Literal["current", "baseline"]
    name: str
    kind: str  # function | struct | typedef | macro | asm_label | uprog | syscall_stub
    start_line: int
    end_line: int
    change_type: ChangeType
    provenance_status: ProvenanceStatus
    calls: list[str] = field(default_factory=list)


def _node_text(node: Node, source_bytes: bytes) -> str:
    return source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _extract_declarator_identifier(node: Node | None, source_bytes: bytes) -> str | None:
    if node is None:
        return None
    if node.type in {"identifier", "type_identifier", "field_identifier"}:
        return _node_text(node, source_bytes)
    if node.type == "function_declarator":
        return _extract_declarator_identifier(node.child_by_field_name("declarator"), source_bytes)
    if node.type in {"pointer_declarator", "array_declarator", "parenthesized_declarator"}:
        return _extract_declarator_identifier(node.child_by_field_name("declarator"), source_bytes)
    for child in node.children:
        found = _extract_declarator_identifier(child, source_bytes)
        if found:
            return found
    return None


def _collect_calls(node: Node, source_bytes: bytes, out: list[str]) -> None:
    if node.type == "call_expression":
        fn = node.child_by_field_name("function")
        if fn is not None:
            name = _node_text(fn, source_bytes).strip()
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
                if name not in out:
                    out.append(name)
    for child in node.children:
        _collect_calls(child, source_bytes, out)


def _derive_symbol_provenance(
    start_line: int,
    end_line: int,
    file_change_type: ChangeType,
    file_prov: ProvenanceStatus,
    line_provenance: list[dict[str, str | int]],
) -> tuple[ChangeType, ProvenanceStatus]:
    if not line_provenance:
        return file_change_type, file_prov

    overlapping = [
        lp for lp in line_provenance
        if start_line <= int(lp["line_no"]) <= end_line
    ]
    if not overlapping:
        return file_change_type, file_prov

    changes = {str(lp["change_type"]) for lp in overlapping}
    provs = {str(lp["provenance_status"]) for lp in overlapping}

    if "modified" in changes or ("added" in changes and "unchanged" in changes):
        sym_change: ChangeType = "modified"
    elif changes == {"added"}:
        sym_change = "added"
    elif changes == {"removed"}:
        sym_change = "removed"
    elif "added" in changes:
        sym_change = "modified"
    else:
        sym_change = "unchanged"

    if "verified_baseline" in provs and "unknown" not in provs:
        sym_prov: ProvenanceStatus = "verified_baseline"
    elif "patch_supported" in provs:
        sym_prov = "patch_supported"
    else:
        sym_prov = file_prov

    return sym_change, sym_prov


def index_source_file(
    path: str,
    side: Literal["current", "baseline"],
    content: str,
    file_change_type: ChangeType,
    file_prov: ProvenanceStatus,
    line_provenance: list[dict[str, str | int]],
) -> list[IndexedSymbol]:
    """Extract symbols and call relations from a C/H/ASM/Makefile/usys.pl source file."""
    suffix = PurePosixPath(path).suffix.lower()
    name = PurePosixPath(path).name
    symbols: list[IndexedSymbol] = []

    if suffix in {".c", ".h"}:
        parser = Parser(_C_LANGUAGE)
        source_bytes = content.encode("utf-8", errors="replace")
        tree = parser.parse(source_bytes)

        def visit(node: Node) -> None:
            if node.type == "function_definition":
                fn_name = _extract_declarator_identifier(node.child_by_field_name("declarator"), source_bytes)
                if fn_name:
                    s_line = node.start_point.row + 1
                    e_line = max(s_line, node.end_point.row + 1)
                    calls: list[str] = []
                    body = node.child_by_field_name("body")
                    if body is not None:
                        _collect_calls(body, source_bytes, calls)
                    ct, ps = _derive_symbol_provenance(s_line, e_line, file_change_type, file_prov, line_provenance)
                    symbols.append(
                        IndexedSymbol(
                            path=path,
                            side=side,
                            name=fn_name,
                            kind="function",
                            start_line=s_line,
                            end_line=e_line,
                            change_type=ct,
                            provenance_status=ps,
                            calls=calls,
                        )
                    )
                return

            if node.type == "struct_specifier" and node.child_by_field_name("body") is not None:
                st_name_node = node.child_by_field_name("name")
                if st_name_node is not None:
                    st_name = _node_text(st_name_node, source_bytes)
                    s_line = node.start_point.row + 1
                    e_line = max(s_line, node.end_point.row + 1)
                    ct, ps = _derive_symbol_provenance(s_line, e_line, file_change_type, file_prov, line_provenance)
                    symbols.append(
                        IndexedSymbol(
                            path=path,
                            side=side,
                            name=f"struct {st_name}",
                            kind="struct",
                            start_line=s_line,
                            end_line=e_line,
                            change_type=ct,
                            provenance_status=ps,
                        )
                    )

            if node.type == "type_definition":
                td_name = _extract_declarator_identifier(node.child_by_field_name("declarator"), source_bytes)
                if td_name:
                    s_line = node.start_point.row + 1
                    e_line = max(s_line, node.end_point.row + 1)
                    ct, ps = _derive_symbol_provenance(s_line, e_line, file_change_type, file_prov, line_provenance)
                    symbols.append(
                        IndexedSymbol(
                            path=path,
                            side=side,
                            name=td_name,
                            kind="typedef",
                            start_line=s_line,
                            end_line=e_line,
                            change_type=ct,
                            provenance_status=ps,
                        )
                    )

            if node.type in {"preproc_def", "preproc_function_def"}:
                m_node = node.child_by_field_name("name")
                if m_node is not None:
                    m_name = _node_text(m_node, source_bytes)
                    s_line = node.start_point.row + 1
                    e_line = max(s_line, node.end_point.row + 1)
                    ct, ps = _derive_symbol_provenance(s_line, e_line, file_change_type, file_prov, line_provenance)
                    symbols.append(
                        IndexedSymbol(
                            path=path,
                            side=side,
                            name=m_name,
                            kind="macro",
                            start_line=s_line,
                            end_line=e_line,
                            change_type=ct,
                            provenance_status=ps,
                        )
                    )

            for child in node.children:
                visit(child)

        visit(tree.root_node)
        return symbols

    # Fallback indexers for assembly, usys.pl, Makefile
    lines = content.splitlines()
    if path.endswith(".S") or suffix == ".s":
        for idx, raw in enumerate(lines, start=1):
            m = _ASM_LABEL_RE.match(raw.strip())
            if m:
                ct, ps = _derive_symbol_provenance(idx, idx, file_change_type, file_prov, line_provenance)
                symbols.append(
                    IndexedSymbol(
                        path=path,
                        side=side,
                        name=m.group(1),
                        kind="asm_label",
                        start_line=idx,
                        end_line=idx,
                        change_type=ct,
                        provenance_status=ps,
                    )
                )
    elif name == "usys.pl":
        for idx, raw in enumerate(lines, start=1):
            m = _USYS_ENTRY_RE.search(raw)
            if m:
                ct, ps = _derive_symbol_provenance(idx, idx, file_change_type, file_prov, line_provenance)
                symbols.append(
                    IndexedSymbol(
                        path=path,
                        side=side,
                        name=f"entry:{m.group(1)}",
                        kind="syscall_stub",
                        start_line=idx,
                        end_line=idx,
                        change_type=ct,
                        provenance_status=ps,
                    )
                )
    elif name == "Makefile":
        for idx, raw in enumerate(lines, start=1):
            for m in _MAKEFILE_UPROG_RE.finditer(raw):
                ct, ps = _derive_symbol_provenance(idx, idx, file_change_type, file_prov, line_provenance)
                symbols.append(
                    IndexedSymbol(
                        path=path,
                        side=side,
                        name=f"uprog:_{m.group(1)}",
                        kind="uprog",
                        start_line=idx,
                        end_line=idx,
                        change_type=ct,
                        provenance_status=ps,
                    )
                )

    return symbols
