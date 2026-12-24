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

/** What `page` does while nothing changes: its main-thread CPU time as a multiple of a fixed loop's in the same frames
 * (`work`; what slows a runner slows both), and the callbacks, timers, layouts and paints beyond the glass's one callback
 * a frame (`extra`, a count). */
export async function idleWork(page) {
  await page.evaluate(() => {
    window.__watching = false; // the frame sampler of perf/run.mjs is not the editor's work
    const memory = new Int32Array(16384);
    window.__calibrating = true;
    function calibrate() {
      let x = 1;
      for (let i = 0; i < 300000; i++) { x = (Math.imul(x, 1103515245) + 12345) | 0; memory[(x >>> 8) & 16383] += x; }
      if (window.__calibrating) requestAnimationFrame(calibrate);
    }
    requestAnimationFrame(calibrate);
  });
  await page.waitForTimeout(1500);
  const stop = await traceCpu(page);
  await page.waitForTimeout(2000);
  const { main } = await stop();
  await page.evaluate(() => { window.__calibrating = false; });
  const named = (...names) => main.filter((e) => names.includes(e.name));
  const cpu = (list) => list.reduce((sum, e) => sum + (e.tdur ?? 0) / 1000, 0);
  const loop = named("FunctionCall").filter((e) => e.args?.data?.functionName === "calibrate");
  const work = cpu(named("ThreadControllerImpl::RunTask")) / cpu(loop) - 1;
  const extra = Math.max(0, named("FireAnimationFrame").length - 2 * loop.length) + named("TimerFire", "Layout", "UpdateLayoutTree", "Paint").length;
  return { work, extra, frames: loop.length, loop_ms: cpu(loop) / loop.length };
}
