/* display-fleet HA-1 in headless Chromium: from the input event of an edit (add, move, resize, remove, replace) to the
 * frame on which the panel's glass and the editor's outlines both show it, over scripted edits, on the 7" with the
 * 30-tile stress design and the 3.5" Kitchen; every frame's outlines checked against the renderer's own tile boxes for
 * the glass then shown; frame times during a drag; what an idle glass costs.
 *
 *   npm run perf -- --bundle <dir with panel.js, wasi.js, render.wasm> [--edits 200] [--out perf/out] [--check]
 *
 * --check fails at once on a main-thread CPU p95 over perf/limits.json's, on an edit shown more animation frames after its
 * input than allowed (a timer, a round trip or a second pass on the way), on any frame whose outlines disagree with the
 * glass, on edits that never showed, and on the idle glass's renders, share and extra callbacks, which are counts and a
 * ratio within the run and so do not follow the runner. Of an edit's wall time only the fastest edit of each kind is
 * limited: a wait that blocks the page costs every edit, a busy runner spares some. A miss that the runner can cause (a
 * long drag frame holding at least 8 ms of main-thread work; HA-1: 20 ms; and a drag frame holding more work than a
 * 60 Hz frame) is measured again up to 3 times and fails when every attempt misses: a starved or slower runner seldom
 * misses three times, a regression always does. */
