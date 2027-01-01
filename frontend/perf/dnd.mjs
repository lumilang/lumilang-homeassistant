/* display-fleet HA-4 in headless Chromium, on the pinned renderer: a tile under the pointer is highlighted; during a
 * drag (a palette row, a tile) every place it can go is shown and the one under the pointer stands out; the drop lands
 * where the pointer was; a tile picked up by keyboard shows its places. The marks are the renderer's, so each is seen as
 * a change in the canvas's pixels. Screenshots mid-drag go to perf/out/dnd-*.png.
 *
 *   node perf/dnd.mjs [--bundle <dir>]      (after `vite build --config perf/vite.config.ts`) */
import { createServer } from "node:http";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import assert from "node:assert/strict";
import { chromium } from "playwright-core";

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
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.clock.setFixedTime(new Date("2026-01-05T10:00:00Z")); // the glass shows the time: a minute that turns between two looks changed its pixels
  await page.goto(`http://127.0.0.1:${server.address().port}/?design=kitchen`);
  await page.locator(S(".glass .tile.hit")).first().waitFor({ timeout: 60000 });
  await page.waitForTimeout(1200);
  const frame = () => page.evaluate(() => new Promise((ok) => requestAnimationFrame(() => ok())));
  // A checksum of the glass's pixels: the renderer draws every mark, so a mark shows or goes as this changes.
  const pixels = () => page.evaluate(() => {
    const c = document.querySelector("lumilang-displays").shadowRoot.querySelector(".glass canvas.render");
    const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
    let h = 2166136261;
    for (let i = 0; i < d.length; i += 4) h = Math.imul(h ^ (d[i] | (d[i + 1] << 8) | (d[i + 2] << 16)), 16777619);
    return h >>> 0;
  });
  const settle = async () => { await frame(); await page.waitForTimeout(120); };
  const order = () => page.evaluate(() => [...document.querySelector("lumilang-displays").shadowRoot.querySelectorAll(".glass .tile.hit")]
    .map((t) => [Number(t.dataset.index), t.getAttribute("aria-label")]).sort((a, b) => a[0] - b[0]));

  await check("a tile under the pointer is highlighted", async () => {
    const t = page.locator(S(`.glass .tile.hit[data-index="1"]`));
    const b = await t.boundingBox();
    await page.mouse.move(5, 5);
    await settle();
    const idle = await pixels();
    await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
    await settle();
    assert.notEqual(await pixels(), idle, "the renderer outlines it while it is under the pointer");
    await page.screenshot({ path: join(OUT, "dnd-hover.png") });
    await page.mouse.move(5, 5);
    await settle();
    assert.equal(await pixels(), idle, "and not after");
  });

  /** Where the renderer drew tile `index` on the glass now, in panel px (its tree), or null. */
  const drawnAt = (p, index) => p.evaluate((i) => {
    const c = document.querySelector("lumilang-displays").shadowRoot.querySelector(".glass canvas.render");
    const n = ((c?._meter ?? c?._panel)?.tree?.() ?? []).find((x) => x.name === `t${i}`);
    return n ? [n.x, n.y, n.w, n.h] : null;
  }, index);
  /** The dragged tile's picture: its box on the page, whole inside the viewport. */
  const ghost = (p) => p.evaluate(() => {
    const g = document.querySelector("lumilang-displays").shadowRoot.querySelector(".ghost-tile");
    if (!g) return null;
    const r = g.getBoundingClientRect();
    return { w: r.width, h: r.height, inside: r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight, img: !!g.querySelector("img") };
  });
  const near = (a, b, px) => a && b && a.every((v, k) => Math.abs(v - b[k]) <= px);

  await check("a palette row dragged over a tile is drawn whole, the glass shows the screen as the drop would leave it, and the drop lands there (HA-61)", async () => {
    await page.mouse.move(5, 5);
    await settle();
    const idle = await pixels();
    const row = page.locator(S(`[role="listitem"]`)).filter({ hasText: "Desk lamp" }).first();
    const from = await row.boundingBox();
    const to = await page.locator(S(`.glass .tile.hit[data-index="1"]`)).boundingBox();
    const other = await page.locator(S(`.glass .tile.hit[data-index="3"]`)).boundingBox();
    await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
    await page.mouse.down();
    const drag = async (x, y) => { for (let k = 1; k <= 16; k++) { await page.mouse.move(from.x + ((x - from.x) * k) / 16, from.y + ((y - from.y) * k) / 16); await frame(); } await settle(); };
    await drag(to.x + to.width / 2, to.y + to.height / 2);
    await page.waitForTimeout(300);
    const over = await pixels();
    assert.notEqual(over, idle, "the glass draws the screen as the drop would leave it");
    const gh = await ghost(page);
    assert.ok(gh && gh.inside && gh.w > 40 && gh.h > 30, `the dragged tile is drawn whole inside the page: ${JSON.stringify(gh)}`);
    const shown = await drawnAt(page, 1); // the new tile takes tile 1's cell: index 1 in the preview
    await page.screenshot({ path: join(OUT, "dnd-drag-palette.png") });
    await page.mouse.move(other.x + other.width / 2, other.y + other.height / 2, { steps: 6 });
    await settle();
    await page.waitForTimeout(300);
    assert.notEqual(await pixels(), over, "over another tile the glass shows that drop instead");
    await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, { steps: 6 });
    await settle();
    await page.waitForTimeout(300);
    await page.mouse.up();
    await page.waitForTimeout(800);
    assert.match((await order()).find(([i]) => i === 1)?.[1] ?? "", /Desk lamp/, "the drop takes the tile's place, which makes room");
    const landed = await drawnAt(page, 1);
    assert.ok(near(landed, shown, 4), `it lands where the glass showed it (0.6 mm is 4 px here): ${shown} → ${landed}`);
  });

  await check("a tile dropped on another takes its cell, and the other makes room (HA-61)", async () => {
    const src = page.locator(S(`.glass .tile.hit[data-index="0"]`));
    const name = (await src.getAttribute("aria-label")).split(",")[0];
    const from = await src.boundingBox();
    const to = await page.locator(S(`.glass .tile.hit[data-index="2"]`)).boundingBox();
    const was = await drawnAt(page, 2);
    await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
    await page.mouse.down();
    for (let k = 1; k <= 16; k++) { await page.mouse.move(from.x + ((to.x + to.width / 2 - from.x) * k) / 16, from.y + ((to.y + to.height / 2 - from.y) * k) / 16); await frame(); }
    await settle();
    await page.waitForTimeout(300);
    const gh = await ghost(page);
    assert.ok(gh?.img, "the tile's own picture follows the pointer");
    await page.screenshot({ path: join(OUT, "dnd-drag-tile.png") });
    await page.mouse.up();
    await page.waitForTimeout(800);
    const moved = (await order()).find(([, l]) => l.startsWith(`${name},`));
    assert.ok(moved, `${name} is on the glass`);
    assert.ok(near(await drawnAt(page, moved[0]), was, 4), `${name} took the cell of the tile it was dropped on`);
  });

  await check("a tile picked up by keyboard shows its places, and arrows step it into a free cell or trade (HA-50)", async () => {
    await page.mouse.move(5, 5);
    await settle();
    const t = page.locator(S(`.glass .tile.hit[data-index="1"]`));
    const name = (await t.getAttribute("aria-label")).split(",")[0];
    await t.focus();
    if ((await t.getAttribute("aria-pressed")) === "true") await page.keyboard.press("Escape"); // put down: Enter picks up
    await settle();
    const before = await pixels();
    await page.keyboard.press("Enter");
    await settle();
    assert.notEqual(await pixels(), before, "the renderer shows the places");
    await page.screenshot({ path: join(OUT, "dnd-keyboard.png") });
    const free = await page.locator(S(".glass button.cell")).count();
    const from = await t.boundingBox();
    let moved = false;
    for (const key of ["ArrowDown", "ArrowRight", "ArrowLeft", "ArrowUp"]) {
      await page.keyboard.press(key);
      await page.waitForTimeout(400);
      const now = await page.locator(S(".glass .tile.hit")).evaluateAll((els, n) => {
        const el = els.find((e) => e.getAttribute("aria-label").startsWith(`${n},`));
        const r = el?.getBoundingClientRect();
        return r ? { x: r.x, y: r.y } : null;
      }, name);
      if (now && (Math.abs(now.x - from.x) > 2 || Math.abs(now.y - from.y) > 2)) { moved = true; break; }
    }
    assert.ok(moved, `${name} steps into a free cell, or trades with its neighbour (${free} free)`);
    await page.keyboard.press("Escape");
  });

  // A tile larger than a cell moved onto cells it covers itself (HA-61): stress30's first 2x2 on the 7" (4 columns).
  const big = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await big.goto(`http://127.0.0.1:${server.address().port}/?design=stress30`);
  await big.locator(S(".glass .tile.hit")).first().waitFor({ timeout: 60000 });
  await big.waitForTimeout(1500);
  await check("a 2x2 tile dragged one column over lands there, on cells it covered itself (HA-61)", async () => {
    const labels = await big.evaluate(() => [...document.querySelector("lumilang-displays").shadowRoot.querySelectorAll(".glass .tile.hit")].map((t) => [Number(t.dataset.index), t.getAttribute("aria-label")]));
    const [index] = labels.find(([, l]) => /2×2 tile/.test(l)) ?? [];
    assert.ok(index != null, "a 2×2 tile on screen 1");
    const box = await big.locator(S(`.glass .tile.hit[data-index="${index}"]`)).boundingBox();
    const before = await drawnAt(big, index);
    const col = box.width / 2 + 4; // a cell and its gap, near enough: half the 2×2's width
    const start = [box.x + box.width / 4, box.y + box.height / 4];
    await big.mouse.move(...start);
    await big.mouse.down();
    for (let k = 1; k <= 12; k++) { await big.mouse.move(start[0] + (col * k) / 12, start[1]); await big.evaluate(() => new Promise((ok) => requestAnimationFrame(() => ok()))); }
    await big.waitForTimeout(400);
    await big.screenshot({ path: join(OUT, "dnd-oversized.png") });
    await big.mouse.up();
    await big.waitForTimeout(900);
    const name = labels.find(([i]) => i === index)[1].split(",")[0];
    const now = await big.evaluate((n) => [...document.querySelector("lumilang-displays").shadowRoot.querySelectorAll(".glass .tile.hit")].find((t) => t.getAttribute("aria-label").startsWith(`${n},`))?.dataset.index, name);
    const after = await drawnAt(big, Number(now));
    assert.ok(after && after[0] > before[0] + before[2] / 4 && Math.abs(after[1] - before[1]) < 4, `${name} moved one column right: ${before} → ${after}`);
  });

  // Across pages: the "pages" design (3, 0, 12 and 1 tiles).
  const pg = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await pg.goto(`http://127.0.0.1:${server.address().port}/?design=pages`);
  await pg.locator(S(".glass .tile.hit")).first().waitFor({ timeout: 60000 });
  await pg.waitForTimeout(1200);
  const shown = () => pg.evaluate(() => [...document.querySelector("lumilang-displays").shadowRoot.querySelectorAll(".glass .tile.hit")]
    .map((t) => { const r = t.getBoundingClientRect(); return { y: Math.round(r.top), x: Math.round(r.left), label: t.getAttribute("aria-label") }; })
    .sort((a, b) => a.y - b.y || a.x - b.x).map((t) => t.label));
  const nameOf = (label) => label.split(",")[0];
  const settled = async () => { await pg.evaluate(() => new Promise((ok) => requestAnimationFrame(() => ok()))); await pg.waitForTimeout(500); };

  /** Where the glass is (HA-60): the design page and screen it shows, from the editor's own attributes. */
  const at = (p = pg) => p.evaluate(() => { const c = document.querySelector("lumilang-displays").shadowRoot.querySelector("section.center"); return [Number(c.dataset.page), Number(c.dataset.sub)]; });
  /** The glass turned until it shows design page `page`'s first screen, by Page Up / Page Down on it. */
  const goTo = async (page, p = pg) => {
    for (let k = 0; k < 40; k++) {
      const [now, sub] = await at(p);
      if (now === page && sub === 0) return;
      await p.locator(S("section.center")).press(now > page || (now === page && sub > 0) ? "PageUp" : "PageDown");
      await p.waitForTimeout(60);
    }
    throw new Error(`the glass never showed page ${page + 1}`);
  };
  /** A mouse drag from `from` to the glass's right edge (or the page key beside it, `key`), held there `ms`, then into the glass's middle and dropped. */
  const viaEdge = async (p, from, ms, shot, key) => {
    const g = await p.locator(S(".glass")).boundingBox();
    const k = key && await p.locator(S(".page-key.on")).boundingBox();
    const edge = k ? [k.x + k.width / 2, k.y + k.height / 2] : [g.x + g.width - 6, g.y + g.height / 2], mid = [g.x + g.width / 2, g.y + g.height / 2];
    await p.mouse.move(from[0], from[1]);
    await p.mouse.down();
    for (let k = 1; k <= 16; k++) { await p.mouse.move(from[0] + ((edge[0] - from[0]) * k) / 16, from[1] + ((edge[1] - from[1]) * k) / 16); await p.waitForTimeout(16); }
    await p.waitForTimeout(ms);
    if (shot) await p.screenshot({ path: join(OUT, shot) });
    for (let k = 1; k <= 8; k++) { await p.mouse.move(edge[0] + ((mid[0] - edge[0]) * k) / 8, edge[1]); await p.waitForTimeout(16); }
    await p.waitForTimeout(150);
    await p.mouse.up();
  };

  await check("a tile held at the glass's right edge turns the page under it, and dropped there moves to that page; one undo puts it back (HA-60)", async () => {
    const before = await shown();
    const src = pg.locator(S('.glass .tile.hit[data-index="0"]'));
    const name = nameOf(await src.getAttribute("aria-label"));
    const from = await src.boundingBox();
    // Page 1 to the empty page 2 (500 ms), then on to page 3 (700 more).
    await viaEdge(pg, [from.x + from.width / 2, from.y + from.height / 2], 1400, "dnd-edge.png");
    await settled();
    assert.equal((await at())[0], 2, "the glass turned to page 3");
    assert.ok((await shown()).some((l) => nameOf(l) === name), `the editor shows ${name} on page 3`);
    await pg.locator(S('button[aria-label="Undo"]')).click();
    await goTo(0);
    await settled();
    assert.deepEqual(await shown(), before, "one undo step");
  });

  await check("a tile held at the page key beside the glass turns the page as at the edge (HA-60)", async () => {
    await goTo(0);
    await settled();
    const from = await pg.locator(S('.glass .tile.hit[data-index="0"]')).boundingBox();
    await viaEdge(pg, [from.x + from.width / 2, from.y + from.height / 2], 1400, null, true);
    await settled();
    assert.equal((await at())[0], 2, "the glass turned to page 3");
    await pg.locator(S('button[aria-label="Undo"]')).click();
    await goTo(0);
    await settled();
  });

  await check("after a move across pages the canvas is what the compiler lays out for the saved design: order, sizes, page split", async () => {
    const t = pg.locator(S('.glass .tile.hit[data-index="1"]'));
    await t.focus();
    await pg.keyboard.press("Enter");
    await pg.keyboard.press("PageDown"); // onto the empty page 2
    await settled();
    await pg.locator(S(".savebar .btn:not(.text)")).click();
    await settled();
    for (const at of [0, 1]) {
      await goTo(at);
      await settled();
      const want = await pg.evaluate(async (at) => {
        const api = window.__api, d = await api.getDesign("pages");
        const c = await api.compile(d, d.board, {});
        const first = d.pages.slice(0, at).reduce((n, p) => n + p.tiles.length, 0);
        const laid = c.layout.find((l) => l.tiles.some((x) => x.index >= first && x.index < first + d.pages[at].tiles.length));
        return [...laid.tiles].sort((a, b) => a.row - b.row || a.col - b.col).map((x) => [x.index + 1, x.size.replace("x", "×")]);
      }, at);
      const got = (await shown()).map((l) => [Number(/position (\d+)/.exec(l)[1]), /, ([12]×[12]) tile/.exec(l)[1]]);
      assert.deepEqual(got, want, `page ${at + 1}`);
    }
  });

  // HA-3: a 2.4" glass holds two tiles a screen; panel_look fills its last one, so the trailing new page is there.
  const small = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await small.goto(`http://127.0.0.1:${server.address().port}/?design=panel_look`);
  await small.locator(S(".glass .tile.hit")).first().waitFor({ timeout: 60000 });
  await small.waitForTimeout(1200);
  await check("a device held at the glass's edge turns to the new page after the last, and dropped there starts a page holding it (HA-3, HA-60)", async () => {
    const pages = await small.evaluate(() => window.__api.getDesign("panel_look").then((d) => d.pages.length));
    // The last screen: on to the new page after it, and one back.
    for (let k = 0; k < 40 && (await at(small))[0] < pages; k++) await small.locator(S("section.center")).press("PageDown");
    await small.locator(S("section.center")).press("PageUp");
    await small.waitForTimeout(300);
    const row = await small.locator(S(`[role="listitem"]`)).filter({ hasText: "Coffee machine" }).first().boundingBox();
    await viaEdge(small, [row.x + row.width / 2, row.y + row.height / 2], 1300, "dnd-trailing.png");
    await small.waitForTimeout(600);
    assert.equal((await at(small))[0], pages, "the editor shows the page the drop made");
    assert.match(await small.locator(S(".glass .tile.hit")).first().getAttribute("aria-label"), /Coffee machine/);
  });

  // A warning's note comes with an answer and leaves by itself: a glass that moved for it would move under a finger.
  // On a phone too, where a long sentence must not make the note reach up over the glass's area.
  for (const [width, height] of [[1440, 900], [360, 740]]) {
    const warned = await browser.newPage({ viewport: { width, height } });
    await warned.goto(`http://127.0.0.1:${server.address().port}/?store=1`);
    await warned.locator(S(".hero .acts .btn.big")).first().waitFor({ timeout: 60000 });
    const made = await warned.evaluate(async () => {
      const d = await window.__api.createDesign({ name: "Warned", board: "esp32_8048s070c" });
      await window.__api.updateDesign(d.id, d.rev, { ...d, pages: [{ tiles: [{ entity: "light.gone_from_the_upstairs_guest_bathroom_ceiling" }] }] });
      return d.id;
    });
    await warned.goto(`http://127.0.0.1:${server.address().port}/?store=1&path=${encodeURIComponent(`/design/${made}`)}`);
    await check(`a new warning's note neither moves nor covers the glass, ${width} px wide`, async () => {
      await warned.locator(S(".glass .tile.hit")).first().waitFor({ timeout: 60000 });
      await warned.locator(S(".alert.fresh")).waitFor();
      const shown = await warned.locator(S(".glass")).boundingBox();
      const note = await warned.locator(S(".alert.fresh")).boundingBox(), stage = await warned.locator(S(".stage")).boundingBox();
      await warned.screenshot({ path: join(OUT, `dnd-warning-${width}.png`) });
      assert.ok(note.y >= stage.y + stage.height - 1, `the note starts at ${note.y}, over the glass's area, which ends at ${stage.y + stage.height}`);
      assert.ok(note.height <= 80, `the note is ${note.height} px high: more than two lines of it`);
      await warned.locator(S(".alert.fresh .icb")).click();
      await warned.locator(S(".alert.fresh")).waitFor({ state: "detached" });
      assert.deepEqual(await warned.locator(S(".glass")).boundingBox(), shown);
    });
    await warned.close();
  }
} finally {
  await browser.close();
  server.close();
}
for (const [n, r] of checks) console.log(`${r === "ok" ? "ok  " : "FAIL"} ${n}${r === "ok" ? "" : `: ${r}`}`);
if (checks.some(([, r]) => r !== "ok")) process.exit(1);
