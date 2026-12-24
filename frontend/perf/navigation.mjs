/* The browser panel across Home Assistant's page changes, in headless Chromium: what a card created again costs in requests,
 * compiles, instances and time to its first picture, for a view switch, a dashboard change and a full reload (WEB-17).
 * lumilang.js is the integration's own file, the bundle is perf/bundle (sh perf/bundle.sh), both served as HA's
 * static paths serve them; the hass object is a stand-in whose relay sends one document. No Home Assistant runs here.
 *
 *   node perf/navigation.mjs [--frontend-cache none|year] [--nodes 40] [--cpu 1] [--json out.json] [--check]
 *
 * --check fails unless a card created again re-fetches nothing, compiles nothing, boots no second renderer and no second
 * relay subscription within the park's lifetime, and a change of size or of panel boots a new one. */
import { createServer } from "node:http";
import { gzipSync } from "node:zlib";
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { chromium } from "playwright-core";

const HERE = new URL(".", import.meta.url).pathname;
const arg = (name, fallback) => { const at = process.argv.indexOf(`--${name}`); return at < 0 ? fallback : process.argv[at + 1]; };
const FRONTEND = join(HERE, "../../custom_components/lumilang/frontend/");
const BUNDLE = join(HERE, "bundle/");
const FRONTEND_CACHE = arg("frontend-cache", "year");
const CHECK = process.argv.includes("--check");
const YEAR = "public, max-age=2678400";   // HA's CachingStaticResource
const TYPES = { ".js": "text/javascript", ".wasm": "application/wasm", ".json": "application/json", ".html": "text/html" };
const NODES = Number(arg("nodes", "40"));   // a screen of a few dozen tiles, not a lone label
const CPU = Number(arg("cpu", "1"));   // CPU slowdown: 4 is a mid-range tablet
const DOC = JSON.stringify({ lumilang: 1, id: "nav", root: { type: "box", children: Array.from({ length: NODES }, (_, at) => ({ type: "label", text: `Tile ${at}` })) } });
function join(...parts) { return new URL(parts.join("/").replace(/\/+/g, "/"), "file:///").pathname; }

const requests = [];
const asked = new Set();   // every file asked for, with its query
const zipped = new Map();
const server = createServer((req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.pathname === "/") {
    const hash = createHash("sha256").update(readFileSync(`${FRONTEND}lumilang.js`)).digest("hex").slice(0, 12);
    return res.writeHead(200, { "content-type": "text/html" }).end(PAGE(hash));
  }
  const frontend = url.pathname.startsWith("/lumilang_static/frontend/");
  const root = frontend ? FRONTEND : BUNDLE;
  const name = url.pathname.split("/").pop();
  let body;
  try { body = readFileSync(root + name); } catch { return res.writeHead(404).end(); }
  const head = { "content-type": TYPES[name.slice(name.lastIndexOf("."))] ?? "application/octet-stream" };
  if (name === "render.wasm" && /gzip/.test(req.headers["accept-encoding"] ?? "")) {
    if (!zipped.has(name)) zipped.set(name, gzipSync(body, { level: 9 }));
    body = zipped.get(name);
    head["content-encoding"] = "gzip";
  }
  const etag = `"${name.length}-${body.length}"`;
  Object.assign(head, { etag, vary: "accept-encoding" });
  if (!frontend || FRONTEND_CACHE === "year") head["cache-control"] = YEAR;
  const status = req.headers["if-none-match"] === etag ? 304 : 200;
  asked.add(name + url.search);
  requests.push({ name, status, bytes: status === 200 ? body.length : 0 });
  if (status === 304) return res.writeHead(304, head).end();
  res.writeHead(200, { ...head, "content-length": body.length }).end(body);
});
await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
const ORIGIN = `http://127.0.0.1:${server.address().port}`;

