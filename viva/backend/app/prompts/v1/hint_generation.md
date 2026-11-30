Generate progressive hint level `level` (1, 2, or 3) for the active question without contradicting prior hints.
- Level 1: Concept cue only (point to the OS principle or component; NEVER reveal the final answer or exact solution steps).
- Level 2: Mechanism cue (point to the relevant mechanism, syscall, or data structure interaction).
- Level 3: Guided reasoning (narrow step-by-step direction toward the solution, still leaving final synthesis to the learner).
Return JSON object with keys: `level`, `text`, `evidence_ids`.
