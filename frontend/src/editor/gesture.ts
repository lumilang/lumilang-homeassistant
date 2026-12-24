/* The panel's system edge swipe, for the editor's glass: display-fleet panel/main/gesture.c's recogniser, ported. A
 * document's `on.swipe` (LumiLang SPEC §7) names a swipe in from an edge, and the panel's system layer (panel_gesture.c)
 * recognises it, not the renderer: the virtual panel draws a document but has no system layer, so the editor is it.
 * A stroke inside the screen stays the document's (a tap, a scroll); only one that starts in a 4 mm strip at an edge
 * and travels inward quickly is taken from it, and committed past 12 mm (or 6 mm thrown). */

/** gesture.h's thresholds, in millimetres and milliseconds. */
export const STRIP_MM = 4, CLAIM_MM = 4, CLAIM_MS = 300, COMMIT_MM = 12, CANCEL_MM = 6, FLING_MM_S = 30, VEL_MS = 60;

export type Edge = "left" | "right" | "top" | "bottom";
/** What a stroke is: not one of ours (idle), watched, taken from the document (drag), done (commit or cancel). */
export type Phase = "idle" | "watch" | "drag" | "commit" | "cancel";
export interface Glass { w: number; h: number; dpi: number; round: boolean }

/** gesture.c `gest_edge_at`: the strip a point (panel px) is in, if any; on a round glass, the ring outside the inscribed square. */
export function edgeAt(g: Glass, x: number, y: number): Edge | null {
  const { w, h } = g;
  if (x < 0 || y < 0 || x >= w || y >= h) return null;
  if (g.round) {
    const r = Math.min(w, h) / 2, dx = x - w / 2, dy = y - h / 2, d2 = dx * dx + dy * dy;
    if (d2 > r * r || d2 < (r * 0.707) ** 2) return null;
    return Math.abs(dx) >= Math.abs(dy) ? (dx < 0 ? "left" : "right") : dy < 0 ? "top" : "bottom";
  }
  const strip = Math.max(1, Math.min(px(g, STRIP_MM), Math.min(w, h) / 8));
  const near = Math.min(x, w - 1 - x, y, h - 1 - y);
  if (near >= strip) return null;
  return near === x ? "left" : near === w - 1 - x ? "right" : near === y ? "top" : "bottom"; // ties go to back
}

/** gesture.c `gest_swipe_dir`: a document's name for a stroke in from `edge` (the finger's travel); none from the top. */
export const swipeOf = (edge: Edge): "left" | "right" | "up" | null => ({ left: "right", right: "left", bottom: "up", top: null } as const)[edge];

const px = (g: Glass, mm: number) => (mm * g.dpi) / 25.4;
const inward = (e: Edge, dx: number, dy: number) => (e === "left" ? dx : e === "right" ? -dx : e === "top" ? dy : -dy);
const along = (e: Edge, dx: number, dy: number) => Math.abs(e === "left" || e === "right" ? dy : dx);

/** gesture.c `gest_feed` as a stroke: feed each pointer sample (panel px, ms); the phase says what the stroke is now. */
export class EdgeStroke {
  phase: Phase = "idle";
  edge: Edge | null = null;
  private sx = 0; private sy = 0; private st = 0; private down = false;
  private hist: [number, number][] = []; // [inward travel, ms], newest last

  constructor(private g: Glass) {}

  feed(x: number, y: number, pressed: boolean, ms: number): Phase {
    if (!pressed) {
      if (this.phase === "drag") {
        const travel = inward(this.edge!, x - this.sx, y - this.sy);
        const ref = this.hist.find(([, t]) => ms - t <= VEL_MS) ?? this.hist.at(-1);
        const dt = ref ? ms - ref[1] : 0;
        const speed = dt > 0 ? ((travel - ref![0]) * 1000) / dt : 0;
        const thrown = travel >= px(this.g, CANCEL_MM) && speed >= px(this.g, FLING_MM_S);
        this.phase = travel >= px(this.g, COMMIT_MM) || thrown ? "commit" : "cancel";
      } else this.phase = "idle";
      this.down = false;
      return this.phase;
    }
    if (!this.down) {
      [this.down, this.sx, this.sy, this.st, this.hist] = [true, x, y, ms, [[0, ms]]];
      this.edge = edgeAt(this.g, x, y);
      this.phase = this.edge ? "watch" : "idle";
      return this.phase;
    }
    if (this.phase !== "watch" && this.phase !== "drag") return this.phase;
    const dx = x - this.sx, dy = y - this.sy, t = inward(this.edge!, dx, dy);
    this.hist.push([t, ms]);
    if (this.hist.length > 8) this.hist.shift();
    if (this.phase === "watch") {
      if (ms - this.st > CLAIM_MS) return (this.phase = "idle"); // too slow: somebody dragging a control
      if (t < px(this.g, CLAIM_MM) || along(this.edge!, dx, dy) > t) return this.phase; // not yet, or not mostly inward
      this.phase = "drag";
    }
    return this.phase;
  }

