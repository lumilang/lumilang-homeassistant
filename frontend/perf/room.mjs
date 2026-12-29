/* HA-240 in headless Chromium: the layout follows the room the editor really has. Home Assistant's own sidebar takes 256 px
 * (56 folded) of the window, so the editor is narrower than the window; at 1280, 1180, 1024, 900 and 820 px, sidebar open and
 * folded, English and German, the three columns are kept only where the glass still gets about 320 px, else the phone's tabs
 * (Devices / Screen / Tile) are shown. In each: the two keys under the glass stay on one line, and a device from the list gets
 * onto the glass (dragged in the three columns, tapped in the tabs).
 *
 *   node perf/room.mjs [--bundle <dir>]      (after `vite build --config perf/vite.config.ts`) */
import { createServer } from "node:http";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import { chromium } from "playwright-core";

const HERE = new URL(".", import.meta.url).pathname;
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const BUNDLE = arg("bundle", join(HERE, "bundle"));
const OUT = join(HERE, "out");
mkdirSync(OUT, { recursive: true });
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
const SAY = { en: { edit: "Edit layout", tryit: "Try it", devices: "Devices" }, de: { edit: "Layout bearbeiten", tryit: "Ausprobieren", devices: "Geräte" } };
const fails = [];
const SHOTS = process.argv.includes("--shots");
for (const lang of ["en", "de"]) for (const W of [1280, 1180, 1024, 900, 820]) for (const [side, sideName] of [[256, "open"], [56, "folded"]]) {
  const tag = `${lang} ${W}px sidebar ${sideName}`;
  const fail = (m) => fails.push(`${tag}: ${m}`);
  const page = await browser.newPage({ viewport: { width: W, height: 800 }, colorScheme: "dark" });
  page.on("pageerror", (e) => fail(`page error ${e.message.slice(0, 120)}`));
  await page.goto(`${base}?design=kitchen&lang=${lang}&ai=ok`);
  await page.locator(".glass .tile.hit").first().waitFor({ timeout: 60000 });
  // The panel Home Assistant gives the editor: the window less its sidebar.
  await page.evaluate((w) => { const el = document.querySelector("lumilang-displays"); el.style.cssText = `display:block;width:${w}px;height:100vh`; }, W - side);
  await page.waitForTimeout(1500);
  const S = SAY[lang];
  const tabs = await page.locator(".mtabs").first().isVisible();
  const g = await page.locator(".glass").first().boundingBox();
  const wide = !tabs;
  if (wide && (!g || g.width < 318)) fail(`three columns, but the glass is only ${g ? g.width.toFixed(0) : "absent"} px wide`);
  if (tabs && !(await page.locator(".ed[data-m=\"screen\"] > .center").first().isVisible())) fail("tabs layout, but the screen is not shown");
  if (tabs && g && g.width < 250) fail(`tabs layout, but the glass is only ${g.width.toFixed(0)} px wide`);
  for (const label of [S.edit, S.tryit]) {
    const b = await page.getByRole("button", { name: label, exact: true }).first().boundingBox();
    if (!b || b.height > 44) fail(`"${label}" is not on one line (${b ? b.height.toFixed(0) : "absent"} px high)`);
  }
  const count = () => page.locator(".glass .tile.hit").count();
  const pagesOf = async () => Number(await page.locator("section.center").first().getAttribute("data-pages"));
  const before = await count(), pagesBefore = await pagesOf();
  if (wide) {
    const row = page.locator(`[role="listitem"]`).filter({ hasText: "Desk lamp" }).first();
    const from = await row.boundingBox();
    const cell = await page.locator(".glass .tile.hit").nth(1).boundingBox();
    if (!from || !cell) fail("no list row or no tile to drop on");
    else {
      await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
      await page.mouse.down();
      await page.mouse.move(cell.x + cell.width / 2, cell.y + cell.height / 2, { steps: 20 });
      await page.waitForTimeout(300);
      await page.mouse.up();
      await page.waitForTimeout(800);
      if ((await count()) !== before + 1) fail(`dragging a device onto the glass added ${(await count()) - before} tiles`);
    }
  } else {
    await page.getByRole("tab", { name: S.devices }).first().click().catch(async () => { await page.getByRole("button", { name: S.devices }).last().click(); });
    await page.waitForTimeout(400);
    await page.locator(`[role="listitem"]`).filter({ hasText: "Desk lamp" }).first().click();
    await page.waitForTimeout(1200);
    // The new tile is picked: the key to edit it names it (the page was full, so it stands on the next screen).
    if (!(await page.getByRole("button", { name: /Desk lamp/ }).count())) fail("adding a device from the list picked no new tile");
    // And the glass shows it: the picked tile is on the screen shown, and the key to edit it is only there for a tile that is.
    if (!(await page.locator('.glass .tile.hit[aria-label^="Desk lamp"]').count())) fail("the new tile is not on the screen the glass shows");
  }
  if (SHOTS) await page.screenshot({ path: join(OUT, `room-${lang}-${W}-${sideName}.png`) });
  console.log(tag, tabs ? "tabs" : "three columns", `glass ${g ? g.width.toFixed(0) : "-"} px`);
  await page.close();
}
await browser.close(); server.close();
if (fails.length) { console.error(`room: ${fails.length} problems\n${fails.join("\n")}`); process.exit(1); }
console.log("room: the layout follows the editor's own room at 20 widths, the glass wide enough or the tabs, one-line keys, a device gets onto the glass");
