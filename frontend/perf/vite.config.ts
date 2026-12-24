import { defineConfig } from "vite";

// perf/run.mjs's page: the editor on the fixture house (not shipped).
export default defineConfig({
  root: __dirname,
  esbuild: { jsx: "automatic", jsxImportSource: "preact" },
  server: { fs: { allow: [".."] } },
  build: { outDir: "dist", emptyOutDir: true, target: "es2022", minify: "esbuild", modulePreload: false },
});
