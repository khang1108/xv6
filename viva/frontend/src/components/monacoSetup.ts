import { loader } from "@monaco-editor/react";
import * as monaco from "monaco-editor";
import editorWorker from "monaco-editor/esm/vs/editor/editor.worker?worker";

let monacoConfigured = false;

export const isJsdomEnv = (): boolean =>
  typeof navigator !== "undefined" && navigator.userAgent.toLowerCase().includes("jsdom");

export function ensureLocalMonacoConfigured(): void {
  if (isJsdomEnv() || monacoConfigured || typeof window === "undefined") return;
  const g = self as unknown as { MonacoEnvironment?: { getWorker: () => Worker } };
  if (!g.MonacoEnvironment) {
    g.MonacoEnvironment = {
      getWorker() {
        return new editorWorker();
      },
    };
  }
  loader.config({ monaco });
  monacoConfigured = true;
}

export function detectLanguage(path: string | undefined): string {
  if (!path) return "plaintext";
  const low = path.toLowerCase();
  if (low.endsWith(".c") || low.endsWith(".h") || low.endsWith(".s")) return "c";
  if (low.endsWith(".py")) return "python";
  if (low.endsWith(".pl")) return "perl";
  if (low.endsWith(".sh")) return "shell";
  if (low.endsWith("makefile")) return "makefile";
  return "plaintext";
}
