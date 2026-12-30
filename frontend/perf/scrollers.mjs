/* @req HA-24 */
/* In headless Chromium, on the pinned renderer: for every board of the catalogue, a design that chooses scroll,
 * carousel, list or sections is drawn so by Edit layout. Where the board can have it: the renderer draws it (not one flat colour), the tiles on the
 * glass are hit targets, the wheel scrolls them along, a tile picked in the scroller is selected, and a device added after the
 * view leaves the view where it was (HA-2). Where it can't (no touch,
 * round): the grid or focus is drawn and the findings say why.
 *
 *   node perf/scrollers.mjs [--bundle <dir>] [--only <board>]      (after `vite build --config perf/vite.config.ts`) */
import { createServer } from "node:http";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const HERE = new URL(".", import.meta.url).pathname;
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const BUNDLE = arg("bundle", join(HERE, "bundle"));
const boards = JSON.parse(readFileSync(join(HERE, "../../tests/fixtures/board_catalogue.json"), "utf8")).filter((b) => !arg("only") || b.id === arg("only"));
// Light tiles (a switch's cost): the heavy kinds are a fixed few of the node budget, and what scrolls is what the budget holds.
const LIGHT = /^(light|switch|sensor|binary_sensor|input_boolean|scene|button|lock|fan|cover|valve|siren|automation)\./;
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
// The design's layout select is the Screen inspector's: with a tile selected the inspector is the tile's, so put it down first (a click on the stage's own background), or the editor is in Try it.
const layoutSelect = async (page) => {
  const sel = page.locator(S("#df-d-layout"));
  if (!(await sel.count())) {
    // Try it has no inspector: back to Edit layout; then a selected tile is put down (Escape on any tile).
    const edit = page.locator(S("button")).filter({ hasText: /^Edit layout$/ });
    if (await edit.count()) await edit.click();
    if (!(await sel.count())) {
      await page.locator(S(".stage")).click({ position: { x: 3, y: 3 } });
    }
    await sel.waitFor({ state: "attached" });
  }
  // The layout sits under the inspector's More fold: open it when it is shut.
  if (!(await sel.isVisible())) await page.locator(S("details.more > summary")).click();
  await sel.waitFor();
  return sel;
};
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
const settle = async (page, ms = 450) => { await page.evaluate(() => new Promise((ok) => requestAnimationFrame(() => ok()))); await page.waitForTimeout(ms); };

/** The glass now: hit target indexes and where they are, whether the one selected has a grip, whether it drew more than one colour. */
const glass = (page) => page.evaluate(() => {
  const root = document.querySelector("lumilang-displays").shadowRoot;
  const c = root.querySelector(".glass canvas.render:not(.beneath)") ?? root.querySelector(".glass canvas.render");
  let colours = 0;
  if (c && c.width && c.height) {
    const px = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
    const seen = new Set();
    for (let i = 0; i < px.length && seen.size < 3; i += 4) seen.add((px[i] << 16) | (px[i + 1] << 8) | px[i + 2]);
    colours = seen.size;
  }
  const rect = root.querySelector(".glass").getBoundingClientRect();
  return {
    hits: [...root.querySelectorAll(".glass .tile.hit")].map((t) => Number(t.dataset.index)),
    at: [...root.querySelectorAll(".glass .tile.hit")].map((t) => { const b = t.getBoundingClientRect(); return `${t.dataset.index}:${Math.round(b.x)},${Math.round(b.y)}`; }).join(),
    grip: !!root.querySelector(".glass .tile.hit.sel .handle"),
    colours,
    box: [rect.x, rect.y, rect.width, rect.height],
    findings: root.querySelector(".findings")?.textContent ?? "",
    alert: root.querySelector('[role="alert"], .alert.err')?.textContent ?? null,
  };
});

/** The glass once the tiles stopped moving: a snap or a throw still running on a loaded node would move the tile about to be clicked. */
const still = async (page) => {
  let now = await glass(page);
  for (let i = 0; i < 20; i++) {
    await page.waitForTimeout(300);
    const next = await glass(page);
    if (next.at === now.at) return next;
    now = next;
  }
  return now;
};

