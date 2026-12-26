/* The page's main-thread CPU time over a span of its own clock (performance.now()), from a Chromium trace's thread
 * time (tdur). A shared runner stretches wall time when it is starved; CPU time is the editor's own work. */

/** Starts tracing `page`; `stop()` resolves to `cpu(t0, t1)`: main-thread CPU ms between two performance.now() times. */
export async function traceCpu(page) {
  const cdp = await page.context().newCDPSession(page);
  const events = [];
  cdp.on("Tracing.dataCollected", (e) => { for (const x of e.value) if (x.ph === "X" || x.ph === "M" || x.name === "df-sync") events.push(x); });
  await cdp.send("Tracing.start", { traceConfig: { includedCategories: ["toplevel", "blink.user_timing", "devtools.timeline"] }, transferMode: "ReportEvents" });
  await page.evaluate(() => performance.mark("df-sync"));
  return async function stop() {
    const done = new Promise((ok) => cdp.once("Tracing.tracingComplete", ok));
    await cdp.send("Tracing.end");
    await done;
    await cdp.detach();
    const sync = events.find((e) => e.name === "df-sync");
    const main = events.find((e) => e.name === "thread_name" && e.args?.name === "CrRendererMain" && e.pid === sync?.pid);
    if (!sync || !main) throw new Error("the trace has no df-sync mark or no renderer main thread");
    const offset = sync.ts / 1000 - sync.args.data.startTime; // trace ms = page ms + offset
    const all = events.filter((e) => e.ph === "X" && e.pid === main.pid && e.tid === main.tid && e.name === "ThreadControllerImpl::RunTask" && e.tdur != null)
      .map((e) => [e.ts / 1000 - offset, (e.ts + e.dur) / 1000 - offset, e.tdur / 1000]).sort((x, y) => x[0] - y[0]);
    // Outermost tasks only: a task run inside another (a nested run loop) is already in the outer one's time.
    const tasks = [];
    for (const t of all) if (!tasks.length || t[0] >= tasks.at(-1)[1]) tasks.push(t);
    // A task partly inside the span counts for the share of its wall time that is inside.
    const cpu = (t0, t1) => tasks.reduce((sum, [a, b, c]) => {
      const over = Math.min(b, t1) - Math.max(a, t0);
      return over > 0 ? sum + (b > a ? (c * over) / (b - a) : c) : sum;
    }, 0);
    // What the main thread did in a span: its traced events' CPU ms by name, the most first (nested ones overlap).
    const named = events.filter((e) => e.ph === "X" && e.pid === main.pid && e.tid === main.tid && e.tdur != null && e.name !== "ThreadControllerImpl::RunTask")
      .map((e) => [e.ts / 1000 - offset, (e.ts + e.dur) / 1000 - offset, e.tdur / 1000, e.name]);
    cpu.why = (t0, t1) => {
      const by = new Map();
      for (const [a, b, c, n] of named) if (a < t1 && b > t0) by.set(n, (by.get(n) ?? 0) + c);
      return [...by].sort((x, y) => y[1] - x[1]).slice(0, 6).map(([n, ms]) => `${n} ${ms.toFixed(1)}`).join(", ");
    };
    cpu.main = events.filter((e) => e.ph === "X" && e.pid === main.pid && e.tid === main.tid);
    return cpu;
  };
}

/** The longest wait for the glass to park; a glass that never does is measured as it is. */
export const SETTLE_MS = 6000;

/** Waits until `page`'s glass has parked on its timer, which the glass reports itself (PanelPreview's `park`). */
async function waitUntilParked(page) {
  const started = Date.now();
  const settled = await page.waitForFunction(() => window.__dfPerf.parked, null, { timeout: SETTLE_MS, polling: 50 }).then(() => true, () => false);
  return { settle_ms: Date.now() - started, settled };
}

