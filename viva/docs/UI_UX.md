# UI/UX — Learning Workspace

## 1. Principles

Desktop-first for local use; clean IDE + chat style, Vietnamese copy with technical terms. Focus on learning, not sales/dashboard decoration. Default Practice route. One-time API setup and lab import; no login/landing page. Responsive enough that narrower windows can collapse navigation and context panels. Use readable contrast, keyboard navigation and visible focus. Do not encode change type or mastery by color alone.

## 2. Navigation

| Screen | Purpose |
|---|---|
| Practice | Default interactive, adaptive QA |
| Mock Viva | Nine-question full practice |
| Knowledge | Import/manage and inspect 3 labs, source/diff/spec/flow |
| Progress | Topic coverage, skills, weak areas, session history |
| Settings | Base URL, API key, model, test/save, optional capabilities |

## 3. First launch

If API is not configured, show a small setup panel with Go to Settings, not a login gate. Settings: provider base URL, masked key entry, model ID, test connection (no lab content), save; advanced context window/capability overrides collapsed. Never fetch or display stored secret; leave blank to retain it, explicit clear to remove. Disclose remote provider sees selected lab/answer context.

If no labs ready, offer Import lab with lab selector, spec, optional guide, source ZIP/local path and patch, optional baseline. Show progress and validation report: missing input, changed files, provenance status, topic mapping confidence. Partial lab may permit theory; show why implementation/mock disabled. No import of report required. Default to saved settings/snapshot on subsequent launch.

## 4. Practice screen

```text
+-------------------+------------------------------------+-----------------------------+
| OS Viva           | Lab / Topic (optionally hidden)    | Context: Code | Diff | Flow |
| Practice          | Strategy / difficulty (optional)  | Source file and symbol      |
| Mock Viva         |                                    | Read-only Monaco            |
| Knowledge         | AI question                        | Line numbers + highlights   |
| Progress          | Learner answer / AI follow-up      | Click evidence references   |
|                   | Feedback (when allowed)            |                             |
| Lab 01 / topics   |                                    | Collapsible panel           |
| Lab 02 / topics   | [ Answer input                   ] |                             |
| Lab 03 / topics   | [Submit] [Hint] [Explain] [Skip]   |                             |
| Settings          | [Ask deeper] [Next] [End]           |                             |
+-------------------+------------------------------------+-----------------------------+
```

Left sidebar navigation + labs, collapsible. Center shows question first; do not show expected concepts/rubric. Optional configuration before start: scope all (default)/lab/topic, strategy adaptive (default)/coverage/random/workflow, difficulty auto (default)/basic/intermediate/advanced. Do not require setup choices every session. Offer resume last unfinished session, or new practice with clear behavior (retain history).

Actions:
- Submit saves typed answer and displays evaluating; guard duplicate submits. Ctrl+Enter optional, Enter retains line breaks. Keep draft on network failure. Disable illegal actions while operation in flight.
- Hint reveals one additional level; show 1/3, 2/3, 3/3; no answer before Explain.
- Follow-up appears as one AI prompt in the same primary-question thread; do not clear previous turns. Ask deeper is optional and only if policy allows (after review or supported current state).
- Explain explicitly reveals answer, opens review and assistance indicator if before independent answer. Show Direct answer, Concept, Code mapping, Workflow, Edge cases, Viva-ready answer. Lazy-load diagrams.
- Skip records not_attempted and offers review; Next selects new primary question; End preserves session. No accidental loss due to navigation.
- Code/Diff/Flow collapsed or concealed before answering by default; allow intentional opening during Practice and mark assistance. Evidence refs are clickable after permitted reveal, not answer cues before question.

Review UI: concise status (correct/partial/incorrect/unclear/insufficient evidence), correct ideas, missing ideas, misconceptions, next learning suggestion. Emphasize useful explanation over score. Show uncertainty in source or evaluator. Offer retry with a fresh question variant, not mark mastered after seeing answer.

## 5. Code and visualization panel

Full source: file tree/search, syntax highlight, read-only code, line numbers and selection. Focused code: jump to symbol/range in full file. Diff: compare baseline if available, else display patch hunks with old/current sides and provenance notice. Added/modified/removed markers + text labels. Unknown baseline does not mean unchanged. Resolve refs against immutable snapshot, no silent jump to active snapshot when reviewing old session.

Workflow: render sanitized Mermaid from validated graph, show description and assumptions; node selection opens linked source via application events (not untrusted Mermaid click directives). Zoom/pan or full-screen if feasible. Textual fallback if diagram render fails. Label static analysis diagram explicitly. Do not claim runtime trace. Hide review context in Mock Viva until allowed.

## 6. Mock Viva screen

Progress `Question n / 9` plus per-lab 0/3–3/3. Category label is allowed; avoid revealing hidden expected concepts. Three slots each for theory, implementation, scenario. No hints, source panel, answer reveal or correctness feedback during mock by default. Submit/skip then next; if failed evaluation show retry not verdict. End early is explicit incomplete review. At final review list attempted/skipped questions, concepts understood, missing knowledge and recommendations. CTA Practice weak topics starts a normal practice session with selected scope.

## 7. Knowledge and Progress

Knowledge: three lab cards with topic count, snapshot hash/date, readiness, provenance, spec and import/change controls. Source explorer and contextual workflow viewer. No separate unrelated open-domain chatbot. Allow review of previous snapshot if history requires it.

Progress: 12 topics × 4 skills (theory/implementation/workflow/scenario). Show counts of independent vs assisted attempts, mastery states and recent gaps. Coverage = distinct practiced topic-skill cells / eligible cells; label denominator and distinguish unpracticed from weak. Use simple table, not misleading percentage scores. History filters by lab, topic, date, mode; reopen question, answers, feedback and snapshot references. No leaderboard.

## 8. State and errors

Map backend state to UI, not local guessed status. `ready`: start/next; `generating`: loading; `awaiting_answer`: input; `hinting`: hint pending; `evaluating`: keep submitted text; `review`: explanation and next; `completed`: review/history; `error`: human-readable reason, retry same op or safe end. Keep last valid state and draft. Use loading messages such as “Đang đọc source liên quan” only when backend actually reports that phase. API connection indicator must be based on actual recent test, not simulated online state. Avoid exposing prompts, tokens or raw exceptions to normal users.

## 9. Frontend acceptance

Keyboard-friendly; no required login; refresh recovery; no hidden data in browser payload during Mock; click source ref opens correct snapshot and side; diff/diagram fallback handles unknown baseline; invalid API config displays actionable error; duplicate clicks do not create duplicate attempts. Design tokens, component details and exact visual styling may be refined during implementation.
