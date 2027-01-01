/* @req HA-7 @req HA-3 @req HA-4 */
/* Every layout's edge cases on every board class, in headless Chromium on the pinned renderer, moved through by touch on
 * the glass (CDP, perf/touchkit.mjs): pages are turned by the panel's edge swipe, scrollers by a finger's drag, tiles
 * opened by a tap. After every turn the page the glass
 * draws (the renderer's own tree) must be the page the editor shows, and stay so: the editor never sends a page back.
 * Devices are added from the palette; a page starts on the new page after the last (HA-3, HA-60): building is the editor's; moving
 * through it is the glass's. Writes perf/out/edges.json and edges.md (the matrix: supported, n/a with why, or broken
 * with what was seen) and screenshots perf/out/edges-<board>-<layout>.png; exits 1 on anything broken.
 *
 *   node perf/edges.mjs [--bundle <dir>] [--only <board>] [--layout <layout>]   (after `vite build --config perf/vite.config.ts`)
 *   node perf/edges.mjs --merge      (the matrix of the boards' runs, each written to perf/out/edges-<board>.json) */
import { createServer } from "node:http";
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import { chromium } from "playwright-core";
import { touchkit } from "./touchkit.mjs";

const HERE = new URL(".", import.meta.url).pathname;
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const BUNDLE = arg("bundle", join(HERE, "bundle"));
const OUT = join(HERE, "out");
// The board classes: the 3.5" (the default), the 7", a round face, and the narrowest rectangle (one column).
const BOARDS = { dlc35010r: '3.5"', esp32_8048s070c: '7"', gc9a01: "round", esp32_2432s024: '2.4" (one column)' };
// The layouts the editor offers (HA-58: one tile at a time is withdrawn; a round glass still shows the grid that way).
const LAYOUTS = ["grid", "scroll", "carousel", "hero", "list", "split", "sections", "bedside"];
const boards = Object.keys(BOARDS).filter((b) => !arg("only") || b === arg("only"));
const layouts = LAYOUTS.filter((l) => !arg("layout") || l === arg("layout"));
export const CASES = {
  first: "first tile on an empty design",
  row: "a tile that starts a new row",
  overflow: "a tile that overflows to a new page, swiped to",
  note: "a new warning's note, coming and going, leaves the glass where it is (HA-13)",
  add_page: "the new page after the last, swiped to and back",
  drag_turn: "a sideways drag inside the glass turns the screen (UI-98)",
  empty: "an empty page",
  remove_last: "removing the last tile of a page",
  resize: "resizing 1x1 → 2x1 → 2x2",
  drag_page: "dragging a tile to another page (HA-3/HA-4)",
  switch: "switching layout and back",
  budget: "a page past the widget pool and node budget",
  fallback: "round/narrow fallback",
  many: "many pages: dots or the count",
  scroll_drag: "a finger's drag scrolls a scroller",
  try_it: "Try it: swipe, follow, tap",
};

const TYPES = { ".html": "text/html", ".js": "text/javascript", ".wasm": "application/wasm", ".json": "application/json" };
const server = createServer((req, res) => {
  const url = decodeURIComponent(new URL(req.url, "http://x").pathname);
  const file = url.startsWith("/bundle/") ? join(BUNDLE, normalize(url.slice(8))) : join(HERE, "dist", normalize(url === "/" ? "index.html" : url.slice(1)));
  if (!existsSync(file)) return res.writeHead(404).end();
  res.writeHead(200, { "content-type": TYPES[extname(file)] ?? "application/octet-stream" }).end(readFileSync(file));
});
await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
const ORIGIN = `http://127.0.0.1:${server.address().port}`;
mkdirSync(OUT, { recursive: true });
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
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));

