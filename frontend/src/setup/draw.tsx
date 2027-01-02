/* How the setup compiles and draws a card: designs/compile, asked once the card is in view; the drawing is the hidden renderer's (Snapshots). */
import type { RefObject } from "preact";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "preact/hooks";
import type { Api, Board, Compiled, Design, Sample, Screen, Tile } from "../api/types";
import type { Hass } from "../hass";
import { Glass } from "../editor/Glass";
import type { Json, Obj } from "../compile/py";
import { mmScale } from "../editor/paper";
import { localCompile } from "../model/layout";
import type { Live } from "./remix";
import type { TileSheets } from "./sheet";
import { drawOnBoard, holdRenderer, takeSpare, type Crop, type Shot, type Signal, type Snapshots } from "./Snapshots";

export interface Compiler {
  /** Where every tile goes, at once: the editor's own layout. */
  layout(d: Design): Compiled;
  /** Compiled page `page`'s screen as a panel is sent it; the same design is compiled once. */
  screen(d: Design, page: number): Promise<Screen | null>;
}

/** A screen worn in a remix's colours: its dn/lumilang/theme, and every token's colour for a renderer that takes none. */
export type LiveScreen = Screen & { shown?: Record<string, string> };
export const worn = (s: Screen | null, live: Live | null): LiveScreen | null => (s && live ? { ...s, theme: live.message, shown: live.shown } : s);

/** A screen with what only Home Assistant would know taken from the demo. */
const told = (s: Screen, known?: (binding: Obj) => Json | undefined): Screen => {
  if (!known) return s;
  const values = Object.entries((s as { bindings?: Record<string, Obj> }).bindings ?? {}).flatMap(([k, b]) => { const v = known(b); return v === undefined ? [] : [[k, v] as const]; });
  return { ...s, values: { ...s.values, ...Object.fromEntries(values) } } as Screen;
};

export function compilerOf(api: Api, board: Board, hass: Hass, known?: (binding: Obj) => Json | undefined, sample?: Sample, onPages?: (n: number) => void): Compiler {
  // A colour picked anew recompiles nothing: each card's design is the same, only the colours it is worn in differ.
  const kept = new Map<string, Promise<Screen | null>>();
  const more = { ...(sample ? { sample } : {}), ...(board.caps?.length ? { caps: board.caps } : {}) };
  return {
    layout: (d) => localCompile(d, board, hass),
    screen: (d, page) => {
      const key = JSON.stringify([d, page]);
      let p = kept.get(key);
      if (!p) {
        if (kept.size >= 600) kept.clear();
        p = api.compile(d, board.id, { page, preview: true, ...more }).then(({ screen, pages }) => { onPages?.(pages); return screen ? told(screen, known) : null; });
        // A screen that can't be compiled (an energy tile without an Energy setup) is asked again with the next states.
        p = p.catch(() => null);
        kept.set(key, p);
      }
      return p;
    },
  };
}

/** `d` compiled in the panel's look while the page is idle: the first colour picked (S8) then compiles nothing either. */
export function useWarmPanelLook(compiler: Compiler, d: Design, page: number, on: boolean) {
  const key = on && d.theme !== "panel" ? JSON.stringify([d.pages, d.look, page]) : null;
  useEffect(() => {
    if (!key) return;
    const idle = (globalThis as any).requestIdleCallback ?? ((f: () => void) => setTimeout(f, 50));
    const cancel = (globalThis as any).cancelIdleCallback ?? clearTimeout;
    const h = idle(() => void compiler.screen({ ...d, theme: "panel" }, page).catch(() => {}));
    return () => cancel(h);
  }, [compiler, key]);
}

/** Whether `ref` is on screen (or near it); true where the browser can't say. */
export function useInView(ref: RefObject<Element>): boolean {
  const [seen, setSeen] = useState(typeof IntersectionObserver === "undefined");
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === "undefined") return;
    const io = new IntersectionObserver((es) => setSeen(es.some((e) => e.isIntersecting)), { rootMargin: "200px" });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  return seen;
}

/**
 * A card's drawing: `make` gives the screen and crop for what the card shows (`key` names it), drawn once the card is in
 * view. undefined while drawing; null where there is no drawing (the renderer couldn't be had, or drew no such tile),
 * with the `error` that `make` or the renderer threw for this key.
 */
export function useShot(snaps: Snapshots | null, key: string, make: () => Promise<{ screen: Screen | null; crop: Crop }>, visible: boolean, queue?: { api: Api; board: Board }): Drawn {
  const [shot, setShot] = useState<{ key: string; s: Shot | null; error?: unknown } | null>(null);
  // Asked in the render that changed it, not a frame later: a colour picked is on the page by the next frame (S8).
  useLayoutEffect(() => {
    if ((!snaps && !queue) || !visible || shot?.key === key) return;
    const signal: Signal = { gone: false };
    // `queue`: a whole glass on a board of the card's own, one renderer after another (drawOnBoard); what it shows is
    // still asked for at once.
    make()
      .then(({ screen, crop }) => (!screen ? null : snaps ? snaps.draw(screen, crop, signal) : drawOnBoard(queue!.api, queue!.board, async () => screen, signal)))
      .then((s) => { if (!signal.gone) setShot({ key, s }); })
      .catch((error) => { if (!signal.gone) setShot({ key, s: null, error }); });
    return () => { if (snaps) snaps.forget(signal); else signal.gone = true; };
  }, [snaps, queue?.board.id, key, visible]);
  // The last drawing stays up while the next is drawn: no blank frame between two choices.
  const fresh = shot?.key === key;
  return { shot: shot ? shot.s : undefined, fresh, error: fresh ? shot?.error : undefined };
}

