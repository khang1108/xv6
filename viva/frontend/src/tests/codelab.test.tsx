import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CodeLabPage } from "../features/codelab/CodeLabPage";
import { api } from "../api/client";

vi.mock("../api/client", async () => {
  const actual = await vi.importActual<typeof import("../api/client")>("../api/client");
  return {
    ...actual,
    api: {
      ...actual.api,
      listExercises: vi.fn(),
      getExercise: vi.fn(),
      initWorkspace: vi.fn(),
      getWorkspaceTree: vi.fn(),
      readWorkspaceFile: vi.fn(),
      writeWorkspaceFile: vi.fn(),
      createWorkspaceEntry: vi.fn(),
      submitWorkspace: vi.fn(),
      listWorkspaceSubmissions: vi.fn(),
    },
  };
});

describe("CodeLabPage multi-file IDE", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listExercises).mockResolvedValue([
      {
        topic_id: "lab01:pingpong",
        lab_id: "lab01",
        slug: "pingpong",
        title: "pingpong (Pipe & Fork)",
        difficulty: "Easy",
        summary: "Trao đổi 1 byte qua pipe.",
        workspace_initialized: true,
        status: "todo",
        last_submission: null,
      },
    ]);
    vi.mocked(api.getExercise).mockResolvedValue({
      topic_id: "lab01:pingpong",
      lab_id: "lab01",
      slug: "pingpong",
      title: "pingpong (Pipe & Fork)",
      difficulty: "Easy",
      summary: "Trao đổi 1 byte qua pipe.",
      workspace_initialized: true,
      status: "todo",
      last_submission: null,
      description_md: "Viết pingpong.c và đăng ký Makefile.",
      requirements: ["Tạo user/pingpong.c"],
      file_hints: ["Makefile", "user/pingpong.c"],
      default_open_files: ["Makefile"],
      sample_commands: ["pingpong"],
      starter_template_path: "user/pingpong.c",
      starter_template_content: "// starter pingpong\n",
    });
    vi.mocked(api.initWorkspace).mockResolvedValue({
      slug: "pingpong",
      initialized: true,
      qemu_running: false,
      entries: [
        { path: "user", is_dir: true, size: 0, status: "unchanged" },
        { path: "Makefile", is_dir: false, size: 120, status: "unchanged" },
      ],
    });
    vi.mocked(api.getWorkspaceTree).mockResolvedValue({
      slug: "pingpong",
      initialized: true,
      qemu_running: false,
      entries: [
        { path: "user", is_dir: true, size: 0, status: "unchanged" },
        { path: "Makefile", is_dir: false, size: 120, status: "modified" },
        { path: "user/pingpong.c", is_dir: false, size: 42, status: "added" },
      ],
    });
    vi.mocked(api.readWorkspaceFile).mockImplementation(async (_slug, path) => ({
      slug: "pingpong",
      path,
      content: path === "Makefile" ? "UPROGS=\\\n\t$U/_cat\\\n" : "// starter pingpong\n",
      baseline_content: path === "Makefile" ? "UPROGS=\\\n\t$U/_cat\\\n" : null,
      status: path === "Makefile" ? "unchanged" : "added",
    }));
    vi.mocked(api.writeWorkspaceFile).mockImplementation(async (_slug, path, content) => ({
      slug: "pingpong",
      path,
      content,
      baseline_content: null,
      status: "modified",
    }));
    vi.mocked(api.createWorkspaceEntry).mockResolvedValue({
      slug: "pingpong",
      initialized: true,
      qemu_running: false,
      entries: [
        { path: "user", is_dir: true, size: 0, status: "unchanged" },
        { path: "Makefile", is_dir: false, size: 120, status: "unchanged" },
        { path: "user/pingpong.c", is_dir: false, size: 20, status: "added" },
      ],
    });
    vi.mocked(api.listWorkspaceSubmissions).mockResolvedValue([]);
    vi.mocked(api.submitWorkspace).mockResolvedValue({
      submission_id: "sub_1",
      topic_id: "lab01:pingpong",
      slug: "pingpong",
      compile_ok: true,
      compile_output: "ok",
      diagnostics: [],
      passed_all: true,
      passed_count: 3,
      total_count: 3,
      results: [
        {
          id: "tc1",
          name: "Trao đổi ping-pong",
          passed: true,
          expected: "ping/pong",
          actual: "3: received ping\n2: received pong",
          detail: "",
          duration_ms: 120,
        },
      ],
      total_duration_ms: 1800,
      created_at: "2026-12-01T00:00:00Z",
    });
  });

  it("loads stripped exercise, creates starter file, edits multiple tabs, saves and submits", async () => {
    render(<CodeLabPage />);

    await waitFor(() => {
      expect(screen.getByText("pingpong (Pipe & Fork)")).toBeInTheDocument();
    });

    // Starter shortcut shown because user/pingpong.c is stripped
    const starterBtn = await screen.findByRole("button", { name: /Tạo khung user\/pingpong\.c/i });
    fireEvent.click(starterBtn);

    await waitFor(() => {
      expect(api.createWorkspaceEntry).toHaveBeenCalledWith(
        "pingpong",
        "user/pingpong.c",
        "// starter pingpong\n",
        false
      );
    });

    const editor = await screen.findByLabelText("Trình soạn thảo user/pingpong.c");
    fireEvent.change(editor, { target: { value: "int main(void) { exit(0); }\n" } });

    const submitBtn = screen.getByRole("button", { name: /^Submit$/i });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(api.writeWorkspaceFile).toHaveBeenCalledWith(
        "pingpong",
        "user/pingpong.c",
        "int main(void) { exit(0); }\n"
      );
      expect(api.submitWorkspace).toHaveBeenCalledWith("pingpong");
      expect(screen.getByText("Passed (3/3)")).toBeInTheDocument();
    });
  });
});
