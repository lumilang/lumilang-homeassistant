/* @req HA-22 */
/* In headless Chromium, on the pinned renderer: while a tile's grip is dragged, the renderer draws the tile's
 * target span and where each tile of the screen would land (the preview's `m<index>` boxes), and once the pointer is
 * released the tiles are where the preview said, on every size the drag reaches. A size the glass refuses previews the tile
 * where it stays, and stays. The preview is compared with the committed result, both the renderer's, so it goes red when
 * the two stop agreeing. Reports the preview's and the edit's renderer nodes and the time a snap takes to draw.
 *
 *   node perf/resize.mjs [--bundle <dir>] [--phone] [--tol <mm>] [--look <prefix>]      (after `vite build --config perf/vite.config.ts`)
 * --look: screenshots (perf/out/<prefix>-<case>-<selected|drag>.png) of a selected tile and of a drag in progress, no checks. */
import { createServer } from "node:http";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import { chromium } from "playwright-core";

const HERE = new URL(".", import.meta.url).pathname;
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const BUNDLE = arg("bundle", join(HERE, "bundle"));
const TOL = Number(arg("tol", "0.6"));
const PHONE = process.argv.includes("--phone");
const LOOK = arg("look");
const BOARDS = JSON.parse(readFileSync(join(HERE, "../src/compile/data.json"), "utf8")).boards;
const CASES = [
  { design: "kitchen", board: "dlc35010r", label: "3.5in-kitchen", tiles: 3 },
  { design: "stress30", board: "esp32_8048s070c", label: "7in-stress30", tiles: 3 },
];
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".wasm": "application/wasm", ".json": "application/json" };
const server = createServer((req, res) => {
  const url = decodeURIComponent(new URL(req.url, "http://x").pathname);
  const file = url.startsWith("/bundle/") ? join(BUNDLE, normalize(url.slice(8))) : join(HERE, "dist", normalize(url === "/" ? "index.html" : url.slice(1)));
  if (!existsSync(file)) return res.writeHead(404).end();
  res.writeHead(200, { "content-type": TYPES[extname(file)] ?? "application/octet-stream" }).end(readFileSync(file));
});
await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
const ORIGIN = `http://127.0.0.1:${server.address().port}`;
mkdirSync(join(HERE, "out"), { recursive: true });
const S = (sel) => `lumilang-displays >> ${sel}`;
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
const problems = [];
const report = [];

/** The renderer's laid-out nodes now, by name, in its own pixels, and how many nodes it holds. */
const tree = (page) => page.evaluate(() => {
  const c = document.querySelector("lumilang-displays").shadowRoot.querySelector(".glass canvas.render");
  const nodes = c?._panel?.tree?.() ?? [];
  return { nodes: nodes.length, boxes: Object.fromEntries(nodes.filter((n) => n.name).map((n) => [n.name, [n.x, n.y, n.w, n.h]]).reverse()) };
});
const rect = async (loc) => { const r = await loc.boundingBox(); return r && { x: r.x, y: r.y, w: r.width, h: r.height }; };
const settle = async (page, ms = 450) => { await page.evaluate(() => new Promise((ok) => requestAnimationFrame(() => ok()))); await page.waitForTimeout(ms); };

