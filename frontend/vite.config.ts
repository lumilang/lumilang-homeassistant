import { defineConfig } from "vite";

// One ES module, served by the integration like lumilang.js: HA loads it as the Displays panel.
// An app build, not library mode: library mode keeps whitespace in ES output, and this file ships as is.
export default defineConfig({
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
