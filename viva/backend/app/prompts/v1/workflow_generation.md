Propose a structured static workflow graph (`flowchart`, `sequence`, or `call_graph`) grounded in the supplied snapshot evidence.
Rules:
- Max 25 nodes, max 40 edges. Use safe alphanumeric IDs (e.g., `n1`, `n2`).
- Every node should reference valid `evidence_ids` from context when possible.
- If an edge represents a conditional branch, loop, or inferred step not directly observed in static AST, mark `assumption: true` and explain in `assumptions`.
- Do NOT output Mermaid markup directly; output JSON with keys: `title`, `diagram_type`, `nodes` (`[{id,label,kind,evidence_ids}]`), `edges` (`[{from,to,label,relation,evidence_ids,assumption}]`), `assumptions` (`[str]`).
