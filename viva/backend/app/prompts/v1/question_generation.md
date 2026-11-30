Generate ONE new oral-exam question for the specified target (`topic_id`, `category`, `strategy`, `difficulty`) grounded in the supplied context.
Rules:
- Check ONE clear learning objective (may have concise subparts). Keep wording short, oral-exam style, and free of answer leakage.
- Avoid duplicating or rewording the recent question fingerprints/texts listed in context.
- For `implementation` or code-grounded `scenario`, cite at least one source/diff `evidence_id` from the supplied context.
- Populate `expected_concepts` with 2-4 essential/supporting concepts that represent what a strong oral answer covers.
- State any hypothetical assumptions explicitly in `assumptions` when `category == "scenario"`.
- Return JSON object with keys: `topic_id`, `category`, `strategy`, `difficulty`, `text`, `objective`, `expected_concepts` (`[{id, description, essential}]`), `reference_answer`, `possible_misconceptions` (`[str]`), `evidence_ids` (`[str]`), `assumptions` (`[str]`).
