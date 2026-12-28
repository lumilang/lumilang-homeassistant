import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

// editor.js: the code editor, apart from displays.js and fetched when first opened. The vendored language server is
// JSON only here (xml stubbed) and runs on the page, not over a protocol (vscode-languageserver: its types).
const vendor = (p: string) => fileURLToPath(new URL(`./src/vendor/lumilang-editor/${p}`, import.meta.url));
const check = vendor("lumilangcheck");

/** Also the tests' (vitest.config.ts). */
export const alias = [
  { find: /^(#data|@lumilang\/check\/data)$/, replacement: `${check}/data.browser.js` },
  { find: /^@lumilang\/check$/, replacement: `${check}/lumilangcheck.js` },
  { find: /^@lumilang\/check\/(.+)$/, replacement: `${check}/$1.js` },
  { find: /^@lumilang\/format$/, replacement: vendor("lumilang-format/format.js") },
  { find: /^@lumilang\/xml$/, replacement: fileURLToPath(new URL("./src/codeeditor/xml-stub.ts", import.meta.url)) },
  { find: /^vscode-languageserver$/, replacement: fileURLToPath(new URL("./src/codeeditor/lsp-types.ts", import.meta.url)) },
];

export default defineConfig({
  esbuild: { legalComments: "none" },
  resolve: {
    alias,
  },
  build: {
    target: "es2022",
    outDir: "../custom_components/lumilang/frontend",
    emptyOutDir: false,
    minify: "esbuild",
    copyPublicDir: false,
    reportCompressedSize: true,
    rollupOptions: {
      input: "src/codeeditor/index.ts",
      preserveEntrySignatures: "strict",
      output: { format: "es", entryFileNames: "editor.js", inlineDynamicImports: true },
    },
  },
});