/** What the editor and the glass show now: the editor's screen and its tiles, the renderer's own tiles, where it is. */
const state = (page) => page.evaluate(() => {
  const root = document.querySelector("lumilang-displays").shadowRoot;
  const c = root.querySelector(".glass canvas.render");
  const panel = c?._meter ?? c?._panel;
  const tree = panel?.tree?.() ?? [];
  const center = root.querySelector("section.center");
  const hits = [...root.querySelectorAll(".glass .tile.hit")].map((t) => {
    const b = t.getBoundingClientRect();
    return { i: Number(t.dataset.index), label: t.getAttribute("aria-label") ?? "", sel: t.getAttribute("aria-pressed") === "true", x: b.x, y: b.y, w: b.width, h: b.height };
  });
  return {
    screen: Number(center?.dataset.screen ?? -9),
    tiles: (center?.dataset.tiles ?? "").split(",").filter(Boolean).map(Number).sort((a, b) => a - b),
    glass: [...new Set(tree.map((n) => /^t(\d+)$/.exec(n.name ?? "")?.[1]).filter(Boolean).map(Number))].sort((a, b) => a - b),
    texts: tree.map((n) => n.text).filter(Boolean),
    dots: tree.filter((n) => /^dot\d+$/.test(n.name ?? "")).length,
    dotsRow: tree.some((n) => n.name === "dots"),
    hits,
    // Where the editor's glass is (HA-60: no tabs): the design page and its screen, how many pages and screens.
    page: Number(center?.dataset.page ?? -1),
    sub: Number(center?.dataset.sub ?? 0),
    pages: Number(center?.dataset.pages ?? 0),
    screens: Number(center?.dataset.screens ?? 0),
    total: Number(/position \d+ of (\d+)/.exec(hits[0]?.label ?? "")?.[1] ?? 0),
    alert: root.querySelector('[role="alert"], .alert.err')?.textContent ?? null,
    caption: root.querySelector(".pager-note")?.textContent ?? "",
  };
});
/** The editor's state once the glass has stopped changing. */
async function still(page, ms = 250) {
  let now = await state(page);
  for (let i = 0; i < 24; i++) {
    await wait(ms);
    const next = await state(page);
    if (JSON.stringify([next.screen, next.tiles, next.glass, next.hits.map((h) => [h.i, Math.round(h.x), Math.round(h.y)])]) === JSON.stringify([now.screen, now.tiles, now.glass, now.hits.map((h) => [h.i, Math.round(h.x), Math.round(h.y)])])) return next;
    now = next;
  }
  return now;
}
const glassBox = (page) => page.locator(S(".glass")).boundingBox();
/** The panel's edge swipe: in from the right edge is the document's `left` (the next page), from the left its `right`. */
async function swipe(t, page, to) {
  const b = await glassBox(page);
  const y = b.y + b.height / 2;
  const [from, end] = to === "next" ? [b.x + b.width - 2, b.x + b.width * 0.45] : [b.x + 2, b.x + b.width * 0.55];
  await t.swipe([from, y], [end, y]);
  return still(page);
}
/** Where the renderer drew node `name`, in page pixels. */
const nodeAt = (page, name) => page.evaluate((name) => {
  const c = document.querySelector("lumilang-displays").shadowRoot.querySelector(".glass canvas.render");
  const panel = c?._meter ?? c?._panel;
  const n = (panel?.tree?.() ?? []).find((x) => x.name === name);
  if (!n) return null;
  const r = c.getBoundingClientRect(), k = r.width / (c.width / (c._density ?? 1));
  return [r.left + (n.x + n.w / 2) * k, r.top + (n.y + n.h / 2) * k];
}, name);
/** A page turn by touch on the glass: the panel's edge swipe. */
async function turn(t, page, to) {
  const before = await state(page);
  return { before, after: await swipe(t, page, to), how: "edge swipe" };
}
/** A tap on a tile of Edit layout's glass selects it; one that lands while the glass is still redrawing is tapped again. */
async function select(t, page, hit) {
  for (let k = 0; k < 3; k++) {
    await t.tap([hit.x + hit.w / 2, hit.y + hit.h / 2]);
    for (let i = 0; i < 10; i++) { if (await page.locator(S(".glass .tile.hit.sel")).count()) return; await wait(100); }
  }
}
/** The glass draws the page the editor shows: the renderer's tiles are the editor's screen's. */
const agrees = (s) => JSON.stringify(s.glass) === JSON.stringify(s.tiles);
const why = (s) => `editor screen ${s.screen} tiles [${s.tiles}], glass tiles [${s.glass}]`;

