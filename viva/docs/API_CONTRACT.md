# Local API Contract — v1 proposal

All endpoints under `/api/v1`. JSON unless multipart import or source response. Same-origin production; no authentication. FastAPI/Pydantic schemas drive OpenAPI and frontend types. Exact field names below are design contract; revise together if necessary. IDs opaque strings. Use backend state as source of truth.

## 1. Common DTOs

`SourceRef`: id, snapshot_id, path, symbol nullable, side (current/baseline), start_line/end_line (1-based inclusive), change_type, provenance_status. `SpecRef`: document_id, snapshot_id, locator (page/paragraph/heading). Evidence is resolved by backend.

`PublicQuestion`: id, prompt_id, kind (primary/follow_up/clarification), lab_id, topic_id, category, strategy, difficulty, text, optional explicitly allowed snippet. Never includes reference_answer, expected_concepts, rubric, possible_misconceptions or revealing evidence before review. Mock may hide topic/strategy/difficulty labels if configured.

`SessionView`: id, mode, state, state_version, pinned_snapshots, scope, active_question nullable, allowed_actions[], primary_count, mock_progress nullable (current_slot,total=9, per_lab), visible_turns[], revealed_hints[], feedback nullable, review_available, last_error nullable, active_operation nullable. Never serialize private ORM/question fields directly.

`ActionRequest`: client_action_id (UUID), expected_state_version, question_id/prompt_id when applicable. Body extensions described below. A duplicate client_action_id with same payload returns same result/op; differing payload is conflict.

`ErrorResponse`:

```json
{
  "error": {
    "code": "PROVIDER_TIMEOUT",
    "message": "Không nhận được phản hồi từ model. Câu trả lời đã được lưu.",
    "retryable": true,
    "operation_id": "op_123"
  }
}
```

Use 400 invalid request, 404 unknown resource, 409 illegal state/stale version/idempotency mismatch, 422 invalid import or insufficient evidence, 429 provider rate limit (if appropriate), 502 provider invalid response, 503 unavailable, 504 timeout. Never expose raw provider credentials, prompt dumps or stack traces. Error codes stable; messages localized. Long operations may use 202 plus operation ID and status polling; synchronous responses also allowed. Choose one consistent async contract during implementation. Suggested default: request returns 202 for inference/import, client polls operation, result is SessionView or import status; no external queue required. Persist operation before work; recover pending on restart.

## 2. Settings and readiness

| Method & path | Request / response |
|---|---|
| GET `/settings` | base_url, model, key_configured bool, capabilities, context_limit, last_test; no secret |
| PUT `/settings` | base_url, model, optional api_key (write-only; omission retains), clear_key bool, overrides; saved safe view |
| POST `/settings/test` | optional unsaved config, transient key; tests simple completion/capabilities without lab data; returns status and supported/unknown/unsupported flags |
| GET `/health` | local app status, schema version, readiness summary; not provider guarantee |

Validate configured base URL and local origin. Tool and JSON capability overrides optional. Never return key value, even on errors.

## 3. Knowledge endpoints

| Method & path | Request / response |
|---|---|
| GET `/labs` | Three labs with topic_count, readiness, active snapshot, warnings |
| POST `/labs/import` | Multipart lab_id, specification file(s), optional guidelines, source ZIP, patch, optional baseline; optional safe local directory import as a separate explicit action; returns operation ID/status |
| GET `/labs/{lab_id}/topics` | Topics, eligibility and readiness per category |
| GET `/labs/{lab_id}/snapshots` | Snapshot metadata, import warnings, active status |
| GET `/labs/{lab_id}/files?snapshot_id=...&prefix=...` | Paths, change/provenance info, pagination |
| GET `/labs/{lab_id}/source?snapshot_id=...&path=...&side=current&start_line=...&end_line=...` | Numbered excerpt or full text within bound, metadata |
| GET `/labs/{lab_id}/diff?snapshot_id=...&path=...` | Hunk metadata, old/current text/ranges, provenance |
| GET `/labs/{lab_id}/search?snapshot_id=...&q=...` | Bounded search matches with refs |
| GET `/evidence/{id}` | Resolve evidence + exact excerpt if permitted; historical snapshot retained |
| POST `/labs/{lab_id}/workflow` | snapshot_id, topic_id, optional symbol; validated graph and explanation, outside active mock |

Require lab/snapshot consistency, safe normalized paths, bounded read ranges. During an active Mock Viva, UI does not expose source/flow navigation for the session; session APIs deny hidden refs/explanations. As local user owns files, this is a practice interaction policy, not adversarial anti-cheat. Record assistance via practice action when source panel is intentionally opened while answering.

## 4. Sessions

Create:

`POST /sessions`

