import { test, expect } from "@playwright/test";
import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const PORT = 8124;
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
  tmpDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "os-viva-codelab-e2e-"));
  const uvPython = path.join(BACKEND_DIR, ".venv/bin/python");
  serverProc = spawn(
    uvPython,
    ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(PORT)],
    {
      cwd: BACKEND_DIR,
      env: {
        ...process.env,
        OS_VIVA_DATA_DIR: tmpDataDir,
        OS_VIVA_PROVIDER_MODE: "stub",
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

test("Code Lab E2E: stripped pingpong -> multi-file code & Makefile edit -> interactive make qemu -> Submit Passes (3/3)", async ({
  page,
}) => {
  await page.goto(BASE_URL);

  await page.getByRole("button", { name: "Code Lab" }).click();
  await expect(page.getByRole("heading", { name: "pingpong (Pipe & Fork)" })).toBeVisible({
    timeout: 15_000,
  });

  // Stripped state offers quick creation of missing user/pingpong.c
  const starterBtn = page.getByRole("button", { name: /Tạo khung user\/pingpong\.c/i });
  await expect(starterBtn).toBeVisible();
  await starterBtn.click();

  // Switch to clean raw text editing mode for reliable multi-file editing
  await page.getByRole("button", { name: "Chế độ Text thuần" }).click();
  const cEditor = page.getByLabel("Trình soạn thảo user/pingpong.c");
  await cEditor.fill(`#include "kernel/types.h"
#include "user/user.h"

int main(void) {
  int p2c[2], c2p[2];
  if (pipe(p2c) < 0 || pipe(c2p) < 0) exit(1);
  int pid = fork();
  if (pid < 0) exit(1);
  if (pid == 0) {
    close(p2c[1]); close(c2p[0]);
    char b = 0;
    if (read(p2c[0], &b, 1) != 1) exit(1);
    close(p2c[0]);
    printf("%d: received ping\\n", getpid());
    if (write(c2p[1], &b, 1) != 1) exit(1);
    close(c2p[1]);
    exit(0);
  }
  close(p2c[0]); close(c2p[1]);
  char b = 'p';
  if (write(p2c[1], &b, 1) != 1) exit(1);
  close(p2c[1]);
  if (read(c2p[0], &b, 1) != 1) exit(1);
  close(c2p[0]);
  printf("%d: received pong\\n", getpid());
  wait(0);
  exit(0);
}
`);

  // Switch to Makefile tab and register $U/_pingpong\
  await page.getByTitle("Makefile").first().click();
  const mkEditor = page.getByLabel("Trình soạn thảo Makefile");
  const mkContent = await mkEditor.inputValue();
  expect(mkContent).not.toContain("$U/_pingpong");
  await mkEditor.fill(mkContent.replace("$U/_cp\\", "$U/_cp\\\n\t$U/_pingpong\\"));

  // Boot interactive make qemu terminal and execute pingpong manually
  await page.getByRole("button", { name: "make qemu" }).first().click();
  const consolePre = page.getByLabel("Màn hình console QEMU xv6");
  await expect(consolePre).toContainText("init: starting sh", { timeout: 30_000 });
  const cmdBox = page.getByPlaceholder(/Nhập lệnh chạy trong xv6 shell/i);
  await cmdBox.fill("pingpong");
  await page.getByRole("button", { name: "Gửi" }).click();
  await expect(consolePre).toContainText("received ping", { timeout: 10_000 });
  await expect(consolePre).toContainText("received pong", { timeout: 10_000 });
  await page.getByRole("button", { name: "Stop QEMU" }).first().click();

  // Submit against real QEMU test suite
  await page.getByRole("button", { name: /^Submit$/i }).click();
  await expect(page.getByText("Passed (3/3)").first()).toBeVisible({ timeout: 45_000 });
});