async function open(path) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 860 }, hasTouch: true, deviceScaleFactor: 1 });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e.message ?? e)));
  await page.goto(`${ORIGIN}/?store=1${path ? `&path=${encodeURIComponent(path)}` : ""}`);
  return { context, page, errors, t: await touchkit(page) };
}
/** A new design on `board` from the board picker, in `layout`, with no tile. */
async function fresh(board, layout) {
  const o = await open();
  const { page } = o;
  await page.locator(S(".hero .acts .btn.big")).filter({ hasText: /^Add a design$/ }).click();
  await page.locator(S(`[data-board="${board}"]`)).click();
  await page.locator(S("#df-name")).fill(`Edges ${board} ${layout}`);
  // No empty-design exit on the display step any more (HA-57): Next, Skip the layout, then Finish with no widgets.
  await page.locator(S(".dlg footer .btn")).filter({ hasText: /^Next$/ }).click();
  await page.locator(S(".dlg footer .btn")).filter({ hasText: /^Skip$/ }).click();
  await page.locator(S(".dlg footer .btn")).filter({ hasText: /^Finish$/ }).click();
  await page.locator(S(".prow[data-entity]")).first().waitFor({ timeout: 60000 });
  await page.locator(S(".filters button")).nth(2).click();
  while (await page.locator(S(".grp button[aria-expanded=false]")).count()) await page.locator(S(".grp button[aria-expanded=false]")).first().click();
  if (layout !== "grid") await (await layoutSelect(page)).selectOption(layout);
  await wait(300);
  return o;
}
/** One more device from the palette, onto the page shown; the editor's tile count says when it is in. */
async function add(page, entity) {
  const n = (await state(page)).total;
  await page.locator(S(`.prow[data-entity="${entity}"]`)).click();
  for (let i = 0; i < 40 && (await state(page)).total <= n; i++) await wait(100);
  return still(page);
}
/** A design made through the store (this context's localStorage), opened in the editor: for many tiles at once. */
async function stored(board, layout, pages) {
  const o = await open();
  const id = await o.page.evaluate(async ({ board, layout, pages }) => {
    const api = window.__api;
    const d = await api.createDesign({ name: `Edges ${board} ${layout}`, board });
    await api.updateDesign(d.id, d.rev, { ...d, ...(layout === "grid" ? {} : { layout }), pages });
    return d.id;
  }, { board, layout, pages });
  await o.page.goto(`${ORIGIN}/?store=1&path=${encodeURIComponent(`/design/${id}`)}`);
  await o.page.locator(S(".glass canvas.render")).first().waitFor({ timeout: 60000 });
  await wait(1500);
  return o;
}
const tiles = (...ids) => ids.map((entity) => ({ entity }));

// Broken and known, with why, until fixed: reported in the matrix, not failing the run. Nothing is, today.
const KNOWN = () => null;
const matrix = {}; // board -> layout -> case -> [status, note]
const record = (board, layout, k, status, note) => { ((matrix[board] ??= {})[layout] ??= {})[k] = [status, note]; console.log(`${status.padEnd(9)} ${BOARDS[board]} ${layout} · ${CASES[k]}: ${note}`); };
const ok = (b, l, k, note) => record(b, l, k, "supported", note);
const na = (b, l, k, note) => record(b, l, k, "n/a", note);
const broken = (b, l, k, note) => record(b, l, k, "broken", note);

/** Runs one case; an exception is its breakage. */
async function attempt(board, layout, k, fn) {
  try { await fn(); } catch (e) { broken(board, layout, k, String(e.message ?? e).split("\n")[0]); }
}

