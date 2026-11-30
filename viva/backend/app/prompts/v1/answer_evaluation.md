Evaluate the learner's submitted oral-exam answer against the frozen `expected_concepts`, `reference_answer`, and retrieved snapshot evidence.
Rules:
- Accept technically equivalent reasoning and Vietnamese/English phrasing; do NOT mark missing exact line numbers or identifier spellings wrong unless the question explicitly asks for `code_location`.
- Classify `status` accurately as one of: `correct`, `partial`, `incorrect`, `unclear`, `insufficient_evidence`.
  - Use `unclear` when the response is ambiguous/too brief to judge, not automatically `incorrect`.
  - Use `insufficient_evidence` only when the supplied source/spec lacks evidence to judge the learner's claim.
- Do NOT reveal the remaining missing answer in `short_feedback` or `follow_up_question` when `suggested_action` is `follow_up` or `clarify`.
- Return JSON object with keys: `status`, `correct_concept_ids`, `missing_concept_ids`, `misconceptions` (`[{claim, correction, evidence_ids}]`), `skills_exercised` (subset of `["theory", "implementation", "workflow", "scenario"]`), `short_feedback`, `suggested_action` (`"consolidate"|"follow_up"|"clarify"|"hint_or_retry"|"mark_insufficient"`), `follow_up_target`, `follow_up_question`, `evidence_ids`, `confidence_note`.
