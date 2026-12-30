/* @req HA-22 @req HA-50 */
/* In headless Chromium, on the pinned renderer: a tile added from a "+" cell is drawn where that cell was (the
 * placed tile's box against the clicked cell's box, both the renderer's), on the first page and on an added page, on every
 * board of the catalogue, at desktop and phone widths; and on a grid page a tile dragged onto a free cell, or selected
 * and placed with the cell's "Move here", is drawn in that cell (HA-50). Reports the placement error, the renderer's
 * node count and the time from the pick to the new tile's box.
 *
 *   node perf/placement.mjs [--bundle <dir>] [--only <board>] [--phone] [--tol <mm>]      (after `vite build --config perf/vite.config.ts`) */
import { createServer } from "node:http";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import { chromium } from "playwright-core";

const HERE = new URL(".", import.meta.url).pathname;
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const BUNDLE = arg("bundle", join(HERE, "bundle"));
const TOL = Number(arg("tol", "0.6"));
const PHONE = process.argv.includes("--phone");
const SHOTS = process.argv.includes("--shots");
const catalogue = JSON.parse(readFileSync(join(HERE, "../../tests/fixtures/board_catalogue.json"), "utf8")).filter((b) => !arg("only") || b.id === arg("only"));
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

/** The glass's hit targets: cells by "col,row" and tiles by index, as rects in px, plus the renderer's node count. */
const targets = (page) => page.evaluate(() => {
  const root = document.querySelector("lumilang-displays").shadowRoot;
  const rect = (el) => { const r = el.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; };
  const c = root.querySelector(".glass canvas.render");
  return {
    cells: [...root.querySelectorAll(".glass button.cell")].map((el) => ({ key: el.dataset.cell, r: rect(el) })),
    tiles: [...root.querySelectorAll(".glass .tile.hit")].map((el) => ({ i: Number(el.dataset.index), r: rect(el) })),
    glass: rect(root.querySelector(".glass")),
    nodes: c?._panel?.tree?.().length ?? 0,
  };
});