for (const board of process.argv.includes("--merge") ? [] : boards) {
  for (const layout of layouts) {
    // ---- built from an empty design through the palette ------------------------------------------------------
    const o = await fresh(board, layout);
    const { page, t } = o;
    const shown = (await (await layoutSelect(page)).evaluate((s) => s.selectedOptions[0]?.textContent ?? ""));
    await attempt(board, layout, "fallback", async () => {
      await add(page, "light.kitchen_ceiling");
      await page.locator(S(".checks")).click();
      const said = await page.locator(S(".findings")).textContent().catch(() => "");
      await page.locator(S(".checks")).click();
      const lost = /not on this (board|panel)/.test(shown);
      if (!lost) return na(board, layout, "fallback", "shown as chosen");
      if (!/needs (touch|a rectangular (glass|screen)|a wider (glass|screen))/.test(said)) throw new Error(`the option says "${shown}" but no finding says why (${said})`);
      ok(board, layout, "fallback", `option "${shown}"; ${said.match(/[^.]*needs[^.]*\./)?.[0] ?? said}`);
    });
    await attempt(board, layout, "first", async () => {
      const s = await still(page);
      if (s.total !== 1 || s.hits.length !== 1) throw new Error(`${s.hits.length} tiles on the glass, ${s.total} in the design`);
      if (!agrees(s)) throw new Error(why(s));
      ok(board, layout, "first", `drawn on screen ${s.screen + 1}, one page`);
    });
    // A new row: tiles added until one sits below the first on the same screen.
    await attempt(board, layout, "row", async () => {
      for (let n = 0; n < 6; n++) {
        const s = await add(page, "switch.coffee");
        // Below the first row: below tile 1, or on a split page below tile 2 (the first holds the left of every row).
        const first = s.hits.find((h) => h.i === (layout === "split" && s.hits.some((x) => x.i === 1) && board !== "esp32_2432s024" ? 1 : 0));
        const low = s.hits.find((h) => first && h.i > first.i && h.y > first.y + first.h / 2);
        if (s.screen !== 0) return na(board, layout, "row", `tile ${s.total} went to screen ${s.screen + 1}: ${layout === "focus" || board === "gc9a01" ? "one tile a screen" : "a screen of one row"}`);
        if (low) return ok(board, layout, "row", `tile ${low.i + 1} starts row 2 of screen 1`);
        if (s.hits.length < s.total && !s.hits.some((h) => h.i === s.total - 1)) return ok(board, layout, "row", `tile ${s.total} scrolls into a further row (${s.hits.length} in view)`);
      }
      if (layout === "carousel") return na(board, layout, "row", "one line: every tile beside the last");
      throw new Error("no tile went below the first");
    });
    // Overflow: devices added until the page goes on to another screen, which the glass then turns to.
    await attempt(board, layout, "overflow", async () => {
      let s = await still(page);
      // The room for the glass, not the glass: with a second screen the page keys come, and the glass itself gets smaller for them.
      const room = () => page.locator(S(".stage")).boundingBox();
      let was = await room();
      for (let n = 0; n < 40 && s.screens < 2 && s.screen === 0; n++) { was = await room(); s = await add(page, "switch.coffee"); }
      if (s.screens < 2) throw new Error(`${s.total} tiles and no continuation`);
      // The note goes by itself after 8 s: a glass that moves then takes the tile from under a finger about to press it.
      await attempt(board, layout, "note", async () => {
        const note = page.locator(S(".alert.fresh")), close = note.getByRole("button", { name: "Close" });
        if (!(await note.count())) return na(board, layout, "note", "no new warning here");
        const came = await room(), before = await glassBox(page);
        if (was.y !== came.y || was.height !== came.height) throw new Error(`the room for the glass went from ${was.height} to ${came.height} px as the note came`);
        await close.click({ timeout: 2000 }).catch(() => {}); // gone by itself meanwhile: the same thing
        await note.waitFor({ state: "detached" });
        const after = await glassBox(page);
        if (before.y !== after.y || before.height !== after.height) throw new Error(`the glass moved from ${before.y} to ${after.y} px as the note went`);
        ok(board, layout, "note", "the note came and went, the glass stayed");
      });
      const back = s.screen;
      if (back !== 0) { const r = await turn(t, page, "prev"); s = r.after; }
      const total = s.total, first = s.tiles;
      const { after, how } = await turn(t, page, "next");
      if (after.screen !== 1 || after.sub !== 1) throw new Error(`after a ${how} the editor shows screen ${after.screen + 1}`);
      if (!agrees(after) || JSON.stringify(after.tiles) === JSON.stringify(first)) throw new Error(`${how}: ${why(after)}`);
      await wait(1200);
      const held = await state(page);
      if (held.screen !== 1 || !agrees(held)) throw new Error(`the glass did not stay on screen 2: ${why(held)}`);
      const r = await turn(t, page, "prev");
      if (r.after.screen !== 0 || !agrees(r.after)) throw new Error(`turning back: ${why(r.after)}`);
      ok(board, layout, "overflow", `tile ${total} opened screen 2; ${how} there and back, the glass and the editor agree`);
    });
    await page.screenshot({ path: join(OUT, `edges-${board}-${layout}-built.png`) });
    // A sideways drag inside the glass (UI-98), in its header band where no control is: the next screen, and back.
    await attempt(board, layout, "drag_turn", async () => {
      let s = await still(page);
      for (let i = 0; i < 8 && s.screen !== 0; i++) s = (await turn(t, page, "prev")).after;
      // A row where no control or sideways scroller owns the press at `fx` (UI-98), outside the edge strips; null: none.
      const rowFree = (fx) => page.evaluate((fx) => {
        const c = document.querySelector("lumilang-displays").shadowRoot.querySelector(".glass canvas.render");
        const p = c?._meter ?? c?._panel, nodes = p?.tree?.() ?? [], w = c.width / (c._density ?? 1), h = c.height / (c._density ?? 1);
        const owns = (x, y) => nodes.some((n) => x >= n.x && x < n.x + n.w && y >= n.y && y < n.y + n.h && (n.gesture === "exclude" || ((n.depth ?? 1) > 0 && n.type !== "label" && /x/.test(n.scroll ?? ""))));
        // A press on a round glass's ring (outside the inscribed square) is the edge swipe's, not a page drag's (gesture.ts edgeAt).
        const round = document.querySelector("lumilang-displays").shadowRoot.querySelector(".glass.round") != null;
        const ring = (x, y) => round && (x - 0.5) ** 2 + (y - 0.5) ** 2 >= 0.125;
        for (let f = 0.15; f < 0.9; f += 0.05) if (!owns(w * fx, h * f) && !ring(fx, f)) return f;
        return null;
      }, fx);
      const b = await glassBox(page);
      const fy = await rowFree(0.7);
      if (fy == null) return na(board, layout, "drag_turn", "every row is a control's or a sideways scroller's: it keeps the drag, the edge swipe turns");
      await t.swipe([b.x + b.width * 0.7, b.y + b.height * fy], [b.x + b.width * 0.15, b.y + b.height * fy]);
      const next = await still(page);
      // On to screen 2, or (one screen) to the new page after it.
      const to = s.screens > 1 ? next.screen === 1 : next.page === next.pages;
      if (!to || !agrees(next)) throw new Error(`a drag from 70 % to 15 % of the glass: ${why(next)}`);
      const by = (await rowFree(0.3)) ?? 0.5, bb = await glassBox(page); // the glass may sit elsewhere on another screen
      await t.swipe([bb.x + bb.width * 0.3, bb.y + bb.height * by], [bb.x + bb.width * 0.85, bb.y + bb.height * by]);
      const back = await still(page);
      if (back.screen !== 0 || !agrees(back)) throw new Error(`and back: ${why(back)}`);
      ok(board, layout, "drag_turn", `a sideways drag inside the glass turned to ${s.screens > 1 ? "screen 2" : "the new page"} and back`);
    });
    // The new page after the last (HA-3, HA-60): the glass turns onto it from the last screen, empty, a "+" to start it.
    await attempt(board, layout, "add_page", async () => {
      let s = await still(page);
      for (let i = 0; i < 12 && s.page < s.pages; i++) s = (await turn(t, page, "next")).after;
      if (s.page !== s.pages) throw new Error(`the glass never reached the new page: ${why(s)}`);
      const r = await turn(t, page, "prev");
      if (r.after.page !== s.pages - 1 || !agrees(r.after)) throw new Error(`${r.how} back from the new page: ${why(r.after)}`);
      const f = await turn(t, page, "next");
      if (f.after.page !== s.pages || f.after.glass.length) throw new Error(`${f.how} onto the new page: ${why(f.after)}`);
      ok(board, layout, "add_page", `the new page after page ${s.pages}; ${r.how} back and forth`);
      s = f.after;
      // Edit layout draws its "+" where the panel shows the empty text (marks.ts).
      const cells = await page.locator(S(".glass button.cell")).count();
      if (s.glass.length || !cells) broken(board, layout, "empty", `${s.glass.length} tiles and ${cells} "+" on the new page`);
      else ok(board, layout, "empty", `the new page is the editor's own: no tile, a "+" to start it, the hint "${s.caption}"`);
    });
    // The last tile of a page removed: the page stays, empty.
    await attempt(board, layout, "remove_last", async () => {
      let s = await add(page, "light.hall");
      const mine = s.hits.find((h) => h.i === s.total - 1);
      if (!mine) throw new Error(`the added tile is not on the glass: ${why(s)}`);
      await select(t, page, mine);
      await page.locator(S(".glass .tile.hit.sel")).waitFor({ timeout: 5000 });
      const pages = s.pages;
      await page.locator(S("button")).filter({ hasText: /^Remove tile$/ }).click();
      s = await still(page);
      const left = s.pages;
      if (left !== pages) throw new Error(`${pages} pages before, ${left} after`);
      if (s.glass.length || !(await page.locator(S(".glass button.cell")).count())) throw new Error(`the page is not shown empty: ${why(s)}`);
      ok(board, layout, "remove_last", "the page stays, empty, its \"+\" back on the glass");
    });
    // A tile dragged (long-press) from page 1 and held at the glass's right edge: the page turns under it, and it lands there.
    await attempt(board, layout, "drag_page", async () => {
      let s = await still(page);
      for (let i = 0; i < 8 && s.screen !== 0; i++) s = (await turn(t, page, "prev")).after;
      if (s.screen !== 0) throw new Error(`could not swipe back to screen 1 (${s.screen + 1})`);
      const src = s.hits.find((h) => h.i === 0);
      const name = src.label.split(",")[0];
      const g = await glassBox(page), y = g.y + g.height / 2;
      // Dropped right of the middle: after what is there.
      // A drop is aimed by the dragged tile's first cell, not the finger (HA-61: it lands where it is drawn): a bigger tile
      // is picked up by its first cell's middle, or the finger and what it aims at are half a tile apart.
      const [, cols = 1, rows = 1] = /(\d)×(\d) tile/.exec(src.label)?.map(Number) ?? [];
      await t.dragVia([src.x + src.w / cols / 2, src.y + src.h / rows / 2], [g.x + g.width - 4, y], [g.x + g.width * 0.75, y], {
        pause: 700, started: () => page.locator(S(".ghost, .ghost-tile")).count(), turned: async () => (await state(page)).screen !== 0,
      });
      s = await still(page);
      // It left the first place: on the screen the glass turned to, or wherever that place reflows to (a hero's first
      // tile gone, the rest may fit one screen), and the glass shows it.
      const mine = s.hits.find((h) => h.label.startsWith(`${name},`));
      if (!mine || /position 1 of/.test(mine.label) || !agrees(s)) throw new Error(`${name} held at the right edge: the glass shows screen ${s.screen + 1}, ${mine ? `with it at ${mine.label}` : "without it"} (${why(s)})`);
      ok(board, layout, "drag_page", `${name} held at the right edge turned the glass and landed there (${mine.label.split(", ").at(-1)})`);
    });
    // Resizing: a 1x1 tile on screen 1, by its grip, to 2x1 and then 2x2.
    await attempt(board, layout, "resize", async () => {
      let s = await still(page);
      for (let i = 0; i < 8 && s.screen !== 0; i++) s = (await turn(t, page, "prev")).after;
      const one = s.hits.find((h) => /1×1 tile/.test(h.label) && h.i > 0) ?? s.hits.find((h) => /1×1 tile/.test(h.label));
      if (!one) return na(board, layout, "resize", "no 1×1 tile on screen 1");
      await select(t, page, one);
      await page.locator(S(".glass .tile.hit.sel")).waitFor({ timeout: 5000 }).catch(async () => {
        const now = await state(page);
        throw new Error(`a tap on tile ${one.i + 1} at ${Math.round(one.x)},${Math.round(one.y)} selected nothing: now ${now.hits.map((h) => `${h.i}@${Math.round(h.x)},${Math.round(h.y)}`).join(" ")}`);
      });
      if (!(await page.locator(S(".glass .tile.hit.sel .handle")).count())) return na(board, layout, "resize", "no grip: this page offers only 1×1 (one column, or one tile a screen)");
      const screens = s.screens;
      const step = async (dx, dy) => {
        // A tile partly out of its strip has no grip (a carousel card made as wide as the strip).
        if (!(await page.locator(S(".glass .tile.hit.sel .handle")).count())) return "(no grip: partly out of view)";
        const g = await page.locator(S(".glass .tile.hit.sel .handle")).boundingBox();
        if (!g) return null;
        await t.drag([g.x + g.width / 2, g.y + g.height / 2], [g.x + g.width / 2 + dx, g.y + g.height / 2 + dy], { hold: 0, steps: 14 });
        await still(page);
        return page.evaluate((i) => document.querySelector("lumilang-displays").shadowRoot.querySelector(`.glass .tile.hit[data-index="${i}"]`)?.getAttribute("aria-label") ?? "(left this screen)", one.i);
      };
      const wide = await step(one.w + 10, 0);
      const tall = await step(0, one.h + 10);
      const after = await still(page);
      const sizes = [wide, tall].map((l) => l?.match(/(\d×\d) tile/)?.[1] ?? l);
      if (!/2×1|2×2/.test(String(sizes[0]))) return na(board, layout, "resize", `the grip offers no wider size here (${sizes[0]})`);
      ok(board, layout, "resize", `1×1 → ${sizes.join(" → ")}; ${screens} → ${after.screens} screens${tall === "(left this screen)" ? ", the tile moved to the next screen" : ""}`);
    });
    // Switching the layout with every tile in place, and back: the same tiles, in the same order.
    await attempt(board, layout, "switch", async () => {
      const before = await still(page);
      const other = layout === "grid" ? "list" : "grid";
      await (await layoutSelect(page)).selectOption(other === "grid" ? "" : other);
      const mid = await still(page);
      await (await layoutSelect(page)).selectOption(layout === "grid" ? "" : layout);
      const after = await still(page);
      if (mid.total !== before.total || after.total !== before.total) throw new Error(`${before.total} tiles, ${mid.total} as ${other}, ${after.total} back`);
      if (JSON.stringify(after.tiles) !== JSON.stringify(before.tiles) || after.screens !== before.screens) throw new Error(`back as ${layout}: screen tiles [${before.tiles}] → [${after.tiles}], ${before.screens} → ${after.screens} screens`);
      ok(board, layout, "switch", `as ${other} and back: ${after.total} tiles, the same screens and order`);
    });
    await o.context.close();

    // ---- many tiles at once (a design made in the store) -------------------------------------------------------
    await attempt(board, layout, "many", async () => {
      const p = await stored(board, layout, [{ title: "Lots", tiles: tiles(...Array(40).fill("switch.coffee")) }]);
      let s = await still(p.page);
      // A finger's drag inside the screen (not from an edge) scrolls a scroller on the renderer, as on the panel.
      await attempt(board, layout, "scroll_drag", async () => {
        const kind = (await (await layoutSelect(p.page)).evaluate((x) => x.selectedOptions[0]?.textContent ?? ""));
        const scrolls = ["scroll", "list", "sections", "carousel"].includes(layout) && !/not on this (board|panel)/.test(kind);
        if (!scrolls) return na(board, layout, "scroll_drag", ["grid", "hero", "split", "focus", "bedside"].includes(layout) ? "pages, nothing scrolls" : `shown as another layout here (${kind})`);
        const b = await glassBox(p.page);
        const top = Math.min(...s.hits.map((h) => h.i));
        // Where the renderer drew the first tile in view: the glass's own word on whether it scrolled.
        const where = () => p.page.evaluate((name) => { const c = document.querySelector("lumilang-displays").shadowRoot.querySelector(".glass canvas.render"); const n = (c?._meter ?? c?._panel)?.tree?.().find((x) => x.name === name); return n ? [n.x, n.y] : null; }, `t${top}`);
        const moved = async () => { const w = await where(); return !w || Math.hypot(w[0] - at0[0], w[1] - at0[1]) > 20; };
        const at0 = await where();
        const [from, to] = layout === "carousel" ? [[b.x + b.width * 0.86, b.y + b.height * 0.55], [b.x + b.width * 0.06, b.y + b.height * 0.55]] : [[b.x + b.width / 2, b.y + b.height * 0.4], [b.x + b.width / 2, b.y + b.height * 0.02]]; // above a two-row tile's slider, which takes a drag
        await p.t.swipe(from, to);
        let after = await still(p.page, 300), again = "";
        // A drag that lands while the glass is still taking the integration's answer is drawn over by it: once more.
        if (!(await moved())) { await wait(1000); await p.t.swipe(from, to); after = await still(p.page, 300); again = " (on a second drag: the first landed while the glass was redrawn)"; }
        const now = Math.min(...after.hits.map((h) => h.i));
        if (!(await moved())) throw new Error(`tile ${top + 1} drawn where it was before the drag (${at0})`);
        if (after.screen !== s.screen) throw new Error(`the drag turned the page (${s.screen + 1} → ${after.screen + 1})`);
        ok(board, layout, "scroll_drag", `a ${layout === "carousel" ? "sideways" : "vertical"} drag moved the view (tile ${now + 1} first in it, was ${top + 1}); the page stayed${again}`);
        s = after;
      });
      const n = s.screens;
      const count = s.texts.find((x) => /^\d+ \/ \d+$/.test(x));
      const mark = count ? `the count "${count}"` : s.dots ? `${s.dots} dots, each a tap to its page` : s.dotsRow ? "dots (a document a page: drawn, not tapped)" : "no dots";
      const seen = new Set([s.screen]);
      for (let i = 0; i < Math.min(n, 10) && n > 1; i++) {
        const r = await turn(p.t, p.page, "next");
        if (!agrees(r.after)) throw new Error(`${r.how} to screen ${r.after.screen + 1}: ${why(r.after)}`);
        seen.add(r.after.screen);
        s = r.after;
      }
      if (n > 1 && seen.size < Math.min(n, 10)) throw new Error(`${n} screens, ${seen.size} reached by turning`);
      const later = s.texts.find((x) => /^\d+ \/ \d+$/.test(x));
      await p.page.screenshot({ path: join(OUT, `edges-${board}-${layout}-many.png`) });
      await p.context.close();
      ok(board, layout, "many", `40 tiles: ${n} screen${n > 1 ? "s" : ""}, ${mark}${later && later !== count ? ` (then "${later}")` : ""}; ${n > 10 ? "the first 10" : "every screen"} reached on the glass`);
    });
    await attempt(board, layout, "budget", async () => {
      const heavy = tiles(...Array(6).fill(["media_player.living_tv", "climate.kitchen", "light.kitchen_ceiling", "cover.shade", "fan.kitchen_hood", "alarm_control_panel.home"]).flat());
      const p = await stored(board, layout, [{ title: "Heavy", tiles: heavy }]);
      let s = await still(p.page);
      if (s.alert) throw new Error(`alert: ${s.alert}`);
      const n = s.screens;
      await p.page.locator(S(".checks")).click();
      const said = await p.page.locator(S(".findings")).textContent().catch(() => "");
      await p.page.locator(S(".checks")).click();
      for (let i = 1; i < Math.min(n, 6); i++) { // the first screens: each a document the panel must hold
        const r = await turn(p.t, p.page, "next");
        if (!agrees(r.after) || r.after.alert) throw new Error(`screen ${r.after.screen + 1}: ${why(r.after)} ${r.after.alert ?? ""}`);
      }
      await p.context.close();
      ok(board, layout, "budget", `36 heavy tiles cut into ${n} screen${n > 1 ? "s" : ""}${/holds about/.test(said) ? ` ("${said.match(/[^.]*holds about[^.]*\./)?.[0]}")` : ""}; the first ${Math.min(n, 6)} turned to and drawn, none refused`);
    });

    // ---- Try it: the glass's swipe goes to the session, the editor follows, a tap is named -----------------------
    await attempt(board, layout, "try_it", async () => {
      const p = await stored(board, layout, [{ title: "One", tiles: tiles(...Array(12).fill("light.kitchen_ceiling")) }, { title: "Two", tiles: tiles("switch.coffee", "light.hall") }]);
      await p.page.locator(S('button:has-text("Try it")')).click();
      await p.page.waitForFunction(() => document.querySelector("lumilang-displays").shadowRoot.querySelector(".glass canvas.render")?._panel?.tree?.().some((n) => /^t\d+$/.test(n.name ?? "")), null, { timeout: 30000 });
      let s = await still(p.page, 400);
      const tries = await p.page.evaluate(() => window.__tries);
      const start = s.screen;
      const r = await turn(p.t, p.page, "next");
      const emits = await p.page.evaluate(() => (window.__emits ?? []).filter((v) => v.startsWith("page.")));
      const again = await p.page.evaluate(() => window.__tries);
      s = r.after;
      if (s.screen === start) throw new Error(`a ${r.how} left the editor on screen ${start + 1} (emits ${emits})`);
      // The live panel keeps the screens it has left in its tree (drawn off screen), so Try it's glass holds the
      // editor's tiles among others; the picture changing is the other half of "follows".
      if (!s.tiles.length || !s.tiles.every((i) => s.glass.includes(i))) throw new Error(`${r.how}: ${why(s)}`);
      if (again !== tries) throw new Error(`the session started again (${tries} → ${again}): the editor answered the glass's page`);
      const tile = s.hits[0] ?? null;
      const at = tile ? [tile.x + tile.w / 2, tile.y + tile.h / 2] : await nodeAt(p.page, `t${s.tiles[0]}`);
      if (at) await p.t.tap(at);
      const said = await p.page.locator(S('.try-say, [role="dialog"] h2')).first().textContent({ timeout: 3000 }).catch(() => null);
      await p.page.screenshot({ path: join(OUT, `edges-${board}-${layout}-try.png`) });
      await p.context.close();
      ok(board, layout, "try_it", `${r.how} sent ${emits.join(", ")}; the editor follows to screen ${s.screen + 1} with no new session${said ? `; a tap: "${said}"` : ""}`);
    });
  }
}
await browser.close();
server.close();

