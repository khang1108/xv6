# Implementation Plan — Phased Delivery

This is a proposed implementation sequence, not a claim that code exists. Keep scope fixed to ten MVP requirements in PRD. Each phase ends with a runnable or testable vertical slice and explicit acceptance gate. No generated questions in a runtime bank; use synthetic fixtures only for tests.

## Phase 0 — Setup and contracts

Create React/Vite/TS and FastAPI skeleton, dependency lockfiles, SQLite migrations, local data config, `.env.example`, ignore files, basic health route and API client. Confirm local Python/Node versions and packages. Choose consistent API operation mechanism (polling or synchronous) and publish OpenAPI. Verify local-only bind, Origin/Host rules, secret redaction, and safe default settings. No authentication.

Gate: one documented local run command or short dev instructions, health visible, settings save/test with stub provider, no secrets in response, state database survives restart. Tests runnable without real API key.

## Phase 1 — Knowledge foundation (M01, M02)

Implement import pipeline, archive safety, PDF/DOCX parsing, immutable snapshots, patch parser, validation against source, optional exact baseline comparison, symbol indexing, topic mapping and evidence resolver. Start with supplied Page Table package; test nested ZIP handling. Support all 3 specs but mark missing inputs partial. Build basic lab list/readiness UI and inspect source/diff.

Gate: given a known synthetic baseline+patch, correctly identify added/modified/removed/unchanged lines, including new files; detect mismatch and missing baseline; unsafe archive rejected; source/diff retrieval is snapshot-scoped. Real Lab 03 import reports actual evidence/readiness, no claim of validated baseline without input. Lab 01/02 partial status until files provided. Failed reimport preserves prior snapshot.

## Phase 2 — Core QA vertical slice (M03, M06)

Build Context Builder and bounded static retrieval; LLM Gateway with configurable URL/key/model, strict output schemas, tool support optional and fallback. Add task prompts, generated QuestionDraft, evidence validation, attempt persistence and evaluation. Build minimal Practice question/answer/review UI. Integrate with stub and one configured real provider when available.

Gate: generate a question from current imported source (not canned) and store expected criteria before answer; reference resolves to exact source; alternative correct answer accepted; hidden solution absent in public DTO; malformed JSON, nonexistent function or missing source handled safely; timeout preserves attempt; duplicate submit idempotent. Validate selected real provider capabilities and document gaps.

## Phase 3 — Adaptive interaction (M04, M05)

Implement session state machine, automatic follow-up capped at 2, manual deeper, three hint levels, retry/skip/end and on-demand layered explanation. Add read-only source tools and retrieval budgets for compatible provider. Track all supporting material exposure. Add question diversity filters and scope/difficulty selectors with auto defaults.

Gate: follow-up probes actual missing concept, doesn't leak full answer, cap obeyed; hint progression distinct, full solution explicit; skip not incorrect; incomplete evidence not penalized; reload/retry resume state; tools cannot escape snapshot or execute code. Static fallback stays usable.

## Phase 4 — Learning workspace (M07, M08)

Complete desktop-first layout, collapsible context, Monaco read-only source and diff, evidence jumps, structured graph validation, deterministic Mermaid renderer and textual fallback. Implement Knowledge explorer. Use sanitized rendering. Connect UI to actual backend state and allowed_actions, not mock display indicators.

Gate: source reference opens exact snapshot, side and lines; deletion appears on baseline side; unknown provenance clearly labeled; graph references valid; invalid edges marked assumptions or rejected; malicious graph/source strings not executable; narrow layout remains usable. No runtime trace claims.

## Phase 5 — Learning memory (M09)

Record independent/assisted attempts, concept gaps, four skill groups, coverage, history, and rule-based selection. Derive mastery with versioned policy; make all aggregates rebuildable. Add progress matrix and review historical snapshots. Tune weights from usage, not fabricated measurements.

Gate: correct independent attempts and assisted attempts tracked separately; skipped/invalid/insufficient evidence excluded from negative assessment; at least two distinct independent correct variants required for solid default; underserved topics get priority; repeated fingerprint penalized; refresh/restart preserves progress; new snapshot does not silently transfer implementation mastery.

## Phase 6 — Mock Viva & integration (M10)

Nine fixed category/lab slots, dynamic question generation, neutral in-exam status, no hints/revealing evidence/feedback before review, skip and early incomplete review, final weak-topic practice. Finish settings/import guidance, build local static frontend serving, README launch instructions and e2e tests.

Gate: all 9 primary slots exactly once, 3 per lab and one per category; no hidden fields in frontend responses; early end labeled incomplete; retry doesn't increment slot or mastery twice; missing lab prevents mock start; final review reuses exact snapshots; practice can continue after mock.

## Cross-cutting quality checks

| Area | Required cases |
|---|---|
| Import | ZIP traversal, symlinks, expansion limits, nested ZIP, invalid spec, absent baseline, patch mismatch, deleted files |
| Indexing | multiple symbols same name, macro/assembly fallback, approximate relation, modified function with unchanged lines |
| Retrieval | cross-lab/snapshot request rejection, bounded calls, truncation, unsupported tools, conflicting spec/source |
| LLM output | bad JSON, bogus evidence, wrong taxonomy, answer leakage, instruction injection in source/user input, unsupported capability |
| Learning | equivalent answer, partial answer, unclear answer, insufficient evidence, follow-up cap, assisted response, skipped prompt |
| Persistence | duplicate submit, stale state, restart during request, timeout/retry, snapshot update, historical evidence |
| UI | first launch, resume, loading/error, reference navigation, sanitized diagrams, mock answer visibility, local layout |
| Security | loopback/host/origin, path traversal, credential leakage, no arbitrary code execution, remote API privacy notice |

Test layers: deterministic unit tests for parsers/policy/validation; integration tests using temporary filesystem/SQLite and stub LLM; UI component tests and e2e with stub; separate opt-in real provider smoke test. For quality, manually review a small diverse generated set across 3 labs, 3 categories and several strategies; include wrong/partial/alternative correct answers. Verify against exact source rather than relying solely on AI judge. Record findings and prompt/version changes. These are internal test cases, not study bank.

## Definition of done

All ten requirements accepted with evidence. README covers install, configure API, import labs and start practice. No account/cloud dependency, no leaked key, no hardcoded question bank. Known limitations explicitly documented. If a lab's source/baseline or provider is missing, report that as a blocker for its relevant acceptance checks rather than inventing data or claiming full completion.
