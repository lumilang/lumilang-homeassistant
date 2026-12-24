/* Themes in headless Chromium, on the pinned renderer: the editor's Themes opened over a design, a theme built from one
 * colour, a YAML theme read-only, a panel's own colour token, Random, a colour the contrast floors move, night, a colour
 * no theme can be made from, a light and dark pair, and the theme worn by the design (both variants on its glass).
 * The preview's glass is the panel's renderer sent the theme's message: its ground is the message's `bg`, pixel for pixel.
 * Screenshots in perf/out/themes-*.png (the PR's pictures).
 *
 *   node perf/themes.mjs [--bundle <dir>] [--dist <dir>]      (after `vite build --config perf/vite.config.ts`) */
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
const ORIGIN = `http://127.0.0.1:${server.address().port}`;
mkdirSync(OUT, { recursive: true });
const S = (sel) => `lumilang-displays >> ${sel}`;
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });

/** A canvas's pixel colours at a few points, as #rrggbb, and how many colours it drew. */
const pixels = (page, sel) => page.evaluate((sel) => {
  const c = document.querySelector("lumilang-displays").shadowRoot.querySelector(sel);
  if (!c || !c.width) return null;
  const px = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
  const at = (x, y) => { const i = (y * c.width + x) * 4; return "#" + [px[i], px[i + 1], px[i + 2]].map((v) => v.toString(16).padStart(2, "0")).join(""); };
  const seen = new Set();
  for (let i = 0; i < px.length && seen.size < 6; i += 4 * 97) seen.add((px[i] << 16) | (px[i + 1] << 8) | px[i + 2]);
  return { corner: at(1, c.height - 2), colours: seen.size };
}, sel);
const PREVIEW = ".th-preview canvas.render";
/** The ground the open theme shows, as its Background swatch says (lumilang-theme's derive in the page). */
const ground = (page) => page.locator(S('.th-tok[data-token="bg"] code')).textContent();
/** The preview has drawn the open theme: more than one colour, and its ground is `bg` (default: the theme's own). A
 * renderer draws on its own frames, so this waits for that frame rather than a fixed delay. */
