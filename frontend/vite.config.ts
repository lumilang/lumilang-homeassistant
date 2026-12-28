import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { defineConfig } from "vite";

// editor.js (vite.editor.config.ts, built first) is fetched by this bundle under its hash.
const editor = new URL("../custom_components/lumilang/frontend/editor.js", import.meta.url);
const editorSha = existsSync(editor) ? createHash("sha256").update(readFileSync(editor)).digest("hex").slice(0, 12) : "";

// One ES module, served by the integration like lumilang.js: HA loads it as the Displays panel.
// An app build, not library mode: library mode keeps whitespace in ES output, and this file ships as is.
export default defineConfig({
  define: { __EDITOR_SHA__: JSON.stringify(editorSha) },
  esbuild: { jsx: "automatic", jsxImportSource: "preact", legalComments: "none" },
  build: {
    target: "es2022",
    outDir: "../custom_components/lumilang/frontend",
    emptyOutDir: false,
    minify: "esbuild",
    modulePreload: false,
    copyPublicDir: false,
    reportCompressedSize: true,
    rollupOptions: {
      input: "src/main.tsx",
      preserveEntrySignatures: "strict",
      output: { format: "es", entryFileNames: "displays.js", inlineDynamicImports: true },
    },
  },
});
