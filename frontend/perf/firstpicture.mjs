/* The glass from a cold cache to its first picture, in headless Chromium on a throttled connection: how long Edit layout
 * and Try it take to show the panel's renderer, what the glass says meanwhile, and what it says when the renderer's files
 * fail, stall or come without the 2x one. Every scenario must end with a picture or with a stated failure, never blank.
 *
 *   node perf/firstpicture.mjs [--bundle <dir>] [--kbps 1600] [--latency 150] [--only <name>] [--plain] [--check]
 *      (after `vite build --config perf/vite.config.ts`)
 *
 * `two` serves render.wasm again as render-2x.wasm, a stand-in of the same size for a bundle with a 2x renderer (no
 * published bundle has one yet), so the second download and the upgrade are timed, not its pixels. render.wasm is sent
 * gzipped, as HA serves its render.wasm.gz (frontend.py GZIPPED); --plain sends it as HA did before. */
import { createServer } from "node:http";
import { gzipSync } from "node:zlib";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import { chromium } from "playwright-core";

const HERE = new URL(".", import.meta.url).pathname;
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const BUNDLE = arg("bundle", join(HERE, "bundle"));
const KBPS = Number(arg("kbps", "1600"));
const LATENCY = Number(arg("latency", "150"));
const ONLY = arg("only", "");
const CHECK = process.argv.includes("--check");
const PLAIN = process.argv.includes("--plain");
const zipped = new Map();
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".wasm": "application/wasm", ".json": "application/json" };

let two = false, stall = false;
const server = createServer((req, res) => {
  let url = decodeURIComponent(new URL(req.url, "http://x").pathname);
  if (two && url === "/bundle/render-2x.wasm") url = "/bundle/render.wasm";
  if (stall && url.endsWith(".wasm")) return; // never answers: a connection that hangs
  const file = url.startsWith("/bundle/") ? join(BUNDLE, normalize(url.slice(8))) : join(HERE, "dist", normalize(url === "/" ? "index.html" : url.slice(1)));
  if (!existsSync(file)) return res.writeHead(404, file.startsWith(BUNDLE) ? { "cache-control": "public, max-age=2678400" } : {}).end();
  let body = readFileSync(file); // with its length, as HA's static files are served
  const head = { "content-type": TYPES[extname(file)] ?? "application/octet-stream" };
  if (!PLAIN && file.endsWith("render.wasm") && /gzip/.test(req.headers["accept-encoding"] ?? "")) {
    if (!zipped.has(file)) zipped.set(file, gzipSync(body, { level: 9 }));
    body = zipped.get(file);
    head["content-encoding"] = "gzip";
  }
  // As HA's CachingStaticResource serves the renderer's folder (its URL names the firmware version).
  const etag = `"${file.length}-${body.length}"`;
  if (file.startsWith(BUNDLE)) Object.assign(head, { "cache-control": "public, max-age=2678400", etag, vary: "accept-encoding" });
  if (file.startsWith(BUNDLE) && req.headers["if-none-match"] === etag) return res.writeHead(304, head).end();
  res.writeHead(200, { ...head, "content-length": body.length }).end(body);
});
await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
const ORIGIN = `http://127.0.0.1:${server.address().port}`;

