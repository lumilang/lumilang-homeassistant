/* HA-48 in headless Chromium on the pinned renderer: a display created end to end through the setup (board, layout and
 * style, devices), in a house of ?house= entities over six rooms; each step screenshot to --out, the drawings timed.
 *
 *   node perf/setup.mjs [--house 100] [--out <dir>] [--bundle <dir>] [--dist <dir>]   (after `vite build --config perf/vite.config.ts`) */
import { createServer } from "node:http";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import assert from "node:assert/strict";
import { loadavg } from "node:os";
import { chromium } from "playwright-core";

const HERE = new URL(".", import.meta.url).pathname;
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const BUNDLE = arg("bundle", join(HERE, "bundle"));
const DIST = arg("dist", join(HERE, "dist"));
const OUT = arg("out", join(HERE, "out"));
const HOUSE = Number(arg("house", 100));
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".wasm": "application/wasm", ".json": "application/json" };
const server = createServer((req, res) => {
  const url = decodeURIComponent(new URL(req.url, "http://x").pathname);
  const file = url.startsWith("/bundle/") ? join(BUNDLE, normalize(url.slice(8))) : join(DIST, normalize(url === "/" ? "index.html" : url.slice(1)));
  if (!existsSync(file)) return res.writeHead(404).end();
  res.writeHead(200, { "content-type": TYPES[extname(file)] ?? "application/octet-stream" }).end(readFileSync(file));
});
await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
const page = await browser.newPage({ viewport: { width: 1360, height: 1000 } });
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
// Every drawing the setup's renderer makes: what it drew and how long it took.
const hooks = () => { window.__drew = []; window.__compiles = []; window.__dfSetupPerf = { drew: (e) => window.__drew.push({ ...e, at: performance.now() }), compiled: (ms) => window.__compiles.push(ms) }; };
await page.addInitScript(hooks);
await page.goto(`http://127.0.0.1:${server.address().port}/?store=1&house=${HOUSE}`);

const S = (sel) => `lumilang-displays >> ${sel}`;
const dialog = page.locator(S(".dlg"));
const shot = async (name) => { await dialog.screenshot({ path: join(OUT, `${name}.png`) }); console.log(`  ${name}.png`); };
/** Until every drawing in `scope` is of what its card shows; the ms that took. */
const settled = async (scope, ms = 20000, on = page) => {
  const t0 = Date.now();
  await on.waitForFunction((sel) => {
    const root = document.querySelector("lumilang-displays").shadowRoot;
    const all = [...root.querySelectorAll(`${sel} [data-drawn]`)];
    return all.length > 0 && all.every((e) => e.getAttribute("data-drawn") === "true");
  }, scope, { timeout: ms, polling: 20 });
  return Date.now() - t0;
};
/** Colours a drawn canvas holds (a blank one has one), once its bitmap is painted (an effect after the card says drawn). */
const colours = async (sel) => {
  let n = 0;
  for (let i = 0; i < 40 && n <= 2; i++) { n = await coloursNow(sel); if (n <= 2) await page.waitForTimeout(50); }
  return n;
};
const coloursNow = (sel) => page.evaluate((s) => {
  const c = document.querySelector("lumilang-displays").shadowRoot.querySelector(s);
  // A drawing's canvas is handed its bitmap (bitmaprenderer): read through a copy.
  const copy = new OffscreenCanvas(c.width, c.height), g = copy.getContext("2d");
  g.drawImage(c, 0, 0);
  const px = g.getImageData(0, 0, c.width, c.height).data, seen = new Set();
  for (let i = 0; i < px.length && seen.size < 8; i += 4) seen.add((px[i] << 16) | (px[i + 1] << 8) | px[i + 2]);
  return seen.size;
}, sel);
// The node's load as the run starts: a shared runner's figures are read against it.
const report = { load: loadavg().map((l) => +l.toFixed(1)) };

