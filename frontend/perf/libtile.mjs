/* #157 in headless Chromium, on the pinned renderer: the kitchen design with the pinned `ha` library (?lib=1), on a board
 * that announces what the library needs. Its switch (t4, "Coffee machine") is the library's tile; swiped to by the panel's
 * edge swipe, the renderer draws it with no refusal, and the glass is screenshot to perf/out/libtile.png.
 *
 *   node perf/libtile.mjs [--bundle <dir>] [--dist <dir>]      (after `vite build --config perf/vite.config.ts`) */
import { createServer } from "node:http";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { touchkit } from "./touchkit.mjs";

const HERE = new URL(".", import.meta.url).pathname;
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const BUNDLE = arg("bundle", join(HERE, "bundle"));
const DIST = arg("dist", join(HERE, "dist"));
const OUT = join(HERE, "out");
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
const page = await browser.newPage({ viewport: { width: 1400, height: 900 }, hasTouch: true });
const t = await touchkit(page);
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
await page.goto(`http://127.0.0.1:${server.address().port}/?design=kitchen&lib=1`);
await page.locator("lumilang-displays .glass").waitFor({ timeout: 60000 }); // the editor up before it is read

/** The glass: how many colours its canvas drew, and any refusal the editor shows. */
const glass = () => page.evaluate(() => {
  const root = document.querySelector("lumilang-displays").shadowRoot;
  const c = root.querySelector(".glass canvas.render:not(.beneath)") ?? root.querySelector(".glass canvas");
  let colours = 0;
  if (c && c.width && c.height) {
    const px = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
    const seen = new Set();
    for (let i = 0; i < px.length && seen.size < 3; i += 4) seen.add((px[i] << 16) | (px[i + 1] << 8) | px[i + 2]);
    colours = seen.size;
  }
  const panel = c?._meter ?? c?._panel;
  const names = (panel?.tree?.() ?? []).map((n) => n.name).filter(Boolean);
  return { colours, names, alert: root.querySelector('[role="alert"], .alert.err')?.textContent ?? null };
});
let got;
for (let i = 0; i < 200 && !((got = await glass()).colours > 1); i++) await page.waitForTimeout(150);
assert.ok(got.colours > 1, `the glass drew nothing: ${JSON.stringify(got)}`);
// The panel's edge swipe, in from the right, until the renderer's tree holds the switch's tile.
for (let i = 0; i < 4 && !(got = await glass()).names.includes("t4"); i++) {
  const b = await page.locator("lumilang-displays >> .glass").boundingBox();
  const y = b.y + b.height / 2;
  await t.swipe([b.x + b.width - 2, y], [b.x + b.width * 0.45, y]);
  await page.waitForTimeout(1200);
}
assert.ok(got.names.includes("t4"), `the renderer never drew t4: ${got.names.join(" ")}`);
await page.waitForTimeout(1000); // the renderer's next frames: a refusal would show by now
got = await glass();
assert.equal(got.alert, null, `the glass refused: ${got.alert}`);
assert.deepEqual(errors, []);
const doc = JSON.parse(await page.evaluate(() => JSON.stringify(window.__compiled?.screen?.document ?? null)));
const find = (v) => (v && typeof v === "object" ? (v.id === "t4" ? v : Object.values(v).map(find).find(Boolean)) : undefined);
assert.equal(find(doc.root)?.type, "ha_tile", "the switch is not the library's tile");
assert.ok(doc.components.ha_tile, "the library's tile is not inlined");
await page.locator("lumilang-displays >> .glass").screenshot({ path: join(OUT, "libtile.png") });
console.log("t4 is the library's ha_tile, and the renderer drew it: perf/out/libtile.png");
await browser.close();
server.close();
