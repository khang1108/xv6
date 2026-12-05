# Architecture Decision Record

Version 1.0 — design baseline. `Accepted` means explicitly aligned in the brainstorm. `Default` is a proposed choice to implement initially, adjustable after testing; no claim of empirical validation. `Open` requires input/verification during implementation. Keep this log updated; do not silently expand scope.

| ID | Status | Decision | Rationale / implication |
|---|---|---|---|
| D01 | Accepted | Learning-first, local single-user | Prioritize understanding, workflow and variety over exam grade |
| D02 | Accepted | Three xv6 labs, 12 topics | Restrict QA to assignments and necessary prerequisites (`sleep` omitted per user decision & Lab 01 rubric) |
| D03 | Accepted | Ten MVP capabilities in PRD | Avoid feature creep |
| D04 | Accepted | No authentication; local only | No accounts, roles or login; bind loopback, validate origin |
| D05 | Accepted | OpenAI-compatible API configured once | Backend key, base URL and model; capability fallback |
| D06 | Accepted | Specification + source + git patch/diff, optional guidelines | No report required; exact baseline improves provenance |
| D07 | Accepted | Dynamic generation, no hand-written question bank | Generated history/test fixtures are not runtime bank |
| D08 | Accepted | Diff-aware hybrid retrieval | Static context plus bounded read-only tools |
| D09 | Accepted | Adaptive QA, follow-up, progressive hints, explanations | Learn by retrieval, correction and reasoning |
| D10 | Accepted | Code and diff viewer, Mermaid workflow | Source-grounded references and visual comprehension |
| D11 | Accepted | History and mastery, Mock Viva 9 primary questions | All labs × theory/implementation/scenario |
| D12 | Default | Modular monolith; React/TS/Vite + FastAPI | Simple maintainable stack; versions to verify locally |
| D13 | Default | SQLite + local immutable snapshot files | Reproducible history, lightweight persistence |
| D14 | Default | Tailwind/shadcn, Monaco, Mermaid, Pydantic, Tree-sitter C | Useful defaults, not mandatory if compatibility requires alternative |
| D15 | Default | Practice route, Knowledge, Mock Viva, Progress, Settings | Minimal five-screen navigation |
| D16 | Default | Two automatic follow-ups; three hint levels | Balance depth and coverage; user can ask deeper |
| D17 | Default | Mock: no follow-up/hints/source/feedback until review | Simulate real exam; skip and early incomplete review allowed |
| D18 | Default | Adaptive weights C/G/R/D 40/35/15/10 | Starting rule-based heuristic, adjust after usage |
| D19 | Default | Four skill groups, mastery from repeated independent evidence | Avoid false precision; mark assistance separately |
| D20 | Default | Backend state machine, validated structured outputs, source refs | Deterministic policy, no hidden answer leaks |
| D21 | Default | Structured graph -> Mermaid, static explanation only | Safe rendering, source navigation, no runtime trace |
| D22 | Default | 5 additional tool rounds per task, bounded call/time/size budget | Prevent latency/cost loops |
| D23 | Default | No vector DB, microservices, Redis, multi-agent, cloud, voice | Keep MVP lightweight; revisit only explicit new requirements |
| D24 | Default | Vietnamese explanations, technical English terms | Match learner interaction; docs technical identifiers retained |
| D25 | Default | Session-pinned snapshots, idempotent operations | Correct historical code references and retry safety |

## Settled Implementation Decisions (v1.1)

