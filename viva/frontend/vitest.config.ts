import path from "node:path";
import { defineConfig } from "vitest/config";

export default defineConfig({
  esbuild: {
    jsx: "automatic",
  },
  resolve: {
    alias: {
      "monaco-editor/esm/vs/editor/editor.worker?worker": path.resolve(
        __dirname,
        "src/tests/monacoStub.ts"
      ),
      "monaco-editor": path.resolve(__dirname, "src/tests/monacoStub.ts"),
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/tests/setup.ts"],
    include: ["src/tests/**/*.test.{ts,tsx}"],
  },
});