/** What `page` does while nothing changes, over `seconds`: how many callbacks its glass ran (`steps`), how many of
 * those asked the renderer for a frame (`renders`), the CPU time those callbacks cost (`glass_ms`), the main thread's
 * whole CPU time (`task_ms`, a level), the animation frames and timers beyond the ones the glass owns (`extra`), and
 * the page's layout and paint work (`dom`, a level).
 *
 * The span starts once the glass says it has parked, not after a fixed wait a loaded runner outlasts: a span begun
 * inside the settle counts the settle's frames against an idle glass (perf/limits.json's note has the readings).
 * `settle_ms` is how long that wait took, `settled` whether the glass parked within SETTLE_MS.
 *
 * `steps`, `renders` and `extra` are counts, which a runner's speed does not move: a starved runner can only lower
 * them. `glass_ms` is the glass's own callbacks alone and is read against an edit's CPU in the same run (perf/run.mjs's
 * `idle_share`), never against a constant. `task_ms` is not gated: most of it is Chromium's own frame pipeline for a
 * 1440x900 page (measured: 616 tasks in 2 s against 122 animation frames, 136 ms of which 23 ms was the glass's), a
 * floor that differs by machine -- the reason a frozen ratio over it decided by runner (lumilang-homeassistant#23). */
export async function idleWork(page, seconds = 2) {
  await page.evaluate(() => {
    window.__watching = false; // the frame sampler of perf/run.mjs is not the editor's work
    // The glass counts its own callbacks and renders (PanelPreview's `step`), so nothing here drives a frame of its
    // own: an idle glass that asks for no animation frame must leave the page with none.
    window.__dfPerf = Object.assign(window.__dfPerf ?? {}, {
      steps: 0, renders: 0, parked: false,
      tick() { this.steps++; }, render() { this.renders++; }, park(on) { this.parked = on; },
    });
  });
  const { settle_ms, settled } = await waitUntilParked(page);
  const before = await page.evaluate(() => [window.__dfPerf.steps, window.__dfPerf.renders]);
  const stop = await traceCpu(page);
  const from = await page.evaluate(() => {
    window.__changed = [];
    const root = document.querySelector("lumilang-displays").shadowRoot;
    new MutationObserver((list) => { for (const m of list) window.__changed.push({ at: performance.now(), type: m.type, on: (m.target.className ?? m.target.parentElement?.className ?? "") + "", attribute: m.attributeName, html: (m.target.outerHTML ?? m.target.textContent ?? "").slice(0, 160), added: m.addedNodes.length, removed: [...m.removedNodes].map((n) => (n.outerHTML ?? n.textContent ?? "").slice(0, 120)) }); }).observe(root, { subtree: true, childList: true, attributes: true, characterData: true });
    return performance.now();
  });
  await page.waitForTimeout(seconds * 1000);
  const diag = await page.evaluate((t) => ({ fired: (window.__fired ?? []).filter((x) => x.at >= t && x.ms !== 250).map((x) => ({ ...x, at: x.at - t })), changed: window.__changed.slice(0, 8).map((x) => ({ ...x, at: x.at - t })) }), from);
  if (diag.fired.length || diag.changed.length) console.log("DIAG", JSON.stringify(diag));
  // Read before the trace is stopped: a callback between the two would otherwise count against the trace's events and
  // hide an added timer, which is the one direction that must not be hidden.
  const [steps, renders] = await page.evaluate((was) => [window.__dfPerf.steps - was[0], window.__dfPerf.renders - was[1]], before);
  const { main } = await stop();
  const named = (...names) => main.filter((e) => names.includes(e.name));
  const cpuOf = (list) => list.reduce((sum, e) => sum + (e.tdur ?? 0) / 1000, 0);
  // Every animation frame and timer the page ran, the glass's own included, so a loop, an interval or a second
  // renderer anywhere on the page shows here whatever it costs; `extra_why` names them, so one run says what it was.
  const fired = named("FireAnimationFrame", "TimerFire");
  const beyond = fired.slice(steps);
  const extra = beyond.length;
  // The page's layout and paint work, a level and not a gate: the editor's own DOM settles after the edits this run
  // made, and a glass that draws while idle needs a render, which `renders` already counts.
  const dom = named("Layout", "UpdateLayoutTree", "Paint");
  const counted = (list) => [...list.reduce((m, e) => m.set(e.name, (m.get(e.name) ?? 0) + 1), new Map())].map(([n, k]) => `${n} x${k}`).join(", ") || "none";
  return {
    steps, renders, extra, seconds, settle_ms, settled, extra_why: counted(beyond),
    dom: counted(dom),
    glass_ms: cpuOf(fired),
    task_ms: cpuOf(named("ThreadControllerImpl::RunTask")),
  };
}
