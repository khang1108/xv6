import { test, expect } from "@playwright/test";
import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const PORT = 8123;
const BASE_URL = `http://127.0.0.1:${PORT}`;
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const VIVA_ROOT = path.resolve(__dirname, "../..");
const BACKEND_DIR = path.join(VIVA_ROOT, "backend");

let serverProc: ChildProcessWithoutNullStreams | null = null;
let tmpDataDir = "";

async function waitForHealth() {
  for (let i = 0; i < 60; i++) {
    try {
      const r = await fetch(`${BASE_URL}/api/v1/health`);
      if (r.ok) return;
    } catch {
      // retry
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error("Backend server failed to become healthy");
}

test.beforeAll(async () => {
  tmpDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "os-viva-e2e-"));
  const uvPython = path.join(BACKEND_DIR, ".venv/bin/python");
  serverProc = spawn(
    uvPython,
    ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(PORT)],
    {
      cwd: BACKEND_DIR,
      env: {
        ...process.env,
        OS_VIVA_DATA_DIR: tmpDataDir,
        OS_VIVA_PROVIDER_MODE: "openai_compatible",
      },
      stdio: "pipe",
    }
  );
  await waitForHealth();
});

test.afterAll(async () => {
  if (serverProc && !serverProc.killed) {
    serverProc.kill("SIGTERM");
  }
  if (tmpDataDir && fs.existsSync(tmpDataDir)) {
    fs.rmSync(tmpDataDir, { recursive: true, force: true });
  }
});

