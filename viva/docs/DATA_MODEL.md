# Data Model — Local Persistence

## 1. Storage rules

Use SQLite with foreign keys enabled, migrations, transactional state updates, and stable opaque IDs (UUID or equivalent). Timestamps UTC ISO-8601. Source files, patch and raw specs in immutable local snapshot directories; DB stores metadata, evidence indices, state and generated learning content. Do not put API key in ordinary DB tables or export/log data. Credentials in server-side env or protected local credential store/file. JSON columns allowed for evolving AI payloads, schema versioned.

```text
data/
  labs/lab01/snapshots/<snapshot_id>/{spec/,source/,patch/,baseline/}
  labs/lab02/snapshots/<snapshot_id>/...
  labs/lab03/snapshots/<snapshot_id>/...
  staging/
  os_viva.db
```

`baseline/` optional, only if supplied. Source snapshot path is resolved through server metadata, never arbitrary client path. Store content hashes, import warnings, parser/index versions.

## 2. Entity schema (logical, not migration SQL)

| Entity | Key fields and relationships |
|---|---|
| labs | id (lab01..03), title, active_snapshot_id nullable |
| topics | id, lab_id FK, slug, title, display_order; unique lab_id+slug |
| snapshots | id, lab_id FK, content_hash, baseline_commit nullable, readiness, provenance_status, validation_json, index_version, created_at, storage_key |
| documents | id, snapshot_id FK, role spec/guideline, path, hash, extracted_text locator index |
| source_files | id, snapshot_id FK, path, side current/baseline, hash, line_count, change_type, provenance_status; unique snapshot+path+side |
| diff_hunks | id, snapshot_id FK, old/new path, old/new start+count, text, validation_status, source_file_id nullable |
| symbols | id, source_file_id FK, name, kind, start_line, end_line, change_type, provenance_status; names need not be unique |
| symbol_relations | id, from_symbol_id FK, to_symbol_id nullable, target_name, relation, evidence_id, confidence; unresolved allowed |
| topic_links | snapshot_id FK, topic_id FK, source_file_id/symbol_id/diff_hunk_id or spec locator, confidence, origin; validated links only |
| evidence | id, snapshot_id FK, kind source/diff/spec, source_file_id/symbol_id/document_id/diff_hunk_id nullable as relevant, side, inclusive start/end or document locator, excerpt_hash |
| sessions | id, mode practice/mock, scope_json, policy_json, state, state_version, active_question_id nullable, active_prompt_id nullable, active_operation_id nullable, current_slot nullable, started_at, ended_at nullable, completion_reason |
| session_snapshots | session_id FK, lab_id FK, snapshot_id FK; PK session_id+lab_id; pins eligible snapshots at start |
| mock_slots | session_id FK, ordinal 1..9, lab_id, category, question_id nullable, status pending/answered/skipped; unique session_id+ordinal and lab_id+category per session |
| questions | id, session_id FK, topic_id FK, snapshot_id FK, mock_slot nullable, category, strategy, difficulty, text, objective, expected_concepts_json, reference_answer, misconceptions_json, evidence_ids_json, assumptions_json, fingerprint, model_id, prompt_version, valid_status, created_at |
| prompts | id, question_id FK, parent_prompt_id nullable, kind primary/follow_up/clarification, text, expected_subset_json, evidence_ids_json, sequence_no |
| attempts | id, prompt_id FK, session_id FK, answer, status submitted/evaluated/skipped/invalid, assistance_json, submitted_at, evaluation_id nullable, operation_id, client_action_id unique within session |
| evaluations | id, attempt_id FK unique, result_status, correct/missing_concepts_json, misconceptions_json, skills_json, feedback, evidence_ids_json, suggested_action, model_id, prompt_version, created_at |
| hints | id, prompt_id FK, level 1..3, text, evidence_ids_json, shown_at; unique prompt+level |
| reviews | id, question_id FK, attempt_id nullable, explanation_json, graph_json nullable, evidence_ids_json, prompt_version, created_at; cache keyed by question and relevant attempt/context |
| mastery | topic_id FK, snapshot_id FK, skill, level, independent_count, assisted_count, distinct_independent_correct, last_practiced_at, last_independent_correct_at, unresolved_gaps_json, policy_version; PK topic_id+snapshot_id+skill |
| operations | id, session_id nullable, action, client_action_id, state_version, status pending/succeeded/failed/canceled, result_pointer, error_code, retry_count, created_at, completed_at; unique session+client_action_id for session actions |
| settings | key PK, value_json; nonsecret provider config and policy defaults |

Table names are proposed and may be adjusted while retaining semantics. Use normalized tables for core relations, JSON for LLM result payloads. An evidence ID must resolve within the same snapshot; enforce application-level invariants for polymorphic links. Avoid storing redundant entire code blobs in questions; preserve snapshot and excerpts via refs. Freeze prompt templates/version for debugging, not raw secret-bearing HTTP requests.

## 3. Relationships

```mermaid
erDiagram
  LABS ||--o{ TOPICS : contains
  LABS ||--o{ SNAPSHOTS : versions
  SNAPSHOTS ||--o{ SOURCE_FILES : stores
  SOURCE_FILES ||--o{ SYMBOLS : defines
  SNAPSHOTS ||--o{ EVIDENCE : resolves
  SESSIONS ||--o{ SESSION_SNAPSHOTS : pins
  SESSIONS ||--o{ QUESTIONS : generates
  TOPICS ||--o{ QUESTIONS : targets
  QUESTIONS ||--o{ PROMPTS : contains
  PROMPTS ||--o{ ATTEMPTS : receives
  ATTEMPTS ||--o| EVALUATIONS : evaluated_by
  QUESTIONS ||--o{ REVIEWS : explains
  TOPICS ||--o{ MASTERY : tracks
```

## 4. Invariants

- A session pins snapshot IDs; update import does not change running or old session evidence.
- Questions and attempts are immutable historical records except lifecycle/status/result attachments. An invalid question is marked, not overwritten.
- One operation in flight per session; compare state_version, persist input before external call, commit result once. Repeated client_action_id returns previous operation/result and never adds attempts or mastery twice.
- Hint/reveal/source-view assistance recorded before attempt evaluation. Retry does not alter original answer; submit revised answer creates new attempt. Skip has no fabricated answer/evaluation.
- Mock slot categories fixed, no duplicate primary per slot. Slot count is independent of follow-up prompts (disabled in default mock). Expose full review only after completion/early end.
- Mastery aggregates are derived from eligible evaluations, including associated assistance and snapshot. Rebuild using versioned policy after correction. New source snapshot starts new implementation evidence; prior mastery/history is visible as historical, not silently carried to changed code. Theory carryover is optional future refinement.
- Prevent deletion of snapshots referenced by history unless user explicitly chooses a cascade with warning. Do not overwrite snapshots.

## 5. Indexes and operational behavior

Index snapshot+path+side, symbol name+file, topic links, questions by topic/category/date, attempts by session/prompt, operations by session/action ID, mastery by topic/skill/snapshot. Optional SQLite FTS for spec/code search only if helpful. Enable busy timeout, short transactions; use no transaction across LLM calls. On startup detect orphaned pending operations and mark recoverable retry, retaining attempt. SQLite backup may use native backup API; manual copy while app stopped is acceptable for MVP. Provide clear local data path.
