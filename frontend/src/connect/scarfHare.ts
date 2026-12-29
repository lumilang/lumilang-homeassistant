/* The glass's waiting game on "Connect your own AI" (the page's emulator, before an assistant has drawn anything):
 * Scarf Hare, a snow hare jumping over stumps, boulders and firs, played by the browser as a Try it session's server
 * would. scarf-hare.lumi.json is the panel app's document (lumilang-firmware, plugin/plugins/scarf-hare/generate.py);
 * this module is the server: it sends it once, then a state patch per tick, and a tap on the glass comes back as the
 * emit `jump`. The world and its numbers are the panel app's script's, in hundredths of the glass's short side.
 * Nobody tapping: it plays itself; a tap hands it over; a crash shows the score and goes back to playing itself. */
import type { TrySession } from "../api/types";
import scene from "./scarf-hare.lumi.json";

const WIDTHS = [8, 10, 9]; // stump, boulder, fir
const REACH = 4; // half the hare's body, a little forgiving
const JUMP = 165;
const GRAVITY = 440;
const SPEED = 42; // per second at the start
const FASTEST = 70;
const OVER_MS = 2600;
const EARLY_MS = 150; // a tap this long before landing still jumps
const TICK_MS = 40;

export interface World { up: number; vy: number; across: number[]; high: number[]; run: number; score: number;
  passed: boolean[]; mode: "auto" | "play" | "over"; overAt: number; wanted: number }

const heightAt = (rand: () => number) => 8 + rand() * 5;

export function fresh(rand: () => number, mode: World["mode"]): World {
  return { up: 0, vy: 0, across: [90, 185, 280], high: WIDTHS.map(() => heightAt(rand)), run: 0, score: 0,
    passed: WIDTHS.map(() => false), mode, overAt: 0, wanted: -EARLY_MS };
}

const pace = (w: World) => Math.min(FASTEST, SPEED + w.score);

const hits = (w: World) => WIDTHS.some((width, i) => Math.abs(w.across[i]) < width / 2 + REACH && w.up < w.high[i] - 2);

/** One step of the world, `dt` seconds; pure apart from `rand`, so a test can play it. */
export function stepWorld(w: World, dt: number, rand: () => number, now: number): World {
  if (w.mode === "over") return now - w.overAt > OVER_MS ? fresh(rand, "auto") : w;
  const n = { ...w, across: [...w.across], high: [...w.high], passed: [...w.passed] };
  const travelled = pace(n) * dt;
  n.run += travelled;
  WIDTHS.forEach((width, i) => {
    n.across[i] -= travelled;
    if (n.across[i] < -60) {
      n.across[i] = Math.max(...n.across) + 75 + rand() * 40;
      n.high[i] = heightAt(rand);
      n.passed[i] = false;
    }
    if (!n.passed[i] && n.across[i] < -REACH - width / 2) { n.passed[i] = true; n.score++; }
  });
  // The autopilot jumps when an obstacle is as far off as the hare covers while rising.
  if (n.mode === "auto" && n.up === 0 && n.across.some((x) => x > 0 && x <= (pace(n) * JUMP) / GRAVITY)) n.vy = JUMP;
  if (n.up > 0 || n.vy > 0) {
    n.vy -= GRAVITY * dt;
    n.up = Math.max(0, n.up + n.vy * dt);
    if (n.up === 0) {
      n.vy = now - n.wanted < EARLY_MS ? JUMP : 0;
      n.wanted = -EARLY_MS;
    }
  }
  if (n.mode === "play" && hits(n)) { n.mode = "over"; n.overAt = now; }
  return n;
}

/** A tap: it takes the game over from the autopilot, and jumps (or remembers to, just before landing). */
export function tap(w: World, rand: () => number, now: number): World {
  if (w.mode === "over") return w;
  const n = w.mode === "auto" ? { ...fresh(rand, "play"), up: w.up, vy: w.vy } : { ...w };
  if (n.up === 0) n.vy = JUMP;
  else n.wanted = now;
  return n;
}

/** The words the glass shows, in the page's language. */
export interface GameWords { tap: string; score: (n: number) => string }

const r1 = (v: number) => Math.round(v * 10) / 10;

export function stateOf(w: World, words: GameWords): Record<string, unknown> {
  return {
    jy: r1(w.up),
    lg: r1(w.up ? 2.5 : 2 * Math.sin(w.run * 0.5)),
    fl: r1(Math.sin(w.run * 0.3)),
    gx: r1(w.run % 20),
    ...Object.fromEntries(w.across.flatMap((x, i) => [[`ox${i}`, r1(x)], [`oh${i}`, r1(w.high[i])]])),
    score: w.mode === "auto" ? "" : String(w.score),
    hint: w.mode === "over" ? words.score(w.score) : words.tap,
    show_hint: w.mode === "play" ? 0 : 1,
  };
}

/** The game as a Try it session: what PanelPreview's `session.local` starts. */
export function scarfHareSession(words: GameWords, rand: () => number = Math.random) {
  return async (onMessage: (leaf: string, payload: string) => void): Promise<TrySession> => {
    let world = fresh(rand, "auto");
    onMessage("dn/lumilang/theme", "");
    onMessage("dn/lumilang/doc", JSON.stringify(scene));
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
        if (verb === "jump") world = tap(world, rand, performance.now());
      },
      stop: () => clearInterval(id),
    };
  };
}
