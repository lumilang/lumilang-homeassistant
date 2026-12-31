/* The setup's drawings (display-fleet HA-48): one hidden renderer, started from the glass's own bundle (PanelPreview's
 * `load`), draws every card one screen after another, and each bitmap is kept by what it draws (document, state, theme,
 * board, renderer version), so a card is drawn again only when one of those changes. A screen of several tiles is drawn
 * once and cut into one bitmap per tile (`drawTiles`). @req HA-48 */
import type { Api, Board, Screen } from "../api/types";
import { wear } from "../compile/looks";
import type { Obj } from "../compile/py";
import { boxesOf } from "../editor/boxes";
import { glassOf, load } from "../editor/PanelPreview";
import { withoutIconAddress } from "../../../custom_components/lumilang/frontend/picture_links.js";
import { previewFetch } from "../editor/pictures";

/** The whole glass, or tile `t<n>`'s box. */
export type Crop = "glass" | "measured" | number;
/** A drawing, `w` × `h` bitmap pixels at `density` per panel pixel; `bitmap` null where the browser has no canvas to keep it (tests). */
export interface Shot { bitmap: ImageBitmap | null; w: number; h: number; density: number; /** The engine's nodes, in the renderer's px: only of a "measured" glass. */ tree?: any[] }

interface Running {
  panel: { frame(dt: number): Promise<{ image: ImageData | null; dirty: [number, number, number, number] } | null>; tree(): any[]; close?(): void };
  deliver: (leaf: string, payload: string) => void;
  ctx: OffscreenCanvasRenderingContext2D | null;
  surface: OffscreenCanvas | null;
  fw: string;
  display: { w: number; h: number };
  density: number;
  /** The renderer applies dn/lumilang/theme itself (its announce lists `theme`, UI-61); else the colours go in the document. */
  themes: boolean;
  /** Whether it refused the document it was sent last: its glass then still holds the one before. */
  refused(): boolean;
}
/** A card's wait for a drawing. */
export interface Signal { gone: boolean; job?: Job }
/** One screen drawn, cut at each crop into the drawing kept under its key. */
/** `ahead`: drawn ahead of the view, after every drawing asked for in it (a colour picked redraws the view first, S8). */
interface Job { ahead?: boolean; key: string; screen: Screen; cuts: { crop: Crop; key: string }[]; waiters: number; done: Promise<(Shot | null)[]>; resolve: (s: (Shot | null)[]) => void }

const kept = new Map<string, Shot>();
/** Drawing time between yields to the page: under two frames, so a click or a scroll waits no longer. */
const SLICE_MS = 24;
/** Drawings kept per page load, the oldest dropped first: a few MB. */
const KEEP = 600;
function keep(key: string, shot: Shot) {
  kept.set(key, shot);
  for (const [k, s] of kept) { if (kept.size <= KEEP) break; s.bitmap?.close(); takeSpare(s)?.close(); kept.delete(k); }
}

/** A fresh drawing's second bitmap, for the first canvas that shows it to take whole (ShotCanvas): it shows in the frame
 * that puts the canvas up, with no copy made after it. */
const spares = new WeakMap<Shot, ImageBitmap>();
export function takeSpare(s: Shot): ImageBitmap | undefined {
  const b = spares.get(s);
  spares.delete(s);
  return b;
}

/** cyrb53: a document is tens of kB, its key need not be. */
function hash(s: string): string {
  let h1 = 0xdeadbeef, h2 = 0x41c6ce57;
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i);
    h1 = Math.imul(h1 ^ c, 2654435761);
    h2 = Math.imul(h2 ^ c, 1597334677);
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
  return (4294967296 * (2097151 & h2) + (h1 >>> 0)).toString(36);
}

/** Each drawing as it is made, for perf/setup.mjs. */
type PerfHook = { drew(e: { crop: Crop; ms: number; of?: number }): void };
const perf = () => (globalThis as { __dfSetupPerf?: PerfHook }).__dfSetupPerf;

/** Settles once every renderer closed so far has stopped: the next starts after it, so two never run at once. */
let stopped: Promise<unknown> = Promise.resolve();

