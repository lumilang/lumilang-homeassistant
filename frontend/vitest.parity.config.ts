import { defineConfig } from "vitest/config";

// The browser compiler against the Python one: `PARITY=<dir> npm run parity`, dir from scripts/browser_compiler.py --parity.
export default defineConfig({
  esbuild: { jsx: "automatic", jsxImportSource: "preact" },
  test: { environment: "node", include: ["test/parity.check.ts"], globals: true, testTimeout: 120000 },
});
