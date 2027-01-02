/* @req HA-21 */
/* In headless Chromium, on the pinned renderer: for every board of the catalogue, a new design takes
 * every device the palette offers (each tile kind), is saved, and comes back identical after a reload, every tile a hit
 * target on a canvas the renderer drew. Before the first device, the empty first page offers its "+" cell (HA-3) as a
 * hit target inside the glass, and its hint reads at a sensible size clear of every "+" cell. A board that cannot be filled is a finding with its step and error.
 *
 *   node perf/layouts.mjs [--bundle <dir>] [--only <board>]      (after `vite build --config perf/vite.config.ts`) */
import { createServer } from "node:http";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const HERE = new URL(".", import.meta.url).pathname;
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const BUNDLE = arg("bundle", join(HERE, "bundle"));
const boards = JSON.parse(readFileSync(join(HERE, "../../tests/fixtures/board_catalogue.json"), "utf8")).map((b) => b.id).filter((id) => !arg("only") || id === arg("only"));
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

/** What the glass shows now: its hit targets by tile index, and whether the canvas has drawn anything but one colour. */
const glass = (page) => page.evaluate(() => {
  const root = document.querySelector("lumilang-displays").shadowRoot;
  const hits = [...root.querySelectorAll(".glass .tile.hit")].map((t) => Number(t.dataset.index));
  const c = root.querySelector(".glass canvas.render:not(.beneath)") ?? root.querySelector(".glass canvas");
  let colours = 0;
  if (c && c.width && c.height) {
    const px = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
    const seen = new Set();
    for (let i = 0; i < px.length && seen.size < 3; i += 4) seen.add((px[i] << 16) | (px[i + 1] << 8) | px[i + 2]);
    colours = seen.size;
  }
  return { hits, colours, marks: root.querySelector(".stage")?.dataset.marks, alert: root.querySelector('[role="alert"], .alert.err')?.textContent ?? null };
});

/** The "+" cells on the glass: whether the topmost element at each one's centre is that cell, whether it lies inside the glass,
 * and the empty-page hint's box against it: the hint must exist, read at a sensible size, and share no pixel with a cell. */
const plusCells = (page) => page.evaluate((HINT) => {
  const root = document.querySelector("lumilang-displays").shadowRoot;
  const g = root.querySelector(".glass").getBoundingClientRect();
  // Wherever the editor puts it: the boxes of the hint's own text, a line each.
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  let text = null;
  for (let n = w.nextNode(); n && !text; n = w.nextNode()) if (n.textContent.includes(HINT)) text = n;
  const range = text && document.createRange();
  if (range) range.selectNodeContents(text);
  const lines = range ? [...range.getClientRects()] : [];
  const hint = text?.parentElement;
  return [...root.querySelectorAll(".glass button.cell")].map((c) => {
    const r = c.getBoundingClientRect(), top = root.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
    return {
      hit: top === c || c.contains(top),
      inside: r.width > 0 && r.height > 0 && r.left >= g.left && r.top >= g.top && r.right <= g.right && r.bottom <= g.bottom,
      hint: hint ? { font: parseFloat(getComputedStyle(hint).fontSize), overlaps: lines.some((h) => h.left < r.right && r.left < h.right && h.top < r.bottom && r.top < h.bottom), seen: lines.some((h) => h.width > 0 && h.height > 0) } : null,
    };
  });
}, "Drag devices here, or click a cell.");

/** Every screen of the design's page in turn: the tile indexes each one drew, in order. */
async function screens(page, n) {
  const seen = [], levels = [];
  // The glass is turned with Page Down (HA-60): every screen of design page 0, until the glass leaves it.
  const where = () => page.evaluate(() => { const c = document.querySelector("lumilang-displays").shadowRoot.querySelector("section.center"); return [Number(c.dataset.page), Number(c.dataset.sub)]; });
  for (let i = 0; i < 40 && (await where()).join() !== "0,0"; i++) await page.locator(S("section.center")).press("PageUp");
  for (let k = 0; ; k++) {
    if (k > 0) {
      const was = (await where()).join();
      await page.locator(S("section.center")).press("PageDown");
      for (let i = 0; i < 40 && (await where()).join() === was; i++) await page.waitForTimeout(50);
      if ((await where())[0] !== 0) break;
    }
    await page.waitForFunction((was) => { // the glass has turned to the screen the editor shows, which shares no tile with the last
      const r = document.querySelector("lumilang-displays").shadowRoot, hits = [...r.querySelectorAll(".glass .tile.hit")].map((t) => t.dataset.index);
      return hits.length && !hits.some((i) => was.includes(Number(i))) && hits.sort().join() === r.querySelector("section.center").dataset.tiles.split(",").sort().join();
    }, seen.at(-1) ?? [], { timeout: 30000 });
    await page.waitForTimeout(150);
    const g = await glass(page);
    assert.equal(g.alert, null, `screen ${k + 1}: ${g.alert}`);
    assert.ok(g.colours > 1, `screen ${k + 1}: the canvas is one flat colour`);
    seen.push(g.hits);
    levels.push(Number(g.marks));
  }
  const all = seen.flat().sort((a, b) => a - b);
  assert.deepEqual(all, [...Array(n).keys()], `every tile is a hit target on exactly one of ${seen.length} screens (${seen.map((s) => s.length)})`);
  return { n: seen.length, levels };
}

