/* The editor by touch, in headless Chromium on the pinned renderer (CDP touch, perf/touchkit.mjs): Edit layout's tap
 * selects, a long-press drag moves, the grip resizes; Try it's swipe in from the edge pages and a tap's action is only named
 * ("This tap would …"), with no service called. Screenshots go to perf/out/touch-*.png.
 *
 *   node perf/touch.mjs [--bundle <dir>]      (after `vite build --config perf/vite.config.ts`)  @req HA-34 */
import { createServer } from "node:http";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { touchkit } from "./touchkit.mjs";

const HERE = new URL(".", import.meta.url).pathname;
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const BUNDLE = arg("bundle", join(HERE, "bundle"));
const OUT = join(HERE, "out");
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".wasm": "application/wasm", ".json": "application/json" };
const server = createServer((req, res) => {
  const url = decodeURIComponent(new URL(req.url, "http://x").pathname);
  const file = url.startsWith("/bundle/") ? join(BUNDLE, normalize(url.slice(8))) : join(HERE, "dist", normalize(url === "/" ? "index.html" : url.slice(1)));
  if (!existsSync(file)) return res.writeHead(404).end();
  res.writeHead(200, { "content-type": TYPES[extname(file)] ?? "application/octet-stream" }).end(readFileSync(file));
});
await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
mkdirSync(OUT, { recursive: true });
const S = (sel) => `lumilang-displays >> ${sel}`;
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
const checks = [];
const check = async (name, fn) => {
  try { await fn(); checks.push([name, "ok"]); } catch (e) { checks.push([name, String(e.message ?? e).split("\n")[0]]); }
};
const settle = async (page, ms = 300) => { await page.evaluate(() => new Promise((ok) => requestAnimationFrame(() => ok()))); await page.waitForTimeout(ms); };
const centre = async (loc) => { const b = await loc.boundingBox(); return [b.x + b.width / 2, b.y + b.height / 2]; };
/** Where the renderer drew node `name`, in page pixels. */
const nodeAt = (page, name) => page.evaluate((name) => {
  const c = document.querySelector("lumilang-displays").shadowRoot.querySelector(".glass canvas.render");
  const n = (c?._panel?.tree?.() ?? []).find((x) => x.name === name);
  if (!n) return null;
  const r = c.getBoundingClientRect(), k = r.width / c.width;
  return [r.left + (n.x + n.w / 2) * k, r.top + (n.y + n.h / 2) * k];
}, name);
const pixels = (page) => page.evaluate(() => {
  const c = document.querySelector("lumilang-displays").shadowRoot.querySelector(".glass canvas.render");
  const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
  let h = 2166136261;
  for (let i = 0; i < d.length; i += 4) h = Math.imul(h ^ (d[i] | (d[i + 1] << 8) | (d[i + 2] << 16)), 16777619);
  return h >>> 0;
});
const open = async (design) => {
  const context = await browser.newContext({ viewport: { width: 1280, height: 860 }, hasTouch: true, deviceScaleFactor: 1 });
  const page = await context.newPage();
  await page.goto(`http://127.0.0.1:${server.address().port}/?design=${design}`);
  await page.locator(S(".glass .tile.hit")).first().waitFor({ timeout: 60000 });
  await settle(page, 1200);
  return { page, touch: await touchkit(page) };
};
const order = (page) => page.evaluate(() => [...document.querySelector("lumilang-displays").shadowRoot.querySelectorAll(".glass .tile.hit")]
  .map((t) => [Number(t.dataset.index), t.getAttribute("aria-label")]).sort((a, b) => a[0] - b[0]).map((x) => x[1]));

