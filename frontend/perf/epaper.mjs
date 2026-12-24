/* An e-paper board's glass in headless Chromium, on the pinned renderer: the panel's pixels drawn at a whole number of device
 * pixels each (every run of one colour a multiple of it), 1x, under a Paper look that is CSS over a canvas it never changes;
 * a colour board's glass is as it was. Screenshots in perf/out/epaper-*.png.
 *
 *   node perf/epaper.mjs [--bundle <dir>] [--dist <dir>]      (after `vite build --config perf/vite.config.ts`) */
import { createServer } from "node:http";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import assert from "node:assert/strict";
import { chromium } from "playwright-core";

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
const S = (sel) => `lumilang-displays >> ${sel}`;

/** The board's glass open in the editor at `dpr`, drawn: its canvas's size on the screen and what it holds. */
async function open(board, dpr, query = "", look = true) {
  const page = await (await browser.newContext({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: dpr })).newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.clock.setFixedTime("2026-01-05T10:24:00"); // two pictures of one glass must not straddle a minute
  if (!look) await page.addInitScript(() => localStorage.setItem("df-paper-look", "0"));
  await page.goto(`http://127.0.0.1:${server.address().port}/?design=kitchen&rtt=0&theme=ha_light&board=${board}${query}`);
  const canvas = page.locator(S(".glass canvas.render")).first();
  await canvas.waitFor();
  const read = () => canvas.evaluate((c) => {
    const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
    const seen = new Set();
    for (let i = 0; i < d.length; i += 4) seen.add((d[i] << 16) | (d[i + 1] << 8) | d[i + 2]);
    const r = c.getBoundingClientRect(), dp = devicePixelRatio;
    return { w: c.width, h: c.height, device: [r.width * dp, r.height * dp], ir: c.style.imageRendering, colours: seen.size, data: c.toDataURL() };
  });
  let got;
  for (let i = 0; i < 100 && !((got = await read()).colours > 1); i++) await page.waitForTimeout(150);
  assert.ok(got.colours > 1, `${board}: nothing was drawn ${errors.join("; ")}`);
  return { page, got, errors };
}

const failures = [];
const check = (what, f) => { try { f(); console.log(`ok: ${what}`); } catch (e) { failures.push(what); console.error(`FAIL: ${what}: ${e.message}`); } };

for (const [board, query, w, h] of [["nm-epd-420", "", 400, 300], ["epd-custom", "&epd=800x480", 800, 480]]) {
  for (const dpr of [1, 2]) {
    const { page, got, errors } = await open(board, dpr, query);
    const k = Math.round(got.device[0] / w * 1000) / 1000;
    check(`${board} at ${dpr}x: 1x canvas, ${k} device px per panel px, pixelated`, () => {
      assert.deepEqual([got.w, got.h], [w, h]);
      assert.ok(Math.abs(k - Math.round(k)) < 0.001 && Math.abs(got.device[1] - k * h) < 0.05, `${k}, ${got.device}`);
      assert.equal(got.ir, "pixelated");
      assert.equal(got.colours <= 2, true, "only ink and paper");
      assert.deepEqual(errors, []);
    });
    const overlay = await page.locator(S(".glass .paper")).count();
    const same = (await open(board, dpr, query, false));
    check(`${board} at ${dpr}x: the overlay is there, off it is gone, and the canvas holds the same pixels`, () => {
      assert.equal(overlay, 1);
      assert.equal(got.data, same.got.data);
    });
    assert.equal(await same.page.locator(S(".glass .paper")).count(), 0);
    await page.locator(S(".frame")).first().screenshot({ path: join(OUT, `epaper-${board}-${dpr}x-paper.png`) });
    await same.page.locator(S(".frame")).first().screenshot({ path: join(OUT, `epaper-${board}-${dpr}x-exact.png`) });
    await page.context().close();
    await same.page.context().close();
  }
}

/** The canvas's colour at the four corners of the glass: a backdrop would show there (Glass look, gradients and glows). */
const corners = (page) => page.locator(S(".glass canvas.render")).first().evaluate((c) => {
  const x = c.getContext("2d");
  return [[0, 0], [c.width - 1, 0], [0, c.height - 1], [c.width - 1, c.height - 1]].map(([a, b]) => [...x.getImageData(a, b, 1, 1).data.slice(0, 3)].join());
});
for (const look of ["standard", "glass"]) {
  const { page, got } = await open("nm-epd-420", 1, `&look=${look}`);
  const seen = await corners(page);
  check(`nm-epd-420, ${look} look: the page is one flat colour in all four corners, two inks at most`, () => {
    assert.equal(new Set(seen).size, 1, seen.join(" | "));
    assert.ok(got.colours <= 2);
  });
  await page.locator(S(".frame")).first().screenshot({ path: join(OUT, `epaper-nm-epd-420-${look}-look.png`) });
  await page.context().close();
}

{
  const { page, got } = await open("dlc35010r", 1);
  check("a colour board has no paper look and is drawn as it was (smooth, not pixelated)", () => {
    assert.equal(got.ir, "auto");
    assert.ok(got.colours > 2);
  });
  assert.equal(await page.locator(S(".papertoggle, .glass .paper")).count(), 0);
}

await browser.close();
server.close();
if (failures.length) { console.error(`${failures.length} failed`); process.exit(1); }
