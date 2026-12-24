/* The document optimiser's equivalence gate: every document scripts/lumilangopt_equiv.py wrote out, before and after,
 * drawn by the pinned renderer (perf/bundle, sh perf/bundle.sh) on each board and state it names, must be the same
 * pixels with the same render report; and on the 3.5" board the same taps must emit the same events and draw the
 * same frames. Prints each document's bytes and the renderer's heap_live before and after; exits 1 on any difference.
 *
 * A document with an `after` per board went through the board passes for that board's size classes, which
 *   node frontend/perf/lumilangopt.mjs --classes '[{"size": "480x320", "dpi": 165, "shape": "rect"}, ...]'
 * prints as this renderer resolves them, so they are the panel's own (display-fleet DEV-25), not a copy of its rule.
 *
 *   python scripts/lumilangopt_equiv.py OUT && node frontend/perf/lumilangopt.mjs OUT [--bundle <dir>] [--json <file>] */
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const HERE = new URL(".", import.meta.url).pathname;
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const DIR = process.argv[2];
const BUNDLE = arg("bundle", join(HERE, "bundle"));
const { run, resident } = await import(join(BUNDLE, "wasi.js"));
const module = await WebAssembly.compile(readFileSync(join(BUNDLE, "render.wasm")));
const enc = new TextEncoder();

const tagged = (stdout, tag) => String(stdout).split("\n").filter((l) => l.startsWith(`@@${tag} `)).map((l) => JSON.parse(l.slice(tag.length + 3)));
// What the panel reports of a document (its report to HA), not what it cost: heap and timings are the point.
const REPORT = ["ok", "err", "id", "nodes", "classes", "unknown_types", "ignored_props", "layers", "truncated", "image_placeholders"];
const report = (out) => { const f = tagged(out.stdout, "LUMILANG")[0] ?? {}; return Object.fromEntries(REPORT.map((k) => [k, f[k]])); };

async function draw(doc, board, state) {
  const [w, h] = board.size.split("x").map(Number);
  const files = new Map([["doc.lumi.json", doc]]);
  const args = ["render", "--size", board.size, "--dpi", String(board.dpi), "--shape", board.shape, "--seed", "1",
    "--tick", "1000", "--no-tree", "--raw", "/out", "--doc", "/doc.lumi.json"];
  if (state) args.push("--state", JSON.stringify(state));
  const out = await run(module, { args, files });
  const px = out.files.get(`out-${w}x${h}.rgb`);
  const f = tagged(out.stdout, "LUMILANG")[0] ?? {};
  return { code: out.code, px, report: report(out), heap: f.heap_live, err: out.code ? out.stderr.slice(-300) : "" };
}

const differ = (a, b) => {
  if (!a || !b || a.length !== b.length) return -1;
  let n = 0;
  for (let i = 0; i < a.length; i += 3) if (a[i] !== b[i] || a[i + 1] !== b[i + 1] || a[i + 2] !== b[i + 2]) n++;
  return n;
};

/* Taps on a grid over the glass, a frame down and a frame up each, on one resident instance as panel.js drives it:
 * each step's emitted events and a hash of its frame. */
async function taps(doc, board, state) {
  const [w, h] = board.size.split("x").map(Number);
  const inst = await resident(module, {});
  const steps = [];
  let cold = true;
  const frame = (touch) => {
    const args = ["--size", board.size, "--dpi", String(board.dpi), "--shape", board.shape, "--nav", "gesture",
      "--scale", "1", "--partial", "--seed", "1", "--no-tree", "--fb", "--tick", cold ? "1000" : "120", "--doc", "/doc.lumi.json"];
    if (state) args.push("--state", JSON.stringify(state));
    if (cold) inst.files.set("doc.lumi.json", doc);
    else args.push("--resume", "--same-doc", ...(touch ? ["--touch", touch] : []));
    inst.files.set("cmd", enc.encode(args.join("\0")));
    const out = inst.call();
    cold = false;
    const { memory, lumilang_fb } = inst.exports;
    const rgba = new Uint8Array(memory.buffer, lumilang_fb(), w * h * 4);
    let hsh = 2166136261;
    for (let i = 0; i < rgba.length; i += 7) hsh = Math.imul(hsh ^ rgba[i], 16777619) >>> 0;
    return { code: out.code, fev: tagged(out.stdout, "FEV").map((e) => JSON.stringify(e)), hash: hsh };
  };
  steps.push(frame(null));
  for (let gy = 1; gy <= 3; gy++) {
    for (let gx = 1; gx <= 4; gx++) {
      const x = Math.round((w * gx) / 5), y = Math.round((h * gy) / 4);
      steps.push(frame(`${x},${y},1`));
      steps.push(frame(`${x},${y},0`));
      steps.push(frame(null));
    }
  }
  return steps;
}

