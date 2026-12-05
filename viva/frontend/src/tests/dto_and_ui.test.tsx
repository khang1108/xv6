import { render, screen, fireEvent } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { EvidenceChip } from "../components/EvidenceChip";
import { MonacoCodeViewer } from "../components/MonacoCodeViewer";
import { QuestionTextView } from "../components/QuestionTextView";
import { SafeMermaidDiagram } from "../components/SafeMermaidDiagram";
import type { SourceRef, WorkflowResponse } from "../api/types";

describe("OS Viva UI components", () => {
  it("renders EvidenceChip with snapshot/side metadata and triggers jump handler", () => {
    const ref: SourceRef = {
      id: "ev_1",
      snapshot_id: "snap_1",
      path: "kernel/vm.c",
      symbol: "vmprint",
      side: "baseline",
      start_line: 10,
      end_line: 18,
      change_type: "removed",
      provenance_status: "verified_baseline",
    };
    const onClick = vi.fn();
    render(<EvidenceChip sourceRef={ref} onClick={onClick} />);
    const btn = screen.getByRole("button");
    expect(btn).toHaveTextContent("kernel/vm.c:L10-18");
    expect(btn).toHaveTextContent("(vmprint)");
    expect(btn).toHaveTextContent("[baseline]");
    fireEvent.click(btn);
    expect(onClick).toHaveBeenCalledWith(ref);
  });

  it("displays unknown provenance warning and line highlights in MonacoCodeViewer fallback", () => {
    render(
      <MonacoCodeViewer
        mode="source"
        highlightStart={2}
        highlightEnd={2}
        diffFile={null}
        source={{
          snapshot_id: "snap_u",
          path: "user/foo.c",
          side: "current",
          start_line: 1,
          end_line: 2,
          total_lines: 2,
          change_type: "unchanged",
          provenance_status: "unknown",
          lines: [
            { line_no: 1, text: "int a = 1;", change_type: "unchanged", provenance_status: "unknown" },
            { line_no: 2, text: "int b = 2;", change_type: "unchanged", provenance_status: "unknown" },
          ],
          symbols: [],
          truncated: false,
        }}
      />
    );
    expect(screen.getByText(/không khẳng định code này chưa thay đổi/i)).toBeInTheDocument();
    expect(screen.getByText("int b = 2;")).toBeInTheDocument();
  });

  it("renders SafeMermaidDiagram with static-analysis notice and textual steps", () => {
    const wf: WorkflowResponse = {
      snapshot_id: "snap_1",
      topic_id: "lab03:vmprint",
      title: "Luồng vmprint",
      diagram_type: "flowchart",
      mermaid_code: 'flowchart TD\n  n1["vmprint"]',
      nodes: [
        {
          id: "n1",
          label: "vmprint",
          kind: "process",
          evidence_refs: [],
        },
      ],
      edges: [],
      assumptions: ["Nhánh điều kiện được suy luận tĩnh"],
      textual_steps: ["[process] vmprint"],
      static_analysis_notice: "Sơ đồ phân tích tĩnh từ mã nguồn (không phải runtime trace).",
    };
    render(<SafeMermaidDiagram workflow={wf} />);
    expect(screen.getByText(/không phải runtime trace/i)).toBeInTheDocument();
    expect(screen.getByText(/\[process\] vmprint/)).toBeInTheDocument();
    expect(screen.getByText(/Nhánh điều kiện được suy luận tĩnh/)).toBeInTheDocument();
  });

  it("renders QuestionTextView with fenced C fill-in-the-blank code blocks", () => {
    const sample =
      "Điền 1–2 dòng code bị khuyết trong pingpong:\n```c\nif (pid == 0) {\n  // ___ ĐIỀN 1-2 DÒNG CODE ___\n  read(p2c[0], &b, 1);\n}\n```";
    render(<QuestionTextView text={sample} />);
    expect(screen.getByText(/Điền 1–2 dòng code bị khuyết/i)).toBeInTheDocument();
    expect(screen.getByText("// ___ ĐIỀN 1-2 DÒNG CODE ___")).toBeInTheDocument();
    expect(screen.getByText("read(p2c[0], &b, 1);")).toBeInTheDocument();
  });
});
