// The write-out of a LumiLang document for a panel, built from lumilang-tools' `@lumilang/check` into one script that a
// bare JavaScript engine runs, for write_out.py: `ticks`, `needle`, `scale` and every `use` become plain nodes, and a
// node's own colours and fonts go into its `style`.
//   node scripts/write_out_build.mjs FIRMWARE_DIR ESBUILD_DIR OUT   (scripts/lumilang_build.sh runs it)
// FIRMWARE_DIR is a lumilang-firmware checkout with its npm packages, ESBUILD_DIR a folder esbuild is installed in.
// OUT/write-out.js defines `writeOut(document, libraries)`: JSON texts in, `{document}` or `{problems}` as JSON out.
import { createRequire } from "node:module";
import path from "node:path";

const [firmware, esbuildFolder, out] = process.argv.slice(2).map((folder) => path.resolve(folder));
const { build } = createRequire(path.join(esbuildFolder, "package.json"))("esbuild");

// The three things the package takes from its host that a bare engine lacks: UTF-8 both ways, and a deep copy.
const HOST = `
globalThis.TextEncoder ??= class { encode(text = "") {
  return Uint8Array.from(unescape(encodeURIComponent(String(text).toWellFormed())), (letter) => letter.charCodeAt(0)); } };
globalThis.TextDecoder ??= class { decode(bytes) {
  return decodeURIComponent(escape(Array.from(bytes, (byte) => String.fromCharCode(byte)).join(""))); } };
globalThis.structuredClone ??= (value) => Array.isArray(value) ? value.map(structuredClone)
  : value !== null && typeof value === "object"
    ? Object.fromEntries(Object.entries(value).map(([key, held]) => [key, structuredClone(held)])) : value;
`;
const ENTRY = `
import { inlineLibraries } from "@lumilang/check/lumilanglib";
import { liftPaint } from "@lumilang/check/paintonnode";
globalThis.writeOut = (document, libraries) => {
  const { doc, problems } = inlineLibraries(JSON.parse(document), JSON.parse(libraries));
  const errors = problems.filter((problem) => problem.severity === "error");
  if (errors.length) return JSON.stringify({ problems: errors });
  const lifted = liftPaint(doc);  // colours and fonts written on a node: the panel reads them in its \`style\` alone
  const twice = lifted.problems.map(({ path, what, why, fix }) => ({ path, message: \`\${what}: \${why}. \${fix}\` }));
  return JSON.stringify(twice.length ? { problems: twice } : { document: lifted.doc });
};
`;

// Every module is free of side effects, so the checker the package also holds (and its schema compile) is left out.
const unused = { name: "unused-left-out", setup(builder) {
  builder.onResolve({ filter: /.*/ }, async (wanted) => {
    if (wanted.pluginData === "resolved" || wanted.kind === "entry-point") return undefined;
    const { path: file, resolveDir, importer, kind } = wanted;
    const found = await builder.resolve(file, { resolveDir, importer, kind, pluginData: "resolved" });
    return { ...found, sideEffects: false };
  });
} };

const { metafile } = await build({
  stdin: { contents: ENTRY, resolveDir: firmware },
  banner: { js: HOST.trim().replaceAll(/\n\s*/g, " ") },
  outfile: path.join(out, "write-out.js"),
  bundle: true, format: "iife", minify: true, target: "es2022", metafile: true, logLevel: "error", plugins: [unused],
});
const [bundled] = Object.values(metafile.outputs);
const foreign = Object.entries(bundled.inputs)
  .filter(([file, { bytesInOutput }]) => bytesInOutput && file !== "<stdin>" && !file.includes("packages/lumilangcheck/"));
if (foreign.length) throw new Error(`write-out.js would carry other packages' code: ${foreign.map(([file]) => file)}`);
console.log(`write-out.js: ${bundled.bytes} B`);
