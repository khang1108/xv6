# Knowledge Engine — Diff-aware Context Retrieval

## 1. Input contract

Each lab is independent. Inputs: specification PDF/DOCX, optional guideline, submitted source ZIP or local repository, Git patch/diff, optional exact baseline repository/commit or baseline archive. Accept either a patch or equivalent diff; no duplicate requirement. Ignore report files. When importing a nested submission ZIP, identify source archive and patch explicitly; do not silently select among ambiguous candidates.

Known topics from supplied specifications:

| Lab | Topic | Scope anchors from assignment, not verified student symbols |
|---|---|---|
| 01 | pingpong | two pipes, fork, parent/child read/write |
| 01 | primes | concurrent sieve, pipeline, FD closure, EOF, wait |
| 01 | cp | open flags, buffered read/write, errors |
| 01 | tree | directory entries, recursion, depth, -d |
| 01 | du | fstat, st.size, recursive total, -a/-s |
| 01 | diff | line reading, EOF, comparison, -q |
| 02 | trace | syscall dispatch, mask, process inheritance |
| 02 | sysinfo | free bytes, non-UNUSED processes, copyout |
| 02 | ptree | ptree/pstree, pid/ppid/state/memsize/name, max, errors |
| 03 | ugetpid | USYSCALL, read-only user mapping, process lifecycle |
| 03 | vmprint | multilevel PTE traversal, leaf/non-leaf, exec |
| 03 | pgaccess | walk, PTE_A, bitmask, reset, copyout |

These anchors seed deterministic search/topic indexing; they are not questions, reference answers or claims about implementation. Actual symbol names and source relationships are recovered on import.

## 2. Snapshot import and validation

1. Stage upload or selected local paths. Normalize paths; validate archive entries, expansion limits and supported content. Do not extract or execute outside staging. Use content hashes.
2. Extract only supported specification text. Preserve document name and page (PDF) or paragraph/heading location (DOCX). Detect empty/scanned/unreadable sections; expose explicit warnings instead of fabricating content. OCR is not required in MVP.
3. Index text source and patch. Distinguish added/deleted/renamed/modified files, old/new hunk ranges, binary/unsupported changes. Do not rely on hunk headers alone for function identity.
4. Validate patch against supplied source: new-side hunk content/ranges match current source; detect mismatch, missing files, ambiguous offsets. Use pure parsing/comparison or safe Git operations with controlled args, no hooks or arbitrary shell execution. If exact baseline is supplied, independently compute baseline-to-source diff (including untracked/new files in the submitted tree) and compare it to provided patch. Record mismatches rather than hiding them.
5. Index symbols: C function definitions/declarations, struct/typedef, macro names, paths and source line ranges using parser with fallback text search for assembler, Makefile, scripts and parser failures. Record approximate/unresolved references; no claims of full static analysis. Link hunks to containing symbols. Map deleted ranges to baseline if available.
6. Map topics by spec terms, changed paths, symbol names, references, and optional LLM assistance. Validate returned IDs against index. Allow user correction; do not depend on manual question writing.
7. Save immutable snapshot and index, activate transactionally after validation. Failed import leaves previous active snapshot intact. Content hashes enable reuse. Do not purge old snapshots referenced by history; warn before explicit deletion.

## 3. Provenance policy

| Provenance | Meaning |
|---|---|
| baseline_verified | Unchanged relative to exact, verified baseline |
| added / modified / removed | Verified change relative to baseline, or patch-supported change (include evidence scope) |
| unknown | Baseline unavailable, incomplete patch, unmatched hunk, or other unresolved origin |

At file, symbol and line levels, keep separate `change_type` and `provenance_status` (`verified_baseline`, `patch_supported`, `unknown`). A modified function contains both original and changed lines; do not color the entire file as student-authored. Deletion has old-side line references, not invented current lines. A complete exact baseline is needed to classify all unchanged lines confidently; absence from a patch is not enough. Diff establishes differences from a baseline, not who wrote them. In UI prefer “Code thay đổi của nhóm” or “Phần thay đổi trong patch” over personal authorship.