for (const c of CASES) {
  const dpi = BOARDS[c.board].dpi, mmOf = (px) => (px * 25.4) / dpi;
  const context = await browser.newContext({ viewport: PHONE ? { width: 390, height: 844 } : { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e.message ?? e)));
  const errs = [];
  const tag = `${c.label}-${PHONE ? "phone" : "desktop"}`;
  try {
    await page.goto(`${ORIGIN}/?design=${c.design}`);
    await page.locator(S(".glass .tile.hit")).first().waitFor({ timeout: 60000 });
    await settle(page, 1500);
    const glass = page.locator(S(".glass"));
    const pick = async (i) => { if (await page.locator(S(`.glass .tile.hit.sel[data-index="${i}"]`)).count()) return; await page.locator(S(`.glass .tile.hit[data-index="${i}"]`)).click(); await settle(page, 300); };
    const grip = async () => rect(page.locator(S(".glass .tile.hit.sel .handle")));
    /** Holds the grip and moves it by (dx, dy) px in steps; resolves to the pointer's position. */
    const hold = async (dx, dy) => {
      const g = await grip();
      const x = g.x + g.w / 2, y = g.y + g.h / 2;
      await page.mouse.move(x, y);
      await page.mouse.down();
      for (let k = 1; k <= 10; k++) await page.mouse.move(x + (dx * k) / 10, y + (dy * k) / 10);
      await settle(page, 350);
    };
    const geometry = async (i) => {
      const hits = await page.evaluate(() => [...document.querySelector("lumilang-displays").shadowRoot.querySelectorAll(".glass .tile.hit")].map((t) => Number(t.dataset.index)));
      const t = await tree(page);
      const box = (n) => t.boxes[n];
      const b = box(`t${i}`);
      return { hits, t, b };
    };

    const first = (await geometry(0)).hits.sort((a, z) => a - z).slice(0, c.tiles); // the tiles the first screen shows
    if (LOOK) {
      // The first tile, one column wider: its neighbours' fate is on show.
      await pick(first[0]);
      await glass.screenshot({ path: join(HERE, "out", `${LOOK}-${tag}-selected.png`) });
      if (PHONE) await page.screenshot({ path: join(HERE, "out", `${LOOK}-${tag}-selected-page.png`) });
      const g = await geometry(first[0]);
      const px = (await rect(glass)).w / BOARDS[c.board].w;
      await hold((g.b[2] + (2 / 25.4) * dpi) * px, 0);
      const mid = await tree(page);
      console.log(`${tag}: renderer nodes ${g.t.nodes} selected, ${mid.nodes} dragging`);
      if (process.env.BOXES) console.log(JSON.stringify(Object.fromEntries(Object.entries(mid.boxes).filter(([k]) => /^[mt]\d+$/.test(k)).map(([k, b]) => [k, b.map(Math.round)]))));
      await glass.screenshot({ path: join(HERE, "out", `${LOOK}-${tag}-drag.png`) });
      if (PHONE) await page.screenshot({ path: join(HERE, "out", `${LOOK}-${tag}-drag-page.png`) });
      await page.keyboard.press("Escape");
      await page.mouse.up();
      continue;
    }

    const gap = (2 / 25.4) * dpi; // the 2 mm gap in renderer pixels
    for (const i of first) {
      await pick(i);
      const before = await geometry(i);
      const px = (await rect(glass)).w / BOARDS[c.board].w; // screen px per renderer px
      // What one step of the drag is: a column and a row, from the smallest tile the screen shows.
      const tiles = Object.entries(before.t.boxes).filter(([k]) => /^t\d+$/.test(k)).map(([, b]) => b);
      const one = { cols: Math.min(...tiles.map((b) => b[2])) + gap, rows: Math.min(...tiles.map((b) => b[3])) + gap };
      for (const [name, dx, dy] of [["wider", 1, 0], ["taller", 0, 1], ["both", 1, 1], ["smaller", -1, -1]]) {
        const label = `${c.label} ${PHONE ? "phone" : "desktop"} tile ${i} ${name}`;
        try {
          await pick(i);
          await hold(dx * one.cols * px, dy * one.rows * px);
          const mid = await tree(page);
          const target = mid.boxes[`m${i}`];
          if (!target) { errs.push(`${label}: no preview while dragging`); await page.keyboard.press("Escape"); await page.mouse.up(); continue; }
          const preview = Object.fromEntries(Object.entries(mid.boxes).filter(([k]) => /^m\d+$/.test(k)));
          await page.mouse.up();
          await settle(page);
          const done = await tree(page);
          // A tile that no longer fits the screen goes to the next: the preview then keeps the screen as it is.
          const reference = done.boxes[`t${i}`] ? done.boxes : before.t.boxes;
          const tilesOf = (boxes, re) => Object.keys(boxes).filter((k) => re.test(k)).map((k) => k.slice(1)).sort();
          const shown = tilesOf(preview, /^m\d+$/), landed = tilesOf(reference, /^t\d+$/);
          const off = (k) => Math.max(...[0, 1, 2, 3].map((n) => Math.abs(mmOf(preview[`m${k}`][n] - reference[`t${k}`][n]))));
          const worst = Math.max(0, ...shown.filter((k) => landed.includes(k)).map(off));
          report.push({ label, nodesDuring: mid.nodes, nodesAfter: done.nodes, previewed: shown.length, off: worst });
          if (shown.join() !== landed.join()) errs.push(`${label}: the preview shows tiles ${shown.join(",")}, the screen has ${landed.join(",")}`);
          if (worst > TOL) errs.push(`${label}: the tiles landed ${worst.toFixed(2)} mm from the preview (limit ${TOL})`);
          const undo = page.locator(S('button[aria-label="Undo"]'));
          if (await undo.isEnabled()) await undo.click(); // no edit was made when the size stayed
          await settle(page, 300);
        } catch (e) {
          errs.push(`${label}: ${String(e.message ?? e).split("\n")[0]}`);
          await page.mouse.up().catch(() => {});
        }
      }
    }
    if (errors.length) errs.push(`page errors: ${errors[0]}`);
  } catch (e) {
    errs.push(String(e.message ?? e).split("\n")[0]);
    await page.screenshot({ path: join(HERE, "out", `resize-${tag}.png`) }).catch(() => {});
  } finally {
    if (errs.length) problems.push(`${tag}: ${errs.join("; ")}`);
    await context.close();
  }
}
await browser.close();
server.close();
const worst = report.length ? Math.max(...report.map((r) => r.off)) : NaN;
if (report.length) console.log(`${PHONE ? "phone" : "desktop"}: ${report.length} drags, preview against result at most ${worst.toFixed(2)} mm, renderer nodes ${Math.min(...report.map((r) => r.nodesDuring))}-${Math.max(...report.map((r) => r.nodesDuring))} while dragging, ${Math.min(...report.map((r) => r.nodesAfter))}-${Math.max(...report.map((r) => r.nodesAfter))} at rest`);
problems.forEach((l) => console.log("FAIL", l));
if (!LOOK && (!report.length || problems.length)) process.exit(1);