try {
  const { page, touch } = await open("kitchen");
  await check("Edit layout: a tap on a tile selects it", async () => {
    await touch.tap(await centre(page.locator(S('.glass .tile.hit[data-index="1"]'))));
    await settle(page);
    assert.equal(await page.locator(S('.glass .tile.hit[data-index="1"]')).getAttribute("aria-pressed"), "true");
    await page.screenshot({ path: join(OUT, "touch-selected.png") });
  });
  await check("Edit layout: a long-press drag moves a tile", async () => {
    const before = await order(page);
    const from = await centre(page.locator(S('.glass .tile.hit[data-index="0"]')));
    const to = await centre(page.locator(S('.glass .tile.hit[data-index="2"]')));
    await touch.drag(from, [to[0] + 30, to[1]]);
    await settle(page, 600);
    assert.notDeepEqual(await order(page), before, "the order changed");
  });
  await check("Edit layout: the grip resizes the selected tile by touch", async () => {
    // A 2×1 tile, wherever the drag before left it (HA-61: a drop takes a cell, the others make room).
    await touch.tap(await centre(page.locator(S('.glass .tile.hit[aria-label*="2×1 tile"]')).first()));
    await settle(page);
    const grip = await centre(page.locator(S(".glass .tile.hit.sel .handle")));
    const size = () => page.locator(S(".glass .tile.hit.sel")).getAttribute("aria-label");
    const before = await size();
    await touch.drag(grip, [grip[0] - 160, grip[1]], { hold: 0, steps: 14 }); // a 2×1 made narrower
    await settle(page, 600);
    const after = await size();
    assert.notEqual(after, before, `its label names another size (${before})`);
  });
  await check("Try it: a tap names its action and calls no service", async () => {
    await page.locator(S('button:has-text("Try it")')).click();
    await page.waitForFunction(() => document.querySelector("lumilang-displays").shadowRoot.querySelector(".glass canvas.render")?._panel?.tree?.().some((n) => n.name === "t0"), null, { timeout: 30000 });
    await settle(page, 600);
    await touch.tap(await nodeAt(page, "t0"));
    await page.locator(S('[role="dialog"]')).waitFor({ timeout: 5000 }); // the first tap asks
    await page.waitForTimeout(700);
    await page.screenshot({ path: join(OUT, "touch-ask-devices.png") });
    await page.locator(S('[role="dialog"] button:has-text("Look only")')).click();
    await touch.tap(await nodeAt(page, "t0"));
    const said = page.locator(S(".try-say"));
    await said.waitFor({ timeout: 5000 });
    assert.match(await said.textContent(), /This tap would /);
    assert.equal(await page.evaluate(() => window.__calls), 0, "no service was called");
    await page.screenshot({ path: join(OUT, "touch-would-run.png") });
  });
  await page.context().close();

  const strip = await open("stress30&layout=scroll");
  await check("Edit layout: a finger on the grip of a scrolling page resizes the tile, seen whole, and scrolls nothing", async () => {
    const tile = strip.page.locator(S('.glass .tile.hit[data-index="3"]'));
    await strip.touch.tap(await centre(tile));
    await settle(strip.page);
    const grip = await centre(strip.page.locator(S(".glass .tile.hit.sel .handle"))), touches = () => strip.page.evaluate(() => window.__touched);
    await strip.page.evaluate(() => {
      const c = document.querySelector("lumilang-displays").shadowRoot.querySelector(".glass canvas.render"), was = c._panel.touch;
      window.__touched = 0;
      c._panel.touch = (...a) => { window.__touched++; return was.apply(c._panel, a); };
    });
    await strip.touch.drag(grip, [grip[0], grip[1] + 90], { hold: 0, steps: 14 });
    await settle(strip.page, 600);
    assert.equal(await touches(), 0, "the renderer was given no finger");
    assert.match(await tile.getAttribute("aria-label"), /2×2/);
  });
  await strip.page.context().close();

  const paged = await open("layout_pages");
  const spot = (dx, dy) => paged.page.evaluate(([dx, dy]) => { const r = document.querySelector("lumilang-displays").shadowRoot, d = [...r.querySelectorAll(".glass .page-dots button")].map((b) => b.getBoundingClientRect()); const at = dx < 0 ? d[0] : dx > 9 ? d[d.length - 1] : d[dx]; return [at.x + at.width / 2 + (dx < 0 || dx > 9 ? dx : 0), at.y + at.height / 2 + dy]; }, [dx, dy]);
  const screen = () => paged.page.evaluate(() => { const r = document.querySelector("lumilang-displays").shadowRoot; return [r.querySelector("[data-screen]").dataset.screen, r.querySelector('.page-dots [aria-current="page"]').getAttribute("aria-label").replace(/:.*/, ""), !!r.querySelector('button[aria-label="Undo"]:not([disabled])')].join(" | "); });
  const press = { finger: (at) => paged.touch.tap(at), mouse: (at) => paged.page.mouse.click(...at) };
  for (const [by, tap] of Object.entries(press)) await check(`Edit layout: the page dots turn the page by ${by}, near and beside them too, and it is no edit (HA-60)`, async () => {
    const goes = async (at, to) => { await tap(at); await settle(paged.page, 700); assert.ok((await screen()).startsWith(`${to} | `), `${await screen()}, not screen ${to}`); assert.ok((await screen()).endsWith("false"), "nothing to undo"); };
    await goes(await spot(2, 0), 2);
    await goes(await spot(1, 14), 1); // below the glass's edge, still a finger's width of the dot
    await goes(await spot(3, -8), 3); // above it
    await goes(await spot(60, 0), 4); // right of the row: one on
    await goes(await spot(60, 0), 4); // the last: none on
    await goes(await spot(-60, 0), 3); // left of it: one back
    await goes(await spot(0, 0), 0);
  });
  await check("Edit layout: the page dots answer the arrow keys and say which page is shown", async () => {
    await paged.page.locator(S('.glass .page-dots [aria-current="page"]')).focus();
    for (const [key, to] of [["ArrowRight", 1], ["ArrowRight", 2], ["ArrowLeft", 1], ["End", 4], ["Home", 0]]) {
      await paged.page.keyboard.press(key);
      await settle(paged.page, 500);
      assert.ok((await screen()).startsWith(`${to} | `), `${key}: ${await screen()}`);
    }
    assert.match(await screen(), /Page 1 of 4/);
  });
  await check("a design of one page keeps the glass's size from Edit layout to Try it, and a press beside the glass selects nothing", async () => {
    const one = await open("kitchen");
    const frame = () => one.page.locator(S(".frame")).boundingBox(), sel = () => one.page.locator(S(".glass .tile.hit.sel")).count();
    const a = await frame();
    await one.page.locator(S(".glass .tile.hit")).first().click();
    await settle(one.page, 500);
    assert.equal(await sel(), 1);
    const b = await frame();
    await one.page.mouse.click(b.x - 5 > 9 ? b.x - 12 : b.x + b.width / 2, b.x - 5 > 9 ? b.y + 20 : b.y + b.height + 3);
    await settle(one.page, 500);
    assert.equal(await sel(), 0, "nothing selected");
    await one.page.locator(S('button:has-text("Try it")')).click();
    await settle(one.page, 1200);
    const c = await frame();
    assert.ok(Math.abs(a.width - c.width) < 1, `${a.width} px in Edit layout, ${c.width} in Try it`);
    await one.page.context().close();
  });
  await check("the page keys stand beside the glass, a finger's size, and turn the page in Edit layout and in Try it (HA-60)", async () => {
    const at = () => paged.page.evaluate(() => { const r = document.querySelector("lumilang-displays").shadowRoot, b = (q) => { const x = r.querySelector(q)?.getBoundingClientRect(); return x && { l: x.left, r: x.right, t: x.top, b: x.bottom }; }; return { say: r.querySelector(".pg-at").textContent, f: b(".frame"), back: b(".page-key.back"), on: b(".page-key.on"), wide: innerWidth }; });
    const beside = (s) => { for (const k of [s.back, s.on]) if (k) { assert.ok(k.r - k.l >= 44 && k.b - k.t >= 44, "44 px"); assert.ok(k.r <= s.f.l + 0.5 || k.l >= s.f.r - 0.5, "not over the glass"); assert.ok(k.l >= 0 && k.r <= s.wide, "in the window"); assert.ok(Math.abs((k.t + k.b - s.f.t - s.f.b) / 2) < 2, "in the middle of its height"); } };
    const tap = async (k) => { await paged.touch.tap([(k.l + k.r) / 2, (k.t + k.b) / 2]); await settle(paged.page, 900); };
    for (const mode of ["Edit layout", "Try it"]) {
      if (mode === "Try it") { await paged.page.locator(S('button:has-text("Try it")')).click(); await settle(paged.page, 1800); }
      let s = await at();
      beside(s);
      assert.match(s.say, /Page 1 of 4/, mode);
      assert.equal(s.back, undefined, "no way back from the first");
      await tap(s.on);
      s = await at();
      beside(s);
      assert.match(s.say, /Page 2 of 4/, mode);
      await tap(s.back);
      assert.match((await at()).say, /Page 1 of 4/, mode);
    }
    await paged.page.evaluate(() => { window.__old = window.__trySend; });
    await paged.page.evaluate(() => window.__trySend("dn/lumilang/patch", JSON.stringify({ page: 2 }))); // a page tile was tapped: the session turns
    await settle(paged.page, 700);
    assert.match((await at()).say, /Page 3 of 4/, "the row follows the session");
    await tap((await at()).on);
    assert.match((await at()).say, /Page 4 of 4/, "and the key goes on from there");
    await paged.page.locator(S('button:has-text("Edit layout")')).click();
    await settle(paged.page, 700);
    await paged.page.locator(S('button:has-text("Try it")')).click();
    await settle(paged.page, 1500);
    const say = (await at()).say;
    await paged.page.evaluate(() => window.__old("dn/lumilang/patch", JSON.stringify({ page: 1 })));
    await settle(paged.page, 500);
    assert.equal((await at()).say, say, "a session that is gone turns no page");
  });
  await paged.page.context().close();

  const big = await open("stress30");
  await check("Edit layout: a finger keeps the grip while its tile goes to another row, and the size it showed is the one made", async () => {
    const tile = big.page.locator(S('.glass .tile.hit[data-index="2"]')), y = async () => Math.round((await tile.boundingBox()).y);
    await big.touch.tap(await centre(tile));
    await settle(big.page);
    const at = await y(), b = await tile.boundingBox(), grip = await centre(big.page.locator(S(".glass .tile.hit.sel .handle")));
    await big.page.evaluate(() => { window.__lost = 0; addEventListener("pointercancel", () => window.__lost++, true); });
    await big.touch.drag(grip, [grip[0] + b.width, grip[1]], { hold: 0, steps: 14 });
    await settle(big.page, 600);
    assert.equal(await big.page.evaluate(() => window.__lost), 0, "the browser cancelled the finger's drag");
    assert.match(await tile.getAttribute("aria-label"), /2×1/);
    assert.notEqual(await y(), at, "it went to another row");
    await big.page.locator(S('button[aria-label="Undo"]')).click();
    await settle(big.page, 600);
  });
  await check("Try it: a swipe in from the screen's right edge pages, and runs nothing", async () => {
    // The header is the time (HA-50): no arrows; a swipe turns the page, the dots say where it is.
    await big.page.locator(S('button:has-text("Try it")')).click();
    await big.page.waitForFunction(() => document.querySelector("lumilang-displays").shadowRoot.querySelector(".glass canvas.render")?._panel?.tree?.().some((n) => n.name === "dots"), null, { timeout: 30000 });
    await settle(big.page, 800);
    const before = await pixels(big.page);
    const g = await big.page.locator(S(".glass")).boundingBox();
    await big.touch.swipe([g.x + g.width - 2, g.y + g.height / 2], [g.x + g.width * 0.55, g.y + g.height / 2]);
    await settle(big.page, 900);
    assert.equal(await big.page.evaluate(() => window.__emits.filter((v) => v.startsWith("page.")).length), 1, "one page turn");
    assert.notEqual(await pixels(big.page), before, "the glass shows the next screen");
    assert.equal(await big.page.locator(S(".try-say, [role=dialog]")).count(), 0, "a page turn is no action");
    await big.page.screenshot({ path: join(OUT, "touch-paged.png") });
  });
  await check("Try it: a sideways drag inside the glass follows the finger and turns the page, and runs nothing (UI-98)", async () => {
    const before = await pixels(big.page);
    const turns = () => big.page.evaluate(() => window.__emits.filter((v) => v.startsWith("page.")).length);
    const was = await turns();
    const g = await big.page.locator(S(".glass")).boundingBox();
    const y = g.y + g.height * 0.06; // the header band: no control there owns a drag
    await big.touch.swipe([g.x + g.width * 0.75, y], [g.x + g.width * 0.2, y]);
    await settle(big.page, 900);
    assert.equal(await turns(), was + 1, "one page turn");
    assert.notEqual(await pixels(big.page), before, "the glass shows another screen");
    assert.equal(await big.page.locator(S(".try-say, [role=dialog]")).count(), 0, "a page turn is no action");
  });
  await big.page.context().close();

  const pages = await open("pages");
  await check("Edit layout: a long-press drag held at the glass's right edge turns the page under the tile, and it lands there (HA-4, HA-60)", async () => {
    const src = pages.page.locator(S('.glass .tile.hit[data-index="0"]'));
    const name = (await src.getAttribute("aria-label")).split(",")[0];
    const g = await pages.page.locator(S(".glass")).boundingBox(), y = g.y + g.height / 2;
    await pages.touch.dragVia(await centre(src), [g.x + g.width - 4, y], [g.x + g.width / 2, y], { pause: 1300 });
    await settle(pages.page, 600);
    const page = await pages.page.evaluate(() => Number(document.querySelector("lumilang-displays").shadowRoot.querySelector("section.center").dataset.page));
    assert.equal(page, 2, "two turns: past the empty page 2 to page 3");
    assert.ok((await order(pages.page)).some((l) => l.startsWith(`${name},`)), `${name} is on the page shown`);
    await pages.page.screenshot({ path: join(OUT, "touch-edge.png") });
  });
  await check("Edit layout: a quick sideways swipe on the glass turns the screen, and back (UI-98)", async () => {
    const at = () => pages.page.evaluate(() => document.querySelector("lumilang-displays").shadowRoot.querySelector(".pg-at").textContent);
    const g = await pages.page.locator(S(".glass")).boundingBox(), y = g.y + g.height / 2;
    const before = await at();
    await pages.touch.swipe([g.x + g.width * 0.8, y], [g.x + g.width * 0.2, y]);
    await settle(pages.page, 600);
    const next = await at();
    assert.notEqual(next, before, "the glass turned");
    await pages.touch.swipe([g.x + g.width * 0.2, y], [g.x + g.width * 0.8, y]);
    await settle(pages.page, 600);
    assert.equal(await at(), before, "and back");
  });
  await pages.page.context().close();
} finally {
  await browser.close();
  server.close();
}
for (const [name, r] of checks) console.log(`${r === "ok" ? "ok  " : "FAIL"} ${name}${r === "ok" ? "" : `: ${r}`}`);
process.exit(checks.every(([, r]) => r === "ok") ? 0 : 1);
