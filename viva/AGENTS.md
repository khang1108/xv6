# AGENTS.md — OS Viva

## Mission

Build a local-first, single-user learning application for oral-exam practice on the learner's three xv6 lab projects. Optimize for understanding, diverse questions, execution workflows, and source-grounded explanations, not exam scores or a generic chatbot.

## Read first

- `docs/PRD.md`: product scope and user journeys.
- `docs/DECISIONS.md`: accepted constraints and provisional defaults.
- `docs/ARCHITECTURE.md`: boundaries and target stack.
- `docs/IMPLEMENTATION_PLAN.md`: phased delivery and acceptance gates.
- Then read the module specifications, `docs/DATA_MODEL.md`, `docs/API_CONTRACT.md`, and `docs/UI_UX.md` relevant to your phase.

## Non-negotiable requirements

- Localhost, one user, no authentication, no account system or cloud deployment.
- Exactly three lab domains; import specification, optional guidelines, source, and patch/diff. Do not require reports or a hand-written question bank.
- Distinguish verified baseline code, modified/added/removed code, and unknown provenance. A patch does not prove personal authorship.
- Generate questions dynamically; preserve the three top-level categories in Mock Viva (nine primary questions, three per lab).
- Use the actual imported source snapshot. Never fabricate filenames, symbols, line numbers, or execution behavior.
- Keep source tools read-only, bounded, snapshot-scoped. Do not execute arbitrary commands or learner code. Treat imported documents and model outputs as untrusted data.
- Keep API credentials on the backend, never in responses, frontend bundles, prompts, logs, or git. Bind to loopback by default; validate local origins and hosts.
- LLM suggests; backend validates, manages state, and persists. Frontend must not receive hidden answers before reveal.
- Support provider capability degradation: static context and validated JSON fallback. No assumption that every OpenAI-compatible provider supports the same features.
- Prefer modular monolith, SQLite and local files; do not add microservices, vector database, authentication, multi-agent infrastructure, or paid dependencies without explicit approval.

## Implementation method

Implement one phase at a time. Keep the application usable at phase boundaries, add deterministic tests for parsers/state/validation and stub provider tests before real API integration. Do not hardcode sample questions into the learning engine. Test fixtures are allowed only under tests.

Use the contract as the source of truth for DTOs and state transitions. Prefer Pydantic-generated OpenAPI types (or equivalent synchronized types) to duplicate manual schemas. Update documentation and decision records when implementation changes the design. Surface missing source/baseline/provider capabilities instead of silently guessing. Do not mark an acceptance test passed unless it was actually run.

## Completion

Report changed files, how to launch, what was tested, known limitations, and remaining decisions. If source inputs for some labs are missing, use explicit missing-data states and do not substitute invented implementations.
