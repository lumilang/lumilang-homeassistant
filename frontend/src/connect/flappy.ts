/* The glass's waiting game on "Connect your own AI" (the page's emulator, before an assistant has drawn anything): a
 * Flappy-style bird as a LumiLang document, played by the browser as a Try it session's server would. The panel's own
 * renderer draws it; this module is the server: it sends the document once, then a state patch per tick, and a tap on
 * the glass comes back as the emit `flap`. Every shape is a polygon whose points read the state, so nothing relayouts.
 * Nobody tapping: it plays itself; a tap hands it over; a crash shows the score and goes back to playing itself. */
import type { TrySession } from "../api/types";
import { calc, check, read } from "../compile/value";

/** The world, in the glass box's own 0-100 units (x across, y down). */
const GROUND = 86;
const BIRD_X = 28;
const PIPE_W = 11;
const GAP = 14; // half the opening
const SPACING = 46;
const PIPES = 3;
const SPEED = 26; // across per second
const GRAVITY = 230; // down per second²
const FLAP = -62;
const TICK_MS = 40;
const OVER_MS = 2600;

const r1 = (v: number) => Math.round(v * 10) / 10;

/** The document for a glass of w x h pixels: the bird's shape is drawn in pixels, so it stays round on any glass. */
export function flappyDocument(w: number, h: number): Record<string, unknown> {
  const kx = 100 / w, ky = 100 / h;
  // A point of the bird, (dx, dy) pixels from its centre, turned by `ba` degrees about it.
  const bird = (dx: number, dy: number) => ({
    x: calc(`${BIRD_X} + (${dx} * cos(ba) - ${dy} * sin(ba)) * ${kx.toFixed(4)}`),
    y: calc(`by + (${dx} * sin(ba) + ${dy} * cos(ba)) * ${ky.toFixed(4)}`),
  });
  const R = Math.round(Math.min(w, h) * 0.04) + 4; // the bird's radius, in pixels
  const ring = (n: number, rx: number, ry: number, ox = 0, oy = 0) =>
    Array.from({ length: n }, (_, i) => bird(Math.round(ox + rx * Math.cos((i * 2 * Math.PI) / n)), Math.round(oy + ry * Math.sin((i * 2 * Math.PI) / n))));
  const shape = (cls: string, points: unknown[]) => ({ type: "polygon", class: cls, width: "100%", height: "100%", points });
  const rect = (cls: string, x0: string | number, y0: string | number, x1: string | number, y1: string | number) => {
    const c = (v: string | number) => (typeof v === "number" ? v : calc(v));
    return shape(cls, [[c(x0), c(y0)], [c(x1), c(y0)], [c(x1), c(y1)], [c(x0), c(y1)]].map(([x, y]) => ({ x, y })));
  };
  const at = (pts: number[][]) => pts.map(([x, y]) => ({ x, y }));
  return {
    lumilang: 1,
    id: "flappy",
    classes: {
      sky: { "background-color": "#4ec0ca", "gradient-to": "#c4f0f2", "gradient-direction": "to-bottom" },
      cloud: { "fill-color": "#eafbfc" },
      city: { "fill-color": "#a5e3c8" },
      pipe: { "fill-color": "#74bf2e", "stroke-color": "#3f6b17", "stroke-width": 2 },
      lip: { "fill-color": "#8fd93f", "stroke-color": "#3f6b17", "stroke-width": 2 },
      ground: { "fill-color": "#ded895" },
      grass: { "fill-color": "#73bf2e" },
      stripe: { "fill-color": "#9ee04f" },
      body: { "fill-color": "#f8d02c", "stroke-color": "#5a3a12", "stroke-width": 2 },
      wing: { "fill-color": "#fff6c2", "stroke-color": "#5a3a12", "stroke-width": 1 },
      eye: { "fill-color": "#ffffff", "stroke-color": "#5a3a12", "stroke-width": 1 },
      pupil: { "fill-color": "#202020" },
      beak: { "fill-color": "#f2701f", "stroke-color": "#5a3a12", "stroke-width": 1 },
      score: { color: "#ffffff", font: "display" },
      hint: { color: "#ffffff", font: "title" },
    },
    root: {
      type: "box", id: "game", class: "sky", width: "fill", height: "fill",
      on: { tap: "flap" },
      children: [
        // The whole scene is one widget, drawn back to front.
        { type: "shapes", width: "fill", height: "fill", children: [
          shape("cloud", at([[6, 64], [12, 58], [19, 60], [24, 55], [31, 59], [36, 64]])),
          shape("cloud", at([[58, 66], [64, 60], [71, 61], [77, 56], [86, 60], [92, 66]])),
          shape("city", at([[0, 86], [0, 72], [8, 72], [8, 66], [16, 66], [16, 75], [27, 75], [27, 63], [36, 63], [36, 74], [52, 74], [52, 67], [63, 67], [63, 76], [100, 76], [100, 86]])),
          ...Array.from({ length: PIPES }, (_, i) => {
            const px = `px${i}`, gy = `gy${i}`;
            return [
              rect("pipe", px, 0, `${px} + ${PIPE_W}`, `${gy} - ${GAP + 5}`),
              rect("lip", `${px} - 1`, `${gy} - ${GAP + 5}`, `${px} + ${PIPE_W + 1}`, `${gy} - ${GAP}`),
              rect("pipe", px, `${gy} + ${GAP + 5}`, `${px} + ${PIPE_W}`, GROUND),
              rect("lip", `${px} - 1`, `${gy} + ${GAP}`, `${px} + ${PIPE_W + 1}`, `${gy} + ${GAP + 5}`),
            ];
          }).flat(),
          rect("ground", 0, GROUND, 100, 100),
          rect("grass", 0, GROUND, 100, GROUND + 3),
          ...Array.from({ length: 13 }, (_, i) => shape("stripe", [[`${i * 9} - gx`, GROUND], [`${i * 9 + 4} - gx`, GROUND], [`${i * 9 + 2.5} - gx`, GROUND + 3], [`${i * 9 - 1.5} - gx`, GROUND + 3]]
            .map(([x, y]) => ({ x: calc(String(x)), y })))),
          // The bird: body, wing, eye, beak, all turned with it.
          shape("body", ring(10, R, Math.round(R * 0.82))),
          shape("wing", [bird(-R, -Math.round(R * 0.3)), bird(-Math.round(R * 0.15), 0), bird(-Math.round(R * 0.6), Math.round(R * 0.5))]),
          shape("eye", ring(8, Math.round(R * 0.36), Math.round(R * 0.36), Math.round(R * 0.38), -Math.round(R * 0.32))),
          shape("pupil", ring(4, Math.max(2, Math.round(R * 0.12)), Math.max(2, Math.round(R * 0.12)), Math.round(R * 0.52), -Math.round(R * 0.3))),
          shape("beak", [bird(Math.round(R * 0.6), Math.round(R * 0.05)), bird(Math.round(R * 1.45), Math.round(R * 0.25)), bird(Math.round(R * 0.6), Math.round(R * 0.5))]),
        ] },
        { type: "label", id: "score", class: "score", text: read("score"), at: [50, 13] },
        { type: "label", id: "hint", class: "hint", text: read("hint"), at: [50, 38], hidden: check("show_hint", "==", 0) },
      ],
    },
  };
}