/* A page as HA's: the card's module as an extra js url, and a view that navigation replaces, as Lovelace does. */
const PAGE = (hash) => `<!doctype html><meta charset=utf-8><body style="margin:0"><div id=view style="width:480px"></div>
<script>
customElements.define("home-assistant", class extends HTMLElement {});
const stats = window.__stats = { subscribe: 0, unsubscribe: 0, announce: 0, compile: 0, instantiate: 0, compileMs: 0 };
for (const name of ["compile", "compileStreaming"]) {
  const real = WebAssembly[name];
  WebAssembly[name] = async function (...args) {
    const t = performance.now();
    try { return await real.apply(this, args); } finally { stats.compile++; stats.compileMs += performance.now() - t; }
  };
}
const instantiate = WebAssembly.instantiate;
WebAssembly.instantiate = function (...args) { stats.instantiate++; return instantiate.apply(this, args); };
const connection = { addEventListener() {}, removeEventListener() {}, subscribeMessage: async (callback) => {
  stats.subscribe++;
  setTimeout(() => callback({ leaf: "dn/lumilang/doc", payload: ${JSON.stringify(DOC)} }), 0);
  return async () => { stats.unsubscribe++; };
}, sendMessagePromise: async (msg) => { if (msg.leaf === "up/announce") stats.announce++; } };
const hass = { language: "en", user: { is_admin: true }, connection,
  callWS: async () => ({ url: "/lumilang_static/virtual-panel/vp/", fw: "bundle", name: "Kitchen", display: { w: 400, h: 240, dpi: 96, shape: "rect" } }) };
/* A view with a card of this panel at this width, or with none: the old one goes, a new one is made, as Lovelace does. */
window.show = (panel, width = 400) => {
  const view = document.getElementById("view");
  view.style.width = width + "px";
  if (!panel) return view.replaceChildren(document.createTextNode("another view"));
  const card = document.createElement("lumilang-card");
  card.setConfig({ panel_id: panel });
  card.hass = hass;
  view.replaceChildren(card);
  window.__card = card;
};
/* Milliseconds from now until the card's canvas holds a picture. */
window.firstFrame = () => new Promise((ok, no) => {
  const began = performance.now();
  const look = () => {
    const canvas = window.__card?.shadowRoot.querySelector("canvas");
    if (canvas && !canvas.hidden && canvas.width) {
      const data = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data;
      for (let at = 3; at < data.length; at += 4) if (data[at]) return ok(Math.round(performance.now() - began));
    }
    if (performance.now() - began > 15000) return no(new Error("no frame in 15 s"));
    requestAnimationFrame(look);
  };
  look();
});
</script><script type=module src="/lumilang_static/frontend/lumilang.js?v=${hash}"></script>`;

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
const context = await browser.newContext({ viewport: { width: 800, height: 600 } });
const page = await context.newPage();
if (CPU > 1) await (await context.newCDPSession(page)).send("Emulation.setCPUThrottlingRate", { rate: CPU });
page.on("pageerror", (error) => { throw error; });

const results = [];
async function step(name, act, { reloads = false } = {}) {
  requests.length = 0;
  const before = reloads ? { subscribe: 0, unsubscribe: 0, announce: 0, compile: 0, instantiate: 0, compileMs: 0 } : await page.evaluate(() => ({ ...window.__stats }));
  const began = Date.now();
  await act();
  const frameMs = await page.evaluate(() => window.firstFrame());
  const after = await page.evaluate(() => ({ ...window.__stats }));
  const delta = (key) => after[key] - before[key];
  const fetched = requests.filter((r) => r.status === 200);
  results.push({ name, frameMs, requests: requests.length, fetchedBytes: fetched.reduce((sum, r) => sum + r.bytes, 0),
    wasmRequests: requests.filter((r) => r.name === "render.wasm").map((r) => r.status).join(",") || "cache",
    compiles: delta("compile"), compileMs: Math.round(after.compileMs - before.compileMs), instances: delta("instantiate"),
    subscribes: delta("subscribe"), announces: delta("announce"), wallMs: Date.now() - began });
}
const ready = async () => { await page.waitForFunction(() => customElements.get("lumilang-card")); };

await page.goto(ORIGIN);
await ready();
await step("first load", () => page.evaluate(() => window.show("kiosk")));
await page.evaluate(() => window.show(null));   // a view with no card has no frame: only the way back is measured
await step("view switch back", () => page.evaluate(() => window.show("kiosk")));
await step("dashboard A to B, same panel", () => page.evaluate(() => window.show("kiosk")));
await step("a card of another width", () => page.evaluate(() => window.show("kiosk", 300)));
await step("a card of another panel", () => page.evaluate(() => window.show("pantry", 300)));
await step("full reload (F5)", async () => { await page.reload(); await ready(); await page.evaluate(() => window.show("kiosk")); }, { reloads: true });
await step("reload and a view switch back", async () => { await page.evaluate(() => window.show(null)); await page.evaluate(() => window.show("kiosk")); });
await browser.close();
server.close();

console.table(results);
if (arg("json")) writeFileSync(arg("json"), JSON.stringify(results, null, 2));
if (CHECK) {
  const by = Object.fromEntries(results.map((r) => [r.name, r]));
  const again = ["view switch back", "dashboard A to B, same panel"].map((n) => by[n]);
  const failed = [];
  if (!asked.has("text.json?v=" + [...asked].find((a) => a.startsWith("lumilang.js?v="))?.split("?v=")[1])) failed.push("text.json is asked for without the module's version, and is cached for a month");
  for (const r of again) {
    if (r.requests || r.compiles || r.instances || r.subscribes) failed.push(`${r.name}: a card created again fetched, compiled, booted or subscribed anew`);
  }
  if (!by["a card of another width"].instances || !by["a card of another panel"].instances) failed.push("another size or panel must boot its own renderer");
  if (failed.length) { console.error(failed.join("\n")); process.exit(1); }
}