async function drawnIn(page, bg) {
  bg ??= await ground(page);
  let got = null;
  for (let i = 0; i < 200; i++) {
    got = await pixels(page, PREVIEW);
    if (got && got.colours > 1 && got.corner === bg) return got;
    await page.waitForTimeout(150);
  }
  assert.fail(`the preview did not draw in ${bg}: ${JSON.stringify(got)}`);
}
const shot = async (page, name, whole = false) => {
  const target = whole ? page : page.locator(S(".dlg"));
  await target.screenshot({ path: join(OUT, `themes-${name}.png`) });
  console.log(`perf/out/themes-${name}.png`);
};
const errors = [];
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1 });
const page = await context.newPage();
page.on("pageerror", (e) => errors.push(String(e.message ?? e)));
// Random, seeded: the same pictures every run.
await page.addInitScript(() => {
  let a = 46;
  Math.random = () => { a = (a + 0x6d2b79f5) >>> 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
});
await page.goto(`${ORIGIN}/?design=kitchen&rtt=0&themes=1`);
await page.locator(S(".glass canvas.render")).first().waitFor();
/** Until `f()` holds, or fail saying `what`: state, never a fixed delay. */
const until = async (what, f) => {
  for (let i = 0; i < 200; i++) { if (await f()) return; await page.waitForTimeout(150); }
  assert.fail(what);
};
const press = (name) => page.locator(S(`.th button:text-is("${name}")`)).click();
const pick = (token, hex) => page.locator(S(`.th-tok[data-token="${token}"] input[type="color"]`)).evaluate((el, v) => {
  el.value = v;
  el.dispatchEvent(new Event("change", { bubbles: true }));
}, hex);
const setSeed = async (hex) => { await page.locator(S("#df-th-seed")).fill(hex); await page.locator(S("#df-th-seed")).press("Tab"); };

// 1. Themes, from the editor's toolbar: Harbour, registered in YAML, read-only (derived by the editor on load), and a
// new theme from one colour. The panel showing the design names its own colours: `glow` more, `grass` less.
// Themes and the glass's light/dark preview sit in the toolbar's ⋮ menu (More actions).
const menuItem = async (name) => {
  await page.locator(S('button[aria-label="More actions"]')).click();
  await page.locator(S('[role="menuitem"]')).filter({ hasText: name }).click();
};
const openThemes = () => menuItem(/^Themes$/);
await openThemes();
await page.locator(S(".dlg .th")).waitFor();
await until("Harbour was derived on load", async () =>
  (await page.evaluate(async () => (await new Promise((r) => window.__api.subscribeThemes(r))).find((x) => x.id === "y_harbour").pin)) !== null);
await drawnIn(page);
assert.equal(await page.locator(S("fieldset.th-fields")).evaluate((f) => f.disabled), true, "a YAML theme is read-only");
await shot(page, "1-yaml");
await page.locator(S(".th-list > .btn >> text=New theme")).click();
await page.locator(S("#df-th-name")).fill("Ocean");
await setSeed("#0077be");
const ocean = await drawnIn(page);
assert.equal(await page.locator(S('.th-tok[data-token="grass"]')).count(), 0, "a token the panel lacks is left out");
await pick("glow", "#ffcc00");
await page.locator(S('.th-tok[data-token="glow"] >> text=without a contrast check')).waitFor();
await shot(page, "2-seed-own-token");

// 2. Random: another colour and style, always readable; the glass follows.
await page.locator(S(".th-random")).click();
await until("Random made another theme", async () => (await ground(page)) !== ocean.corner);
const random = await drawnIn(page);
assert.notEqual(random.corner, ocean.corner, "Random changed the glass");
await shot(page, "3-random");

// 3. A colour the floors refuse: Secondary text too faint on the ground. The panel moves it, and says so.
await pick("muted", "#444444");
await page.locator(S(".th-warn")).first().waitFor();
const warning = await page.locator(S(".th-warn")).first().textContent();
assert.match(warning, /Your Secondary text #444444 is too hard to read on Background \(contrast \d+, needs 60\), so the panel shows #[0-9a-f]{6} instead\./);
await shot(page, "4-contrast");

// 4. Night: the panel's own dim colours from this colour, its colour changes ignored; the glass shows them.
await press("Night");
await page.locator(S("figcaption >> text=Your design at night")).waitFor();
await drawnIn(page);
await shot(page, "5-night");

// 5. A colour no theme can be made from: it says why in words, and Save and Use are off.
await press("Light");
await page.locator(S("button.btn.text >> text=Clear my colour changes")).click();
await page.locator(S("#df-th-dir")).selectOption("signal");
await setSeed("#00ee66");
const alert = await page.locator(S('.th [role="alert"]')).textContent();
assert.match(alert, /can't make a readable theme/);
assert.equal(await page.locator(S("footer button >> text=Save theme")).isDisabled(), true);
await shot(page, "6-underivable");

// 6. Light and dark: Random makes both from one colour; each variant on the glass in turn.
await press("Light and dark");
await page.locator(S(".th-random")).click();
await page.locator(S('.th [role="alert"]')).waitFor({ state: "detached" });
await page.locator(S('.th-variants [role="tab"] >> text=Light variant')).click();
const lightBg = await ground(page);
await drawnIn(page, lightBg);
await shot(page, "7-pair-light");
await page.locator(S('.th-variants [role="tab"] >> text=Dark variant')).click();
const darkBg = await ground(page);
assert.notEqual(darkBg, lightBg);
await drawnIn(page, darkBg);

// 7. Saved, and worn by the design: the editor's glass wears it, and its light/dark toggle shows each variant.
await page.locator(S("footer button >> text=Save theme")).click();
await page.locator(S("footer button >> text=Use for this design")).click();
await page.locator(S(".dlg .th")).waitFor({ state: "detached" });
const worn = await page.evaluate(() => document.querySelector("lumilang-displays").shadowRoot.querySelector("#df-d-theme")?.value ?? null);
assert.match(worn, /^custom:t[0-9a-f]{8}$/);
const theme = await page.evaluate(async () => (await new Promise((r) => window.__api.subscribeThemes(r))).find((x) => x.name === "Ocean"));
const editorGround = async () => (await pixels(page, ".center .glass canvas.render"))?.corner;
// Not toggled, it wears HA's mode now: the fixture house's sun is up, so the light variant.
await until("the editor's glass wears HA's mode (light: the sun is up)", async () => (await editorGround()) === theme.variants.light.shown.bg);
await menuItem(/^Preview in dark mode$/);
await until("the glass toggle shows the dark variant", async () => (await editorGround()) === theme.variants.dark.shown.bg);
await page.locator(S(".toast")).waitFor({ state: "detached" });
await shot(page, "8-worn", true);

// 8. At phone width: one column, the glass above the colours, within the dialog.
await page.setViewportSize({ width: 390, height: 844 });
await openThemes();
await page.locator(S(".dlg .th")).waitFor();
await drawnIn(page);
const fits = await page.evaluate(() => {
  const root = document.querySelector("lumilang-displays").shadowRoot;
  // The glass is never shrunk below 1x: a figure narrower than it scrolls, and that figure fits the dialog.
  const dlg = root.querySelector(".dlg").getBoundingClientRect(), fig = root.querySelector(".th-preview").getBoundingClientRect();
  return fig.right <= dlg.right && fig.left >= dlg.left;
});
assert.ok(fits, "the glass's figure fits the phone's dialog");
await shot(page, "9-phone");

assert.deepEqual(errors, []);
console.log(JSON.stringify({ ok: true, dark: theme.variants.dark.shown.bg, light: theme.variants.light.shown.bg }));
await browser.close();
server.close();