```json
{
  "mode": "practice",
  "scope": {"lab_ids": ["lab01", "lab02", "lab03"], "topic_ids": []},
  "strategy": "adaptive",
  "difficulty": "auto",
  "client_action_id": "new-session-unique-id"
}
```

Response SessionView in `ready`, with immutable session snapshots selected. Reject no eligible lab; Mock requires all three eligible, fixed nine slot plan. Repeating create with same action ID returns same session. Empty topic_ids means all eligible topics. `strategy` adaptive/coverage/random/workflow. `difficulty` auto/basic/intermediate/advanced.

| Method & path | Extra request fields | Behavior |
|---|---|---|
| GET `/sessions/{id}` | — | Recover session view on reload |
| POST `/sessions/{id}/next` | ActionRequest | Generate next primary in ready/review; one slot only |
| POST `/sessions/{id}/answer` | ActionRequest + answer (nonempty string) | Save attempt, evaluate, return visible feedback/next prompt or mock slot advance |
| POST `/sessions/{id}/hint` | ActionRequest | Next hint level for active prompt; Practice only |
| POST `/sessions/{id}/assistance` | ActionRequest + kind source/diff/flow | Record pre-answer supporting material use |
| POST `/sessions/{id}/explain` | ActionRequest | Reveal and/or generate review explanation; Practice active/review or completed mock |
| POST `/sessions/{id}/deeper` | ActionRequest | Generate user-requested follow-up within same primary; Practice review or supported active state |
| POST `/sessions/{id}/skip` | ActionRequest | Mark unattempted current prompt/primary; practice review or mock next slot; do not discard prior evaluated turns |
| POST `/sessions/{id}/workflow` | ActionRequest + optional target symbol | Review-side diagram generation, only if allowed |
| POST `/sessions/{id}/end` | ActionRequest | Preserve history, set completed or incomplete mock reason |
| POST `/sessions/{id}/retry` | ActionRequest + failed_operation_id | Retry same failed action/attempt, no duplicate progress |
| GET `/sessions/{id}/review` | — | Visible review, only when policy permits; full mock summary after end |
| GET `/operations/{id}` | — | Status pending/succeeded/failed/canceled, safe phase and result/error |

Example answer request:

```json
{
  "client_action_id": "unique-answer-action-id",
  "expected_state_version": 4,
  "question_id": "q_123",
  "prompt_id": "p_123",
  "answer": "Em nghĩ rằng..."
}
```

Example practice evaluation public payload (illustrative):

```json
{
  "status": "partial",
  "feedback": "Em đã nêu được mục đích quản lý tài nguyên; hãy liên hệ thêm điều kiện kết thúc đọc pipe.",
  "next_prompt": {"kind": "follow_up", "text": "Khi pipe rỗng nhưng đầu ghi vẫn mở, read() có nhận EOF không?"},
  "review_available": false
}
```

Return actual IDs and updated SessionView in production. In active mock replace feedback with neutral submission confirmation and progress only. Feedback before follow-up must not reveal tested missing answer. Full evaluation details available at review.

## 5. State actions

| State | Allowed session actions |
|---|---|
| ready | next, end |
| generating/evaluating/hinting | read/poll; end with explicit cancellation/discard handling |
| awaiting_answer (practice) | answer, hint (if remaining), assistance, explain, skip, end; deeper if policy permits |
| awaiting_answer (mock) | answer, skip, end |
| review (practice) | explain, workflow, deeper, next, end |
| completed | read review, allowed explanation/workflow, create separate session |
| error | retry, end; safe state recovery if failed action not required |

Backend always returns allowed_actions and checks expected version. Mock answer/skip advances to ready until slot 9 then completed; practice skip enters review. End early marks mock incomplete. A user may choose to retry failed evaluation or explicitly end; no implicit result. Workflow/explanation sub-ops do not consume primary slots. Request validation enforces actual active prompt, state and mode.

## 6. History and progress

| Method & path | Response |
|---|---|
| GET `/progress?lab_id=...` | eligible coverage denominator, topic-skill cells, independent/assisted counts, last dates, gaps and policy version |
| GET `/history?mode=...&lab_id=...&cursor=...` | paginated session summaries and status |
| GET `/history/{session_id}` | saved public session/review with historical refs according to reveal policy |

Do not infer masteries for unattempted or invalid questions. No score required. A new practice session for weak topics uses normal create endpoint with topic filters.

## 7. Compatibility tests

Generate OpenAPI, derive frontend types, snapshot test public DTO for hidden fields, test stale state/idempotency, blocked mock hint and source reveal, malformed source paths, cross-snapshot evidence, failed API and retry, final slot completion. Contracts use synthetic test data; do not ship seeded questions as runtime bank.