console.log(`setup walkthrough, ${HOUSE} entities (load ${report.load.join(" ")}):`);
await page.locator(S(".hero .acts .btn")).filter({ hasText: /^Add a display$/ }).click();
await page.locator(S("#df-room")).selectOption("kitchen");
await page.locator(S("#df-name")).fill("Kitchen wall");
await shot("1-board");
// A glass of one's own (HA-57): its size and dpi, drawn as typed; then back to the 3.5".
await page.locator(S('[data-board="custom"]')).click();
await page.locator(S("#df-c-w")).fill("1024");
await page.locator(S("#df-c-h")).fill("600");
await page.locator(S("#df-c-dpi")).fill("170");
await shot("1-board-custom");
await page.locator(S('[data-board="dlc35010r"]')).click();
await page.locator(S(".dlg footer .btn")).filter({ hasText: /^Next$/ }).click();

// Step 2: every layout and style drawn on the board by the one renderer. A card draws once in view: each group is
// scrolled to in turn.
const groups = async (on = page) => {
  let ms = 0;
  // The promoted energy design is compiled by the integration (the browser's compiler has no energy tile): here only
  // the bedside start is drawn by the renderer.
  for (const [g, only] of [["df-setup-start", ' [data-value="bedside"]'], ["df-setup-layout", ""], ["df-setup-style", ""]]) {
    // Cards are drawn at 1x, so a group is taller than the view: walked card by card, each drawn as it comes near.
    for (const c of await on.locator(S(`[aria-labelledby="${g}"] > .bcard`)).all()) await c.scrollIntoViewIfNeeded();
    ms += await settled(`[aria-labelledby="${g}"]${only}`, 20000, on);
  }
  return ms;
};
report.look_ms = await groups();
await page.locator(S('[aria-labelledby="df-setup-start"]')).scrollIntoViewIfNeeded();
await page.locator(S("#df-setup-start")).scrollIntoViewIfNeeded();
await shot("2-start");
const cards = await page.locator(S(".thumbs .bcard")).count();
// No card is a blank frame or a missing drawing: each has ink (pixels off its commonest colour) over a twentieth of a percent of its area at least.
const inks = await page.evaluate(() => [...document.querySelector("lumilang-displays").shadowRoot.querySelectorAll("[aria-labelledby=df-setup-start] .bcard, [aria-labelledby=df-setup-layout] .bcard, [aria-labelledby=df-setup-style] .bcard")].filter((card) => card.dataset.value !== "house3d" && card.dataset.value !== "ai").map((card) => {
  const c = card.querySelector("canvas.shot");
  if (!c) return [card.dataset.value, -1];
  const copy = new OffscreenCanvas(c.width, c.height), g = copy.getContext("2d");
  g.drawImage(c, 0, 0);
  const px = new Uint32Array(g.getImageData(0, 0, c.width, c.height).data.buffer), n = new Map();
  for (const v of px) n.set(v, (n.get(v) ?? 0) + 1);
  return [card.dataset.value, 1 - Math.max(...n.values()) / px.length];
}));
console.log(`  ink: ${inks.map(([v, f]) => `${v} ${(f * 100).toFixed(1)}%`).join(", ")}`);
for (const [v, f] of inks) assert.ok(f > 0.0005, `the ${v} card is a blank frame or has no drawing (ink ${f})`);
for (const v of ["grid", "sections", "ha_dark"]) assert.ok(await colours(`[data-value="${v}"] canvas.shot`) > 2, `the ${v} card drew nothing`);
await shot("2-layout-style");
await page.locator(S('[data-value="hero"]')).click();
await page.locator(S('[data-value="ha_dark"]')).click();
await groups();
await shot("2-layout-style-chosen");
const renderers = await page.evaluate(() => window.__drew.length);
console.log(`  ${cards} cards drawn in ${report.look_ms} ms (${renderers} drawings)`);

