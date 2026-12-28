import { defineConfig } from "vitest/config";
import { alias } from "./vite.editor.config";

export default defineConfig({
  resolve: { alias },
  esbuild: { jsx: "automatic", jsxImportSource: "preact" },
  test: { environment: "happy-dom", include: ["test/**/*.test.ts?(x)"], globals: true },
});
