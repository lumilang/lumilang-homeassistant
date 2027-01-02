import { useEffect, useRef, useState, type MutableRef } from "preact/hooks";
import { TRY_NOTES, type Board, type Design, type LaidPage, type PreviewBundle, type Screen, type TryNote, type TrySession } from "../api/types";
import { useApp } from "../context";
import { Icon } from "../ui/Icon";
import { boxesOf, type Boxes } from "./boxes";
import { EdgeStroke, PagePan } from "./gesture";
import { turnedTo } from "../compile/spec";
import { isPaper } from "./paper";
import { withoutIconAddress } from "../../../custom_components/lumilang/frontend/picture_links.js";
import { lookFetch, pictureFaults, type PictureState } from "./pictures";
import { LEVELS, NO_MARKS, marked, withMarks, type MarkSpec, type MarkState } from "./marks";

/* The panel's own renderer (the virtual-panel bundle, WEB-18) on the editor's glass. Try it feeds it a `designs/try`
 * session, so taps reach HA through try_emit exactly as a board's would; Edit layout feeds it each compile's screen
 * (the bound values as they are now) and keeps one renderer across edits, so an edit is one document sent. */

/** How long the glass waits: a download that brings no byte, HA naming the renderer, and the first picture once started. */
export const WAIT = { stallMs: 20_000, bundleMs: 150_000, firstMs: 30_000 };

/** Why the glass has no picture: each says so on the glass with a Retry key. */
export type Why = "download" | "timeout" | "crashed" | "refused" | "unavailable" | "session";
export class LoadError extends Error {
  constructor(readonly why: Why, message: string, readonly status?: number) { super(message); }
}
/** What the glass says until its first picture: asking HA, the wasm's bytes as they come, starting the renderer. */
export type Phase =
  | { s: "loading"; step: "bundle" | "download" | "start"; got?: number; total?: number }
  | { s: "ready" }
  | { s: "failed"; why: Why; reason: string };

type Progress = { got: number; total: number };
interface Fetch { module: Promise<WebAssembly.Module | null>; progress: Progress; listeners: Set<(p: Progress) => void> }
/** Each wasm once per URL; a failed one is fetched again on Retry. A 404 of the optional 2x one is kept: no such file. */
const fetches = new Map<string, Fetch>();
const scripts = new Map<string, Promise<{ startPanel: any }>>();
/** Every wasm fetched again from the next glass on (tests). */
export const forgetDownloads = () => fetches.clear();

const bite = <T,>(p: Promise<T>, ms: number, err: () => Error) => {
  let id = 0;
  return Promise.race([p, new Promise<never>((_, no) => { id = setTimeout(() => no(err()), ms) as unknown as number; })]).finally(() => clearTimeout(id));
};