// Step 3: the catalogue, each device its tile, drawn as it scrolls into view.
const drawsBefore = await page.evaluate(() => window.__drew.length);
const t0 = Date.now();
await page.locator(S(".dlg footer .btn")).filter({ hasText: /^Next$/ }).click();
await page.locator(S(".setup-dev")).waitFor();
/** Every card whose box is in the dialog's view drawn. */
const viewDrawn = () => page.waitForFunction(() => {
  const root = document.querySelector("lumilang-displays").shadowRoot, dlg = root.querySelector(".dlg .body").getBoundingClientRect();
  const seen = [...root.querySelectorAll(".dcard")].filter((c) => { const r = c.getBoundingClientRect(); return r.bottom > dlg.top && r.top < dlg.bottom; });
  return seen.length > 0 && seen.every((c) => c.querySelector(".dt").getAttribute("data-drawn") !== "false");
}, null, { timeout: 20000, polling: 10 });
await viewDrawn();
report.catalogue_first_view_ms = Date.now() - t0;
const total = await page.locator(S('.dcard:not([data-entity^="tile:"])')).count();
report.proposed = await page.evaluate(() => [...document.querySelector("lumilang-displays").shadowRoot.querySelectorAll('.dcard[data-entity^="tile:"]')].map((c) => [c.dataset.entity, c.querySelector(".dt").getAttribute("data-drawn")]));
console.log(`  proposed widgets: ${report.proposed.map(([k, d]) => `${k} ${d === "true" ? "drawn" : "no drawing"}`).join(", ")}`);
assert.ok(await colours('.dcard canvas.shot') > 2, "a catalogue tile drew nothing");
await shot("3-devices");
// Down the catalogue a view at a time until every card is drawn.
const t1 = Date.now();
for (let i = 0; i < 60; i++) {
  const left = await page.evaluate(() => [...document.querySelector("lumilang-displays").shadowRoot.querySelectorAll('.dcard .dt')].filter((d) => d.getAttribute("data-drawn") === "false").length);
  if (!left) break;
  const ts = Date.now();
  await page.evaluate(() => { const d = document.querySelector("lumilang-displays").shadowRoot.querySelector(".dlg .body"); d.scrollTop += d.clientHeight * 0.9; });
  await viewDrawn();
  (report.steps ??= []).push([left, Date.now() - ts]);
}
report.catalogue_all_ms = report.catalogue_first_view_ms + (Date.now() - t1);
// As the one with every card in view: under 1 s, failing at twice it; the first view as before the sheets (~250 ms).
assert.ok(report.catalogue_all_ms < 2000, `scrolling the catalogue through took ${report.catalogue_all_ms} ms`);
assert.ok(report.catalogue_first_view_ms < 1000, `the catalogue's first view took ${report.catalogue_first_view_ms} ms`);
const tiles = (await page.evaluate(() => window.__drew)).slice(drawsBefore).filter((d) => d.crop !== "glass").map((d) => d.ms).sort((a, b) => a - b);
const proposedDrawn = report.proposed.filter(([, d]) => d === "true").length;
report.catalogue = { cards: total, drawn: tiles.length, mean_ms: +(tiles.reduce((a, b) => a + b, 0) / tiles.length).toFixed(1), p95_ms: +tiles[Math.floor(tiles.length * 0.95)].toFixed(1), max_ms: +tiles.at(-1).toFixed(1) };
console.log(`  catalogue of ${total}: first view drawn in ${report.catalogue_first_view_ms} ms, all in ${report.catalogue_all_ms} ms; ${tiles.length} tile drawings, mean ${report.catalogue.mean_ms} ms, p95 ${report.catalogue.p95_ms} ms`);
assert.equal(tiles.length, total + proposedDrawn, "a tile was drawn twice, or not at all");
await page.evaluate(() => { document.querySelector("lumilang-displays").shadowRoot.querySelector(".dlg .body").scrollTop = 0; });

// Search, then add: a whole room, which fills the 3.5" grid's screens and goes on.
await page.locator(S('.setup-dev input[type="search"]')).fill("lamp");
await viewDrawn();
await shot("3-devices-search");
await page.locator(S('.setup-dev input[type="search"]')).fill("");
// The rooms but the first start collapsed: open Living room, then add one of its devices.
await page.locator(S('section.grp[aria-label="Living room"] .room button[aria-expanded="false"]')).click();
await page.locator(S('button[aria-label^="Add Living room"]')).first().click();
await page.locator(S('button[aria-label="Add all of Kitchen"]')).click();
await settled(".pv");
const fill = await page.locator(S(".pv .fill")).textContent();
assert.match(fill, /Kitchen: \d+ devices on \d+ screens/);
await shot("3-devices-added");
// The preview is swiped, not tabbed (HA-59): to the first screen, then the next.
for (let i = 0; i < 6; i++) await page.locator(S(".pvglass")).press("ArrowLeft");
await page.locator(S(".pvglass")).press("ArrowRight");
await settled(".pv");
await page.locator(S(".pv")).screenshot({ path: join(OUT, "3-devices-screen-2.png") });
console.log(`  ${fill}`);