export class Snapshots {
  private running: Promise<Running> | null = null;
  private queue: Job[] = [];
  private jobs = new Map<string, Job>();
  private busy = false;
  /** Another board's renderer took its place: a drawing asked of it is null, whatever its screen. */
  closed = false;
  /** When the page last had the main thread: a screen of tiles after another, with a compile between, is one slice. */
  private yielded = 0;
  private idle = 0;
  /** Drawings made and found kept: what the tests and perf count. */
  readonly stats = { drawn: 0, kept: 0 };

  constructor(readonly api: Api, readonly board: Board) {}

  private start(): Promise<Running> {
    this.running ??= (async () => {
      const info = await this.api.previewBundle(this.board.id);
      // Drawn at 2x wherever the bundle has a 2x renderer, as the glass is (PanelPreview's `load`); else at 1x.
      const [bundle, one, two] = await load(info.url, 2, info.x2 === true);
      const density = two ? 2 : 1;
      const display = glassOf(info, this.board);
      let deliver: Running["deliver"] = () => {};
      let caps: string[] = [], refused = false;
      const publish = (leaf: string, text: string) => {
        if (leaf === "announce") try { caps = JSON.parse(text).caps ?? []; } catch { /* no caps: none */ }
        if (leaf === "lumilang/report") try { const r = JSON.parse(text); if (r.what === "doc" || r.t === "built") refused = r.t === "refused"; } catch { /* no report */ }
        return true;
      };
      const transport = { async connect({ onMessage, onConnect }: any) { deliver = onMessage; onConnect(); }, publish, close() {} };
      const over = () => { if (this.closed) throw new Error("closed before it started"); };
      over(); // once closed, `stopped` waits for this very start
      await stopped;
      over();
      const panel = await bundle.startPanel({ module: two ?? one, transport, id: "setup-previews", fw: info.fw, display, fetcher: previewFetch, ...(two ? { density } : {}) });
      const surface = typeof OffscreenCanvas === "undefined" ? null : new OffscreenCanvas(display.w * density, display.h * density);
      return { panel, deliver: (l, p) => deliver(l, p), surface, ctx: surface?.getContext("2d") ?? null, fw: info.fw, display, density, themes: caps.includes("theme"), refused: () => refused };
    })();
    this.running.catch(() => (this.running = null));
    return this.running;
  }

  /** Resolves once the renderer runs; rejects with why it can't (no bundle, an integration without one). */
  ready(): Promise<void> { return this.start().then(() => {}); }

  private keyOf(r: Running, s: Screen, crop: Crop): string {
    return [this.board.id, r.fw, crop, hash(JSON.stringify([s.document, s.state, s.values, s.theme]))].join("|");
  }

  /** A tile's drawing is kept by what it shows (`key`, the caller's), not by the screen it was drawn on. */
  private tileKey(r: Running, key: string): string { return [this.board.id, r.fw, "tile", hash(key)].join("|"); }

  /** The tile drawing kept under `key`, where the renderer runs and drew it before: no wait for a card drawn already. */
  async keptTile(key: string): Promise<Shot | undefined> {
    const hit = kept.get(this.tileKey(await this.start(), key));
    if (hit) this.stats.kept++;
    return hit;
  }

  /** `screen` drawn and cropped, from the kept ones when it was drawn before; null where the renderer drew no such tile,
   * or the card went away first (`forget`) and no other card waits for the same drawing. */
  async draw(screen: Screen, crop: Crop, signal?: Signal): Promise<Shot | null> {
    const r = await this.start();
    if (signal?.gone) return null;
    const key = this.keyOf(r, screen, crop);
    const hit = kept.get(key);
    if (hit) { this.stats.kept++; return hit; }
    return (await this.enqueue(r, key, screen, [{ crop, key }], signal))[0];
  }

  /** One screen of tiles drawn once, cut into tile `crops[i]`'s drawing, kept under `keys[i]` (what that tile shows). */
  async drawTiles(screen: Screen, crops: number[], keys: string[], ahead = false): Promise<(Shot | null)[]> {
    const r = await this.start();
    const cuts = crops.map((crop, i) => ({ crop, key: this.tileKey(r, keys[i]) }));
    return this.enqueue(r, cuts.map((c) => c.key).join(","), screen, cuts, undefined, ahead);
  }