import { createServer } from "node:http";
import { mkdirSync, readFileSync, writeFileSync, existsSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import { chromium } from "playwright-core";
import { SETTLE_MS, idleWork, traceCpu } from "./cpu.mjs";

const STALL_WORK = 8; // ms of main-thread work in a drag frame below which a long frame is not the editor's
const HERE = new URL(".", import.meta.url).pathname;
const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const BUNDLE = arg("bundle", join(HERE, "bundle"));
const EDITS = Number(arg("edits", "200"));
const OUT = arg("out", join(HERE, "out"));
const CHECK = process.argv.includes("--check");
const ONLY = arg("only", "");
const VERBOSE = process.argv.includes("--verbose");
const ATTEMPTS = 3;
const CASES = [
  { design: "stress30", board: "esp32_8048s070c", label: '7" stress30' },
  { design: "kitchen", board: "dlc35010r", label: '3.5" Kitchen' },
];
const BOARDS = JSON.parse(readFileSync(join(HERE, "../src/compile/data.json"), "utf8")).boards;
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm", ".json": "application/json", ".css": "text/css" };

function serve() {
  const dist = join(HERE, "dist");
  const server = createServer((req, res) => {
    const url = decodeURIComponent(new URL(req.url, "http://x").pathname);
    const file = url.startsWith("/bundle/") ? join(BUNDLE, normalize(url.slice(8))) : join(dist, normalize(url === "/" ? "index.html" : url.slice(1)));
    if (!existsSync(file)) { res.writeHead(404).end(); return; }
    res.writeHead(200, { "content-type": TYPES[extname(file)] ?? "application/octet-stream" }).end(readFileSync(file));
  });
  return new Promise((ok) => server.listen(0, "127.0.0.1", () => ok(server)));
}

/* In the page before the editor loads: inputs, commits (the frame put with its outlines), a frame sampler. */
function instrument() {
  const w = window;
  w.__fired = [];
  const timer = w.setTimeout.bind(w);
  w.setTimeout = (f, ms, ...rest) => {
    const stack = new Error().stack.split("\n").slice(2, 5).map((line) => line.trim().replace(/https?:\/\/[^/]+/, "")).join(" < ");
    return timer(typeof f === "function" ? (...args) => { w.__fired.push({ at: performance.now(), ms, stack }); f(...args); } : f, ms, ...rest);
  };
  const interval = w.setInterval.bind(w);
  w.setInterval = (f, ms, ...rest) => interval((...args) => { w.__fired.push({ at: performance.now(), ms, stack: "interval " + String(f).slice(0, 120) }); f(...args); }, ms, ...rest);
  w.__inputs = [];
  // The edit's own input: the first pointerup, click or keydown after the harness arms it.
  for (const type of ["pointerup", "click", "keydown"]) addEventListener(type, (e) => { if (w.__armed) { w.__armed = false; w.__inputs.push({ t: e.timeStamp, handled: performance.now(), type }); } }, true);
  w.__drawn = [];
  w.__dfPerf = {
    drawn(s, b) {
      const e = { t: performance.now(), doc: JSON.stringify(s.document), state: JSON.stringify({ ...s.state, ...s.values }), boxes: [...b.tiles].map(([i, x]) => [i, x.x, x.y, x.w, x.h]), raf: 0 };
      w.__drawn.push(e);
      requestAnimationFrame((frameTime) => { e.raf = performance.now(); e.frameTime = frameTime; });
    },
  };
  w.__samples = [];
  w.__frames = [];
  w.__sampling = false;
  w.__watching = true;
  let last = 0;
  const tick = (ts) => {
    if (w.__sampling) {
      const root = document.querySelector("lumilang-displays")?.shadowRoot;
      const glass = root?.querySelector(".glass");
      if (glass) {
        const g = glass.getBoundingClientRect();
        const rects = [...root.querySelectorAll(".glass .tile.hit")].map((el) => {
          const r = el.getBoundingClientRect();
          return [Number(el.dataset.index), r.left - g.left, r.top - g.top, r.width, r.height];
        });
        w.__samples.push({ drawn: w.__drawn.length - 1, scale: g.width, rects });
      }
      if (last) w.__frames.push([ts, ts - last]);
    }
    last = ts;
    if (w.__watching) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

const shadow = (sel) => `lumilang-displays >> ${sel}`;
const frame = (page) => page.evaluate(() => new Promise((ok) => requestAnimationFrame(() => ok())));

async function waitDrawn(page, since, prevDoc) {
  return page.evaluate(async ({ since, prevDoc }) => {
    const t0 = performance.now();
    for (;;) {
      const input = window.__inputs.at(-1);
      const d = input && window.__drawn.slice(since).find((e) => e.doc !== prevDoc && e.raf && e.t >= input.t);
      const frames = d && window.__frames.filter(([ts]) => ts > input.handled && ts <= d.frameTime).length;
      if (d) return { frames, latency: d.raf - input.t, input: input.type, commit: d.t - input.t, t0: input.t, t1: d.raf };
      if (performance.now() - t0 > 5000) return null;
      await new Promise((ok) => setTimeout(ok, 5));
    }
  }, { since, prevDoc });
}

async function tileBox(page, index) {
  return page.locator(shadow(`.glass .tile.hit[data-index="${index}"]`)).boundingBox({ timeout: 2000 }).catch(() => null);
}

async function runCase(browser, base, c, idleFrom = null) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  await page.addInitScript(instrument);
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(`${base}/?design=${c.design}`);
  await page.locator(shadow(".glass .tile.hit")).first().waitFor({ timeout: 60000 });
  await page.waitForTimeout(1500);
  // HA-15: a baseline is a 1x figure; frame times of a glass drawn at 2x describe no panel.
  const density = await page.evaluate(() => document.querySelector("lumilang-displays").shadowRoot.querySelector(".glass canvas.render")?._density);
  if (density !== 1) throw new Error(`the glass is drawn at density ${density}: perf records 1x figures only`);
  const glass = BOARDS[c.board];
  const glassW = glass.w;
  const lastDoc = () => page.evaluate(() => window.__drawn.at(-1)?.doc ?? null);
  const results = [];
  const drag = [];
  await page.evaluate(() => { window.__sampling = true; });
  const stopTrace = await traceCpu(page);
  const kinds = ["resize", "move", "add", "remove", "replace"];
  let adds = 0;
  const missed = Object.fromEntries(kinds.map((kd) => [kd, 0]));
  const skipped = Object.fromEntries(kinds.map((kd) => [kd, 0]));
  const arm = () => page.evaluate(() => { window.__armed = true; });
  for (let n = 0; results.length < EDITS && n < EDITS * 3; n++) {
    const kind = kinds[n % kinds.length];
    const skip = () => { skipped[kind]++; if (VERBOSE) console.log(n, kind, "skipped"); };
    const since = await page.evaluate(() => window.__drawn.length);
    const prev = await lastDoc();
    // The tile edited: the second the screen shows (else its first); an add can push a tile onto the next screen.
    const shownTiles = await page.evaluate(() => [...document.querySelector("lumilang-displays").shadowRoot.querySelectorAll(".glass .tile.hit")].map((t) => Number(t.dataset.index)).sort((a, b) => a - b));
    const k = shownTiles[1] ?? shownTiles[0] ?? 0;
    // Select tile k (a click that changes no document).
    const sel = async () => {
      const b = await tileBox(page, k);
      if (!b) {
        if (VERBOSE && !globalThis.__shot) { globalThis.__shot = 1; await page.screenshot({ path: join(OUT, "no-tile.png") }); }
        if (VERBOSE) console.log(n, kind, "no tile", k, await page.evaluate(() => [...document.querySelector("lumilang-displays").shadowRoot.querySelectorAll(".glass .tile")].map((t) => t.dataset.index + (t.classList.contains("hit") ? "h" : "")).join(" ")));
        return false;
      }
      await page.mouse.click(b.x + b.width / 2, b.y + b.height / 2);
      await page.waitForTimeout(40);
      return true;
    };
    if (kind === "resize") {
      if (!(await sel())) { skip(); continue; }
      // The other of 1×1 and 2×1: the tile's own size is pressed.
      const now2 = await page.locator(shadow(`.sizes button[aria-pressed="true"]`)).filter({ hasText: "2×1" }).count();
      const btn = page.locator(shadow(`.sizes button:not([disabled])`)).filter({ hasText: now2 ? "1×1" : "2×1" });
      if (!(await btn.count())) { skip(); continue; }
      await arm();
      await btn.first().click();
    } else if (kind === "move") {
      if (!(await sel())) { skip(); continue; }
      // The screen's second tile one place left, and back next time: always a move, and the design stays as it was.
      await arm();
      await page.keyboard.press("ArrowLeft");
    } else if (kind === "add") {
      const row = page.locator(shadow(`[role="listitem"]`)).nth(adds++ % 8);
      const from = await row.boundingBox(), to = await tileBox(page, k);
      if (!from || !to) { skip(); continue; }
      await page.waitForTimeout(300); // the drag alone: the last edit's work done
      await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
      await page.mouse.down();
      const steps = 12;
      await page.evaluate(() => { window.__dragFrom = window.__frames.length; });
      for (let s = 1; s <= steps; s++) {
        await page.mouse.move(from.x + ((to.x + 4 - from.x) * s) / steps, from.y + ((to.y + to.height / 2 - from.y) * s) / steps);
        await frame(page);
      }
      await page.waitForTimeout(80);
      drag.push(...(await page.evaluate(() => window.__frames.slice(window.__dragFrom))).map((f, i) => [...f, i]));
      await arm();
      await page.mouse.up();
    } else if (kind === "remove") {
      // The tile the add before put in (still selected, if on another screen too): each cycle leaves the design as it
      // found it.
      const rm = page.locator(shadow(`.insp button.btn.danger`)).filter({ hasText: "Remove tile" });
      if (!(await rm.count())) { skip(); continue; }
      await arm();
      await rm.first().click();
    } else if (kind === "replace") {
      if (!(await sel())) { skip(); continue; }
      const change = page.locator(shadow(`.insp button.btn.text`)).first();
      if (!(await change.count())) { skip(); continue; }
      await change.click();
      // A device not on the screen yet: two identical tiles would make a later move no change at all.
      const onScreen = await page.evaluate(() => [...document.querySelector("lumilang-displays").shadowRoot.querySelectorAll(".glass .tile.hit")].map((t) => t.getAttribute("aria-label").split(",")[0]));
      const opts = page.locator(shadow(`[role="dialog"] [role="option"]`));
      const names = await opts.evaluateAll((els) => els.map((e) => e.querySelector(".t div")?.textContent ?? ""));
      // One-row devices only: a resize of a shade or a thermostat can take two rows and leave one tile on the screen.
      const simple = ["Ceiling", "Counter strip", "Hall", "Desk lamp", "Coffee machine", "Towels", "Towel heater", "Guest mode", "Night lights", "Siren"];
      const pick = names.findIndex((nm, j) => j >= n % 5 && simple.includes(nm) && !onScreen.includes(nm));
      if (pick < 0) { await page.keyboard.press("Escape"); skip(); continue; }
      const opt = opts.nth(pick);
      await arm();
      await opt.click();
    }
    const got = await waitDrawn(page, since, prev);
    // An edit that never reaches the glass is the failure HA-1 is about: counted, and in the numbers at 5 s.
    if (got) results.push({ kind, ...got });
    else { missed[kind]++; results.push({ kind, frames: 300, latency: 5000, input: "none", commit: 5000 }); }
    if (VERBOSE) console.log(n, kind, got ? got.latency.toFixed(1) : "no new frame");
    await page.waitForTimeout(60);
  }
  await page.evaluate(() => { window.__sampling = false; });
  const cpu = await stopTrace();
  for (const r of results) r.cpu = r.t0 == null ? r.latency : cpu(r.t0, r.t1);
  // Each drag frame with the main thread's own work in it: a long frame the editor did not fill is the runner's.
  const dragFrames = drag.map(([ts, dt, at]) => ({ dt, cpu: cpu(ts - dt, ts), at, why: () => cpu.why(ts - dt, ts) }));
  // The idle glass: nothing changes for 2 s, once it has parked. Its gates fail at once, so an attempt after the first
  // can only re-measure a pass: attempt 1's figures are carried instead of paying the wait and the trace again.
  const idle = idleFrom ?? (await idleWork(page));
  // Every sampled frame's outlines against the renderer's own boxes for the document then on the glass.
  const truth = await page.evaluate(async (glass) => {
    const { run } = await import("/bundle/wasi.js");
    const module = await WebAssembly.compile(await (await fetch("/bundle/render.wasm")).arrayBuffer());
    const out = {};
    const docs = [...new Set(window.__samples.map((s) => s.drawn).filter((i) => i >= 0))];
    for (const i of docs) {
      const d = window.__drawn[i];
      const r = await run(module, { args: ["render", "--size", `${glass.w}x${glass.h}`, "--dpi", String(glass.dpi), "--shape", glass.shape, "--nav", "gesture", "--scale", "1", "--seed", "1", "--doc", "/doc.lumi.json", "--state", d.state], files: new Map([["doc.lumi.json", new TextEncoder().encode(d.doc)]]) });
      out[i] = String(r.stdout).split("\n").filter((l) => l.startsWith("@@W ")).map((l) => JSON.parse(l.slice(4))).filter((w) => /^t\d+$/.test(w.name ?? ""))
        .reduce((m, w) => (m[w.name.slice(1)] ??= [w.x, w.y, w.w, w.h], m), {});
    }
    return out;
  }, glass);
  const samples = await page.evaluate(() => window.__samples);
  let bad = 0, checked = 0;
  const badFrames = [];
  for (const s of samples) {
    const want = truth[s.drawn];
    if (!want) continue;
    const k = s.scale / glassW;
    checked++;
    const miss = s.rects.length !== Object.keys(want).length || s.rects.some(([i, x, y, w, h]) => {
      const b = want[i];
      return !b || [x - b[0] * k, y - b[1] * k, w - b[2] * k, h - b[3] * k].some((d) => Math.abs(d) > 1.01);
    });
    if (miss) { bad++; if (badFrames.length < 5) badFrames.push({ ...s, want, k }); }
  }
  await page.close();
  const sorted = (xs) => xs.slice().sort((a, b) => a - b);
  const q = (xs, p) => xs[Math.min(xs.length - 1, Math.floor(p * xs.length))];
  const lat = sorted(results.map((r) => r.latency)), cpus = sorted(results.map((r) => r.cpu));
  const byKind = Object.fromEntries(kinds.map((kd) => {
    const l = sorted(results.filter((r) => r.kind === kd).map((r) => r.latency));
    const c = sorted(results.filter((r) => r.kind === kd).map((r) => r.cpu));
    const waits = sorted(results.filter((r) => r.kind === kd).map((r) => r.frames));
    return [kd, { n: l.length, frames_p95: q(waits, 0.95), fastest: l[0], p50: q(l, 0.5), p95: q(l, 0.95), cpu_p95: q(c, 0.95) }];
  }));
  // A long frame in which the main thread did next to nothing (CI: 50-83 ms holding 0-7 ms, one in ~1150 frames, in
  // runs of editor-free commits too) is the runner or the compositor stalling, not the editor: only a frame holding
  // at least STALL_WORK ms of main-thread work counts as the editor's. The raw longest frame stays in the report.
  const longFrames = dragFrames.filter((f) => f.dt > 20 && f.cpu >= STALL_WORK);
  return {
    case: c.label, board: c.board, design: c.design, edits: lat.length, missed, skipped, p50: q(lat, 0.5), p95: q(lat, 0.95), max: lat.at(-1),
    cpu_p50: q(cpus, 0.5), cpu_p95: q(cpus, 0.95), edit_max_frames: Math.max(...results.map((r) => r.frames)), byKind,
    frames_checked: checked, frames_disagreeing: bad, disagreeing_examples: badFrames,
    drag_frames: dragFrames.length, drag_max_frame: Math.max(0, ...dragFrames.filter((f) => f.cpu >= STALL_WORK).map((f) => f.dt)), drag_raw_max_frame: Math.max(0, ...dragFrames.map((f) => f.dt)), drag_frames_over_20ms: longFrames.length,
    drag_max_work: Math.max(0, ...dragFrames.map((f) => f.cpu)), drag_long_frames: longFrames,
    drag_busiest: dragFrames.slice().sort((a, b) => b.cpu - a.cpu).slice(0, 5).map((f, i) => ({ ...f, why: i < 2 ? f.why() : undefined })),
    idle, idle_renders: idle.renders, idle_steps: idle.steps,
    idle_glass_ms: idle.glass_ms, idle_task_ms: idle.task_ms,
    // The idle glass's own callbacks against one edit's CPU, both from this run on this machine: a figure the runner's
    // speed largely cancels out of, where a constant calibrated on one machine did not (#23).
    idle_seconds: idle.seconds, idle_share: idle.glass_ms / q(cpus, 0.5), idle_extra: idle.extra,
    idle_settle_ms: idle.settle_ms, idle_settled: idle.settled,
    idle_extra_why: idle.extra_why, idle_dom: idle.dom, errors,
  };
}

/** Why `r` misses perf/limits.json: `[noisy, why]`, noisy where only wall time says so (a starved runner can). */
function verdict(r, limits) {
  const l = limits[r.board];
  const fails = [];
  const hard = (why) => fails.push([false, why]), wall = (why) => fails.push([true, why]);
  // A limit that is missing, or a number that didn't come out, is a check that cannot run: a failure, not a pass.
  for (const k of ["edit_frames", "edit_fastest_ms", "cpu_p95_ms", "drag_frame_ms", "drag_work_ms", "idle_renders", "idle_share", "idle_extra"]) if (!Number.isFinite(l?.[k])) hard(`perf/limits.json has no ${k}`);
  for (const k of ["edit_max_frames", "cpu_p95", "drag_max_frame", "drag_max_work", "idle_renders", "idle_share", "idle_extra"]) if (!Number.isFinite(r[k])) hard(`no ${k} was measured`);
  if (fails.length) return fails;
  if (r.edits < EDITS) hard(`${r.edits} of ${EDITS} edits made`);
  const miss = Object.values(r.missed).reduce((a, b) => a + b, 0);
  if (miss) hard(`${miss} edits never reached the glass (${JSON.stringify(r.missed)})`);
  for (const [kd, v] of Object.entries(r.byKind)) if (v.n < (EDITS / 5) * 0.9) hard(`only ${v.n} ${kd} edits (skipped ${r.skipped[kd]})`);
  if (!r.frames_checked) hard("no frame's outlines were checked");
  if (r.frames_disagreeing) hard(`${r.frames_disagreeing} frames whose outlines disagree with the glass`);
  if (!r.drag_frames) hard("no drag was measured");
  if (r.cpu_p95 > l.cpu_p95_ms) hard(`main-thread CPU p95 ${r.cpu_p95.toFixed(1)} ms over the limit ${l.cpu_p95_ms} ms`);
  if (!r.edit_max_frames) hard("no animation frame was counted in any edit");
  for (const [kd, v] of Object.entries(r.byKind)) {
    if (!(v.frames_p95 <= l.edit_frames)) hard(`${kd}: p95 of ${v.frames_p95} animation frames from the edit to the glass showing it, over ${l.edit_frames}`);
    if (!(v.fastest <= l.edit_fastest_ms)) hard(`${kd}: the fastest edit took ${v.fastest?.toFixed(1)} ms, over ${l.edit_fastest_ms} ms`);
  }
  if (r.drag_max_work > l.drag_work_ms) wall(`a drag frame holding ${r.drag_max_work.toFixed(1)} ms of main-thread work, over ${l.drag_work_ms} ms`);
  if (r.drag_max_frame > l.drag_frame_ms) wall(`a drag frame of ${r.drag_max_frame.toFixed(1)} ms, over ${l.drag_frame_ms} ms`);
  if (!r.idle_renders) hard("an idle glass asked the renderer for no frame at all: its clock would stop");
  const never = r.idle_settled ? "" : ` (it never parked in the ${SETTLE_MS} ms before the span, so the span holds its settle)`;
  if (r.idle_renders > l.idle_renders) hard(`an idle glass asked the renderer for ${r.idle_renders} frames in ${r.idle_seconds} s, over ${l.idle_renders}${never}`);
  if (r.idle_share > l.idle_share) hard(`an idle glass spends ${r.idle_share.toFixed(2)} of one edit's main-thread CPU time, over ${l.idle_share}${never}`);
  if (r.idle_extra > l.idle_extra) hard(`an idle page ran ${r.idle_extra} animation frames or timers (${r.idle_extra_why}) beyond the glass's own ${r.idle_steps}, over ${l.idle_extra}`);
  return fails;
}

const server = await serve();
const base = `http://127.0.0.1:${server.address().port}`;
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
const limits = JSON.parse(readFileSync(join(HERE, "limits.json"), "utf8"));
const report = [];
const fails = [];
const f = (x) => (x == null ? "-" : x.toFixed(1));
try {
  for (const c of CASES.filter((x) => !ONLY || x.design === ONLY)) {
    // A miss that only wall time shows is measured again, up to ATTEMPTS times: a regression misses every time, a
    // starved runner seldom twice. A miss in CPU time or correctness fails at once.
    for (let attempt = 1; ; attempt++) {
      const r = await runCase(browser, base, c, attempt > 1 ? report.at(-1).idle : null);
      r.attempt = attempt;
      report.push(r);
      console.log(`${r.case}${attempt > 1 ? ` (attempt ${attempt})` : ""}: edits ${r.edits} p50 ${f(r.p50)} p95 ${f(r.p95)} max ${f(r.max)} ms, main-thread CPU p50 ${f(r.cpu_p50)} p95 ${f(r.cpu_p95)} ms, shown within ${r.edit_max_frames} animation frames | frames checked ${r.frames_checked}, disagreeing ${r.frames_disagreeing} | drag max frame ${f(r.drag_max_frame)} ms (raw ${f(r.drag_raw_max_frame)}; most work in one ${f(r.drag_max_work)} ms), over 20 ms ${r.drag_frames_over_20ms}/${r.drag_frames} | idle renders ${r.idle_renders} in ${r.idle_steps} callbacks over ${r.idle_seconds} s, glass CPU ${f(r.idle_glass_ms)} ms = ${r.idle_share.toFixed(2)} of an edit's (main thread ${f(r.idle_task_ms)} ms), extra ${r.idle_extra} (${r.idle_extra_why}), DOM ${r.idle_dom}, parked after ${r.idle_settle_ms} ms${r.idle_settled ? "" : " (never)"}`);
      for (const [k, v] of Object.entries(r.byKind)) console.log(`    ${k.padEnd(8)} n ${v.n} frames p95 ${v.frames_p95} fastest ${f(v.fastest)} p50 ${f(v.p50)} p95 ${f(v.p95)} CPU p95 ${f(v.cpu_p95)}`);
      for (const lf of r.drag_long_frames.slice(0, 5)) console.log(`    long drag frame ${f(lf.dt)} ms (frame ${lf.at} of its drag), main-thread work ${f(lf.cpu)} ms`);
      console.log(`    busiest drag frames: ${r.drag_busiest.map((x) => `${f(x.cpu)} ms (frame ${x.at}, ${f(x.dt)} ms long)`).join(", ")}`);
      for (const x of r.drag_busiest.filter((b) => b.why)) console.log(`      in it: ${x.why}`);
      if (r.errors.length) console.log("  page errors:", r.errors.slice(0, 3));
      if (!CHECK) break;
      const v = verdict(r, limits);
      for (const [noisy, why] of v) console.log(`    ${noisy ? "wall time" : "FAIL"}: ${why}`);
      if (!v.length) break;
      if (v.some(([noisy]) => !noisy) || attempt >= ATTEMPTS) { fails.push(...v.map(([, why]) => `${r.case}: ${why}`)); break; }
    }
  }
} finally {
  await browser.close();
  server.close();
}
mkdirSync(OUT, { recursive: true });
writeFileSync(join(OUT, "perf.json"), JSON.stringify(report, null, 1));
if (CHECK) {
  if (fails.length) { console.error(fails.join("\n")); process.exit(1); }
  console.log("within perf/limits.json");
}
