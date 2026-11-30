"""Unit tests for Tree-sitter C symbol extraction, fallback indexers, and topic mapping."""

from __future__ import annotations

from app.knowledge.c_indexer import index_source_file
from app.knowledge.topic_mapper import map_snapshot_to_topics


def test_c_indexer_extracts_functions_structs_macros_calls_and_line_provenance() -> None:
    code = (
        "#define PTE_A (1L << 6)\n"
        "struct ptree_info {\n"
        "  int pid;\n"
        "};\n"
        "typedef unsigned long pte_t;\n"
        "void helper(void) {\n"
        "  return;\n"
        "}\n"
        "int sys_pgaccess(void) {\n"
        "  helper();\n"
        "  return 0;\n"
        "}\n"
    )
    # Only lines 9..12 modified; line 6..8 unchanged
    line_prov = [
        {"line_no": ln, "change_type": "modified" if ln >= 9 else "unchanged", "provenance_status": "verified_baseline"}
        for ln in range(1, 13)
    ]
    syms = index_source_file("kernel/sysproc.c", "current", code, "modified", "verified_baseline", line_prov)
    by_name = {s.name: s for s in syms}

    assert "PTE_A" in by_name and by_name["PTE_A"].kind == "macro"
    assert "struct ptree_info" in by_name and by_name["struct ptree_info"].kind == "struct"
    assert "pte_t" in by_name and by_name["pte_t"].kind == "typedef"
    assert by_name["helper"].change_type == "unchanged"
    assert by_name["sys_pgaccess"].change_type == "modified"
    assert "helper" in by_name["sys_pgaccess"].calls


def test_fallback_indexers_for_asm_usys_makefile() -> None:
    asm_syms = index_source_file("kernel/trampoline.S", "current", "trampoline:\n  ret\n", "unchanged", "unknown", [])
    assert any(s.name == "trampoline" and s.kind == "asm_label" for s in asm_syms)

    usys_syms = index_source_file("user/usys.pl", "current", 'entry("pgaccess");\n', "modified", "patch_supported", [])
    assert any(s.name == "entry:pgaccess" and s.kind == "syscall_stub" for s in usys_syms)

    mk_syms = index_source_file("Makefile", "current", "UPROGS=\\\n\t$U/_pingpong\\\n", "modified", "patch_supported", [])
    assert any(s.name == "uprog:_pingpong" and s.kind == "uprog" for s in mk_syms)


def test_topic_mapper_links_artifacts() -> None:
    links = map_snapshot_to_topics(
        "lab01",
        source_files=[
            {
                "id": "sf_1",
                "path": "user/pingpong.c",
                "side": "current",
                "content": "int main() { pipe(p); fork(); read(p[0], &b, 1); }",
                "change_type": "added",
            }
        ],
        symbols=[
            {
                "id": "sym_1",
                "source_file_id": "sf_1",
                "path": "user/pingpong.c",
                "side": "current",
                "name": "main",
                "kind": "function",
                "change_type": "added",
            }
        ],
        hunks=[],
        doc_sections=[
            {
                "document_id": "doc_1",
                "locator": "para 1",
                "text": "Chương trình pingpong dùng pipe và fork gửi 1 byte.",
            }
        ],
    )
    pingpong_links = [l for l in links if l.topic_id == "lab01:pingpong"]
    assert any(l.source_file_id == "sf_1" for l in pingpong_links)
    assert any(l.symbol_id == "sym_1" for l in pingpong_links)
    assert any(l.document_id == "doc_1" for l in pingpong_links)