// One run per board can go in parallel (--only); `--merge` writes the matrix of every board's run.
if (!process.argv.includes("--merge")) writeFileSync(join(OUT, `edges-${arg("only") ?? "all"}${arg("layout") ? `-${arg("layout")}` : ""}.json`), JSON.stringify(matrix, null, 1));
else for (const f of readdirSync(OUT).filter((f) => /^edges-.*\.json$/.test(f))) for (const [b, ls] of Object.entries(JSON.parse(readFileSync(join(OUT, f), "utf8")))) for (const [l, cs] of Object.entries(ls)) Object.assign((matrix[b] ??= {})[l] ??= {}, cs);
const mark = (c) => (!c ? "–" : c[0] === "supported" ? "✓" : c[0] === "n/a" ? "n/a" : "✗");
let md = "";
for (const layout of layouts) {
  md += `\n### ${layout}\n\n| Case | ${boards.map((b) => BOARDS[b]).join(" | ")} |\n|---|${boards.map(() => "---").join("|")}|\n`;
  for (const [k, name] of Object.entries(CASES)) md += `| ${name} | ${boards.map((b) => mark(matrix[b]?.[layout]?.[k])).join(" | ")} |\n`;
}
md += "\n### Notes\n\n";
for (const b of boards) for (const l of layouts) for (const [k, c] of Object.entries(matrix[b]?.[l] ?? {})) if (c[0] !== "supported") md += `- ${BOARDS[b]} ${l}, ${CASES[k]}: ${c[0]}, ${c[1]}${c[0] === "broken" && KNOWN(b, l, k) ? ` (known: ${KNOWN(b, l, k)})` : ""}\n`;
writeFileSync(join(OUT, "edges.md"), md);
const bad = Object.entries(matrix).flatMap(([b, ls]) => Object.entries(ls).flatMap(([l, cs]) => Object.entries(cs).filter(([k, c]) => c[0] === "broken" && !KNOWN(b, l, k)))).length;
console.log(`\n${bad} broken; matrix in perf/out/edges.md`);
process.exit(bad ? 1 : 0);