interface World { by: number; vy: number; px: number[]; gy: number[]; gx: number; score: number; passed: boolean[];
  mode: "auto" | "play" | "over"; overAt: number; t: number }

const gapAt = (rand: () => number) => 30 + rand() * 32;

/** One step of the world, `dt` seconds; pure apart from `rand`, so a test can play it. */
export function stepWorld(w: World, dt: number, rand: () => number, now: number): World {
  const n = { ...w, px: [...w.px], gy: [...w.gy], passed: [...w.passed], t: w.t + dt };
  if (n.mode === "over") {
    // The bird falls to the ground, and the game plays itself again after a moment.
    n.vy = Math.min(n.vy + GRAVITY * dt, 120);
    n.by = Math.min(GROUND - 3, n.by + n.vy * dt);
    if (now - n.overAt > OVER_MS) return fresh(rand, "auto");
    return n;
  }
  for (let i = 0; i < PIPES; i++) {
    n.px[i] -= SPEED * dt;
    if (n.px[i] < -PIPE_W - 2) {
      n.px[i] = Math.max(...n.px) + SPACING;
      n.gy[i] = gapAt(rand);
      n.passed[i] = false;
    }
    if (!n.passed[i] && n.px[i] + PIPE_W < BIRD_X) { n.passed[i] = true; n.score++; }
  }
  n.gx = (n.gx + SPEED * dt) % 9;
  if (n.mode === "auto") {
    // The autopilot: flap when below the next opening's middle and falling.
    const next = n.px.map((x, i) => [x, i]).filter(([x]) => x + PIPE_W > BIRD_X - 4).sort((a, b) => a[0] - b[0])[0];
    const aim = next ? n.gy[next[1]] + 5 : 50;
    if (n.by > aim && n.vy > -10) n.vy = FLAP;
  }
  n.vy = Math.min(n.vy + GRAVITY * dt, 120);
  n.by += n.vy * dt;
  if (n.by < 3) { n.by = 3; n.vy = 0; }
  if (n.mode === "play" && hits(n)) { n.mode = "over"; n.overAt = now; }
  return n;
}

