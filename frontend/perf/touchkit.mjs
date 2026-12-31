/* Real touch for the browser tests: CDP Input.dispatchTouchEvent, as display-fleet's docs/verify_*.mjs drive the LumiLang
 * canvas. Thin on purpose: targets are points today; once display-fleet-private's touch-surface overlay is loaded in a
 * test setup (never shipped), they come from its data-lumilang-* elements instead. The page's context needs hasTouch. */
export async function touchkit(page) {
  const cdp = await page.context().newCDPSession(page);
  const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
  const send = (type, points) =>
    cdp.send("Input.dispatchTouchEvent", { type, touchPoints: points.map(([x, y]) => ({ x, y, id: 1, radiusX: 4, radiusY: 4, force: 1 })) });
  const path = async (from, to, steps, hold) => {
    await send("touchStart", [from]);
    if (hold) await wait(hold);
    for (let k = 1; k <= steps; k++) {
      await send("touchMove", [[from[0] + ((to[0] - from[0]) * k) / steps, from[1] + ((to[1] - from[1]) * k) / steps]]);
      await wait(30); // the renderer reads its pointer every 33 ms: each step is seen
    }
    await send("touchEnd", []);
  };
  return {
    tap: async (at) => { await send("touchStart", [at]); await wait(60); await send("touchEnd", []); },
    longPress: async (at, ms = 600) => { await send("touchStart", [at]); await wait(ms); await send("touchEnd", []); },
    /** A finger held `hold` ms (the editor's long-press is 400), then moved: a drag. */
    drag: (from, to, { hold = 500, steps = 12 } = {}) => path(from, to, steps, hold),
    swipe: (from, to) => path(from, to, 10, 0),
    /** A finger held `hold` ms, moved to `via`, kept there `pause` ms, then moved to `to` and lifted: a drag that waits
     * at the glass's edge for the page to turn (HA-60). `started` and `turned` say when the page did its part: a busy
     * machine does it later, and a person waits until they see it. Each is waited for 5 s at most. */
    dragVia: async (from, via, to, { hold = 500, pause = 700, steps = 10, started, turned } = {}) => {
      const until = async (seen) => { for (let k = 0; seen && k < 100 && !(await seen()); k++) await wait(50); };
      await send("touchStart", [from]);
      await wait(hold);
      await until(started);
      let at = from;
      for (const [goal, n] of [[via, steps], [to, steps]]) {
        const start = at;
        for (let k = 1; k <= n; k++) { at = [start[0] + ((goal[0] - start[0]) * k) / n, start[1] + ((goal[1] - start[1]) * k) / n]; await send("touchMove", [at]); await wait(30); }
        if (goal === via) { await wait(pause); await until(turned); }
      }
      await send("touchEnd", []);
    },
  };
}