/** The renderer kept on `board` while the sheet that draws on it is open. Before anything else runs: a waiting thumbnail
 * would start its own board's in between. */
export function useHeld(board: Board | undefined) {
  useLayoutEffect(() => (board ? holdRenderer(board) : undefined), [board?.id]);
}

/** A catalogue card's tile, drawn by `sheet` (sheet.ts) with the others once the card is near the view; as useShot's. */
export function useTileShot(sheet: TileSheets | null, key: string, tile: Tile, ref: RefObject<Element>, live: Live | null = null): Drawn {
  const [shot, setShot] = useState<{ key: string; s: Shot | null } | null>(null);
  // Before the first paint, so the sheet's observers see the card in the frame that shows it.
  useLayoutEffect(() => {
    if (!sheet || !ref.current || shot?.key === key) return;
    return sheet.watch(ref.current, key, tile, (s) => setShot({ key, s }), live);
  }, [sheet, key]);
  return { shot: shot ? shot.s : undefined, fresh: shot?.key === key };
}

/** A card's drawing (the last one while the next is drawn), and whether it is of what the card shows now. */
export interface Drawn { shot: Shot | null | undefined; fresh: boolean; error?: unknown }

/** A drawing on a canvas, `scale` CSS px per panel px whatever its density; `fill`: as wide as its box instead. */
export function ShotCanvas({ shot, scale, label, fill }: { shot: Shot; scale: number; label?: string; fill?: boolean }) {
  const c = useRef<HTMLCanvasElement>(null);
  // Handed over, not drawn: a 2D canvas costs the page's frames a texture of its own to make (a hundred cards). Before
  // the paint, so the frame that puts the canvas up shows the drawing.
  useLayoutEffect(() => {
    const el = c.current, bitmap = shot.bitmap;
    if (!el || !bitmap) return;
    [el.width, el.height] = [shot.w, shot.h];
    const spare = takeSpare(shot);
    if (spare) return void el.getContext("bitmaprenderer")?.transferFromImageBitmap(spare);
    let gone = false;
    Promise.resolve().then(() => createImageBitmap(bitmap))
      .then((b) => (gone ? b.close() : el.getContext("bitmaprenderer")?.transferFromImageBitmap(b))).catch(() => {});
    return () => { gone = true; };
  }, [shot]);
  return <canvas ref={c} class="shot" role={label ? "img" : undefined} aria-label={label} aria-hidden={label ? undefined : "true"} style={fill ? { width: "100%", height: "auto" } : { width: (shot.w / shot.density) * scale, height: (shot.h / shot.density) * scale }} />;
}

/** A whole glass's drawing in its bezel at `px` CSS px per panel pixel; an empty glass until it is first drawn, light
 * where the design wears a light look (so an empty page is the colour it will be, not black). */
export function GlassShot({ board, px, drawn, label, light }: { board: Board; px: number; drawn: Drawn; label?: string; light?: boolean }) {
  const { shot, fresh } = drawn;
  return (
    <Glass board={board} s={mmScale(board, px)} px={px} mode="thumb" light={light}>
      <div class="shotwrap" data-drawn={!fresh ? "false" : shot ? "true" : "none"}>
        {shot && <ShotCanvas shot={shot} scale={px} label={label} />}
      </div>
    </Glass>
  );
}

/**
 * `design`'s first screen as the panel draws it, by the renderer the integration ships (never a hand-drawn copy): the
 * Displays cards, the board picker's samples and Compare. Drawn once it is near the view, again when what it shows
 * changes. An empty design is drawn too: the panel's own "nothing to show yet" is what its glass shows.
 */
export function RenderedThumb({ api, board, design, hass, px, label, light, page = 0, sample, onPages }: {
  api: Api; board: Board; design: Design; hass: Hass; px: number; label?: string; light?: boolean; page?: number; /** Devices Home Assistant does not have. */ sample?: Sample; /** How many pages Home Assistant laid it out on. */ onPages?: (n: number) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const visible = useInView(ref);
  const compiler = useMemo(() => compilerOf(api, board, hass, undefined, sample, onPages), [api, board.id, board.w, board.h, board.dpi, board.shape]);
  const key = JSON.stringify([design.pages, design.theme, design.look, design.header, design.title, board.id, page]);
  const [shot, setShot] = useState<{ key: string; s: Shot | null } | null>(null);
  useLayoutEffect(() => {
    if (!visible || shot?.key === key) return;
    const signal: Signal = { gone: false };
    drawOnBoard(api, board, () => compiler.screen(design, page), signal).then((s) => { if (!signal.gone) setShot({ key, s }); });
    return () => { signal.gone = true; };
  }, [key, visible]);
  return <div ref={ref}><GlassShot board={board} px={px} drawn={{ shot: shot ? shot.s : undefined, fresh: shot?.key === key }} label={label} light={light} /></div>;
}