/** The bird inside a pipe or on the ground. */
function hits(w: World): boolean {
  if (w.by >= GROUND - 3) return true;
  return w.px.some((x, i) => BIRD_X + 3 > x - 1 && BIRD_X - 3 < x + PIPE_W + 1 && Math.abs(w.by - w.gy[i]) > GAP - 3);
}

function fresh(rand: () => number, mode: World["mode"]): World {
  const px = Array.from({ length: PIPES }, (_, i) => 70 + i * SPACING);
  return { by: 45, vy: 0, px, gy: px.map(() => gapAt(rand)), gx: 0, score: 0, passed: px.map(() => false), mode, overAt: 0, t: 0 };
}

/** The words the glass shows, in the page's language. */
export interface GameWords { tap: string; score: (n: number) => string }

export function stateOf(w: World, words: GameWords): Record<string, unknown> {
  return {
    by: r1(w.by),
    ba: Math.round(Math.max(-25, Math.min(70, w.vy * 0.9))),
    ...Object.fromEntries(w.px.flatMap((x, i) => [[`px${i}`, r1(x)], [`gy${i}`, r1(w.gy[i])]])),
    gx: r1(w.gx),
    score: w.mode === "auto" ? "" : String(w.score),
    hint: w.mode === "over" ? words.score(w.score) : words.tap,
    show_hint: w.mode === "play" ? 0 : 1,
  };
}

/** The game as a Try it session: what PanelPreview's `session.local` starts. */
export function flappySession(glass: { w: number; h: number }, words: GameWords, rand: () => number = Math.random) {
  return async (onMessage: (leaf: string, payload: string) => void): Promise<TrySession> => {
    let world = fresh(rand, "auto");
    onMessage("dn/lumilang/theme", "");
    onMessage("dn/lumilang/doc", JSON.stringify(flappyDocument(glass.w, glass.h)));
    onMessage("dn/lumilang/state", JSON.stringify(stateOf(world, words)));
    let last = performance.now();
    const id = setInterval(() => {
      const now = performance.now();
      world = stepWorld(world, Math.min(0.1, (now - last) / 1000), rand, now);
      last = now;
      onMessage("dn/lumilang/patch", JSON.stringify(stateOf(world, words)));
    }, TICK_MS);
    return {
      async emit(leaf, payload) {
        if (leaf !== "up/lumilang/emit") return;
        let verb = "";
        try { verb = JSON.parse(payload).v; } catch { return; }
        if (verb !== "flap") return;
        if (world.mode === "over") return;
        if (world.mode === "auto") world = { ...fresh(rand, "play"), by: world.by };
        world = { ...world, vy: FLAP };
      },
      stop: () => clearInterval(id),
    };
  };
}
