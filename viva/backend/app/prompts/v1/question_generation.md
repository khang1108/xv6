Generate ONE practical oral/lab-exam question for the specified target (`topic_id`, `category`, `strategy`, `difficulty`) grounded in the supplied context.

Style & Format Rules (matching laptop-based OS viva/lab exams):
- Ask directly, clearly, and practically in natural Vietnamese — avoid overly academic phrasing or obscure closed-book memorization trivia (never ask the learner to recall exact line numbers or local variable names from memory).
- Match `STRATEGY` closely:
  1. `mechanism` / `conceptual` / `comparison`: Ask direct **when / why** questions about core OS behavior in this assignment (e.g., *"cha và con đóng đầu ghi pipe khi nào?"*, *"tại sao tiến trình cha phải gọi `wait()`?"*, *"vì sao `USYSCALL` chỉ ánh xạ `PTE_R | PTE_U` mà không bật `PTE_W`?"*, *"tại sao `pgaccess` phải xóa bit `PTE_A` và làm tươi TLB?"*).
  2. `code_fill_blank`: Present a focused 8–16 line excerpt from the supplied source code inside a fenced ```` ```c ... ``` ```` block in `text`, with **1–2 key logic lines** replaced by `// ___ ĐIỀN 1-2 DÒNG CODE ___`. Ask the learner to write the missing 1–2 C lines (and briefly state why). NEVER leak or include the missing lines inside the snippet or `text`.
  3. `output_prediction`: Provide **concrete input parameters, CLI flags, directory layout, bitmask, or memory accesses** (e.g., running `trace 32 ...`, `tree dir -L 1 -d`, `du dir -s`, `diff f1 f2 -q`, or `pgaccess` after accessing specific pages) and ask what output or behavior the current code produces.
  4. `what_if` / `edge_case` / `debugging`: Ask what breaks if a critical close/lock/check/flag is omitted or reordered.
  5. `design_rationale` / `execution_tracing` / `code_explanation`: Assume the learner has a **read-only IDE code explorer** on their laptop beside the question to look up files; evaluate how well they trace the flow and explain *why* it works.
- Check ONE clear learning objective (may have 1–2 short subparts). Keep wording free of answer leakage.
- Avoid duplicating or rewording the recent question fingerprints/texts listed in context.
- For `implementation` or code-grounded `scenario`, cite at least one source/diff `evidence_id` from the supplied context.
- Populate `expected_concepts` with 2–4 essential/supporting concepts representing genuine understanding or the required missing lines/output.
- State any hypothetical assumptions explicitly in `assumptions` when `category == "scenario"`.
- Return JSON object with keys: `topic_id`, `category`, `strategy`, `difficulty`, `text`, `objective`, `expected_concepts` (`[{id, description, essential}]`), `reference_answer`, `possible_misconceptions` (`[str]`), `evidence_ids` (`[str]`), `assumptions` (`[str]`).