/* In the page: each distinct thing the glass says, and when its canvas first holds a picture. */
function watch() {
  const w = window;
  w.__said = [];
  w.__picture = null;
  w.__upgrade = null;
  const tick = () => {
    const root = document.querySelector("lumilang-displays")?.shadowRoot;
    const glass = root?.querySelector(".glass");
    const text = [glass?.querySelector(".pstate")?.textContent, root?.querySelector("section > p.fine")?.textContent, root?.querySelector("section > .alert.err")?.textContent]
      .filter(Boolean).join(" | ").replace(/\d[\d.,]* (kB|MB)/g, "n $1");
    if (text !== (w.__said.at(-1)?.text ?? "")) w.__said.push({ t: Math.round(performance.now()), text });
    const c = glass?.querySelector(w.__canvas ?? "canvas.render");
    if (w.__picture && !w.__upgrade && c && w.__width && c.width > w.__width) w.__upgrade = Math.round(performance.now());
    if (!w.__picture && c?.width) {
      w.__width = c.width;
      // Two rows: a 2x glass drawn by a renderer that ignores `density` fills only its top-left quarter.
      const g = c.getContext("2d", { willReadFrequently: true });
      for (const y of [c.height >> 2, c.height >> 1]) {
        const d = g.getImageData(0, y, c.width, 1).data;
        for (let i = 3; i < d.length && !w.__picture; i += 4) if (d[i]) w.__picture = Math.round(performance.now());
      }
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

const SCENARIOS = [
  { name: "hidpi-no2x", note: "HiDPI, the bundle has no render-2x.wasm (every published bundle today)", dpr: 2 },
  { name: "lowdpi", note: "a 1x screen", dpr: 1 },
  { name: "hidpi-2x", note: "HiDPI, the bundle has a render-2x.wasm (stand-in)", dpr: 2, two: true },
  { name: "hidpi-2x-blocked", note: "HiDPI, render-2x.wasm fails on the network", dpr: 2, two: true, block: /render-2x\.wasm/ },
  { name: "both-blocked", note: "both wasm files fail on the network, then Retry with the network back", dpr: 2, two: true, block: /\.wasm/, retry: true, expect: "failed" },
  { name: "stalled", note: "the wasm requests never answer", dpr: 2, stall: true, expect: "failed", wait: 45000 },
  { name: "try-it", note: "Try it, HiDPI, no render-2x.wasm", dpr: 2, try: true },
  { name: "preload", note: "the Displays home read for 8 s, then a design opened", dpr: 2, home: 8000 },
  { name: "preload-quick", note: "the Displays home read for 2 s, then a design opened", dpr: 2, home: 2000 },
  { name: "second-load", note: "the editor opened again in the same browser, its HTTP cache kept", dpr: 2, again: true },
];

mkdirSync(join(HERE, "out"), { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
const problems = [];
try {
  for (const sc of SCENARIOS.filter((s) => !ONLY || s.name === ONLY)) {
    two = !!sc.two;
    stall = !!sc.stall;
    const ctx = await browser.newContext({ viewport: { width: 1366, height: 800 }, deviceScaleFactor: sc.dpr });
    const page = await ctx.newPage();
    const cdp = await ctx.newCDPSession(page);
    await cdp.send("Network.enable");
    await cdp.send("Network.setCacheDisabled", { cacheDisabled: !sc.again });
    // Bytes of each wasm response as they came over the wire, per page load.
    const wire = new Map();
    let wasmBytes = {};
    cdp.on("Network.responseReceived", (e) => { if (/\.wasm$/.test(e.response.url)) wire.set(e.requestId, e.response.url.replace(/.*\//, "")); });
    cdp.on("Network.loadingFinished", (e) => { const n = wire.get(e.requestId); if (n) wasmBytes[n] = (wasmBytes[n] ?? 0) + e.encodedDataLength; });
    await cdp.send("Network.emulateNetworkConditions", { offline: false, latency: LATENCY, downloadThroughput: (KBPS * 1000) / 8, uploadThroughput: (KBPS * 1000) / 8 });
    const logs = [];
    page.on("console", (m) => { if (m.type() === "error" || m.type() === "warning") logs.push(m.text().slice(0, 160)); });
    let blocked = !!sc.block;
    if (sc.block) await page.route(sc.block, (r) => (blocked ? r.abort("failed") : r.continue()));
    await page.addInitScript(watch);
    // Timed from the navigation (the editor's own script is throttled too, the same before and after); Try it from its key.
    if (sc.again) {
      // A first visit fills the cache; what is timed is the next one.
      await page.goto(`${ORIGIN}/?design=kitchen${two ? "&x2=1" : ""}`);
      for (let i = 0; i < 600 && !(await page.evaluate(() => window.__picture)); i++) await page.waitForTimeout(100);
      wasmBytes = {};
    }
    await page.goto(`${ORIGIN}/?design=kitchen${sc.home ? "&home=1" : ""}${two ? "&x2=1" : ""}`, { waitUntil: "commit" });
    let t0 = 0;
    if (sc.home) {
      await page.locator("lumilang-displays >> button[aria-label^='Open ']").first().waitFor();
      await page.waitForTimeout(sc.home);
      t0 = await page.evaluate(() => performance.now());
      await page.locator("lumilang-displays >> button[aria-label^='Open ']").first().click();
    }
    if (sc.try) {
      for (let i = 0; i < 600 && !(await page.evaluate(() => window.__picture)); i++) await page.waitForTimeout(100);
      t0 = await page.evaluate(() => { window.__canvas = "canvas.render:not(.beneath)"; window.__picture = null; return performance.now(); });
      await page.locator("lumilang-displays >> .seg button >> nth=1").click();
    }
    const deadline = Date.now() + (sc.wait ?? 60000);
    const shot = (what) => page.locator("lumilang-displays >> .frame").first().screenshot({ path: join(HERE, "out", `firstpicture-${sc.name}-${what}.png`) }).catch(() => {});
    let shotProgress = false;
    while (Date.now() < deadline) {
      const r = await page.evaluate(() => ({ picture: window.__picture, said: window.__said.at(-1)?.text ?? "" }));
      if (!shotProgress && / (of|kB|MB)/.test(r.said)) { shotProgress = true; await shot("progress"); }
      if (sc.expect === "failed" && /Retry$/.test(r.said)) await shot("failed");
      if (r.picture || (sc.expect === "failed" && /retry/i.test(r.said))) break;
      await page.waitForTimeout(100);
    }
    if (sc.two && !sc.block) for (let i = 0; i < 300 && !(await page.evaluate(() => window.__upgrade)); i++) await page.waitForTimeout(100);
    let r = await page.evaluate(() => ({ picture: window.__picture, said: window.__said, upgrade: window.__upgrade }));
    const first = r.picture ? r.picture - t0 : null;
    if (first) { await page.waitForTimeout(300); await shot("picture"); }
    const out = { scenario: sc.name, first_picture_ms: first && Math.round(first), upgrade_ms: r.upgrade && Math.round(r.upgrade - t0), said: r.said.map((s) => `${Math.round(s.t - t0)} ms: ${s.text || "(nothing)"}`) };
    if (sc.retry) {
      blocked = false;
      const key = page.locator("lumilang-displays >> .pstate button");
      if (await key.count()) {
        const t1 = await page.evaluate(() => performance.now());
        await key.click();
        for (let i = 0; i < 600 && !(await page.evaluate(() => window.__picture)); i++) await page.waitForTimeout(100);
        r = await page.evaluate(() => ({ picture: window.__picture }));
        out.after_retry_ms = r.picture ? Math.round(r.picture - t1) : null;
      } else out.after_retry_ms = "no Retry key";
    }
    out.console = logs.slice(0, 4);
    out.wasm_bytes = wasmBytes;
    console.log(`${sc.name} (${sc.note}): first picture ${first == null ? "never" : `${Math.round(first)} ms`}${out.upgrade_ms ? `, 2x on the glass at ${out.upgrade_ms} ms` : ""}${"after_retry_ms" in out ? `, after Retry ${out.after_retry_ms} ms` : ""}${sc.home ? " (from the click)" : ""}; wasm over the wire: ${JSON.stringify(wasmBytes)}`);
    for (const s of out.said) console.log(`    ${s}`);
    for (const l of out.console) console.log(`    console: ${l}`);
    const told = out.said.at(-1) ?? "";
    if (sc.expect === "failed" ? !/Retry$/.test(told) : first == null) problems.push(`${sc.name}: ${sc.expect === "failed" ? "a failure with a Retry key" : "a picture"} expected, the glass said "${told}"`);
    // Blank: the glass said nothing at some moment before its first picture (or ever, without one).
    if (out.said.some((x) => x.endsWith("(nothing)") && parseInt(x) >= 0 && (first == null || parseInt(x) < first - 50))) problems.push(`${sc.name}: the glass said nothing while it had no picture`);
    if (sc.again && Object.values(wasmBytes).some((b) => b > 2000)) problems.push(`${sc.name}: the wasm came over the network again (${JSON.stringify(wasmBytes)})`);
    if (out.upgrade_ms && !sc.home && !sc.again && out.upgrade_ms - first < 500) problems.push(`${sc.name}: the first picture waited for the 2x renderer`);
    if (sc.retry && typeof out.after_retry_ms !== "number") problems.push(`${sc.name}: Retry did not bring a picture`);
    await ctx.close();
  }
} finally {
  await browser.close();
  server.close();
}
if (CHECK && problems.length) { console.error(problems.join("\n")); process.exit(1); }
if (problems.length) console.log(`problems:\n  ${problems.join("\n  ")}`);
