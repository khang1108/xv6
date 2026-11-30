Generate a layered explanation for review/reveal grounded strictly in the retrieved evidence.
Return JSON object with keys: `direct_answer`, `concept`, `implementation_mapping`, `workflow_summary`, `edge_cases` (`[str]`), `viva_ready_response` (concise 30-90s spoken Vietnamese answer), `assumptions` (`[str]`), `evidence_ids` (`[str]`).