- **D26 (Accepted)**: Source code lives inside `viva/` (`viva/backend`, `viva/frontend`, runtime state in `viva/data/`). Backend pinned to Python 3.12 (`uv`), frontend managed via `pnpm`.
- **D27 (Accepted)**: Async operation contract uses HTTP `202 Accepted` + `OperationView` polling (`GET /api/v1/operations/{id}`) for LLM/import tasks, and synchronous HTTP `200 OK` for pure session state transitions (`create`, `assistance`, `skip`, `end`).
- **D28 (Accepted)**: SQLite migrations via versioned `.sql` files (`backend/app/storage/migrations/`), `PRAGMA foreign_keys = ON`, `WAL`, `busy_timeout = 5000`. API key stored in `viva/data/.credentials.json` (`0600`) or env vars, never SQLite.
- **D29 (Accepted)**: Support safe local Git commit-range import (`POST /api/v1/labs/import-git`) for parent `xv6-labs-2024` commits (`lab01: 79e8024..4e029f2`, `lab02: 4e029f2..71ced26`, `lab03: 71ced26..7a1d026`) alongside multipart ZIP/patch upload.
- **D30 (Accepted)**: Code Lab sandbox (`ScreenId = "codelab"`) — LeetCode problem pane + VS Code multi-file IDE + interactive `make qemu` terminal + automated QEMU grader:
  - Mutable coding workspaces are strictly isolated inside `viva/data/workspaces/<slug>/` (`current/` + immutable stripped `.base/`) and temporary grading happens inside `viva/data/staging/grade_<uuid>/`. Parent repo (`cfg.repo_root`) is only read via `git archive`/`git show` and never modified; Knowledge snapshots (`viva/data/labs/*/snapshots/*`) and AI tutor read-only tools remain strictly read-only.
  - Selecting an exercise initializes its workspace with the target exercise's solution stripped so the learner must implement it from scratch across the relevant xv6 source files (`Makefile`, `user/*`, `kernel/*`).
  - Loopback `Host` and `Origin` checks apply to both HTTP state-changing routes and WebSocket `/api/v1/codelab/ws/qemu/{slug}`.
  - Every `make` and `qemu-system-riscv64` subprocess is launched in its own process group (`start_new_session=True`) with strict wall-clock timeouts and guaranteed `os.killpg(..., SIGKILL)` cleanup on disconnect, stop, or grading completion so runaway code never leaks QEMU processes.
- **D31 (Accepted)**: Comprehension-first viva questioning & built-in read-only `SnapshotIdeExplorer` in Practice and Mock Viva:
  - Prompt rules (`question_generation.md`, `answer_evaluation.md`, `shared_rules.md`) explicitly target genuine assignment & OS comprehension (design rationale, mechanism flow, what-if failure modes, resource lifecycles, trade-offs) and forbid closed-book memorization trivia (line numbers, local identifier names, syntax recall).
  - Practice and Mock Viva both embed a read-only `SnapshotIdeExplorer` (collapsible folder tree, modified-file filter, symbol/code search, multi-tab Monaco viewer with `Source`/`Diff`) backed strictly by `/api/v1/labs/{lab_id}/files|source|diff|search` so learners can browse and verify code themselves without leaking hidden answers, hints, or grading rubrics.
- **D32 (Accepted)**: Align viva question taxonomy & rendering with actual laptop-based OS viva/lab exams:
  - Focus on practical, high-signal oral exam formats: (1) direct **when/why** mechanism questions (`mechanism`, `conceptual`), (2) **concrete parameter dry-run / `output_prediction`** (passing specific CLI arguments/inputs and predicting exact output/behavior), and (3) **fill-in-1–2-lines of code** (`code_fill_blank`) using masked ```` ```c ```` excerpts without unmasked `snippet_json` leakage.
  - Render fenced code blocks cleanly in Practice and Mock Viva via `QuestionTextView`.

## Open items before full implementation validation

- Identify actual OpenAI-compatible provider/model, context limit, tool-calling/structured-output capabilities, latency/cost constraints when running against a live remote/local model. Offline tests validate contracts using `StubLLMProvider`.
- Tune topic mapping, duplicate detection, evaluator thresholds, and mastery weights empirically after extended live practice.
- No voice, timed exam or additional product features assumed. If later requested, add a new decision rather than altering agreed MVP silently.

## Evidence and uncertainty

The three lab topic lists come from user-provided assignment files. Code examples in the brainstorm were illustrative, not verified against the full submitted repositories. This design deliberately specifies provenance and evidence handling rather than declaring a particular implementation correct. No runtime build, provider test or xv6 execution has been performed as part of creating these documents.