// S8-S9: a colour swatch recolours every tile in view and the page at once; More opens the theme's fields beside them.
await page.locator(S(".pvglass")).press("ArrowLeft");
await page.evaluate(() => { document.querySelector("lumilang-displays").shadowRoot.querySelector(".dlg .body").scrollTop = 0; });
await viewDrawn();
await settled(".pv");
await shot("5-colours-before");
/** Taps `sel` and times it to every drawing in the dialog's view drawn again in the new colours, and to their next frame. */
const pick = (sel) => page.evaluate(async (sel) => {
  const root = document.querySelector("lumilang-displays").shadowRoot, dlg = root.querySelector(".dlg .body").getBoundingClientRect();
  // The drawings in view, found before the tap: reading boxes while it redraws would cost it a layout per look.
  const inView = [...root.querySelectorAll(".dcard, .pv .pvglass")].filter((e) => { const r = e.getBoundingClientRect(); return r.bottom > dlg.top && r.top < dlg.bottom; });
  const shown = () => inView.map((e) => e.querySelector(".dt, .shotwrap")).filter(Boolean);
  const drawsBefore = window.__drew.length;
  // Watched as the attributes change (a microtask after each render), not polled: drawing ahead of the view between two
  // polls would be counted in.
  let stale = 0, drawn = 0;
  const done = new Promise((ok) => {
    const mo = new MutationObserver(() => {
      const all = shown();
      if (all.some((e) => e.getAttribute("data-drawn") === "false")) stale ||= performance.now() - t0;
      else if (stale) { drawn = performance.now() - t0; mo.disconnect(); requestAnimationFrame(ok); }
    });
    mo.observe(root, { subtree: true, attributes: true, attributeFilter: ["data-drawn"] });
    setTimeout(() => { mo.disconnect(); drawn ||= 9999; ok(); }, 5000);
  });
  const t0 = performance.now();
  root.querySelector(sel).click();
  await done; // the frame that shows them: painted as it ends
  return { rendered_ms: +stale.toFixed(1), drawn_ms: +drawn.toFixed(1), painted_ms: +(performance.now() - t0).toFixed(1), tiles: shown().length, drawings: window.__drew.length - drawsBefore };
}, sel);
report.colours = {};
for (const [name, sel] of [["teal", '.sw[data-seed="#009688"]'], ["violet", '.sw[data-seed="#673ab7"]'], ["light", ".swtail .seg button:first-child"],
  ["dark", ".swtail .seg button:last-child"], ["blue", '.sw[data-seed="#2196f3"]'], ["pink", '.sw[data-seed="#e91e63"]'], ["own", ".sw.own"], ["teal again", '.sw[data-seed="#009688"]']]) {
  const r = (report.colours[name] = await pick(sel));
  console.log(`  colour ${name}: ${r.tiles} drawings in view redrawn in ${r.drawn_ms} ms (the step rendered in ${r.rendered_ms}), in the frame of ${r.painted_ms} ms (${r.drawings} drawn)`);
  if (name === "violet" || name === "light") await shot(`5-colours-after-${name}`);
  // HA-48 asks 100 ms to the last tile in view; a shared runner is slower and noisier, so CI fails at twice it.
  assert.ok(r.painted_ms < 200, `colour ${name} took ${r.painted_ms} ms to every tile in view`);
}
await shot("5-colours-after-teal");
await page.locator(S(".swtail .btn")).filter({ hasText: /^More$/ }).click();
await page.locator(S(".th-sheet")).waitFor();
report.colours.more_random = await pick(".th-sheet .th-random");
console.log(`  More, Random: redrawn in ${report.colours.more_random.drawn_ms} ms`);
await shot("5-colours-more");
await page.locator(S(".th-sheet .btn")).filter({ hasText: /^Cancel$/ }).click();
await settled(".pv");
await shot("5-colours-more-cancelled");

