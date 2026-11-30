# System Architecture

## 1. Architectural style

Local modular monolith. Một backend FastAPI chịu trách nhiệm domain state, một frontend React/TypeScript. SQLite quản lý dữ liệu có cấu trúc; filesystem lưu snapshot source, spec và patch. Model là API từ xa hoặc local OpenAI-compatible. Không có agent độc lập, background worker infrastructure hoặc vector DB bắt buộc.

```mermaid
flowchart TD
  UI[Practice / Mock Viva / Knowledge / Progress / Settings] --> API[Local API]
  API --> OR[Learning Orchestrator]
  API --> K[Knowledge Engine]
  API --> DB[(SQLite)]
  OR --> POL[Adaptive Policy]
  OR --> AI[Question / Evaluation / Hint / Explanation / Workflow]
  AI --> CTX[Context Builder]
  AI --> G[LLM Gateway]
  CTX --> K
  G --> TOOLS[Bounded read-only tool executor]
  TOOLS --> K
  K --> FS[(Immutable lab snapshots)]
  K --> DB
  OR --> DB
  G --> LLM[OpenAI-compatible provider]
```

## 2. Responsibilities and boundaries

| Module | Owns | Does not own |
|---|---|---|
| API | Request validation, DTOs, HTTP errors | Learning decisions |
| Knowledge | Safe import, snapshots, diff/source index, retrieval, evidence resolution | Session transitions |
| Learning | Session state, attempts, policy, feedback reveal, mastery | Provider-specific transport |
| LLM | Capability config, prompt construction, token budget, tool loop, JSON validation | Database updates or mode policy |
| Storage | Transactions, migrations, repository adapters, filesystem storage | Pedagogical decisions |
| UI | Presentation, input, source navigation, rendering | Ground truth of code origin, hidden answer keys |

Dependency direction: API -> application services -> domain/repository interfaces. LLM gateway may call only approved knowledge read methods through an executor. Keep module imports acyclic. Backend owns state and decides whether a proposed follow-up is allowed. Provider responses are untrusted.

## 3. Proposed stack (implementation defaults)

Frontend: React, TypeScript, Vite, Tailwind, shadcn/ui, Monaco Editor (read-only source/diff), Mermaid. Backend: Python, FastAPI, Pydantic, OpenAI-compatible client/SDK, Tree-sitter C, PDF text parser (PyMuPDF) and python-docx. SQLite via a simple repository/transaction layer; migration tooling may be chosen during implementation. Use pinned compatible versions and verify capabilities in the local environment; no library version has been validated in this design.

In development Vite can proxy `/api` to FastAPI. In local build FastAPI may serve built static assets and API from the same origin. Bind both dev servers to loopback by default. No authentication; do not expose to LAN/internet.

## 4. Key flows

Import: validate inputs -> stage safe extraction -> parse documents -> resolve baseline/diff -> index symbols and topics -> validate -> atomically activate snapshot. Keep previous snapshot if import fails.

Practice: select learning target -> retrieve context -> optionally explore source tools -> validate question -> persist -> show only public question -> save submitted attempt -> evaluate -> apply policy -> persist result -> return feedback or next action.

Review: resolve evidence by snapshot and source range -> generate explanation/graph on demand -> validate -> cache if appropriate -> render code and diagram. No runtime claims from static analysis alone.

## 5. Project layout (proposed)

```text
os-viva/
  AGENTS.md
  docs/
  frontend/
    src/{app,features,components,api,types}/
  backend/
    app/{api,knowledge,learning,llm,storage,schemas,prompts}/
    tests/
  data/
    labs/{lab01,lab02,lab03}/snapshots/
    staging/
    os_viva.db
  .env.example
  .gitignore
  README.md
```

Do not commit data, API keys, actual environment config, SQLite, or imported submissions by default. The actual data directory can be configurable.

## 6. Local security and privacy

- Backend listens on 127.0.0.1; restrict allowed hosts and Origin on state-changing requests; use same-origin requests by default, no wildcard CORS. No auth is acceptable only for intended local single-user deployment.
- API key lives server-side (env or a separate local credential file excluded from git, with restrictive permissions where supported). Settings API returns configured/not configured, never key value. Do not include keys in logs, request dumps, prompts or errors.
- Only connect to a user-configured provider URL; allow HTTPS remotely and explicit loopback HTTP for local model servers. Test connection should be explicit, use no imported lab content. Prevent URL credentials from being logged; avoid arbitrary tool-driven network requests.
- Imported ZIPs and patch paths are untrusted: reject traversal, absolute paths, symlinks and unsafe file types; apply file count, size and decompression limits. Never run imported programs, build scripts, git hooks or shell instructions.
- Tools read from the authorized snapshot only, no arbitrary filesystem or command access. Model-generated Markdown/diagram text rendered with escaping/sanitization; disallow untrusted Mermaid HTML, links/click handlers and raw directives.
- Local website does not mean local inference. Relevant code, spec and answers are sent to the configured provider; disclose that before first practice and minimize context. Avoid source content logging by default.

## 7. Resilience and observability

Persist attempts before inference. Use idempotency keys/operation IDs, a single in-flight state-changing operation per session, atomic commits and recoverable errors. Keep network calls outside DB transactions; verify state version before committing results. Retain drafts in UI local state/storage, never store API key there.

Provider timeout/rate limit/transient failure: bounded retry, then user-visible retry; do not retry invalid credentials automatically. Invalid JSON/evidence: bounded repair/regeneration, otherwise explicit failure. Track operation time, provider/model, token counts when provided, and tool-call summaries without source or credential dumps. Detailed debug logging opt-in with warning.

## 8. Trade-offs

Static context alone is cheap but may omit dependencies. Hybrid retrieval improves exploration while adding latency and compatibility risk. Limit loops and reuse context. Parser-based symbol indexes are approximate for macro expansion/function pointers; mark unresolved relationships. No live execution traces in MVP. Learning state reflects evaluated attempts, not objective mastery.