  private enqueue(r: Running, key: string, screen: Screen, cuts: Job["cuts"], signal?: Signal, ahead = false): Promise<(Shot | null)[]> {
    // Closed while it was asked (another board's renderer started): nothing is drawn, and nothing waits for ever.
    if (this.closed) return Promise.resolve(cuts.map(() => null));
    let job = this.jobs.get(key);
    if (!job) {
      let resolve!: Job["resolve"];
      const done = new Promise<(Shot | null)[]>((ok) => (resolve = ok));
      job = { ahead, key, screen, cuts, waiters: 0, done, resolve };
      this.jobs.set(key, job);
      this.queue.push(job);
    }
    if (!ahead) job.ahead = false; // now wanted in view
    job.waiters++;
    if (signal) signal.job = job;
    void this.pump(r);
    return job.done;
  }

  /** The card waiting for a drawing went away (scrolled out, closed): it is not drawn for it. */
  forget(signal: Signal) {
    if (!signal.gone && signal.job) signal.job.waiters--;
    signal.gone = true;
  }

  private async pump(r: Running) {
    if (this.busy) return;
    this.busy = true;
    if (performance.now() - this.idle > SLICE_MS) this.yielded = performance.now();
    try {
      while (this.queue.length && !this.closed) {
        const first = this.queue.findIndex((j) => !j.ahead);
        const job = this.queue.splice(Math.max(0, first), 1)[0];
        if (job.waiters <= 0) { this.jobs.delete(job.key); job.resolve(job.cuts.map(() => null)); continue; }
        const t0 = performance.now();
        let shots: (Shot | null)[] = job.cuts.map(() => null);
        try { shots = await this.render(r, job.screen, job.cuts.map((c) => c.crop)); } catch { /* a screen the renderer refuses has no drawing */ }
        if (this.closed) shots = job.cuts.map(() => null); // closed while it drew: an empty glass, not to be kept
        this.jobs.delete(job.key);
        const ms = (performance.now() - t0) / job.cuts.length;
        job.cuts.forEach((c, i) => {
          const shot = shots[i];
          if (shot) { keep(c.key, shot); this.stats.drawn++; }
          perf()?.drew({ crop: c.crop, ms, of: job.cuts.length });
        });
        job.resolve(shots);
        // The page answers input and paints between slices of drawings, not after each: a yield costs a frame's layout.
        if (performance.now() - this.yielded > SLICE_MS) { await new Promise((ok) => setTimeout(ok, 0)); this.yielded = performance.now(); }
      }
    } finally {
      this.busy = false;
      this.idle = performance.now();
    }
  }

  private async render(r: Running, s: Screen & { shown?: Record<string, string> }, crops: Crop[]): Promise<(Shot | null)[]> {
    r.deliver("lumilang/theme", s.theme ? JSON.stringify(s.theme) : "");
    // A screen worn in a theme's colours (setup/remix.ts): a renderer that takes no dn/lumilang/theme gets them in the document.
    r.deliver("lumilang/doc", JSON.stringify(withoutIconAddress(s.shown && !r.themes ? wear(s.document as Obj, s.shown) : s.document)));
    r.deliver("lumilang/state", JSON.stringify({ ...s.state, ...s.values }));
    // A first frame, then one long one: a state's fade (180 ms) has settled by it.
    for (let f = 0; f < 2; f++) {
      const frame = await r.panel.frame(f ? 500 : 16);
      if (frame?.image && r.ctx) r.ctx.putImageData(frame.image, 0, 0, ...frame.dirty);
      if (r.refused()) throw new Error("refused");
    }
    // The tree is in the renderer's own pixels (2x ones from a 2x renderer), as the surface is; read once a screen.
    const whole = (c: Crop) => c === "glass" || c === "measured";
    const tiles = crops.some((c) => !whole(c)) ? boxesOf(r.panel.tree()).tiles : null;
    return Promise.all(crops.map(async (crop) => {
      const box = whole(crop) ? { x: 0, y: 0, w: r.display.w * r.density, h: r.display.h * r.density } : tiles!.get(crop as number);
      if (!box || box.w < 1 || box.h < 1) return null;
      const [x, y, w, h] = [box.x, box.y, box.w, box.h].map(Math.round);
      // Copied onto a canvas of the box's own size: Android Chrome's createImageBitmap(surface, x, y, w, h) ignores the
      // crop and squeezes the whole glass into w × h, the page's title and all.
      const tile = r.surface ? new OffscreenCanvas(w, h) : null, g = tile?.getContext("2d");
      g?.drawImage(r.surface!, x, y, w, h, 0, 0, w, h);
      const cut = () => createImageBitmap(tile!);
      const [bitmap, spare] = g && typeof createImageBitmap === "function" ? await Promise.all([cut(), cut()]) : [null, null];
      const shot: Shot = { bitmap, w, h, density: r.density, ...(crop === "measured" ? { tree: r.panel.tree() } : {}) };
      if (spare) spares.set(shot, spare);
      return shot;
    }));
  }