const results = [];
const problems = [];
for (const board of catalogue) {
  const context = await browser.newContext({ viewport: PHONE ? { width: 390, height: 844 } : { width: 1440, height: 900 } });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e.message ?? e)));
  const errs = [];
  try {
    await page.goto(`${ORIGIN}/?store=1`);
    await page.locator(S(".hero .acts .btn.big")).filter({ hasText: /^Add a design$/ }).click();
    await page.locator(S(`[data-board="${board.id}"]`)).click();
    await page.locator(S("#df-name")).fill(`Place ${board.id}`);
    // No empty-design exit on the display step any more (HA-57): Next, Skip the layout, then Finish with no widgets.
    await page.locator(S(".dlg footer .btn")).filter({ hasText: /^Next$/ }).click();
    await page.locator(S(".dlg footer .btn")).filter({ hasText: /^Skip$/ }).click();
    await page.locator(S(".dlg footer .btn")).filter({ hasText: /^Finish$/ }).click();
    await page.locator(S(".glass button.cell")).first().waitFor({ timeout: 60000 });
    await page.waitForTimeout(500);
    const place = async (label, pick) => {
      const before = await targets(page);
      if (SHOTS) await page.screenshot({ path: join(HERE, "out", `placement-${board.id}-${label.replace(/\W+/g, "_")}-before.png`) });
      const cell = pick(before.cells);
      if (!cell) return label.includes("first cell") ? errs.push(`${label}: no cell to click`) : undefined; // a full screen offers none (its "+" is beside the glass)
      const px = before.glass[2] / board.mm[0]; // px per mm
      await page.locator(S(`.glass button.cell[data-cell="${cell.key}"]`)).click();
      await page.locator(S(".pop input[type=search]")).fill("switch");
      const t0 = Date.now();
      await page.locator(S(".pop [role=option]")).first().click();
      let after = null;
      for (let k = 0; k < 100 && !after; k++) {
        await page.waitForTimeout(50);
        const now = await targets(page);
        if (now.tiles.length === before.tiles.length + 1) after = now;
      }
      if (!after) return errs.push(`${label}: no tile after the pick`);
      const ms = Date.now() - t0;
      if (SHOTS) await page.screenshot({ path: join(HERE, "out", `placement-${board.id}-${label.replace(/\W+/g, "_")}-after.png`) });
      // The new tile: the one whose top-left is nearest the clicked cell's, each against its own glass (the glass moves as the hint goes).
      // The glass may be another size after the edit (the bar for unsaved changes takes room): each offset is taken on its own glass, in its own scale.
      const k = after.glass[2] / before.glass[2];
      const err = Math.min(...after.tiles.map((t) => Math.max(Math.abs((t.r[0] - after.glass[0]) / k - (cell.r[0] - before.glass[0])), Math.abs((t.r[1] - after.glass[1]) / k - (cell.r[1] - before.glass[1]))))) / px;
      results.push({ board: board.id, label, cell: cell.key, errMm: err, ms, nodes: after.nodes, cells: before.cells.length });
      if (err > TOL) errs.push(`${label}: tile ${err.toFixed(2)} mm from the cell it was added from (limit ${TOL})`);
    };
    await place("first page, first cell", (c) => c[0]);
    await place("first page, last cell", (c) => c.at(-1));
    await place("first page, middle cell", (c) => c[Math.floor(c.length / 2)]);
    // An added page starts empty: its cells are the same lines.
    // The new page after the last (HA-3, HA-60): the glass turned onto it with Page Down.
    for (let k = 0; k < 40; k++) {
      const [at, n] = await page.evaluate(() => { const c = document.querySelector("lumilang-displays").shadowRoot.querySelector("section.center"); return [Number(c.dataset.page), Number(c.dataset.pages)]; });
      if (at >= n) break;
      await page.locator(S("section.center")).press("PageDown");
    }
    await page.locator(S(".glass button.cell")).first().waitFor({ timeout: 30000 });
    await page.waitForTimeout(500);
    await place("added page, first cell", (c) => c[0]);
    await place("added page, last cell", (c) => c.at(-1));
    // HA-50: a tile already on the grid, put in the last free cell by drag, then back into the first by tap-to-place.
    const move = async (label, how, pick) => {
      const before = await targets(page);
      const cell = pick(before.cells), tile = before.tiles[0];
      if (!cell || !tile || before.tiles.length < 2) return; // a full screen, or a focus glass: no free cell to move to
      const px = before.glass[2] / board.mm[0];
      const mid = (r) => [r[0] + r[2] / 2, r[1] + r[3] / 2];
      if (how === "drag") {
        const [x0, y0] = mid(tile.r), [x1, y1] = mid(cell.r);
        await page.mouse.move(x0, y0);
        await page.mouse.down();
        await page.mouse.move(x0 + 8, y0 + 8, { steps: 4 });
        await page.mouse.move(x1, y1, { steps: 12 });
        await page.mouse.up();
      } else {
        await page.locator(S(`.glass .tile.hit[data-index="${tile.i}"]`)).click({ position: { x: 8, y: 8 } }); // beside its name, which a selected tile edits (HA-213)
        await page.locator(S(`.glass button.cell[data-cell="${cell.key}"]`)).click();
        await page.locator(S(".pop .move-here")).click();
      }
      let err = Infinity;
      for (let k = 0; k < 100 && err > TOL; k++) {
        await page.waitForTimeout(50);
        const now = await targets(page);
        const t = now.tiles.find((x) => x.i === tile.i);
        const k = now.glass[2] / before.glass[2];
        if (t) err = Math.max(Math.abs((t.r[0] - now.glass[0]) / k - (cell.r[0] - before.glass[0])), Math.abs((t.r[1] - now.glass[1]) / k - (cell.r[1] - before.glass[1]))) / px;
      }
      if (SHOTS) await page.screenshot({ path: join(HERE, "out", `placement-${board.id}-${label.replace(/\W+/g, "_")}.png`) });
      results.push({ board: board.id, label, cell: cell.key, errMm: err, ms: 0, nodes: before.nodes, cells: before.cells.length });
      if (err > TOL) errs.push(`${label}: tile ${err.toFixed(2)} mm from the cell it was moved to (limit ${TOL})`);
    };
    await move("moved by drag to the last free cell", "drag", (c) => c.at(-1));
    await move("placed by tap in the first free cell", "tap", (c) => c[0]);
    if (errors.length) errs.push(`page errors: ${errors[0]}`);
  } catch (e) {
    errs.push(String(e.message ?? e).split("\n")[0]);
    await page.screenshot({ path: join(HERE, "out", `placement-${board.id}.png`) }).catch(() => {});
  } finally {
    if (errs.length) problems.push(`${board.id}: ${errs.join("; ")}`);
    await context.close();
  }
}
await browser.close();
server.close();
for (const b of catalogue) {
  const r = results.filter((x) => x.board === b.id);
  if (!r.length) continue;
  const max = Math.max(...r.map((x) => x.errMm)), ms = r.filter((x) => x.ms).map((x) => x.ms).sort((a, z) => a - z);
  const first = Math.max(...r.filter((x) => x.label.includes("first cell")).map((x) => x.errMm));
  console.log(`${b.id} ${PHONE ? "phone" : "desktop"}: ${r.length} placements, error ${max.toFixed(2)} mm (first cells ${first.toFixed(2)}), median pick-to-tile ${ms[ms.length >> 1]} ms, renderer nodes ${r.map((x) => x.nodes).join("/")}`);
}
problems.forEach((l) => console.log("FAIL", l));
if (!catalogue.length || problems.length) process.exit(1);