function wasmAt(u: string, optional = false): Fetch {
  const had = fetches.get(u);
  if (had) return had;
  const name = u.slice(u.lastIndexOf("/") + 1);
  const progress = { got: 0, total: 0 }, listeners = new Set<(p: Progress) => void>();
  const module = (async () => {
    const ctl = new AbortController();
    let id = 0, bark!: (e: Error) => void;
    const stalled = new Promise<never>((_, no) => (bark = no));
    stalled.catch(() => {});
    // No byte for stallMs: the request is dropped and the glass says it timed out.
    const kick = () => {
      clearTimeout(id);
      id = setTimeout(() => { bark(new LoadError("timeout", `${name}: no data for ${WAIT.stallMs / 1000} s`)); ctl.abort(); }, WAIT.stallMs) as unknown as number;
    };
    let bytes: Uint8Array;
    kick();
    try {
      const r = await Promise.race([fetch(u, { signal: ctl.signal }), stalled]);
      if (r.status === 404 && optional) return null;
      if (!r.ok) throw new LoadError("download", `${name}: HTTP ${r.status}`, r.status);
      // Gzipped (frontend.py GZIPPED): the length is the compressed one and the bytes read are inflated, so no total.
      progress.total = r.headers.get("content-encoding") ? 0 : Number(r.headers.get("content-length")) || 0;
      const reader = r.body?.getReader?.();
      if (!reader) bytes = new Uint8Array(await Promise.race([r.arrayBuffer(), stalled]));
      else {
        const parts: Uint8Array[] = [];
        stalled.catch(() => reader.cancel().catch(() => {}));
        for (;;) {
          const { done, value } = await Promise.race([reader.read(), stalled]);
          if (done) break;
          kick();
          parts.push(value);
          progress.got += value.length;
          listeners.forEach((l) => l(progress));
        }
        bytes = new Uint8Array(progress.got);
        let at = 0;
        for (const x of parts) { bytes.set(x, at); at += x.length; }
      }
    } catch (e) {
      throw e instanceof LoadError ? e : new LoadError("download", `${name}: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      clearTimeout(id);
    }
    try {
      return await WebAssembly.compile(bytes as BufferSource);
    } catch (e) {
      throw new LoadError("crashed", `${name} is not a renderer this browser can run: ${e instanceof Error ? e.message : e}`);
    }
  })();
  const f = { module, progress, listeners };
  fetches.set(u, f);
  module.catch(() => fetches.delete(u));
  return f;
}
function scriptAt(u: string) {
  if (!scripts.has(u)) {
    const p = bite(import(/* @vite-ignore */ u), WAIT.stallMs, () => new LoadError("timeout", `panel.js: no answer in ${WAIT.stallMs / 1000} s`))
      .catch((e) => { throw e instanceof LoadError ? e : new LoadError("download", `panel.js: ${e instanceof Error ? e.message : e}`); });
    scripts.set(u, p);
    p.catch(() => scripts.delete(u));
  }
  return scripts.get(u)!;
}
/** render.wasm, then render-2x.wasm (after it, not beside it: the two would share the connection, and the first picture
 * would wait for both). */
const sharpAt = (url: string, want2x = true) => {
  const one = wasmAt(`${url}render.wasm`);
  const two = want2x ? one.module.then(() => wasmAt(`${url}render-2x.wasm`, true).module) : Promise.resolve(null);
  two.catch(() => {}); // said once the 1x renderer runs; before that the 1x failure is the one said
  return { one, two };
};

/** panel.js, render.wasm and, at density 2, render-2x.wasm where the bundle has one (null where it has none or fails),
 * from the shared downloads, for a renderer of one's own (setup's snapshots). */
export async function load(url: string, density = 1, x2 = false): Promise<[{ startPanel: any }, WebAssembly.Module, WebAssembly.Module | null]> {
  const { one, two } = sharpAt(url, density === 2 && x2);
  return Promise.all([scriptAt(`${url}panel.js`), one.module as Promise<WebAssembly.Module>, two.catch(() => null)]);
}

/**
 * The renderer fetched and compiled as soon as the Displays page opens, so the glass has it when the editor is shown:
 * HA's bundle (the virtual panel's, the same for every board), panel.js, render.wasm, then render-2x.wasm. A failure
 * here is only logged; the glass asks again and says why.
 */
export function preloadRenderer(api: { previewBundle(board: string): Promise<{ url: string; x2?: boolean }> }, board: string) {
  api.previewBundle(board).then((info) => {
    void scriptAt(`${info.url}panel.js`).catch(() => {});
    sharpAt(info.url, info.x2 === true).one.module.catch(() => {});
  }).catch((e) => console.debug(LOG, "not preloaded:", e));
}
const LOG = "[LumiLang] the panel's renderer:";

export type { Boxes };

/** The glass a renderer draws: the bundle's, else the board's, in the board's colour format (RGB565, or e-paper's). */
export function glassOf(info: { display?: PreviewBundle["display"] }, board: Board): PreviewBundle["display"] {
  const d = info.display ?? { w: board.w, h: board.h, dpi: board.dpi, shape: board.shape };
  return { ...d, color: d.color ?? board.color };
}

/** Edit layout's handle on the renderer: `show` a compiled screen now, from the edit's own handler. */
export interface PreviewControl {
  show(screen: Screen, laid: LaidPage): void;
  /** What the pointer is over (a tile, a cell, the bar a drop would take): drawn by the renderer from its next frame. */
  mark(m: Partial<MarkState>): void;
  /** Scrolls the scroller under panel pixel (x, y) by (dx, dy) px as a finger would, then re-reads where the tiles are. */
  scroll(x: number, y: number, dx: number, dy: number): Promise<void>;
}

/** What the panel's page verbs say happened on the glass: a step, or the page it shows now (`page.show` from the page key). */
export interface PageTurn { verb: string; value?: number }

/** A session the browser serves itself (Connect your own AI's waiting game): it sends what HA's Try it would and takes
 * the glass's emits. `name` keys the glass: a new name is a new renderer. */
export interface LocalSession { name: string; start: (onMessage: (leaf: string, payload: string) => void) => Promise<TrySession> }

export interface PreviewProps {
  board: Board;
  /** `failed` says why: the BundleError HA reports when the renderer can't be had, or what stopped it. The glass says it too. */
  onState?: (s: "loading" | "ready" | "failed", reason?: string) => void;
  /** Try it: a live session of the design on page `page`; `onWouldRun` names what a tap would have run on HA. */
  session?: { design: Design; page: number } | { entry: string } | LocalSession;
  onWouldRun?: (steps: string[]) => void;
  /** The link images on the glass that failed to load, with the reasons; empty once they all show (HA-170). */
  onPictures?: (failed: PictureState[]) => void;
  /** The fetcher of its linked pictures, for a glass with a key to press for those of the home (picture_links.js); without it they stay out. */
  pictures?: typeof lookFetch;
  /** An entry's Try it: what it says beside the glass (`status`) and of a tap (`ran`, `dead`, `ask`), with the session. */
  onNote?: (note: TryNote, value: any, session: TrySession | null) => void;
  /** Edit layout: the compiled screen to show (and its page's layout), and `onDrawn` with where its tiles are, in the
   * task that puts the frame showing it: the outlines and the glass change on one frame. */
  screen?: Screen;
  laid?: LaidPage;
  onDrawn?: (screen: Screen, laid: LaidPage, boxes: Boxes, level: number) => void;
  /** Edit layout's marks (marks.ts), drawn over the screen by the renderer; `level` says how many of them it took. */
  marks?: MarkSpec | null;
  /** The screen is of the design before an edit: new marks wait for the edit's own, so that one document has both. */
  old?: boolean;
  control?: (c: PreviewControl | null) => void;
  /** Where every node is, whenever the glass has drawn something else (a scroll, a page, a value): at most every 120 ms,
   * and once more when it rests. In panel pixels, not clipped. */
  onTree?: (nodes: any[]) => void;
  /** Try it: turns the page as the document's own swipe does, for the keys beside the glass; false where it has none (no touch). */
  turner?: MutableRef<((step: 1 | -1) => boolean) | null>;
  /** The glass turned a page: the document's swipe (the panel's system edge swipe, recognised here), or a page verb the
   * renderer emitted (a header step, a dot). The page shown is the panel's; the editor follows it and sends nothing back. */
  onPage?: (turn: PageTurn) => void;
  /** Edit layout: a drag on the glass that is no edge swipe, long-press or tile move scrolls the page's scroller, as a finger. */
  scrolls?: boolean;
  /** Edit layout's page drag (UI-98, HA-60): which neighbours the screen shown has, and turning to one. Try it turns
   * by the document's own swipe instead, as a panel does. */
  pan?: { prev: boolean; next: boolean; turn: (step: 1 | -1) => void } | null;
}

/** The renderer's node under panel pixel (x, y) that owns a sideways drag: a slider, a toggle or an arc that takes a
 * finger, a node the tree marks `"gesture": "exclude"` (one with a `drag`), or a container that scrolls sideways, the
 * screen itself and a label's text excepted (UI-98's arbitration; the tree dump's `scroll` is LVGL's direction, "xy" on
 * the screen). The tree names no gesture for a slider or an arc, so they go by type. */
export function ownsDrag(nodes: { x: number; y: number; w: number; h: number; gesture?: string; clickable?: boolean; scroll?: string; type?: string; depth?: number }[], x: number, y: number): boolean {
  return nodes.some((n) => x >= n.x && x < n.x + n.w && y >= n.y && y < n.y + n.h
    && (n.gesture === "exclude" || (n.clickable === true && /^(slider|arc|toggle)$/.test(n.type ?? ""))
      || ((n.depth ?? 1) > 0 && n.type !== "label" && /x/.test(n.scroll ?? ""))));
}

/** Longer than the renderer's pointer read period (LVGL's 33 ms). */
const READ_MS = 40;

/** The page of a document that holds one page of several (spec.py: `<design>_<page + 1>`), or null: `state` names its own. */
export function pageOfDoc(id: unknown, state: string): number | null {
  const m = typeof id === "string" ? /_(\d+)$/.exec(id) : null;
  try { return m && +m[1] > 0 && JSON.parse(state)?.page === undefined ? +m[1] - 1 : null; } catch { return null; }
}

/** A press in Try it, until it is known whether a control of the document's took it. */
export interface Press { control?: boolean; read: number; then?: () => void }

/** After each frame until `press.control` is known: `ms` is that frame's. A control answers a finger beyond its own box, so
 * which one took it is the renderer's to say: the node its tree marks "pressed". True when this frame told. */
export function readPress(press: Press, nodes: { type?: string; gesture?: string; state?: string[] }[], ms: number): boolean {
  if (press.control !== undefined) return false;
  const held = nodes.some((n) => n.state?.includes("pressed") && (n.gesture === "exclude" || /^(slider|arc|toggle)$/.test(n.type ?? "")));
  press.read += ms;
  if (held || press.read >= READ_MS) press.control = held;
  return press.control !== undefined;
}

/** A sideways scroller under (x, y), inside every box around it: a closed sheet's children are nowhere. */
export function scrollsSideways(nodes: { x: number; y: number; w: number; h: number; scroll?: string; type?: string; depth?: number }[], x: number, y: number): boolean {
  const open: number[][] = [];
  return nodes.some((n) => {
    const d = n.depth ?? 1, up = open[d - 1] ?? [-Infinity, -Infinity, Infinity, Infinity];
    const b = (open[d] = [Math.max(up[0]!, n.x), Math.max(up[1]!, n.y), Math.min(up[2]!, n.x + n.w), Math.min(up[3]!, n.y + n.h)]);
    return d > 0 && n.type !== "label" && /x/.test(n.scroll ?? "") && x >= b[0]! && x < b[2]! && y >= b[1]! && y < b[3]!;
  });
}

/** What perf/run.mjs hangs on the page to count what a glass does; absent everywhere else. */
const dfPerf = () => (globalThis as { __dfPerf?: { tick?(): void; render?(): void; park?(on: boolean): void; drawn?(s: Screen, b: Boxes): void } }).__dfPerf;

/**
 * How often a glass with nothing moving asks the renderer for a frame. It then asks for no animation frame at all, so
 * the browser stops driving it and the tab goes quiet; a frame the renderer draws, an edit, a patch, a message from the
 * session, a touch and a page turn all wake it to one render an animation frame again. Only a document that starts
 * moving on the renderer's own clock (a minute rolling over on a clock face, an icon that arrived) waits, and never
 * longer than this. Longer than READ_MS, so a wake covers a pointer read.
 */
const IDLE_MS = 250;

/**
 * Square pixels when the glass is drawn at a whole number of device pixels per panel pixel; smooth scaling otherwise,
 * where nearest-neighbour makes some rows and columns twice as thick as others (a 2x renderer, display-fleet PR 1189, is the real fix).
 */
export function evenPixels(c: HTMLCanvasElement, dpr = globalThis.devicePixelRatio || 1): void {
  const k = (c.getBoundingClientRect().width * dpr) / (c.width || 1);
  c.style.imageRendering = k >= 1 && Math.abs(k - Math.round(k)) < 0.02 ? "pixelated" : "auto";
}

export function PanelPreview(p: PreviewProps) {
  const { api, t } = useApp();
  const canvas = useRef<HTMLCanvasElement>(null);
  // The running renderer: its inbox (dn/ leaves), a frame drawn now rather than at the next animation frame, and the
  // screen sent but not yet on the glass.
  const live = useRef<{ send: (leaf: string, payload: string) => void; kick: () => void; busy: () => boolean; wake: () => void } | null>(null);
  // A screen shown while a frame is drawing: sent once it is done, so a frame draws only screens sent before it began.
  const held = useRef<{ s: Screen; laid: LaidPage } | null>(null);
  const pending = useRef<{ s: Screen; laid: LaidPage; seq: number } | null>(null);
  // Documents sent to the renderer, counted: a frame shows the screen sent last before it started, not one sent
  // while it was drawing.
  const sent = useRef(0);
  // The renderer's clock: the milliseconds its frames were handed, counted as each begins.
  const pumped = useRef(0);
  const latest = useRef(p);
  latest.current = p;
  const shown = useRef<{ s: Screen; laid: LaidPage } | null>(null);
  // What the renderer took of the marks (marks.ts LEVELS: a document too big for it is sent again with fewer), sticky
  // for the screen; the pointer's marks, kept for the next document; and a refusal to answer after the frame.
  const level = useRef(0);
  const sizingShown = useRef(false); // a resize drag draws other sizes of the screen: what they need is not the screen's own level
  // The level the page's screen at rest was last drawn at: an edit's next screen starts there, not at all the marks, so a
  // dense page the renderer takes with fewer marks is not rendered twice an edit (HA-1).
  const rest = useRef({ page: -1, level: 0 });
  const hot = useRef<MarkState>(NO_MARKS);
  const refused = useRef(false);
  const sentMarks = useRef("");
  // A screen shown and not sent yet (it goes once this task's renders are done), and whether it is another screen.
  const queued = useRef(false);
  const newScreen = useRef(false);
  // The document on the glass (its `on.swipe`), the glass's geometry, and the stroke the system layer is watching.
  const onGlass = useRef<Record<string, any> | null>(null);
  const geometry = useRef({ w: p.board.w, h: p.board.h, dpi: p.board.dpi, round: p.board.shape === "round" });
  const onSent = useRef<unknown>(null);
  const press = useRef<Press | null>(null); // Try it: the press being read
  const stroke = useRef<(Press & { id: number; rec: EdgeStroke; pan: PagePan | null; x0: number; y0: number; t0: number; cx: number; cy: number; claimed: boolean; panned: boolean; fwd: boolean; onTarget: boolean; mouse: boolean }) | null>(null);
  const sessionRef = useRef<TrySession | null>(null);
  const pageNow = useRef(0); // Try it: the page key the panel holds, as HA's state and the glass's own swipes left it
  const lastPage = useRef(0); // and the number of the last page, where the state says it
  const key = !p.session ? p.board.id : "start" in p.session ? `${p.session.name}${p.board.id}` : "entry" in p.session ? `${p.session.entry}${p.board.id}` : JSON.stringify([p.session.design.pages, p.session.design.theme, p.session.design.look, p.session.page, p.board.id]);
  const [phase, setPhase] = useState<Phase>({ s: "loading", step: "bundle" });
  // The 2x renderer was there and failed: the glass is the 1x one's, and says so in a corner.
  const [at1x, setAt1x] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    onSent.current = null; // a new renderer holds no document yet
    let treeAt = 0, treeDue = false;
    let on = true, raf = 0, beat = 0, panel: any = null, meter: any = null, next: any = null, wait = 0, refusal = "";
    // When something last changed: a frame the renderer drew, or anything sent to it. Until IDLE_MS after that the
    // glass draws on every animation frame; after it, every IDLE_MS on a timer and on no animation frame at all, so a
    // still glass costs four renders a second rather than sixty and leaves the browser's frame pipeline alone.
    // `beat` is the whole state of the pump: set while the glass is parked on its timer, 0 while it draws on
    // animation frames. `pump` is `step` below, reachable from here once the renderer runs.
    let awake = performance.now();
    let pump: ((now: number) => void) | null = null;
    const wake = () => {
      awake = performance.now();
      if (!beat || !on || !pump) return;
      clearTimeout(beat);
      beat = 0;
      dfPerf()?.park?.(false);
      raf = requestAnimationFrame(pump);
    };
    // A hidden tab runs no animation frame, so a glass drawing on them stopped by itself; one on a timer would not,
    // and a background tab would keep rendering. So the timer is not armed while the page is hidden, and showing it
    // again wakes the glass.
    const hidden = () => typeof document !== "undefined" && document.visibilityState === "hidden";
    const onShown = () => { if (!hidden()) wake(); };
    addEventListener("visibilitychange", onShown);
    let session: { stop: () => void; emit: (l: string, p: string) => Promise<void> } | null = null;
    live.current = null;
    pending.current = null;
    held.current = null;
    refused.current = false;
    let said: Phase = { s: "loading", step: "bundle" };
    const say = (ph: Phase) => {
      if (!on || said.s === "failed") return;
      said = ph;
      setPhase(ph);
      if (ph.s !== "loading" || ph.step === "bundle") latest.current.onState?.(ph.s, ph.s === "failed" ? ph.reason : undefined);
    };
    const fail = (why: Why, e: unknown) => {
      const reason = e instanceof Error ? e.message : String(e);
      if (on && said.s !== "failed") console.error(LOG, why, e);
      say({ s: "failed", why, reason });
      cancelAnimationFrame(raf);
      clearTimeout(beat);
      clearTimeout(wait);
      live.current = null;
      session?.stop();
      session = sessionRef.current = null;
    };
    say(said);
    if (latest.current.session) onGlass.current = null; // the session before's: nothing turns until this one's is here
    setAt1x(false);
    const two = (why: unknown) => { if (on) { console.warn(LOG, "the 2x renderer failed, so the glass is drawn at 1x:", why); setAt1x(true); } };
    // What every renderer is sent, kept so one that starts later (the 2x one) is given the same: the latest document,
    // theme and state, and the patches since that state.
    const delivers: ((leaf: string, payload: string) => void)[] = [];
    const kept = new Map<string, string>();
    let patches: string[] = [];
    const inbox = (leaf: string, payload: string) => {
      // A screen that is only looked at asks no address for its icons (the renderer's icon store is the page's, whoever drew first).
      if (leaf === "lumilang/doc" && !p.pictures && payload.includes('"provider"')) try { payload = JSON.stringify(withoutIconAddress(JSON.parse(payload))); } catch { /* the renderer reports it */ }
      if (leaf === "lumilang/state" || leaf === "lumilang/patch") {
        try { const v = JSON.parse(payload); if (typeof v?.page === "number") pageNow.current = Math.floor(v.page); if (typeof v?.last === "number") lastPage.current = v.last; } catch { /* the renderer reports it */ }
      }
      if (leaf === "lumilang/patch") patches.push(payload);
      else { kept.delete(leaf); kept.set(leaf, payload); if (leaf === "lumilang/state") patches = []; }
      delivers.forEach((d) => d(leaf, payload));
      wake(); // a document, state, patch or theme the renderer has not drawn yet: frames at full rate again
    };
    (async () => {
      try {
        // Try it: the session starts while the renderer downloads; what it sends first is kept for the renderer.
        const onTry = (leaf: string, payload: string) => {
          if (!on) return; // a session replaced while it still started
          if (leaf === "error") return fail("session", payload);
          if (leaf === "would_run") return latest.current.onWouldRun?.(JSON.parse(payload));
          if ((TRY_NOTES as readonly string[]).includes(leaf)) return latest.current.onNote?.(leaf as TryNote, JSON.parse(payload), sessionRef.current);
          if (leaf === "dn/lumilang/doc") try { onGlass.current = payload ? JSON.parse(payload) : null; } catch { /* the renderer reports it */ }
          const was = pageNow.current;
          inbox(leaf.startsWith("dn/") ? leaf.slice(3) : leaf, payload);
          // A design too large for one document comes a page a document: its state names no page, the document's id does.
          if (leaf === "dn/lumilang/state") pageNow.current = pageOfDoc(onGlass.current?.id, payload) ?? pageNow.current;
          if (pageNow.current !== was) latest.current.onPage?.({ verb: "page.show", value: pageNow.current }); // a tile that opens a page: the session turned it
        };
        const sess = latest.current.session;
        const started = sess && ("start" in sess ? sess.start(onTry) : "entry" in sess ? api.tryEntry!({ entry_id: sess.entry, board: p.board.id }, onTry) : api.tryIt({ design: sess.design, board: p.board.id, page: sess.page, ...(p.board.caps?.length ? { caps: p.board.caps } : {}) }, onTry));
        started?.then((s) => { if (!on) s.stop(); else { session = s; sessionRef.current = s; } }, (e) => fail("session", e));
        const info = await bite(api.previewBundle(p.board.id), WAIT.bundleMs, () => new LoadError("timeout", `Home Assistant did not say where the renderer is in ${WAIT.bundleMs / 1000} s`))
          .catch((e) => { throw e instanceof LoadError ? e : new LoadError("unavailable", e instanceof Error ? e.message : String(e)); });
        if (!on) return;
        // HA-15: the glass is drawn at 2x; every figure (where the tiles are, a refusal) is a 1x render's, and so is every
        // emit to a Try it session. The 1x renderer is shown first, and the 2x one replaces it once it has drawn.
        // Try it and an e-paper board are drawn by the 1x renderer alone: no 2x one is fetched or started.
        // A bundle without a 2x renderer (every published one today) is drawn at 1x and says nothing: that is the norm.
        const sharp2x = !p.session && !isPaper(p.board) && info.x2 === true;
        const { one, two: sharp } = sharpAt(info.url, sharp2x);
        const progress = (g: Progress) => { if (said.s === "loading" && said.step !== "start") say({ s: "loading", step: "download", got: g.got, total: g.total }); };
        one.listeners.add(progress);
        if (one.progress.got) progress(one.progress);
        let mod: { startPanel: any }, module: WebAssembly.Module;
        try { [mod, module] = await Promise.all([scriptAt(`${info.url}panel.js`), one.module as Promise<WebAssembly.Module>]); }
        finally { one.listeners.delete(progress); }
        if (!on) return;
        say({ s: "loading", step: "start" });
        const display = glassOf(info, p.board);
        geometry.current = { w: display.w, h: display.h, dpi: display.dpi, round: display.shape === "round" };
        // `measures`: this renderer's reports are the figures (the 1x one's).
        const transport = (measures: boolean) => ({
          async connect({ onMessage, onConnect }: any) {
            delivers.push(onMessage);
            kept.forEach((m, l) => onMessage(l, m));
            patches.forEach((m) => onMessage("lumilang/patch", m));
            onConnect();
          },
          publish(leaf: string, payload: string) {
            if (!measures) return true;
            session?.emit(`up/${leaf}`, payload).catch(() => {});
            if (leaf === "lumilang/emit") turned(payload);
            // A document the renderer refused: it keeps drawing the last one, and so do the outlines.
            if (leaf === "lumilang/report" && payload.includes('"refused"')) {
              pending.current = null;
              refused.current = true;
              onSent.current = null; // it does not hold this one: it goes again with the next state
              try { refusal = JSON.parse(payload).why ?? ""; } catch { refusal = ""; }
            }
            return true;
          },
          close() {},
        });
        const start = (module: WebAssembly.Module, d: number, id: string, measures: boolean) =>
          mod.startPanel({ module, transport: transport(measures), id, fw: info.fw, display, ...(d > 1 ? { density: d } : {}), fetcher: p.pictures ?? lookFetch,
            ...(measures ? { onPictures: (list: PictureState[]) => latest.current.onPictures?.(pictureFaults(list)) } : {}) });
        panel = meter = await start(module, 1, "editor-measure", true);
        if (!on) return panel.close();
        if (sharp2x) sharp.then(async (m) => {
          // The bundle has none (the panel's own bundle never does): 1x is the picture, and nothing failed to say.
          if (!on || !m) return;
          const r = await start(m, 2, "editor-preview", false);
          if (on && said.s !== "failed") next = r; else r.close();
        }).catch(two);
        const c = canvas.current!;
        const size = (d: number) => {
          Object.assign(c as any, { _panel: panel, _meter: meter, _density: d });
          [c.width, c.height] = [display.w * d, display.h * d];
          evenPixels(c);
        };
        size(1);
        const ctx = c.getContext("2d")!;
        let last = performance.now(), first = true, busy = false, crashes = 0;
        wait = setTimeout(() => { if (first) fail("timeout", new Error(`the panel drew nothing in ${WAIT.firstMs / 1000} s`)); }, WAIT.firstMs) as unknown as number;
        // The area the renderer drew, from its own memory: valid only until its next frame, so put at once.
        const put = (f: { image: ImageData | null; dirty: [number, number, number, number] }) => { if (f.image) ctx.putImageData(f.image, 0, 0, ...f.dirty); };
        const step = async (now: number) => {
          dfPerf()?.tick?.(); // perf/run.mjs counts an idle glass's callbacks
          if (!on || busy || said.s === "failed") return;
          busy = true;
          // Both ways in are cancelled: `kick` can arrive while a beat is pending, and two pumps would then run.
          cancelAnimationFrame(raf);
          if (beat) { clearTimeout(beat); beat = 0; }
          let again: { s: Screen; laid: LaidPage } | null = null;
          try {
            const drawing = sent.current, dt = now - last;
            pumped.current += Math.max(0, dt);
            dfPerf()?.render?.(); // perf/run.mjs counts an idle glass's renders
            let f = await panel.frame(dt); // null: nothing changed
            if (meter !== panel) await meter.frame(dt); // its clock and tree follow the glass's, unseen
            if (next) {
              // The 2x renderer, drawing unseen until it has a whole frame: then it is the glass, at once.
              let g = null;
              try { g = await next.frame(dt); } catch (e) { next.close(); next = null; two(e); }
              if (g) { panel = next; next = null; size(2); f = g; }
            }
            last = now;
            const touching = press.current;
            if (touching && touching.control === undefined && readPress(touching, meter.tree?.() ?? [], dt)) touching.then?.();
            if (f) awake = now; // it drew: something is moving, so keep asking every frame
            crashes = 0;
            again = refused.current && level.current < LEVELS ? shown.current : null; // too big with its marks: fewer
            if (refused.current && first && !again) throw new LoadError("refused", `the panel refused the document${refusal ? ` (${refusal})` : ""}`);
            refused.current = false;
            const w = pending.current;
            if (w && drawing >= w.seq && meter.tree) {
              // The screen just sent, on the glass with its outlines in one task: its tiles where this very frame put them.
              if (f) put(f);
              // The renderer lays a camera's picture in with the frame after a document's first: both before the browser paints.
              if (f && Object.values((w.s as { bindings?: Record<string, { camera?: unknown } | null> }).bindings ?? {}).some((b) => b?.camera)) {
                const g = await panel.frame(0);
                if (g) put(g);
              }
              const boxes = boxesOf(meter.tree());
              if (pending.current === w) pending.current = null; // only once the boxes are in hand: a tree() that throws is asked again next frame
              if (!sizingShown.current) rest.current = { page: w.laid.page, level: level.current };
              latest.current.onDrawn?.(w.s, w.laid, boxes, level.current);
              dfPerf()?.drawn?.(w.s, boxes); // perf/run.mjs
            } else if (f) put(f);
            if (f) treeDue = true;
            if (treeDue && latest.current.onTree && meter.tree && (now - treeAt > 120)) { treeDue = false; treeAt = now; latest.current.onTree(meter.tree()); }
            if (f && first) { first = false; clearTimeout(wait); say({ s: "ready" }); }
          } catch (e) {
            // A frame that fails is skipped and the next one draws; three in a row is a renderer that has crashed.
            if (e instanceof LoadError) { busy = false; return fail(e.why, e); }
            if (++crashes === 1) console.warn(LOG, "a frame failed", e);
            if (crashes >= 3) { busy = false; return fail("crashed", e); }
          }
          busy = false;
          if (!on) return;
          // Nothing has changed for IDLE_MS and nothing is waiting: ask for no animation frame, so the browser stops
          // driving this glass, and ask the renderer again on a timer. It is still asked, so its own clock moves and a
          // document that animates by itself goes on; `dt` carries the whole gap, so that clock is right either way.
          // Anything that changes calls wake(), which goes back to one render an animation frame. @req HA-1
          const parking = now - awake > IDLE_MS && !pending.current && !held.current && !next;
          dfPerf()?.park?.(parking); // perf/run.mjs waits for a parked glass before it measures an idle one
          if (parking) {
            if (!hidden()) beat = setTimeout(() => { beat = 0; step(performance.now()); }, IDLE_MS) as unknown as number;
          } else raf = requestAnimationFrame(step);
          const h = held.current;
          if (h) { held.current = null; show(h.s, h.laid); }
          else if (again) { level.current++; show(again.s, again.laid); }
        };
        pump = step;
        live.current = { send: inbox, kick: () => { wake(); step(performance.now()); }, busy: () => busy, wake };
        if (!p.session && latest.current.screen && latest.current.laid) show(latest.current.screen, latest.current.laid);
        raf = requestAnimationFrame(step);
      } catch (e) {
        if (on) fail(e instanceof LoadError ? e.why : "crashed", e);
      }
    })();
    return () => {
      on = false;
      live.current = null;
      pending.current = null;
      sessionRef.current = null;
      removeEventListener("visibilitychange", onShown);
      latest.current.onPictures?.([]);
      cancelAnimationFrame(raf);
      clearTimeout(beat);
      clearTimeout(wait);
      session?.stop();
      panel?.close?.();
      if (meter !== panel) meter?.close?.();
      next?.close?.();
    };
  }, [key, attempt]);

  /**
   * Edit layout: the screen's theme, document and state go to the renderer now, as a panel is sent a screen, and a frame
   * is drawn at once; the tiles' boxes are the renderer's for that very frame (`tree()`), handed over in the task that
   * puts it, so the outlines and the glass change together. A newer `show` replaces one still waiting. It is sent once
   * the task's renders are done: an edit's handler shows its screen before the editor renders that screen's marks, and
   * sent at once it would be loaded and drawn twice, the second time with the marks. @req HA-1
   */
  const show = (s: Screen, laid: LaidPage) => {
    if (!live.current) return;
    if (shown.current?.s !== s) newScreen.current = true;
    shown.current = { s, laid };
    if (queued.current) return;
    queued.current = true;
    queueMicrotask(send);
  };
  const send = () => {
    queued.current = false;
    const r = live.current, w = shown.current;
    if (!r || !w) return;
    const { s, laid } = w;
    const sizing = latest.current.marks?.sizing != null;
    if (newScreen.current || sizing !== sizingShown.current) level.current = rest.current.page !== laid.page ? 0 : rest.current.level;
    newScreen.current = false;
    sizingShown.current = sizing;
    if (r.busy()) { held.current = { s, laid }; return; }
    pending.current = { s, laid, seq: ++sent.current };
    const m = latest.current.marks;
    sentMarks.current = JSON.stringify(m ?? null);
    r.send("lumilang/theme", s.theme ? JSON.stringify(s.theme) : "");
    const doc = m ? marked(s.document as Record<string, unknown>, laid, m, level.current) : s.document;
    onGlass.current = doc as Record<string, any>;
    // The same document again with another state (a connected value moved): only the state goes, so its scroller stays.
    const same = doc === s.document && onSent.current === doc;
    onSent.current = doc; // before it goes: a refusal comes back at once
    if (!same) r.send("lumilang/doc", JSON.stringify(doc));
    r.send("lumilang/state", JSON.stringify(doc !== s.document ? withMarks({ ...s.state, ...s.values }, hot.current) : { ...s.state, ...s.values }));
    r.kick();
  };
  const mark = (m: Partial<MarkState>) => {
    const r = live.current;
    const next = { ...hot.current, ...m };
    if (!r || (Object.keys(next) as (keyof MarkState)[]).every((k) => next[k] === hot.current[k])) return;
    hot.current = next;
    // Drawn by the next animation frame, not in this task: a drag's first frame already holds the editor's render (HA-1).
    if (latest.current.marks && level.current < LEVELS) r.send("lumilang/patch", JSON.stringify(m));
  };
  // Edit layout has no touch of its own: a wheel over a scroller is a drag on the virtual panel, in steps the renderer's gesture sees.
  const scroll = async (x: number, y: number, dx: number, dy: number) => {
    const c = canvas.current as any, w = shown.current;
    const panel = c?._meter ?? c?._panel; // the 1x renderer's tree is the figures (HA-15); every renderer is touched
    if (!panel?.touch || !w) return;
    // One sample of the drag: the renderer reads its pointer on its own clock, so a sample it was given less than a read period for is never seen.
    const sample = async (sx: number, sy: number, down: boolean) => {
      const from = pumped.current;
      finger(sx, sy, down);
      for (let i = 0; i < 120 && live.current && pumped.current - from < READ_MS; i++) await new Promise<void>((r) => requestAnimationFrame(() => r()));
    };
    // A drag that starts on a slider (gesture "exclude") moves the slider, not the scroller: start in the scroller's own corner instead.
    const nodes: any[] = panel.tree?.() ?? [];
    if (nodes.some((n) => n.gesture === "exclude" && x >= n.x && x < n.x + n.w && y >= n.y && y < n.y + n.h)) {
      const g = nodes.find((n) => n.name === "grid");
      if (g) [x, y] = [g.x + 2, g.y + 2];
    }
    const steps = 4;
    await sample(x, y, true);
    for (let i = 1; i <= steps; i++) await sample(x - (dx * i) / steps, y - (dy * i) / steps, true);
    await sample(x - dx, y - dy, false);
    await settle();
  };
  /** Where the tiles are now: the same screen's boxes again, after a drag lifts and until a snap or a throw has settled. */
  const settle = async () => {
    const c = canvas.current as any, w = shown.current;
    const panel = c?._meter ?? c?._panel;
    if (!panel || !w) return;
    const where = () => JSON.stringify((panel.tree?.() ?? []).map((n: any) => [n.x, n.y]));
    let last = "";
    for (let i = 0; i < 30; i++) {
      if (!live.current || shown.current?.s !== w.s) break;
      if (!held.current) { pending.current = { ...shown.current, seq: ++sent.current }; live.current.kick(); }
      await new Promise((r) => setTimeout(r, 100));
      const now = where();
      if (i > 0 && now === last) break;
      last = now;
    }
  };
  /** Where a page drag may go: Edit layout's neighbours as the editor says; Try it, the document's own swipe (it wraps). */
  const pageable = (): { prev: boolean; next: boolean } => {
    const own = latest.current.pan;
    if (!latest.current.session) return own ? { prev: own.prev, next: own.next } : { prev: false, next: false };
    const sw = onGlass.current?.on?.swipe;
    return { prev: !!sw?.right, next: !!sw?.left };
  };
  /** A committed page drag: the editor's turn, or in Try it the document's swipe, as the panel's system layer delivers it. */
  const turnTo = (step: 1 | -1): boolean => {
    if (latest.current.session) return swiped(step > 0 ? "left" : "right");
    latest.current.pan?.turn(step);
    return true;
  };
  /** A finger on every renderer (the shown one and the one that measures), in panel pixels. */
  const finger = (x: number, y: number, down: boolean) => {
    const c = canvas.current as any;
    c?._panel?.touch?.(x, y, down);
    if (c?._meter && c._meter !== c._panel) c._meter.touch(x, y, down);
    live.current?.wake(); // the renderer reads its pointer on its own clock: frames at full rate until it has
  };
  /** A page verb the renderer emitted (a header step, a dot's page.show): the glass turned, and the editor follows. */
  const turned = (payload: string) => {
    let e: { v?: string; from?: string; value?: unknown };
    try { e = JSON.parse(payload); } catch { return; }
    if (!e.v?.startsWith("page.")) return;
    // The page shown: the key's value where the emit reports it, a dot's own page (`dot<k>`), else a step to count.
    const dot = /^dot(\d+)$/.exec(e.from ?? "");
    const value = typeof e.value === "number" && e.from === "page" ? e.value : dot ? Number(dot[1]) : undefined;
    latest.current.onPage?.({ verb: e.v, ...(value !== undefined ? { value } : {}) });
  };
  /** The document's own swipe for a committed edge stroke, as the panel's system layer delivers it: its verb, emitted. */
  const swiped = (dir: string): boolean => {
    const doc = onGlass.current, act = doc?.on?.swipe?.[dir];
    const verb = typeof act === "string" ? act : act?.emit;
    if (typeof verb !== "string") return false; // not claimed: the system's own back, nothing the editor shows
    // Try it: the swipe's `set` is the panel's own write, and its emit reports it, as on the panel (no round trip).
    const to = p.session ? turnedTo(act, pageNow.current, lastPage.current) : null;
    if (to !== null) { pageNow.current = to; live.current?.send("lumilang/patch", JSON.stringify({ page: to })); }
    const said = to !== null ? { from: "page", value: to } : {};
    // A swipe that sets the page itself reports it as page.show: a step, by its direction. Before the emit: the session's answer names
    // the page, and a step counted after it would be one too many.
    latest.current.onPage?.({ verb: act?.set ? (dir === "left" ? "page.next" : "page.prev") : verb });
    sessionRef.current?.emit("up/lumilang/emit", JSON.stringify({ doc: doc?.id ?? "", v: verb, ...said })).catch(() => {});
    return true;
  };
  useEffect(() => {
    p.control?.({ show, mark, scroll });
    return () => p.control?.(null);
  }, [p.control]);
  useEffect(() => {
    const ref = p.turner;
    if (!ref || !p.session) return;
    ref.current = turnTo;
    return () => { ref.current = null; };
  });
  useEffect(() => { if (!p.session && p.screen && p.laid && p.screen !== shown.current?.s) show(p.screen, p.laid); }, [p.screen]);
  // The editor's marks changed: the document again, with them.
  const marksKey = JSON.stringify(p.marks ?? null);
  useEffect(() => { const w = shown.current; if (!p.session && !p.old && w && marksKey !== sentMarks.current) show(w.s, w.laid); }, [marksKey, p.old]);

  useEffect(() => {
    const c = canvas.current;
    if (!c || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => evenPixels(c));
    ro.observe(c);
    return () => ro.disconnect();
  }, []);

  // The panel's system layer on the glass (gesture.ts): every stroke over it is watched; one in from an edge is taken from
  // the document and delivered as its swipe. Edit layout's other drags on a scroller go to the renderer as a finger.
  useEffect(() => {
    // The canvas sits in the glass's `.slide`, which a page drag moves; strokes are watched on the glass itself, which
    // does not move, so a press during a slide's spring still lands.
    const c = canvas.current, slideEl = c?.parentElement, glass = slideEl?.parentElement ?? slideEl;
    if (!c || !glass || !slideEl) return;
    // The glass's own box, not the canvas's: a page drag moves the canvas (.slide), never the glass. Measured on each press.
    const box = () => glass.getBoundingClientRect();
    let rect = box();
    const at = (e: PointerEvent): [number, number] => {
      const r = rect, d = (c as any)._density ?? 1;
      return [((e.clientX - r.left) * c.width) / d / (r.width || 1), ((e.clientY - r.top) * c.height) / d / (r.height || 1)];
    };
    let flush = 0, queued: [number, number] | null = null, sentAt = 0;
    // A finger's samples at the renderer's pointer rate: it reads one a frame, so a faster stream would only lag behind.
    const forward = (x: number, y: number) => {
      queued = [x, y];
      if (flush) return;
      const go = () => { flush = 0; if (queued) { finger(...queued, true); queued = null; sentAt = performance.now(); } };
      const wait = READ_MS - (performance.now() - sentAt);
      if (wait <= 0) go(); else flush = window.setTimeout(go, wait);
    };
    const down = (e: PointerEvent) => {
      if (!e.isPrimary || (e.pointerType === "mouse" && e.button !== 0)) return;
      if ((e.target as Element | null)?.closest?.(".handle")) return; // the grip's stroke is the resize's alone: it scrolls nothing and turns no page
      rect = box();
      const [x, y] = at(e);
      const rec = new EdgeStroke(geometry.current);
      rec.feed(x, y, true, e.timeStamp);
      const onTarget = !!(e.target as Element | null)?.closest?.(".tile.hit, .name-hit, .cell, .handle, .part");
      // The page drag (UI-98): where the screen has a page to turn to. A mouse on a tile moves the tile, and a control or a sideways scroller under the finger keeps its drag.
      const nav = pageable();
      const meter = (c as any)._meter ?? (c as any)._panel;
      // Try it asks the renderer whether a control took the press; Edit layout sends it none, so goes by the boxes.
      const nodes = meter?.tree?.() ?? [];
      const owned = (e.pointerType === "mouse" && onTarget) || (p.session ? scrollsSideways : ownsDrag)(nodes, x, y);
      press.current?.then?.(); // a release still waiting goes first
      const pan = nav.prev || nav.next ? new PagePan(geometry.current) : null;
      pan?.feed(x, y, true, e.timeStamp, owned);
      stroke.current = { id: e.pointerId, rec, pan, x0: x, y0: y, t0: e.timeStamp, cx: e.clientX, cy: e.clientY, claimed: false, panned: false, fwd: false, onTarget, mouse: e.pointerType === "mouse", control: p.session ? undefined : false, read: 0 };
      press.current = p.session ? stroke.current : null;
      window.addEventListener("pointermove", move, true);
      window.addEventListener("pointerup", up, true);
      window.addEventListener("pointercancel", up, true);
    };
    const move = (e: PointerEvent) => {
      const s = stroke.current;
      if (!s || e.pointerId !== s.id) return;
      const [x, y] = at(e);
      if (s.pan && !s.claimed && s.control !== true && s.pan.feed(x, y, true, e.timeStamp) === "drag") {
        if (s.control === undefined) return; // not read yet whose press it is: nothing is taken
        if (!s.panned) {
          // Taken from the document, as an edge swipe is: the press is lost, never a click.
          s.panned = true;
          if (p.session || s.fwd) { finger(-1000, -1000, true); finger(-1000, -1000, false); }
          s.fwd = false;
        }
        follow(s.pan.dx);
        return;
      }
      if (s.panned) return;
      if (s.rec.feed(x, y, true, e.timeStamp) === "drag" && !s.claimed) {
        // Taken from the document, as LVGL's lv_indev_wait_release: the press is lost (off the glass), never a click.
        s.claimed = true;
        if (p.session || s.fwd) { finger(-1000, -1000, true); finger(-1000, -1000, false); }
        return;
      }
      if (s.claimed || p.session || !latest.current.scrolls) return;
      // Edit layout: past the 6 px a tile's drag needs, before its long-press, a finger (or a mouse off a tile) scrolls.
      if (!s.fwd && Math.hypot(e.clientX - s.cx, e.clientY - s.cy) > 6 && e.timeStamp - s.t0 < 400 && (!s.mouse || !s.onTarget)) {
        s.fwd = true;
        finger(s.x0, s.y0, true);
        sentAt = performance.now();
      }
      if (s.fwd) forward(x, y);
    };
    const up = (e: PointerEvent) => {
      const s = stroke.current;
      if (!s || e.pointerId !== s.id) return;
      stroke.current = null;
      window.removeEventListener("pointermove", move, true);
      window.removeEventListener("pointerup", up, true);
      window.removeEventListener("pointercancel", up, true);
      const [x, y] = at(e);
      /** A page drag's release: the page turns, or the screen springs back. */
      const turn = (pan: PagePan) => {
        pan.feed(x, y, false, e.timeStamp);
        const step = e.type === "pointerup" ? pan.step : 0;
        const nav = pageable();
        land(step && (step > 0 ? nav.next : nav.prev) ? step : 0);
        swallowClick();
      };
      if (s.panned && s.pan) return turn(s.pan);
      if (s.pan && s.pan.phase === "drag" && s.control !== true) {
        // A page drag whose press is not read yet, or was read since the last move: the release is held from the glass.
        e.stopPropagation();
        const pan = s.pan;
        const release = () => {
          s.then = undefined;
          if (s.control !== false) return finger(x, y, false);
          finger(-1000, -1000, true);
          finger(-1000, -1000, false);
          turn(pan);
        };
        if (s.control === undefined) s.then = release;
        else release();
        return;
      }
      const phase = s.rec.feed(x, y, false, e.timeStamp);
      if (phase === "commit" && e.type === "pointerup" && s.rec.swipe) swiped(s.rec.swipe);
      // Edit layout: a tap on the glass off every tile and "+" (a header step, a page dot) is the panel's, as on its glass.
      const still = Math.hypot(e.clientX - s.cx, e.clientY - s.cy) <= 6 && e.timeStamp - s.t0 < 400;
      if (!p.session && still && !s.onTarget && !s.fwd && e.type === "pointerup") {
        finger(s.x0, s.y0, true);
        setTimeout(() => finger(s.x0, s.y0, false), READ_MS);
      }
      if (s.fwd && !s.claimed) {
        clearTimeout(flush);
        flush = 0;
        const last = queued ?? [x, y];
        queued = null;
        setTimeout(() => { finger(...last, true); setTimeout(() => { finger(...last, false); settle(); }, READ_MS); }, READ_MS);
      }
    };
    /** The screen follows the finger: `dx` panel px, held back where there is no page that way. */
    const slide = slideEl as HTMLElement;
    const pxCss = () => (rect.width || 1) / geometry.current.w;
    const follow = (dx: number) => {
      const nav = pageable();
      const room = dx < 0 ? nav.next : nav.prev;
      slide.classList.remove("springing");
      slide.style.transform = `translateX(${(room ? dx : dx * 0.25) * pxCss()}px)`;
    };
    /** Release: off the glass and in again from the other side when it turns, else back where it was. */
    const land = (step: number) => {
      slide.classList.add("springing");
      if (!step) { slide.style.transform = ""; return; }
      const w = rect.width || slide.clientWidth;
      slide.style.transform = `translateX(${-step * w}px)`;
      setTimeout(() => {
        turnTo(step as 1 | -1);
        slide.classList.remove("springing");
        slide.style.transform = `translateX(${step * w}px)`;
        requestAnimationFrame(() => requestAnimationFrame(() => { slide.classList.add("springing"); slide.style.transform = ""; }));
      }, 180);
    };
    /** A page drag is no tap: the click its release would make on a tile or a "+" is dropped. */
    const swallowClick = () => {
      const eat = (ev: Event) => { ev.stopPropagation(); ev.preventDefault(); };
      window.addEventListener("click", eat, { capture: true, once: true });
      setTimeout(() => window.removeEventListener("click", eat, true), 0);
    };
    glass.addEventListener("pointerdown", down, true);
    return () => {
      glass.removeEventListener("pointerdown", down, true);
      window.removeEventListener("pointermove", move, true);
      window.removeEventListener("pointerup", up, true);
      window.removeEventListener("pointercancel", up, true);
      clearTimeout(flush);
    };
  }, [!!p.session]);

  const touch = (down: boolean) => (e: PointerEvent) => {
    const c = canvas.current;
    if (!c || !p.session || (e.type === "pointermove" && !e.buttons)) return;
    if ((stroke.current?.claimed || stroke.current?.panned) && e.pointerId === stroke.current.id) return; // the system layer has it
    if (e.type === "pointerdown") c.setPointerCapture(e.pointerId);
    const r = c.getBoundingClientRect();
    const d = (c as any)._density ?? 1; // a touch is in panel pixels, whatever the glass is drawn at
    finger(((e.clientX - r.left) * c.width) / d / r.width, ((e.clientY - r.top) * c.height) / d / r.height, down); // the 1x one emits
  };
  const bytes = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} kB`);
  return (
    <>
      <canvas class={`render${p.session ? "" : " beneath"}`} ref={canvas} aria-hidden={p.session ? undefined : "true"}
        onPointerDown={touch(true)} onPointerMove={touch(true)} onPointerUp={touch(false)} onPointerCancel={touch(false)}
        style={{ touchAction: p.session ? "none" : undefined }} />
      {phase.s === "loading" && (
        <div class="pstate" role="status" aria-live="polite">
          <span class="ring" aria-hidden="true" />
          <span class="what">{t(phase.step === "start" ? "preview.starting" : "preview.loading")}</span>
          {phase.step === "download" && !!phase.got && (
            <>
              {!!phase.total && phase.got <= phase.total && <progress max={phase.total} value={phase.got} />}
              <span class="fine">{phase.total && phase.got <= phase.total ? t("preview.progress", { got: bytes(phase.got), total: bytes(phase.total) }) : bytes(phase.got)}</span>
            </>
          )}
        </div>
      )}
      {phase.s === "failed" && (
        <div class="pstate failed" role="alert">
          <Icon name="alert-circle-outline" />
          <span class="what">{t(`preview.failed.${phase.why}`)}</span>
          <span class="fine" title={phase.reason}>{phase.reason}</span>
          <button class="btn" onClick={(e) => { e.stopPropagation(); setAttempt((n) => n + 1); }}>{t("preview.retry")}</button>
        </div>
      )}
      {phase.s === "ready" && at1x && <span class="pnote" role="note" title={t("preview.at_1x_why")}>{t("preview.at_1x")}</span>}
    </>
  );
}