await page.locator(S(".dlg footer .btn")).filter({ hasText: /^Finish$/ }).click();
await page.locator(S(".glass canvas.render")).first().waitFor({ timeout: 20000 });
await page.waitForTimeout(1500);
await page.locator(S(".app")).screenshot({ path: join(OUT, "4-editor.png") });
console.log("  4-editor.png");
const designs = await page.evaluate(() => window.__api.listDesigns());
assert.equal(designs.length, 1);
assert.deepEqual([designs[0].name, designs[0].layout], ["Kitchen wall", "hero"]);
// The remixed colours are a theme of the design's own, worn by it (after More's Cancel: teal, dark as the style chosen).
const themes = await page.evaluate(() => new Promise((ok) => window.__api.subscribeThemes(ok)));
assert.deepEqual(themes.map((x) => [x.name, Object.keys(x.variants), x.variants.dark.seed, `custom:${x.id}`]), [["Kitchen wall", ["dark"], "#009688", designs[0].theme]]);
assert.deepEqual(designs[0].pages.map((p) => p.title), ["Kitchen", "Living room"]);
// The catalogue alone: a viewport that holds every card at once, from the step opening to the last tile drawn.
{
  const tall = await browser.newPage({ viewport: { width: 1360, height: 9000 } });
  tall.on("pageerror", (e) => errors.push(String(e)));
  await tall.addInitScript(hooks);
  await tall.goto(`http://127.0.0.1:${server.address().port}/?store=1&house=${HOUSE}`);
  await tall.locator(S(".hero .acts .btn")).filter({ hasText: /^Add a display$/ }).click();
  // The display's room is the one group open on the devices step, as in the walkthrough above (total counts its cards).
  await tall.locator(S("#df-room")).selectOption("kitchen");
  await tall.locator(S(".dlg footer .btn")).filter({ hasText: /^Next$/ }).click();
  await tall.locator(S(".thumbs")).first().waitFor();
  const t2 = Date.now();
  await tall.locator(S(".dlg footer .btn")).filter({ hasText: /^Next$/ }).click();
  await tall.waitForFunction((n) => {
    const all = [...document.querySelector("lumilang-displays").shadowRoot.querySelectorAll('.dcard:not([data-entity^="tile:"]) .dt')];
    return all.length === n && all.every((d) => d.getAttribute("data-drawn") === "true");
  }, total, { timeout: 20000, polling: 5 });
  report.catalogue_all_in_view_ms = Date.now() - t2;
  const tl = await tall.evaluate(() => { const d = window.__drew.filter((x) => x.crop !== "glass"); return { first: d[0]?.at, last: d.at(-1)?.at, n: d.length, sum: d.reduce((a, x) => a + x.ms, 0), now: performance.now(), compiles: window.__compiles.length, csum: window.__compiles.reduce((a, b) => a + b, 0) }; });
  report.tall = tl;
  console.log(`  every one of ${total} tiles in view at once: all drawn ${report.catalogue_all_in_view_ms} ms after the step opened`);
  // Every tile of a 100-device home under 1 s (the target; 1.5-2.7 s before it); a shared runner is slower and
  // noisier than that, so CI fails at twice it and the figure is reported.
  assert.ok(report.catalogue_all_in_view_ms < 2000, `the catalogue took ${report.catalogue_all_in_view_ms} ms`);
  await tall.close();
}
// A house with one device: the layout cards are filled with the demo home.
{
  const bare = await browser.newPage({ viewport: { width: 1360, height: 1000 } });
  await bare.goto(`http://127.0.0.1:${server.address().port}/?store=1&house=1`);
  await bare.locator(S(".hero .acts .btn")).filter({ hasText: /^Add a display$/ }).click();
  await bare.locator(S(".dlg footer .btn")).filter({ hasText: /^Next$/ }).click();
  await bare.locator(S(".thumbs")).first().waitFor();
  await groups(bare);
  await bare.locator(S(".thumbs")).first().scrollIntoViewIfNeeded();
  await bare.waitForTimeout(300);
  await bare.locator(S(".dlg")).screenshot({ path: join(OUT, "2-layout-style-demo-home.png") });
  console.log("  2-layout-style-demo-home.png");
  await bare.close();
}
assert.deepEqual(errors, []);
report.drawings = await page.evaluate(() => window.__drew);
report.compiles = await page.evaluate(() => window.__compiles);
writeFileSync(join(OUT, "setup.json"), JSON.stringify(report, null, 1));
console.log("the setup created the design as chosen and opened it in the editor");
await browser.close();
server.close();