  close() {
    if (this.closed) return;
    this.closed = true;
    this.queue.forEach((j) => j.resolve(j.cuts.map(() => null)));
    this.queue = [];
    this.jobs.clear();
    stopped = Promise.all([stopped, this.running?.then((r) => r.panel.close?.()).catch(() => {})]);
  }
}

/** Every kept drawing forgotten (tests). */
export function forgetShots() { kept.forEach((s) => s.bitmap?.close()); kept.clear(); }

/** One renderer for the page's life, shared by every setup and every drawing in it (the glass, the layout and style
 * cards, each tile): started as the Displays page opens (`preload`), so the setup's cards draw without waiting for it.
 * Another board's setup stops it and starts that board's: never two at once. */
let shared: Snapshots | null = null;
export function snapshotsFor(api: Api, board: Board): Snapshots {
  if (!shared || shared.api !== api || shared.board.id !== board.id) { shared?.close(); shared = new Snapshots(api, board); }
  return shared;
}

/** A drawing waited for on a page that shows many boards (the Displays cards, the board picker, Compare). */
interface Waiting { api: Api; board: Board; make: () => Promise<Screen | null>; done: (s: Shot | null) => void; signal: Signal; crop: Crop; lost?: number }
const waiting: Waiting[] = [];
let draining = false;
/** How often a drawing lost to another board's renderer is asked again. */
const AGAIN = 3;
/** Boards whose renderer an open setup or store draws with: a thumbnail of another board waits until they close. */
const held: string[] = [];

/** `board`'s renderer kept for an open sheet until the returned release is called. */
export function holdRenderer(board: Board): () => void {
  held.push(board.id);
  return () => { held.splice(held.indexOf(board.id), 1); void drain(); };
}

/** `make`'s screen drawn whole on `board`'s glass, by the one shared renderer: every waiting drawing of the board it
 * runs for first, then one board after another, so a page of many boards never runs two renderers at once. */
export function drawOnBoard(api: Api, board: Board, make: () => Promise<Screen | null>, signal: Signal, crop: Crop = "glass"): Promise<Shot | null> {
  return new Promise((done) => { waiting.push({ api, board, make, done, signal, crop }); void drain(); });
}

async function drain(): Promise<void> {
  if (draining) return;
  draining = true;
  try {
    while (waiting.length) {
      const on = held.length ? waiting.find((w) => held.includes(w.board.id)) : waiting.find((w) => w.board.id === shared?.board.id) ?? waiting[0];
      if (!on) break;
      waiting.splice(waiting.indexOf(on), 1);
      if (on.signal.gone) { on.done(null); continue; }
      try {
        const screen = await on.make();
        // A sheet of another board opened meanwhile: its renderer stays, and this waits until the sheet closes.
        if (held.length && !held.includes(on.board.id)) { waiting.push(on); continue; }
        const snaps = screen && snapshotsFor(on.api, on.board);
        const shot = snaps ? await snaps.draw(screen!, on.crop, on.signal).catch(() => null) : null;
        // Lost, not undrawable: a setup or a preload started another board's renderer. Asked again.
        if (!shot && snaps && snaps.closed && !on.signal.gone && (on.lost = (on.lost ?? 0) + 1) <= AGAIN) waiting.push(on);
        else on.done(shot);
      } catch {
        on.done(null);
      }
    }
  } finally {
    draining = false;
  }
}

/** The panel's renderer fetched, compiled and started for `board` ahead of need; a failure is the setup's to say. */
export function preload(api: Api, board: Board): void {
  snapshotsFor(api, board).ready().catch(() => {});
}
