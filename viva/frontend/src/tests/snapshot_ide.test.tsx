import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SnapshotIdeExplorer } from "../components/SnapshotIdeExplorer";
import { api } from "../api/client";

vi.mock("../api/client", async () => {
  const actual = await vi.importActual<typeof import("../api/client")>("../api/client");
  return {
    ...actual,
    api: {
      ...actual.api,
      listFiles: vi.fn(),
      getSource: vi.fn(),
      getDiff: vi.fn(),
      searchKnowledge: vi.fn(),
    },
  };
});

describe("SnapshotIdeExplorer read-only VS Code explorer", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listFiles).mockResolvedValue([
      {
        path: "user/primes.c",
        side: "current",
        line_count: 20,
        change_type: "added",
        provenance_status: "verified_baseline",
        symbol_count: 1,
      },
      {
        path: "kernel/pipe.c",
        side: "current",
        line_count: 15,
        change_type: "unchanged",
        provenance_status: "verified_baseline",
        symbol_count: 1,
      },
    ]);

    vi.mocked(api.getSource).mockImplementation(async (_lab, path) => {
      if (path === "user/primes.c") {
        return {
          snapshot_id: "snap_1",
          path: "user/primes.c",
          side: "current",
          start_line: 1,
          end_line: 2,
          total_lines: 2,
          change_type: "added",
          provenance_status: "verified_baseline",
          lines: [
            { line_no: 1, text: "void filter(int left_fd) {", change_type: "added", provenance_status: "verified_baseline" },
            { line_no: 2, text: "  read(left_fd, &p, sizeof(int));", change_type: "added", provenance_status: "verified_baseline" },
          ],
          symbols: [
            {
              id: "sym_1",
              name: "filter",
              kind: "function_definition",
              start_line: 1,
              end_line: 2,
              change_type: "added",
              provenance_status: "verified_baseline",
            },
          ],
          truncated: false,
        };
      }
      return {
        snapshot_id: "snap_1",
        path: "kernel/pipe.c",
        side: "current",
        start_line: 1,
        end_line: 1,
        total_lines: 1,
        change_type: "unchanged",
        provenance_status: "verified_baseline",
        lines: [
          { line_no: 1, text: "int pipewrite(struct pipe *pi) { return 0; }", change_type: "unchanged", provenance_status: "verified_baseline" },
        ],
        symbols: [],
        truncated: false,
      };
    });

    vi.mocked(api.getDiff).mockResolvedValue({
      snapshot_id: "snap_1",
      files: [],
      provenance_notice: "verified",
    });

    vi.mocked(api.searchKnowledge).mockResolvedValue([
      {
        kind: "source",
        evidence_id: "ev_pipe",
        path: "kernel/pipe.c",
        symbol: "pipewrite",
        side: "current",
        start_line: 1,
        end_line: 1,
        locator: null,
        snippet: "int pipewrite(struct pipe *pi)",
        change_type: "unchanged",
        provenance_status: "verified_baseline",
      },
    ]);
  });

  it("renders file tree, opens multi-file tabs, and jumps via code search", async () => {
    const onModeChange = vi.fn();
    render(
      <SnapshotIdeExplorer
        labId="lab01"
        snapshotId="snap_1"
        topicSlug="primes"
        mode="source"
        onModeChange={onModeChange}
      />
    );

    // Auto-opens user/primes.c matching topicSlug='primes'
    await waitFor(() => {
      expect(screen.getByText("void filter(int left_fd) {")).toBeInTheDocument();
    });

    // Search for 'pipewrite' and click the match to open kernel/pipe.c in a second tab
    fireEvent.change(screen.getByLabelText("Tìm kiếm mã nguồn trong IDE"), {
      target: { value: "pipewrite" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Tìm" }));

    const matchBtn = await screen.findByText("kernel/pipe.c:L1");
    fireEvent.click(matchBtn);

    await waitFor(() => {
      expect(screen.getByText("int pipewrite(struct pipe *pi) { return 0; }")).toBeInTheDocument();
    });

    // Both tabs remain open so learner can switch back without losing context
    expect(screen.getAllByText("primes.c").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("pipe.c").length).toBeGreaterThanOrEqual(1);
  });
});