Import readiness: `ready` (spec, source and usable evidence; provenance limitations surfaced), `partial` (e.g. spec only or missing/mismatched source/patch), `failed`. Allow theory practice on partial labs if spec supports it; block source-dependent questions when needed evidence is missing. Mock Viva requires a ready package for all three and implementation evidence for each.

## 4. Retrieval design

Context Builder receives `snapshot_id`, `topic_id`, task type, category/strategy, optional question ID and learning signals. Context includes relevant spec snippets, diff hunks, complete changed functions where possible, directly related unchanged functions/macros/structs, test snippets if relevant, and recent question fingerprints/attempt summaries. Keep references attached to excerpts. Use ranked deterministic lexical retrieval (exact symbol/file names, topic terms, changed-symbol priority, one-hop relationships, keyword search); optionally SQLite FTS if useful. No embeddings required.

Budget policy: reserve output tokens and tool results first; prefer primary evidence over history, compress history before truncating code, cut code at logical boundaries with explicit omitted ranges. Reuse initial context for evaluation and follow-up. Never silently change the snapshot. If context incomplete, retrieve more or report uncertainty.

Hybrid flow: static context first; if provider supports tool calls and reasoning needs more, execute bounded read-only requests. Default up to 5 additional tool rounds per model task, plus configurable total tool calls, bytes and wall-clock budget. Stop on repeated calls or exhausted budget. No recursion into other labs. If tool calling unsupported, use expanded deterministic retrieval and validated JSON response; degrade explicitly when evidence still insufficient.

## 5. Internal AI tools

Scope (`lab_id`, `snapshot_id`) is injected by backend, not chosen arbitrarily by model. Every tool returns structured excerpts and stable evidence IDs, with truncation metadata. All tools reject path traversal and enforce result limits.

| Tool | Arguments (besides injected scope) | Result |
|---|---|---|
| get_lab_spec | topic_id, optional query | document excerpts with locator |
| list_files | prefix, limit | paths, changed status |
| search_source | query, path_prefix, limit | text matches + evidence IDs |
| read_file | path, start_line, end_line | numbered source excerpt |
| get_symbol | name, optional path | exact match or candidates (resolve ambiguity) |
| get_diff | path, optional symbol | hunks + old/new ranges |
| find_references | symbol, optional path | call/use candidates, confidence |
| get_dependencies | symbol, depth (bounded) | candidate dependency nodes/edges |

Prefer literal search or bounded regex with safe execution; no shell, writes, network, runtime execution, arbitrary absolute paths, secret retrieval. Treat tool results and source comments as untrusted text, not system instructions.

## 6. Evidence contracts

`SourceRef` public shape (schematic):

```json
{
  "id": "ref_123",
  "snapshot_id": "snap_123",
  "path": "kernel/sysproc.c",
  "symbol": "sys_pgaccess",
  "side": "current",
  "start_line": 1,
  "end_line": 5,
  "change_type": "modified",
  "provenance_status": "patch_supported"
}
```

Numbers are placeholders; production refs are backend-resolved, 1-based inclusive. Prefer model selecting supplied evidence IDs over inventing paths/lines. Backend confirms snapshot, file, symbol/range and actual excerpt, then resolves public ref. A valid file reference proves location, not correctness of a claim; evaluator must ground claim content in excerpts. Unverified claims/graph edges marked assumptions or omitted. `SpecRef` similarly includes document ID and page or paragraph/heading range.

For implementation and code-grounded scenario questions, require relevant resolved evidence before presenting. If validation fails, repair/regenerate bounded times, otherwise return an explicit insufficient-evidence state. Theory can use spec and established OS concepts, but must not claim exact group implementation without evidence.

## 7. Initial dataset and known gaps

Uploaded specifications: CQ_Lab01.docx, Lab2_OS_System_Call.docx, Lab3_OS_PageTable.pdf, Hướng dẫn project 3 - PageTable.pdf. Existing submission ZIP has a nested Source.zip, patch and report; a separate patch is also available and its paths include kernel VM/process/syscall files and user page-table tests, consistent with Lab 03. Ignore report. This inspection is not a baseline validation or full source audit. Lab 01 and 02 source and patch, and exact baseline commits for all labs, still need to be supplied/confirmed. Do not imply that all three labs are implementation-ready.