  /** The document's name for the committed stroke ("left" is in from the right edge), else null. */
  get swipe(): "left" | "right" | "up" | null {
    return this.phase === "commit" && this.edge ? swipeOf(this.edge) : null;
  }
}

/* A page drag (display-fleet UI-98): on a screen that turns pages, a sideways drag anywhere follows the finger and
 * turns the page on release, as a phone's home screen does. It is the same in panel/main/gesture.c (`gest_pan_*`);
 * the vectors in test/gesture.test.ts are the C test's. Arbitration: a stroke that starts in an edge strip is the
 * system's (EdgeStroke), one that starts on a control that owns its drag (`"gesture": "exclude"`: a slider, an arc, a
 * knob) or inside a sideways scroller is the document's, and one mostly vertical is the document's (a scroller). */

/** The share of the glass's width a page drag must travel to turn the page on release. */
export const TURN_SHARE = 0.25;

export class PagePan {
  phase: Phase = "idle";
  /** The finger's sideways travel since the press, panel px: the screen follows it while `drag`. */
  dx = 0;
  private sx = 0; private sy = 0; private st = 0; private down = false;
  private hist: [number, number][] = [];

  constructor(private g: Glass) {}

  /** `owned`: the press is on a control that owns its drag, inside a sideways scroller, or in an edge strip. */
  feed(x: number, y: number, pressed: boolean, ms: number, owned = false): Phase {
    if (!pressed) {
      if (this.phase === "drag") {
        const dx = x - this.sx;
        const ref = this.hist.find(([, t]) => ms - t <= VEL_MS) ?? this.hist.at(-1);
        const dt = ref ? ms - ref[1] : 0;
        const speed = dt > 0 ? (Math.abs(dx - ref![0]) * 1000) / dt : 0;
        const thrown = Math.abs(dx) >= px(this.g, CANCEL_MM) && speed >= px(this.g, FLING_MM_S) && Math.sign(dx - ref![0]) === Math.sign(dx);
        this.dx = dx;
        this.phase = Math.abs(dx) >= this.g.w * TURN_SHARE || thrown ? "commit" : "cancel";
      } else this.phase = "idle";
      this.down = false;
      return this.phase;
    }
    if (!this.down) {
      [this.down, this.sx, this.sy, this.st, this.hist, this.dx] = [true, x, y, ms, [[0, ms]], 0];
      this.phase = owned || edgeAt(this.g, x, y) ? "idle" : "watch";
      return this.phase;
    }
    if (this.phase !== "watch" && this.phase !== "drag") return this.phase;
    const dx = x - this.sx, dy = y - this.sy;
    this.hist.push([dx, ms]);
    if (this.hist.length > 8) this.hist.shift();
    if (this.phase === "watch") {
      if (ms - this.st > CLAIM_MS) return (this.phase = "idle"); // slow: a hold, a control, a tile picked up
      if (Math.abs(dy) > Math.abs(dx) && Math.abs(dy) >= px(this.g, CLAIM_MM)) return (this.phase = "idle"); // a vertical stroke
      if (Math.abs(dx) < px(this.g, CLAIM_MM) || Math.abs(dy) > Math.abs(dx)) return this.phase;
      this.phase = "drag";
    }
    this.dx = dx;
    return this.phase;
  }

  /** The page the committed drag turns to: +1 the next (the finger went left), -1 the one before. */
  get step(): 1 | -1 | 0 {
    return this.phase === "commit" ? (this.dx < 0 ? 1 : -1) : 0;
  }
}
