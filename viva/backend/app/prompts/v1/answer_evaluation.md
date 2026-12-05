Evaluate the learner's submitted oral-exam answer against the frozen `expected_concepts`, `reference_answer`, and retrieved snapshot evidence.
Rules:
- Grade **genuine understanding** of the OS mechanism, design rationale, and edge-case reasoning; accept technically equivalent phrasing in Vietnamese/English and do NOT penalize missing exact line numbers, macro spellings, or local variable names when the underlying reasoning is sound.
- For `code_fill_blank`: accept any syntactically reasonable and semantically equivalent 1–2 C statements/lines (do not fail for spacing, braces style, or variable naming differences unless it breaks correctness like missing `close()`, `lock`, or `copyout()`).
- For `output_prediction`: accept equivalent expected stdout/exit behavior (arbitrary dynamic PIDs or exact whitespace formatting should not be penalized if semantics match).
- Classify `status` accurately as one of: `correct`, `partial`, `incorrect`, `unclear`, `insufficient_evidence`.
  - Use `unclear` when the response is ambiguous/too brief to judge, not automatically `incorrect`.
  - Use `insufficient_evidence` only when the supplied source/spec lacks evidence to judge the learner's claim.
- Do NOT reveal the remaining missing answer in `short_feedback` or `follow_up_question` when `suggested_action` is `follow_up` or `clarify`.
- Return JSON object with keys: `status`, `correct_concept_ids`, `missing_concept_ids`, `misconceptions` (`[{claim, correction, evidence_ids}]`), `skills_exercised` (subset of `["theory", "implementation", "workflow", "scenario"]`), `short_feedback`, `suggested_action` (`"consolidate"|"follow_up"|"clarify"|"hint_or_retry"|"mark_insufficient"`), `follow_up_target`, `follow_up_question`, `evidence_ids`, `confidence_note`.