if (DIR === "--classes") {
  const probe = enc.encode('{"lumilang":1,"id":"classes","root":{"type":"box"}}');
  const out = {};
  for (const board of JSON.parse(process.argv[3])) {
    out[board.size] = tagged((await run(module, { args: ["render", "--size", board.size, "--dpi", String(board.dpi),
      "--shape", board.shape, "--no-tree", "--doc", "/doc.lumi.json"], files: new Map([["doc.lumi.json", probe]]) })).stdout, "LUMILANG")[0].classes;
  }
  console.log(JSON.stringify(out));
  process.exit(0);
}

const manifest = JSON.parse(readFileSync(join(DIR, "manifest.json"), "utf8"));
const read = (f) => new Uint8Array(readFileSync(join(DIR, f)));
let failed = 0;
const rows = [];
for (const entry of manifest.documents) {
  const before = read(entry.before);
  const afters = typeof entry.after === "string" ? null : Object.fromEntries(Object.entries(entry.after).map(([b, f]) => [b, read(f)]));
  const one = afters ? null : read(entry.after);
  const heapAfter = afters ? afters[manifest.heap_board] ?? Object.values(afters)[0] : one;
  const row = { name: entry.name, bytes: [before.length, heapAfter.length], heap: null, renders: 0, differ: [] };
  for (const board of entry.boards) {
    const after = afters ? afters[board.size] : one;
    for (const [k, state] of entry.states.entries()) {
      const a = await draw(before, board, state), b = await draw(after, board, state);
      row.renders += 2;
      if (row.heap === null && board.size === manifest.heap_board) row.heap = [a.heap, b.heap];
      // A dropped class takes its ignored keys with it (a `states` on a panel with `while`, say): fewer may be.
      const px = differ(a.px, b.px), fewer = b.report.ignored_props <= a.report.ignored_props;
      const same = fewer && JSON.stringify({ ...a.report, ignored_props: 0 }) === JSON.stringify({ ...b.report, ignored_props: 0 });
      if (a.code !== b.code || px !== 0 || !same) {
        row.differ.push({ board: board.size, state: k, px, before: a.report, after: b.report, err: a.err || b.err });
      }
    }
  }
  if (entry.taps) {
    const board = entry.boards.find((b) => b.size === manifest.heap_board) ?? entry.boards[0];
    const sa = await taps(before, board, entry.states[0]), sb = await taps(afters ? afters[board.size] : one, board, entry.states[0]);
    const bad = sa.findIndex((s, i) => JSON.stringify(s) !== JSON.stringify(sb[i]));
    row.taps = { steps: sa.length, events: sa.reduce((n, s) => n + s.fev.length, 0) };
    if (bad >= 0) row.differ.push({ board: board.size, taps: bad, before: sa[bad], after: sb[bad] });
  }
  if (row.differ.length) failed++;
  rows.push(row);
  const saved = row.heap && row.heap[0] != null ? `heap_live ${row.heap[0]} -> ${row.heap[1]} (${row.heap[0] - row.heap[1]})` : "";
  console.log(`${row.differ.length ? "DIFFER" : "same  "} ${entry.name.padEnd(36)} ${String(row.bytes[0]).padStart(7)} -> ${String(row.bytes[1]).padStart(7)} B  ${saved}  ${row.renders} renders${row.taps ? `, ${row.taps.steps} tap frames, ${row.taps.events} events` : ""}`);
  for (const d of row.differ) console.log("   ", JSON.stringify(d).slice(0, 600));
}
const json = arg("json", null);
if (json) writeFileSync(json, JSON.stringify(rows, null, 1));
const renders = rows.reduce((n, r) => n + r.renders, 0);
console.log(`${rows.length} documents, ${renders} renders: ${failed ? `${failed} differ` : "every one the same"}`);
process.exit(failed ? 1 : 0);
