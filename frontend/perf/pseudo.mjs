/* The translation contract's pseudo-locale render: the Displays page's main screens in en-XA (every message accented,
 * ~35 % longer, bracketed ⟦…⟧) on the pinned renderer, each screenshot to --out, and in each no raw key, no English
 * that bypassed the catalogue, and no text clipped by its box. The home's own data (device, room, board names) is not
 * the integration's words and is let through.
 *
 *   node perf/pseudo.mjs [--out <dir>] [--bundle <dir>] [--dist <dir>]   (after `vite build --config perf/vite.config.ts`) */
import { createServer } from "node:http";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import { chromium } from "playwright-core";

const HERE = new URL(".", import.meta.url).pathname;
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const BUNDLE = arg("bundle", join(HERE, "bundle"));
const DIST = arg("dist", join(HERE, "dist"));
const OUT = arg("out", join(HERE, "out", "pseudo"));
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".wasm": "application/wasm", ".json": "application/json" };
const server = createServer((req, res) => {
  const url = decodeURIComponent(new URL(req.url, "http://x").pathname);
  const file = url.startsWith("/bundle/") ? join(BUNDLE, normalize(url.slice(8))) : join(DIST, normalize(url === "/" ? "index.html" : url.slice(1)));
  if (!existsSync(file)) return res.writeHead(404).end();
  res.writeHead(200, { "content-type": TYPES[extname(file)] ?? "application/octet-stream" }).end(readFileSync(file));
});
await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
mkdirSync(OUT, { recursive: true });
const base = `http://127.0.0.1:${server.address().port}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
const page = await browser.newPage({ viewport: { width: 1360, height: 1000 } });
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
const S = (sel) => `lumilang-displays >> ${sel}`;
const t = (key, vars) => page.evaluate(([k, v]) => window.__t(k, v), [key, vars]);
const settle = () => page.waitForTimeout(800);

/** Every visible text in the page's shadow root, judged: a raw key, English, or clipped by its box. */
const audit = () => page.evaluate(() => {
  const root = document.querySelector("lumilang-displays").shadowRoot;
  const data = new Set(window.__data.flatMap((s) => String(s ?? "").toLowerCase().split(/[^a-z0-9äöüß]+/)).filter(Boolean));
  const pseudo = /[⟦⟧·àƀçđéƒĝĥíĵķĺɱñóþǫŕšţúṽŵẋýžÀƁÇĐÉƑĜĤÍĴĶĹṀÑÓÞǪŔŠŢÚṼŴẊÝŽ]/;
  const out = { raw: [], english: [], clipped: [], texts: 0 };
  const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const seen = new Set();
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    const text = n.textContent.trim(), el = n.parentElement;
    if (!text || !el || el.closest("style,script,canvas,svg,option,[aria-hidden=true]")) continue;
    if (!el.getClientRects().length || getComputedStyle(el).visibility === "hidden") continue;
    out.texts++;
    if (/^[a-z_]+(\.[a-z0-9_]+)+$/.test(text)) out.raw.push(text);
    else if (/[A-Za-z]{3,}/.test(text) && !pseudo.test(text) && !text.toLowerCase().split(/[^a-z0-9äöüß]+/).filter(Boolean).every((w) => data.has(w) || /^\d/.test(w))) out.english.push(text);
    if (!pseudo.test(text) || seen.has(el)) continue;
    seen.add(el);
    const cs = getComputedStyle(el);
    const xCut = el.scrollWidth > el.clientWidth + 1 && (cs.overflowX !== "visible" || cs.textOverflow === "ellipsis");
    const yCut = el.scrollHeight > el.clientHeight + 1 && cs.overflowY !== "visible";
    if (xCut || yCut) out.clipped.push(`${el.tagName.toLowerCase()}.${[...el.classList].join(".")}: ${text.slice(0, 60)}`);
  }
  return out;
});

const report = {};
const check = async (name, scope) => {
  await settle();
  await (scope ? page.locator(S(scope)).first() : page).screenshot({ path: join(OUT, `${name}.png`) });
  report[name] = await audit();
  const r = report[name];
  console.log(`${name}: ${r.texts} texts, ${r.raw.length} raw keys, ${r.english.length} English, ${r.clipped.length} clipped`);
  for (const k of ["raw", "english", "clipped"]) for (const x of r[k]) console.log(`  ${k}: ${x}`);
};

// The home, empty; the board picker; the setup's steps.
await page.goto(`${base}?store=1&lang=en-XA&house=40`);
await check("home-empty");
await page.locator(S(".hero .acts .btn")).filter({ hasText: await t("home.empty.design") }).click();
await check("board-picker", ".dlg");
await page.locator(S("#df-room")).selectOption({ index: 1 });
await page.locator(S(".dlg footer .btn")).filter({ hasText: await t("setup.next") }).click();
await page.waitForTimeout(3000);
await check("setup-look", ".dlg");
await page.locator(S(".dlg footer .btn")).filter({ hasText: await t("setup.next") }).click();
await page.locator(S(".setup-dev")).waitFor();
await page.waitForTimeout(3000);
await check("setup-devices", ".dlg");
// The editor on a full design, the panels and the diagnostics.
await page.goto(`${base}?lang=en-XA`);
await page.waitForTimeout(4000);
await check("editor");
await page.goto(`${base}?store=1&lang=en-XA&path=${encodeURIComponent("/panels")}`);
await check("panels");
await page.goto(`${base}?store=1&lang=en-XA&path=${encodeURIComponent("/diagnostics")}`);
await check("diagnostics");

writeFileSync(join(OUT, "pseudo.json"), JSON.stringify({ report, errors }, null, 1));
await browser.close();
server.close();
const bad = Object.values(report).reduce((n, r) => n + r.raw.length + r.english.length + r.clipped.length, 0);
if (errors.length) console.log(`page errors: ${errors.join("; ")}`);
if (bad || errors.length) process.exit(1);
console.log("pseudo-locale: no raw key, no English outside the catalogue, nothing clipped");
