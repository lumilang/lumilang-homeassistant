/* @req HA-99 */
/* Every screen scripts/round_fit.py wrote, for the round boards and full pages for the others, drawn by the pinned renderer, read from its own tree: what a
 * person presses (a key) lies inside the glass's circle less MARGIN_MM, nothing to read or press is cut off by its tile
 * (clipped by a container that does not scroll), and nothing at all is drawn past that circle: a text, an icon, a dot, a
 * frame. Exits 1 on any finding, each named by screen and node.
 *
 *   python scripts/round_fit.py OUT && node frontend/perf/roundfit.mjs OUT [--bundle <dir>] */
import { readFileSync } from "node:fs";
import { join } from "node:path";

const HERE = new URL(".", import.meta.url).pathname;
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const DIR = process.argv[2];
const BUNDLE = arg("bundle", join(HERE, "bundle"));
const { run } = await import(join(BUNDLE, "wasi.js"));
const module = await WebAssembly.compile(readFileSync(join(BUNDLE, "render.wasm")));
const MARGIN_MM = 1; // the curve of the glass and its bezel: nothing nearer the edge than this
const TILE_TARGET_MM = 12; // a target this large on both sides is a card, judged by its middle: its corners are only ground

/* The tree's `@@W` rows, each with its parent. */
function tree(stdout) {
  const rows = [], stack = [];
  for (const line of String(stdout).split("\n")) {
    if (!line.startsWith("@@W ")) continue;
    const node = JSON.parse(line.slice(4));
    while (stack.length && stack[stack.length - 1].depth >= node.depth) stack.pop();
    node.up = stack[stack.length - 1] ?? null;
    stack.push(node);
    rows.push(node);
  }
  return rows;
}

const ancestors = (node) => { const out = []; for (let a = node.up; a; a = a.up) out.push(a); return out; };
const clip = (r, a) => {
  const x = Math.max(r.x, a.x), y = Math.max(r.y, a.y);
  return { x, y, w: Math.max(0, Math.min(r.x + r.w, a.x + a.w) - x), h: Math.max(0, Math.min(r.y + r.h, a.y + a.h) - y) };
};

function check(screen, rows) {
  const [w, h] = screen.size.split("x").map(Number);
  const px = screen.dpi / 25.4, cx = w / 2, cy = h / 2, room = Math.min(cx, cy) - MARGIN_MM * px;
  const findings = [];
  for (const node of rows) {
    const up = ancestors(node);
    // A tile ends inside its page, else the line around it is cut.
    if (screen.shape === "rect" && /^t\d+$/.test(node.name ?? "") && node.up && !node.hidden && (node.y < node.up.y || node.y + node.h > node.up.y + node.up.h || node.x < node.up.x || node.x + node.w > node.up.x + node.up.w)) findings.push(`${node.name}: past the edge of its page`);
    if (node.hidden || up.some((a) => a.hidden) || node.layer !== "screen") continue;
    const reads = node.type === "label" && node.text.trim() !== "" && !(node.up && node.up.clickable);
    const presses = node.clickable && node.enabled;
    if (!reads && !presses) continue;
    const name = node.name || (node.text ? JSON.stringify(node.text) : node.type);
    const seen = up.filter((a) => a.type !== "label").reduce(clip, { x: node.x, y: node.y, w: node.w, h: node.h });
    const scrolls = up.some((a) => a.scroll && a.type !== "label" && a.depth > 0);
    // A key's whole box is its target; a label's box may be wider than its ink, so it is cut where less than a line shows, and has an eighth of its height free over and under its letters.
    const cut = presses ? seen.w < node.w - 2 || seen.h < node.h - 2 : seen.h < node.h - Math.max(2, 0.12 * Math.min(node.h, 26)) || seen.w < Math.min(node.w, node.h);
    if (!scrolls && cut) {
      findings.push(`${name}: cut off, ${seen.w}x${seen.h} of its ${node.w}x${node.h} px on the glass`);
      continue;
    }
    if (seen.w === 0 || seen.h === 0) continue; // scrolled out of its scroller: one drag brings it
    if (screen.shape === "rect") continue;
    const card = presses && !reads && seen.w > TILE_TARGET_MM * px && seen.h > TILE_TARGET_MM * px;
    if (!presses) continue; // where a text is drawn is `drawn`'s: its box may be wider than its ink
    const points = card ? [[seen.x + seen.w / 2, seen.y + seen.h / 2]]
      : [[seen.x, seen.y], [seen.x + seen.w, seen.y], [seen.x, seen.y + seen.h], [seen.x + seen.w, seen.y + seen.h]];
    const out = Math.max(...points.map(([x, y]) => Math.hypot(x - cx, y - cy) - room));
    if (out > 0.5) findings.push(`${name}: ${(out / px).toFixed(1)} mm past the circle ${MARGIN_MM} mm inside the glass`);
  }
  return findings;
}

/* What the picture has past the circle that is not the ground in its corner: how far out, and on which side. */
function drawn(screen, rgb) {
  const [w, h] = screen.size.split("x").map(Number), px = screen.dpi / 25.4, room = Math.min(w, h) / 2 - MARGIN_MM * px;
  const at = (x, y) => (y * w + x) * 3, far = (i) => Math.max(...[0, 1, 2].map((c) => Math.abs(rgb[i + c] - rgb[c])));
  const sides = {};
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const dx = x + 0.5 - w / 2, dy = y + 0.5 - h / 2, out = (Math.hypot(dx, dy) - room) / px;
    if (out <= 0.05 || far(at(x, y)) < 12) continue;
    const side = `${Math.abs(dy) < w / 8 ? "" : dy < 0 ? "top " : "bottom "}${Math.abs(dx) < w / 8 ? "" : dx < 0 ? "left" : "right"}`.trim();
    sides[side] = Math.max(sides[side] ?? 0, out);
  }
  return Object.entries(sides).map(([side, out]) => `drawn ${out.toFixed(1)} mm past the circle ${MARGIN_MM} mm inside the glass, ${side}`);
}

const screens = JSON.parse(readFileSync(join(DIR, "screens.json"), "utf8"));
let bad = 0;
for (const screen of screens) {
  const args = ["render", "--size", screen.size, "--dpi", String(screen.dpi), "--shape", screen.shape ?? "round", "--seed", "1", "--tick", "1000",
    "--raw", "/out", "--doc", "/doc.lumi.json", "--state", JSON.stringify(screen.state)];
  const out = await run(module, { args, files: new Map([["doc.lumi.json", readFileSync(join(DIR, screen.doc))]]) });
  const findings = out.code ? [`the renderer refused it (${out.code}): ${String(out.stderr).slice(-200)}`] : [...check(screen, tree(out.stdout)), ...(screen.shape === "rect" ? [] : drawn(screen, out.files.get(`out-${screen.size}.rgb`)))];
  for (const finding of findings) console.log(`${screen.name}: ${finding}`);
  bad += findings.length > 0;
}
console.log(`${screens.length - bad} of ${screens.length} screens keep what is read and pressed inside the glass and its tiles`);
process.exit(bad ? 1 : 0);
