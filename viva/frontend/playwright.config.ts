import { defineConfig } from "@playwright/test";
import os from "node:os";
import path from "node:path";

const cachedChrome = path.join(
  os.homedir(),
  ".cache/ms-playwright/chromium-1255/chrome-linux64/chrome"
);

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  retries: 0,
  use: {
    baseURL: "http://127.0.0.1:8123",
    headless: true,
    launchOptions: {
      executablePath: cachedChrome,
      args: ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
    },
  },
});