const findings = [];
const report = [];
for (const board of boards) {
  let step = "open the editor";
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e.message ?? e)));
  try {
    await page.goto(`${ORIGIN}/?store=1`);
    step = "start a design from the board picker";
    await page.locator(S(".hero .acts .btn.big")).filter({ hasText: /^Add a design$/ }).click();
    await page.locator(S(`[data-board="${board}"]`)).click();
    await page.locator(S("#df-name")).fill(`Layout ${board}`);
    // No empty-design exit on the display step any more (HA-57): Next, Skip the layout, then Finish with no widgets.
    await page.locator(S(".dlg footer .btn")).filter({ hasText: /^Next$/ }).click();
    await page.locator(S(".dlg footer .btn")).filter({ hasText: /^Skip$/ }).click();
    await page.locator(S(".dlg footer .btn")).filter({ hasText: /^Finish$/ }).click();
    await page.locator(S(".prow[data-entity]")).first().waitFor({ timeout: 60000 });
    const id = decodeURIComponent(new URL(page.url()).searchParams.get("path")).split("/").pop();

    step = "find the empty first page's + cell and hint";
    await page.locator(S(".glass button.cell")).first().waitFor({ timeout: 30000 });
    await page.locator(S("text=Drag devices here")).waitFor({ timeout: 30000 }); // blank once the integration's answer is in
    const plus = await plusCells(page);
    assert.ok(plus.length > 0 && plus.every((c) => c.hit && c.inside), `the empty page's + cells are not hit targets inside the glass: ${JSON.stringify(plus)}`);
    assert.ok(plus.every((c) => c.hint?.seen && c.hint.font >= 12 && c.hint.font <= 16), `the empty page's hint is missing or not 12-16 px: ${JSON.stringify(plus[0])}`);
    assert.ok(plus.every((c) => !c.hint.overlaps), `the empty page's hint covers a + cell: ${JSON.stringify(plus)}`);

    step = "offer every device";
    await page.locator(S(".filters button")).nth(2).click();
    while (await page.locator(S(".grp button[aria-expanded=false]")).count()) await page.locator(S(".grp button[aria-expanded=false]")).first().click();
    const rows = await page.locator(S(".prow[data-entity]")).evaluateAll((els) => els.map((e) => e.dataset.entity));
    assert.ok(rows.length >= 30, `the palette offers ${rows.length} devices`);

    step = "add every device";
    for (const [i, entity] of rows.entries()) {
      await page.locator(S(`.prow[data-entity="${entity}"]`)).click();
      try { await page.locator(S(`.prow[data-entity="${entity}"] .onp`)).waitFor({ timeout: 5000 }); }
      catch { throw new Error(`device ${i + 1} of ${rows.length} (${entity}) was not placed`); }
    }

    step = "draw every screen before saving";
    const before = (await screens(page, rows.length)).n;

    step = "save";
    await page.locator(S(".savebar .btn:not(.text)")).click();
    await page.locator(S(".savebar")).waitFor({ state: "detached", timeout: 15000 });
    const saved = await page.evaluate((i) => window.__api.getDesign(i), id);
    const tiles = saved.pages.flatMap((p) => p.tiles);
    assert.equal(tiles.length, rows.length, `${tiles.length} tiles saved of ${rows.length} added`);
    assert.deepEqual(tiles.map((t) => t.entity).sort(), [...rows].sort(), "the saved tiles are the added devices");

    step = "reload";
    await page.reload();
    await page.locator(S(".glass .tile.hit")).first().waitFor({ timeout: 60000 });
    const again = await page.evaluate((i) => window.__api.getDesign(i), id);
    assert.deepEqual(again, saved, "the design read after the reload is the one saved");

    step = "draw every screen after the reload";
    const drawnAfter = await screens(page, rows.length);
    const after = drawnAfter.n;
    assert.equal(after, before, "the same number of screens as before the save");
    assert.deepEqual(errors, [], "page errors");
    report.push(`${board}: ${rows.length} devices on ${after} screens, saved and reloaded identical (marks levels ${drawnAfter.levels.join("")}; 0 all, 3 none)`);
  } catch (e) {
    findings.push(`${board}: cannot be populated at step '${step}': ${String(e.message ?? e).split("\n").slice(0, 6).join(" / ")}${errors.length ? ` (page error: ${errors[0]})` : ""}`);
    await page.screenshot({ path: join(HERE, "out", `layouts-${board}.png`) }).catch(() => {});
  } finally {
    await context.close();
  }
}
await browser.close();
server.close();
report.forEach((l) => console.log("ok  ", l));
findings.forEach((l) => console.log("FAIL", l));
if (!boards.length || findings.length) process.exit(1);