const findings = [];
const report = [];
for (const board of boards) {
  const scrolls = board.touch && board.shape !== "round";
  for (const kind of ["scroll", "carousel", "list", "sections"]) {
    let step = "open the editor";
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const errors = [];
    await page.addInitScript(() => { window.__dfPerf = { drawn: (_s, b) => { window.__drawn = b.tiles.size; } }; }); // the renderer's own count of tiles it drew
    page.on("pageerror", (e) => errors.push(String(e.message ?? e)));
    try {
      await page.goto(`${ORIGIN}/?store=1`);
      step = "start a design from the board picker";
      await page.locator(S(".hero .acts .btn.big")).filter({ hasText: /^Add a design$/ }).click();
      await page.locator(S(`[data-board="${board.id}"]`)).click();
      await page.locator(S("#df-name")).fill(`Scroller ${board.id} ${kind}`);
      // No empty-design exit on the display step any more (HA-57): Next, Skip the layout, then Finish with no widgets.
      await page.locator(S(".dlg footer .btn")).filter({ hasText: /^Next$/ }).click();
      await page.locator(S(".dlg footer .btn")).filter({ hasText: /^Skip$/ }).click();
      await page.locator(S(".dlg footer .btn")).filter({ hasText: /^Finish$/ }).click();
      await page.locator(S(".prow[data-entity]")).first().waitFor({ timeout: 60000 });
      await page.locator(S(".glass button.cell")).first().waitFor({ timeout: 30000 });

      step = "add devices";
      await page.locator(S(".filters button")).nth(2).click();
      while (await page.locator(S(".grp button[aria-expanded=false]")).count()) await page.locator(S(".grp button[aria-expanded=false]")).first().click();
      const rows = (await page.locator(S(".prow[data-entity]")).evaluateAll((els) => els.map((e) => e.dataset.entity))).filter((e) => LIGHT.test(e));
      assert.ok(rows.length >= 16, `the palette offers ${rows.length} light devices`);
      for (const [i, entity] of rows.entries()) {
        await page.locator(S(`.prow[data-entity="${entity}"]`)).click();
        try { await page.locator(S(`.prow[data-entity="${entity}"] .onp`)).waitFor({ timeout: 5000 }); }
        catch { throw new Error(`device ${i + 1} of ${rows.length} (${entity}) was not placed`); }
      }
      await page.locator(S(".glass .tile.hit")).first().waitFor({ timeout: 30000 });
      await settle(page, 600);
      const grid = await glass(page);

      step = `choose ${kind}`;
      await (await layoutSelect(page)).selectOption(kind);
      await settle(page, 900);
      await page.locator(S(".glass .tile.hit")).first().waitFor({ timeout: 30000 });
      const now = await glass(page);
      assert.equal(now.alert, null, `alert: ${now.alert}`);
      assert.ok(now.colours > 1, "the canvas is one flat colour");
      await page.locator(S(".checks")).click();
      const said = (await glass(page)).findings;
      await page.locator(S(".checks")).click();

      if (!scrolls) {
        step = "a board that can't have it says why";
        assert.match(said, board.touch ? /rectangular (glass|screen)/ : /needs touch/, `no finding says why ${board.id} can't have ${kind}: ${said}`);
        assert.ok(now.hits.length <= grid.hits.length + 1, `drawn as it was (${grid.hits.length} tiles), now ${now.hits.length}`);
        report.push(`${board.id} ${kind}: not on this board (${board.touch ? "round" : "no touch"}), said so, ${now.hits.length} tiles on the glass`);
        continue;
      }

      step = "the tiles are on the glass";
      assert.ok(now.hits.length >= 1, "no tile on the glass");
      const first = Math.min(...now.hits);
      const drawn = await page.evaluate(() => window.__drawn);
      assert.ok(now.hits.length < drawn, `nothing to scroll: all ${drawn} tiles of the screen are on the glass, of ${rows.length} devices`);

      step = "the wheel scrolls it";
      // Above the middle: a two-row tile's slider fills its lower half there, and a slider takes a sideways drag.
      await page.mouse.move(now.box[0] + now.box[2] / 2, now.box[1] + now.box[3] * 0.35);
      let moved = now; // a loaded node drops a synthetic drag now and then: wheel again until it has scrolled
      for (let k = 0; k < 10 && (k < 4 || Math.min(...moved.hits) <= first); k++) { await page.mouse.wheel(kind === "carousel" ? 400 : 0, 400); moved = await still(page); }
      assert.ok(moved.hits.length > 0, "no tile on the glass after the wheel");
      assert.ok(Math.min(...moved.hits) > first, `the wheel did not scroll: tiles ${first}.. before, ${Math.min(...moved.hits)}.. after`);

      step = "a tile in the scroller is picked with its grip";
      const pick = moved.hits[Math.floor(moved.hits.length / 2)];
      await page.locator(S(`.glass .tile.hit[data-index="${pick}"]`)).click({ position: { x: 8, y: 8 } }); // beside its name, which a selected tile edits (HA-213)
      await page.locator(S(".glass .tile.hit.sel")).first().waitFor({ timeout: 10000 }).catch(() => {}); // asserted below
      const picked = await still(page);
      assert.ok(await page.locator(S(".glass .tile.hit.sel")).count() === 1, "no tile is selected");
      assert.ok(picked.hits.includes(pick), "the picked tile is not on the glass");
      await page.screenshot({ path: join(HERE, "out", `scrollers-${board.id}-${kind}.png`) });

      step = "a device added after the view leaves the view where it was (HA-2)";
      await page.keyboard.press("Escape");
      const before = await still(page);
      // How many screens the glass turns through (HA-60: said under the glass, no tabs).
      const tabs = async () => Number(/ of (\d+)/.exec((await page.locator(S(".pg-at")).textContent()) ?? "")?.[1] ?? 1);
      const split = await tabs(), held = await page.evaluate(() => window.__drawn);
      const extra = (await page.locator(S(".prow[data-entity]")).evaluateAll((els) => els.map((e) => e.dataset.entity))).find((e) => !rows.includes(e));
      await page.locator(S(`.prow[data-entity="${extra}"]`)).click();
      await page.locator(S(`.prow[data-entity="${extra}"] .onp`)).waitFor({ timeout: 5000 });
      await settle(page, 600);
      const after = await still(page);
      // One more tile can split the page or land on the next screen (the budget, the pool): the header and dots appear, or
      // the strip loses its "+" end and a view at that end is clamped, and the item in view need only stay in view. Only
      // an add onto the screen in view leaves every tile where it was.
      const xy = (g) => new Map(g.at.split(",").reduce((a, v, k, all) => (k % 2 ? a : [...a, [v, all[k + 1]]]), []).map(([iv, y]) => { const [idx, x] = iv.split(":"); return [idx, [x - g.box[0], y - g.box[1]]]; }));
      const was = xy(before), is = xy(after), why = `(${split} screens before, ${await tabs()} after; ${before.at} / ${after.at})`;
      const top = [...was.entries()].sort((a, b) => a[1][1] - b[1][1] || a[1][0] - b[1][0])[0][0];
      assert.ok(is.has(top), `tile ${top}, at the top of the view, left it ${why}`);
      const shifted = [...was].filter(([k, [x, y]]) => !is.has(k) || Math.abs(is.get(k)[0] - x) > 1 || Math.abs(is.get(k)[1] - y) > 1);
      const here = (await tabs()) === split && (await page.evaluate(() => window.__drawn)) === held + 1;
      if (here) assert.deepEqual(shifted, [], `the device went onto the screen in view, and tiles in view moved ${why}`);
      assert.deepEqual(errors, [], "page errors");
      report.push(`${board.id} ${kind}: ${now.hits.length} of ${drawn} tiles of the screen on the glass, wheel scrolled to tile ${Math.min(...moved.hits)}, tile ${pick} picked${picked.grip ? " with its grip" : " (partly out: no grip)"}, the view kept across an add ${here ? "onto it" : "onto another screen"}`);
    } catch (e) {
      findings.push(`${board.id} ${kind}: fails at step '${step}': ${String(e.message ?? e).split("\n").slice(0, 6).join(" / ")}${errors.length ? ` (page error: ${errors[0]})` : ""}`);
      await page.screenshot({ path: join(HERE, "out", `scrollers-${board.id}-${kind}.png`) }).catch(() => {});
    } finally {
      await context.close();
    }
  }
}
await browser.close();
server.close();
report.forEach((l) => console.log("ok  ", l));
findings.forEach((l) => console.log("FAIL", l));
if (!boards.length || findings.length) process.exit(1);
