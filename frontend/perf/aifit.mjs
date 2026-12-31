/* HA-185 in headless Chromium: the AI's line, its add buttons and its answer have room in every state, and the glass
 * does not move between them. For each screen size, each language and each state (the line, a draft waiting, an
 * answer being waited for, an error, a wish typed, no AI set up, and the glass tried, with an empty page too) it measures where the blocks stand and fails on
 * any two that overlap, on a button or message that is cut by its slot, on anything past the page, and on the glass
 * standing anywhere else than it stood with the line alone.
 *
 *   node perf/aifit.mjs [--bundle <dir>] [--lang en|de]      (both languages unless one is named; after `vite build --config perf/vite.config.ts`) */
import { createServer } from "node:http";
import { existsSync, readFileSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import { chromium } from "playwright-core";

const HERE = new URL(".", import.meta.url).pathname;
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const BUNDLE = arg("bundle", join(HERE, "bundle"));
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".wasm": "application/wasm", ".json": "application/json", ".css": "text/css" };
const server = createServer((req, res) => {
  const url = decodeURIComponent(new URL(req.url, "http://x").pathname);
  const file = url.startsWith("/bundle/") ? join(BUNDLE, normalize(url.slice(8))) : join(HERE, "dist", normalize(url === "/" ? "index.html" : url.slice(1)));
  if (!existsSync(file)) return res.writeHead(404).end();
  res.writeHead(200, { "content-type": TYPES[extname(file)] ?? "application/octet-stream" }).end(readFileSync(file));
});
await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
const base = `http://127.0.0.1:${server.address().port}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
const SIZES = [[1280, 860], [1280, 720], [1280, 640], [390, 844], [390, 640], [360, 640], [320, 640]];
// The least glass width (px, at rest) each screen may give: main's own width less what the AI strip may cost, so that the glass cannot shrink unnoticed again.
// Measured 2026-12-29 on this harness (the kitchen design, 480x320): 577.1 at 1280x860 and 1280x720, 478.4 at 1280x640, 331.1 at 390x844 and 390x640, 303.4 at 360x640.
// Since 2026-12-31 the page keys stand beside the glass of a design with more than one screen, which this one has (HA-60): 506.8 at 1280x860 and 1280x720, 435.6 at 1280x640.
const MIN_GLASS = { "1280x860": 500, "1280x720": 500, "1280x640": 430, "390x844": 245, "390x640": 245, "360x640": 215 };
// The sizes that give less while the warning about short answers stands (measured 2026-12-31: 473.1, 366.2, and in German 131.0).
const MIN_LOW = { ...MIN_GLASS, "1280x720": 465, "1280x640": 360, "320x640": 125 };
const STATES = ["line", "typed", "draft", "working", "error", "none", "try", "tryempty", "page", "tile", "low", "lowtyped", "lowdraft", "cut"]; // the last four: an AI that may give short answers only (HA-290)
const SAY = { en: { send: "Send", try: "Try it", page: "Add page", wish: "the coffee machine" }, de: { send: "Senden", try: "Ausprobieren", page: "Seite hinzufügen", wish: "die Kaffeemaschine" } };
const fails = [];
let measured = 0;
const rect = async (loc) => (await loc.count()) ? loc.first().boundingBox() : null;
const hit = (a, b) => a && b && a.x < b.x + b.width - 0.5 && b.x < a.x + a.width - 0.5 && a.y < b.y + b.height - 0.5 && b.y < a.y + a.height - 0.5;
const inside = (a, o, e = 0.5) => a.x >= o.x - e && a.y >= o.y - e && a.x + a.width <= o.x + o.width + e && a.y + a.height <= o.y + o.height + e;

const LANGS = ["en", "de"].filter((l) => !arg("lang") || l === arg("lang"));
if (!LANGS.length) { console.error(`aifit: --lang is en or de, not ${arg("lang")}`); process.exit(2); }
for (const lang of LANGS) for (const [w, h] of SIZES) {
  const glasses = new Map();
  for (const state of w === 320 ? ["line", "typed", "error", "low", "lowtyped", "cut"] : STATES) { // the least width: only what goes to the AI is measured there (HA-294)
    const tag = `${lang} ${w}x${h} ${state}`;
    const fail = (m) => fails.push(`${tag}: ${m}`);
    const page = await browser.newPage({ viewport: { width: w, height: h }, colorScheme: "dark" });
    page.on("pageerror", (e) => fail(`page error ${e.message.slice(0, 120)}`));
    await page.goto(`${base}?design=kitchen&lang=${lang}&ai=${state === "none" ? "none" : state === "working" ? "slow" : state === "error" ? "error" : state.startsWith("low") ? "low" : state === "cut" ? "cut" : "ok"}`);
    await page.getByRole("search").waitFor({ timeout: 60000 });
    await page.locator(".glass .tile.hit").first().waitFor({ timeout: 60000 });
    await page.waitForTimeout(1500);
    const S = SAY[lang], line = page.getByRole("search");
    // Every state is measured after a first edit of any kind, as people meet it.
    const before = await rect(page.locator(".glass"));
    await page.locator(".nm-in").fill("Kitchen again"); await page.locator(".nm-in").press("Tab"); await page.waitForTimeout(600);
    const after = await rect(page.locator(".glass"));
    // The bar for unsaved changes comes with that edit: the glass neither shrinks nor moves for it.
    if (state === "line" && before && after && ["x", "y", "width", "height"].some((k) => Math.abs(before[k] - after[k]) > 0.5)) fail(`the glass moves with the first edit (${JSON.stringify(before)} to ${JSON.stringify(after)})`);
    if (state === "draft" || state === "lowdraft" || state === "working" || state === "error" || state === "cut") {
      await line.getByRole("textbox").fill(S.wish);
      await line.getByRole("button", { name: S.send }).click();
      await page.waitForTimeout(state === "working" ? 600 : 1500);
    }
    if (state === "typed" || state === "lowtyped") { await line.getByRole("textbox").fill(S.wish); await page.waitForTimeout(400); }
    // Adding a page and picking a tile move nothing either (HA-240).
    if (state === "page") { await page.getByRole("button", { name: S.page, exact: true }).click(); await page.waitForTimeout(1200); }
    if (state === "tile") { await page.locator(".glass .tile.hit").first().click(); await page.waitForTimeout(800); }
    if (state === "tryempty") { await page.getByRole("button", { name: S.page, exact: true }).click(); await page.waitForTimeout(800); }
    if (state === "try" || state === "tryempty") { await page.getByRole("button", { name: S.try }).click(); await page.waitForTimeout(1200); }
    const blocks = { glass: ".glass", slot: ".addslot", line: ".ailine", under: ".under" };
    const R = {};
    for (const [k, q] of Object.entries(blocks)) R[k] = await rect(page.locator(q));
    for (const [k, v] of Object.entries(R)) if (!v) fail(`${k} is not on the page`);
    if (Object.values(R).every(Boolean)) {
      const names = Object.keys(R);
      for (let i = 0; i < names.length; i++) for (let j = i + 1; j < names.length; j++) if (hit(R[names[i]], R[names[j]])) fail(`${names[i]} overlaps ${names[j]} (${JSON.stringify(R[names[i]])} ${JSON.stringify(R[names[j]])})`);
      for (const [k, v] of Object.entries(R)) if (v.x < -0.5 || v.x + v.width > w + 0.5) fail(`${k} is past the page's width`);
      const least = (state.startsWith("low") || state === "cut" ? MIN_LOW : MIN_GLASS)[`${w}x${h}`] ?? 0;
      if (state !== "none" && R.glass.width < least) fail(`the glass is ${R.glass.width.toFixed(1)} px wide, at least ${least} px are due at this size`);
      if (R.glass.height < 80) fail(`the glass is only ${Math.round(R.glass.height)} px high`);
      // what is shown in the slot: its buttons or its message, each whole inside it, none over another
      const shown = [];
      for (const q of [".addrow:not(.unseen) .cell.more", ".addslot .alert"]) for (const el of await page.locator(q).all()) shown.push([q, await el.boundingBox()]);
      if ((state === "draft" || state === "lowdraft") && !shown.some(([q]) => q === ".addslot .alert")) fail("the draft's bar is not shown");
      if ((state === "error" || state === "cut") && !shown.some(([q]) => q === ".addslot .alert")) fail("the error is not shown");
      // Try it's note and the wait are read whole, in two lines at most: a finger has no tooltip. An error is read whole too,
      // however long: it grows up over the glass, which does not move.
      if (state === "working" || state === "error" || state === "cut" || state === "try" || state === "tryempty") {
        const q = state === "working" || state === "error" || state === "cut" ? ".addslot .alert .grow" : ".trybar .said", said = page.locator(q);
        if (!(await said.count())) fail(`${q} is not shown`);
        else { const o = await said.first().evaluate((e) => [e.scrollHeight - e.clientHeight, e.textContent]); if (o[0] > 1) fail(`the words are cut by ${o[0]} px: ${o[1]}`); }
      }
      for (const [q, b] of shown) if (b && !inside(b, state === "error" || state === "cut" ? { ...R.slot, y: 0, height: R.slot.y + R.slot.height } : R.slot)) fail(`${q} (${JSON.stringify(b)}) is cut by its slot (${JSON.stringify(R.slot)})`);
      for (let i = 0; i < shown.length; i++) for (let j = i + 1; j < shown.length; j++) if (hit(shown[i][1], shown[j][1])) fail(`${shown[i][0]} overlaps ${shown[j][0]}`);
      // What goes to the AI is read whole while a wish is typed; in a low window it stands in the add buttons' place (HA-294).
      if (state === "typed" || state === "lowtyped") {
        const says = page.locator(".ailine .own-ai.named"), b = await rect(says);
        if (!b) fail("what goes to the AI is not said");
        else {
          if (b.x < -0.5 || b.x + b.width > w + 0.5) fail("what goes to the AI is past the page's width");
          if (await says.locator("span").evaluate((e) => e.scrollHeight - e.clientHeight) > 1) fail("what goes to the AI is cut");
          for (const [q, o] of shown) if (hit(b, o) && await page.locator(q).first().isVisible()) fail(`what goes to the AI overlaps ${q}`);
          if (hit(b, R.glass)) fail("what goes to the AI covers the glass");
          if (hit(b, await rect(line.getByRole("textbox")))) fail("what goes to the AI covers the field");
        }
      }
      // After an error the wish can be sent again as it is: what goes along stands with the error.
      if (state === "error") {
        const says = await rect(page.locator(".addslot .alert .own-ai.named")), box = await rect(page.locator(".addslot .alert"));
        if (!says || !inside(says, box)) fail("what goes to the AI is not in sight beside the error");
        // However long the error is.
        await page.locator(".addslot .alert .grow").evaluate((e) => { e.textContent = `${e.textContent} `.repeat(6); });
        const long = await rect(page.locator(".addslot .alert .own-ai.named"));
        if (!long || !inside(long, await rect(page.locator(".addslot .alert")))) fail("a long error pushes what goes to the AI out of sight");
      }
      // A cut-off answer: the way to raise the limit and what goes to the AI are both in sight, without scrolling.
      if (state === "cut") {
        const box = await rect(page.locator(".addslot .alert.cut"));
        for (const q of [".btn", ".own-ai.named"]) { const b = await rect(page.locator(`.addslot .alert.cut > ${q}`)); if (!box || !b || !inside(b, box)) fail(`${q} is not in sight in the message (${JSON.stringify(b)} in ${JSON.stringify(box)})`); }
      }
      // The warning before is read whole, with its key.
      if (state.startsWith("low")) {
        const box = await rect(page.locator(".ailine .ai-limit"));
        if (!box) fail("the warning is not shown");
        else for (const q of [h > 780 ? ".whole" : ".low", ".btn"]) if (!inside(await rect(page.locator(`.ailine .ai-limit > ${q}`)), box)) fail(`the warning's ${q} is cut`);
      }
      // the controls of the line itself
      for (const el of await page.locator(".ailine input, .ailine button:not(.named button), .ailine select").all()) { const b = await el.boundingBox(); if (b && !inside(b, R.line)) fail(`a control of the line (${(await el.textContent()).trim().slice(0, 20) || await el.getAttribute("aria-label")} ${JSON.stringify(b)}) is cut by it (${JSON.stringify(R.line)})`); }
      glasses.set(state, R.glass); measured++;
    }
    await page.close();
  }
  const low = (s) => s.startsWith("low") || s === "cut"; // the warning takes its room as long as the limit is low: those stand against each other
  // The notice that no AI is set up is as high as its words need (they are never cut) and stands for the whole visit.
for (const [state, g] of glasses) { const ref = glasses.get(low(state) ? "low" : "line"); if (ref && state !== "none" && (Math.abs(g.x - ref.x) > 0.5 || Math.abs(g.y - ref.y) > 0.5 || Math.abs(g.width - ref.width) > 0.5 || Math.abs(g.height - ref.height) > 0.5))
    fails.push(`${lang} ${w}x${h}: the glass moves from the line (${JSON.stringify(ref)}) to ${state} (${JSON.stringify(g)})`); }
}
await browser.close(); server.close();
if (fails.length) { console.error(`aifit: ${fails.length} problems\n${fails.join("\n")}`); process.exit(1); }
console.log(`aifit: ${measured} screens (${LANGS.join(", ")}), no overlap, nothing cut, the glass still`);