test("full OS Viva local journey: settings, 3-lab git import, practice, progress, mock viva", async ({
  page,
}) => {
  // Capture all /api/v1/sessions responses to enforce zero hidden leaks during active Mock Viva
  let activeMockChecking = false;
  const leakedFieldsFound: string[] = [];

  page.on("response", async (resp) => {
    if (!activeMockChecking) return;
    const url = resp.url();
    const isSessionOrOp =
      (url.includes("/api/v1/sessions") && !url.includes("/review")) ||
      url.includes("/api/v1/operations/");
    if (isSessionOrOp && (resp.status() === 200 || resp.status() === 202)) {
      try {
        const text = await resp.text();
        const data = JSON.parse(text);
        const sessObj = data?.result?.session ?? data;
        if (sessObj?.mode === "mock" && sessObj?.state !== "completed") {
          for (const key of ["reference_answer", "expected_concepts", "possible_misconceptions"]) {
            if (text.includes(`"${key}"`)) {
              leakedFieldsFound.push(`${key} in ${url}`);
            }
          }
          if (sessObj.feedback !== null) {
            leakedFieldsFound.push(`feedback non-null in ${url}`);
          }
        }
      } catch {
        // ignore non-json
      }
    }
  });

  await page.goto(BASE_URL);

  // 1. First launch shows setup banner -> navigate to Settings and enable Stub Local Provider
  await expect(page.getByText("Go to Settings")).toBeVisible();
  await page.getByRole("button", { name: "Go to Settings" }).click();
  await page.locator("#provider-mode").selectOption("stub");
  await page.getByRole("button", { name: "Lưu cấu hình" }).click();
  await expect(page.getByText("Đã lưu cấu hình thành công")).toBeVisible();
  await page.getByRole("button", { name: "Kiểm tra kết nối" }).click();
  await expect(page.getByText(/Stub provider cục bộ sẵn sàng/)).toBeVisible();

  // 2. Knowledge: import all 3 labs from workspace Git commits
  await page.getByRole("button", { name: "Knowledge" }).click();
  await page.getByRole("button", { name: "Import cả 3 Lab từ Git Workspace" }).click();
  await expect(page.getByText("Đã import thành công lab03 từ repository cục bộ.")).toBeVisible({
    timeout: 30_000,
  });
  await expect(page.getByText("3/3")).toBeVisible();

  // Verify Mermaid workflow generation in Knowledge
  await page.getByRole("button", { name: /Xem sơ đồ luồng/ }).click();
  await expect(page.getByText(/Sơ đồ phân tích tĩnh từ mã nguồn/)).toBeVisible({ timeout: 15_000 });

  // 3. Practice: Start Practice -> Hint 1 -> Submit equivalent answer -> Explain -> Click SourceRef
  await page.getByRole("button", { name: "Practice" }).click();
  await page.getByRole("button", { name: "Start Practice" }).click();
  await expect(page.getByRole("button", { name: /Hint \(0\/3\)/ })).toBeVisible({ timeout: 15_000 });

  await page.getByRole("button", { name: /Hint \(0\/3\)/ }).click();
  await expect(page.getByText("Gợi ý 1/3")).toBeVisible({ timeout: 10_000 });

  await page
    .getByPlaceholder(/Nhập câu trả lời vấn đáp/)
    .fill("Equivalent answer: cơ chế kiểm soát biên và giải phóng tài nguyên đúng chuẩn xv6.");
  await page.getByRole("button", { name: "Gửi câu trả lời" }).click();
  await expect(page.getByText(/Tổng kết câu hỏi/)).toBeVisible({ timeout: 15_000 });

  await page.getByRole("button", { name: "Giải thích chi tiết" }).click();
  await expect(page.getByText(/Gợi ý trình bày vấn đáp/)).toBeVisible({ timeout: 15_000 });

  // Click SourceRef chip to open right-hand Monaco context panel at exact snapshot
  const evChip = page.locator("button", { hasText: /:L\d+/ }).first();
  if ((await evChip.count()) > 0) {
    await evChip.click();
    await expect(page.getByRole("button", { name: "Ẩn Code/Diff/Flow" })).toBeVisible();
  }

  // End Practice cleanly so Progress matrix records it
  await page.getByRole("button", { name: "Kết thúc" }).click();
  await expect(page.getByText("Đã hoàn thành phiên luyện tập")).toBeVisible();

  // 4. Progress: verify coverage denominator and history list
  await page.getByRole("button", { name: "Progress" }).click();
  await expect(page.getByText("Độ phủ đã luyện (Coverage)")).toBeVisible();
  await expect(page.getByText(/ô chủ đề × kỹ năng hợp lệ/)).toBeVisible();

  // 5. Mock Viva: early end (incomplete), then full 9 slots with 1 skip
  await page.getByRole("button", { name: "Mock Viva" }).click();
  activeMockChecking = true;

  await page.getByRole("button", { name: "Bắt đầu Mock Viva (9 câu)" }).click();
  await expect(page.getByText("Question 1 / 9")).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Kết thúc sớm" }).click();
  await expect(page.getByText("Kết thúc sớm (Incomplete)")).toBeVisible({ timeout: 10_000 });

  await page.getByRole("button", { name: "Phiên Mock mới" }).click();
  await page.getByRole("button", { name: "Bắt đầu Mock Viva (9 câu)" }).click();

  for (let slot = 1; slot <= 9; slot++) {
    await expect(page.getByText(`Question ${slot} / 9`)).toBeVisible({ timeout: 15_000 });
    if (slot === 1) {
      // Verify read-only IDE lookup works in Mock Viva without leaking answers/hints
      await page.getByRole("button", { name: /Mở IDE tra cứu/i }).first().click();
      await expect(page.getByText(/IDE tra cứu mã nguồn/i)).toBeVisible({ timeout: 10_000 });
      await expect(page.getByLabel("Tìm kiếm mã nguồn trong IDE")).toBeVisible();
    }
    if (slot === 3) {
      await page.getByRole("button", { name: "Bỏ qua câu này" }).click();
    } else {
      await page
        .getByPlaceholder(/Nhập câu trả lời cho lượt Mock Viva/)
        .fill(
          slot % 2 === 0
            ? "Equivalent answer: giải thích cơ chế đầy đủ và kiểm soát điều kiện biên."
            : "Trả lời ngắn"
        );
      await page.getByRole("button", { name: "Nộp câu trả lời" }).click();
    }
  }

  await expect(page.getByText("Hoàn thành 9/9 câu")).toBeVisible({ timeout: 20_000 });
  activeMockChecking = false;
  expect(leakedFieldsFound).toEqual([]);

  // Practice weak topics handoff from Mock review
  await page.getByRole("button", { name: "Luyện các chủ đề yếu" }).click();
  await expect(page.getByRole("button", { name: "Start Practice" })).toBeVisible();
});
