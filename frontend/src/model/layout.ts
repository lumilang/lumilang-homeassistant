import { SCROLLING, type Board, type Compiled, type Design, type Finding, type Header, type LaidPage, type LaidTile, type Layout, type Page, type Size, type Verdict } from "../api/types";
import { isDrawing } from "./drawing";
import type { Hass } from "../hass";
import { D } from "../compile/data";
import { grow, lone } from "../compile/fill";
import { mm } from "./boards";
import { shape, sizeSpan, tallSizes, tileSize } from "./tiles";

/* spec.py's grid, in millimetres; the canvas draws the panel with it. */
export const PAD = 2, GAP = 2, ROW_H = 12, TILE_MIN_W = 32, FOCUS_W = 24, MAX_COLUMNS = 6;
/* spec.py BAND_INSET: above and below the dots' one line (mm); HEAD_FONTS: the header's font, the largest that fits. */
export const BAND_INSET = D.spec.BAND_INSET as number;
const HEAD_FONTS = D.spec.HEAD_FONTS as [string, number][];
/* spec.py TITLE_AIRS: the room a page title is given around its line (mm), the most first (HA-212). */
const TITLE_AIRS = D.spec.TITLE_AIRS as number[];
/* A name on two lines of `label` (14 px) over a `caption` (12 px) state: spec.py NAME_TWO_LINES_PX, TILE_PAD. */
export const TILE_PAD = 1.5, NAME_TWO_LINES_PX = 50;
/* spec.py SECTION_H: a sections page's heading line (mm); GRID_ROWS: the most lines a panel's grid takes (lumilang/SPEC.md). */
export const { SECTION_H, GRID_ROWS } = D.spec as Record<string, number>;
/* spec.py's page dots: past how many pages they become a count; the `caption` role's px, the header's and the count's. */
export const MAX_DOTS = 8, CAPTION_PX = 12;
/* A touch glass's edge swipe-in zone (TOUCH.md, UI-57): tiles, and their sliders, start past it. */
export const EDGE_ZONE = 4;
/* spec.py MAX_SHEETS: a page's tiles bring at most this many sheets (lumilangcheck keeps a layer free for an alert). */
export const MAX_SHEETS = 3;

/** spec.py `_line`: one line of a `px` font at this dpi (mm). */
const line = (dpi: number, px = CAPTION_PX) => Math.ceil(((px * 1.25) / dpi) * 25.4 * 10) / 10;

export interface Grid {
  columns: number;
  rows: number;
  columnMm: number;
  rowMm: number;
  padMm: number;
  /** The header's band over the grid and the dots' band under it, and the room between them (mm). */
  topMm: number;
  bottomMm: number;
  /** The header's font size (px): spec.py `Grid.head`'s role. */
  headPx: number;
  roomMm: number;
  focus: boolean;
  /** One document for every screen: a tile may have any size, whatever the columns. */
  flow?: boolean;
  wMm: number;
  hMm: number;
  dpi: number;
}

/**
 * The board's grid (spec.py `Grid.for_display`): rows of at least 12 mm share the room between the header's band (`header`
 * none: the glass's inset) and the dots' (a touch glass's, kept whether or not it pages), so a page's grid is the same
 * whatever it holds. `kind` focus: one tile as wide as the glass (`Grid.focused`); list: one column as wide as the grid's
 * columns together (`Grid.listed`); bedside: the padded glass, no bands. `titled`: some page of the screen has a title,
 * which then has air around it (`Grid.for_display`'s, HA-212). @req HA-50
 */
export function gridFor(board: Board, header: Header | null | undefined, kind: Layout | undefined, titled: boolean): Grid {
  const [w, h] = mm(board);
  let pad = board.touch ? Math.max(PAD, EDGE_ZONE - TILE_PAD) : PAD;
  if (board.shape === "round") pad = (Math.min(w, h) - Math.min(w, h) / Math.SQRT2) / 2;
  const usable = w - 2 * pad;
  const columns = Math.max(1, Math.min(MAX_COLUMNS, Math.floor((usable + GAP) / (TILE_MIN_W + GAP))));
  const focus = kind === "focus" || kind === "bedside" || board.shape === "round" || usable < FOCUS_W;
  const band = line(board.dpi) + 2 * BAND_INSET;
  const bare = kind === "bedside";
  const headed = !bare && (header ?? "status") !== "none";
  let top = headed ? Math.max(pad, band) : pad, headPx = CAPTION_PX;
  const bottom = !bare && board.touch ? Math.max(pad, band) : pad;
  const rowsIn = (room: number) => (focus ? 1 : Math.max(1, Math.floor((room + GAP) / (ROW_H + GAP))));
  const rows = rowsIn(h - top - bottom);
  const airs = titled && header === "title" ? TITLE_AIRS : [];
  find: for (const air of headed ? [...airs, 0] : []) {
    for (const [, px] of HEAD_FONTS) {
      const deep = Math.max(pad, line(board.dpi, px) + air);
      if (rowsIn(h - deep - bottom) === rows) { [top, headPx] = [deep, px]; break find; }
    }
  }
  const room = h - top - bottom;
  const cell = (usable - GAP * (columns - 1)) / columns;
  // A focus page on a wide glass is as wide as its columns are together (`Grid.focused`); a natural focus glass, its width.
  const natural = board.shape === "round" || usable < FOCUS_W;
  const columnMm = !focus ? cell : natural ? usable : columns * cell + (columns - 1) * GAP;
  const rowMm = focus ? room : (room - GAP * (rows - 1)) / rows;
  const list = kind === "list" && !focus;
  if (kind === "flow") return { columns: 1, rows, columnMm: usable, rowMm: ROW_H, padMm: pad, topMm: top, bottomMm: bottom, headPx, roomMm: room, focus, flow: true, wMm: w, hMm: h, dpi: board.dpi };
  return { columns: focus || list ? 1 : columns, rows, columnMm: list ? columns * cell + (columns - 1) * GAP : columnMm, rowMm, padMm: pad, topMm: top, bottomMm: bottom, headPx, roomMm: room, focus, wMm: w, hMm: h, dpi: board.dpi };
}

/** Whether a page of the design has a title a person typed: the grid keeps air around it (spec.py `titled`, HA-212). */
export const typedTitled = (design: Pick<Design, "pages">): boolean => design.pages.some((p) => !!p.title);

/** The grid of a filled screen: `rows` of them share the room (spec.py `_filled`); of a page of a document, its `columns`. */
export const gridOfRows = (g: Grid, rows?: number, columns?: number): Grid =>
  g.flow && columns ? { ...g, columns, columnMm: (g.columnMm - GAP * (columns - 1)) / columns }
  : rows && !g.focus ? { ...g, rows, rowMm: (g.roomMm - GAP * (rows - 1)) / rows } : g;

const SHAPES = D.document.SHAPES;
/** document.py `size_class`. */
const sizeClass = ({ wMm: w, hMm: h }: Pick<Grid, "wMm" | "hMm">) =>
  h > w ? (w < 72 ? "portrait" : h >= 135 ? "upright" : "regular") : w > 100 && h >= 62 ? (h >= 80 ? "large" : "wide") : h >= 48 ? "regular" : "compact";

/** document.py `arrange` (`_packed`), for tiles without headings in the document's order: the columns a page of them has
 * on this board, and the tiles of each of its screens, with the rows they have there. @req HA-311 */
export function arrange(sizes: { span: number; rows: number; low?: number }[], g: Pick<Grid, "wMm" | "hMm">): { columns: number; pages: number[][]; rows: number[] } {
  const [most, room, one] = SHAPES[sizeClass(g)], several = sizes.length !== 1;
  let best: { key: number[]; columns: number; pages: number[][]; rows: number[] } | null = null;
  for (let n = several && most > 1 ? 2 : 1; n <= (several ? most : 1); n++) for (const low of several ? [0, 1] : [0]) for (const skip of [0, 1]) {
    const rows = sizes.map((t) => (low && t.low && (t.low > 1 || Math.min(t.span, n) > 1) ? t.low : t.rows));
    const pages: number[][] = [];
    let left = sizes.map((_, i) => i), lines = 0;
    while (left.length) {
      const page: number[] = [], over: number[] = [];
      let free = 0, above = 0, line = 0, full = false;
      for (const i of left) {
        const span = Math.min(sizes[i].span, n), tall = Math.min(rows[i] === 1 ? one : rows[i] * ROW_H + (rows[i] - 1) * GAP, room), beside = span <= free;
        const more = beside ? Math.max(tall - line, 0) : tall + (page.length ? GAP : 0);
        if (full || (page.length && above + more > room)) { over.push(i); full ||= !skip; continue; }
        if (!beside) lines++;
        [above, line, free] = [above + more, beside ? Math.max(line, tall) : tall, (beside ? free : n) - span];
        page.push(i);
      }
      pages.push(page);
      left = over;
    }
    const key = [pages.length, skip, -(pages[0]?.length ?? 0), low, lines, n];
    const less = best && key.map((v, k) => v - best!.key[k]).find((v) => v);
    if (!best || less! < 0) best = { key, columns: n, pages, rows };
  }
  return best!;
}

/** The lines a tile's name may take (spec.py `_two_lines`): two on a taller tile, or where one row holds them. */
export const nameLines = (rows: number, g: Grid): 1 | 2 => (rows > 1 || ((ROW_H - 2 * TILE_PAD) * g.dpi) / 25.4 >= NAME_TWO_LINES_PX ? 2 : 1);

export interface Box { x: number; y: number; w: number; h: number }

/** Where a laid tile sits on the glass, in millimetres. */
export function tileBox(g: Grid, t: Pick<LaidTile, "col" | "row" | "span" | "rows">): Box {
  const x = g.padMm + t.col * (g.columnMm + GAP);
  const y = g.topMm + t.row * (g.rowMm + GAP);
  return { x, y, w: t.span * g.columnMm + (t.span - 1) * GAP, h: t.rows * g.rowMm + (t.rows - 1) * GAP };
}

/** Why a board shows a layout other than the one asked for (spec.py `pick`). */
export type Why = "touch" | "round" | "narrow";

/** spec.py `pick`: the layout a page gets on `board`, and why it is not the one asked for. */
export function pickLayout(asked: Layout | undefined, board: Board, g = gridFor(board, undefined, undefined, false)): [Layout, Why | null] {
  const scrolls = !!asked && SCROLLING.includes(asked);
  if (g.focus && asked !== "bedside") return ["focus", asked && !["grid", "focus", "flow"].includes(asked) ? (board.shape === "round" ? "round" : "narrow") : null];
  if (scrolls && !board.touch) return ["grid", "touch"];
  if (asked === "flow" && !board.touch) return ["grid", null];
  if (asked === "split" && !leadOf(g)) return ["grid", "narrow"];
  return [asked ?? "grid", null];
}

/** spec.py `Grid.lead`: a split page's first tile's columns, half the grid's (the rest beside it); 0 on one column. */
export const leadOf = (g: { columns: number; focus: boolean }) => (g.focus ? 0 : Math.floor(g.columns / 2));

/** spec.py `Bed`'s keys: the round keys a bedside screen holds on `board` (HA-47). */
export function bedKeys(board: Board): number {
  const g = gridFor(board, undefined, undefined, false), [lo, hi] = D.spec.KEY_MM as [number, number], most = D.spec.BEDSIDE_KEYS as number;
  const w = g.wMm - 2 * g.padMm, h = g.hMm - 2 * g.padMm;
  const key = Math.max(lo, Math.min(hi, (w - 2 * GAP) / most, h * 0.3));
  return Math.max(1, Math.min(most, Math.floor((w + GAP) / (key + GAP))));
}

/** spec.py `SECTIONS`: a sections page's group of a tile, by its entity's domain. */
export const sectionOf = (entity?: string) => (D.spec.SECTIONS as Record<string, string>)[(entity ?? "").split(".")[0]] ?? "other";

/** The layout page `p` asks for: its own over the design's, but `flow` holds for every page. */
const layoutOf = (design: Design, p: Page) => (design.layout === "flow" ? "flow" : p.layout ?? design.layout);

/** The layout each of `design`'s pages gets on `board`. */
export function kindsOf(design: Design, board: Board): Layout[] {
  const g = gridFor(board, undefined, undefined, false);
  const kinds = design.pages.map((p) => pickLayout(layoutOf(design, p), board, g)[0]);
  return kinds[0] === "grid" && lone(design.pages) ? ["focus"] : kinds;
}

/** The grid that says which sizes a tile may have: the glass's own where a filled page's only tile is drawn as a focus. */
export const sizesGrid = (design: Design, board: Board, g: Grid): Grid => (lone(design.pages) ? gridFor(board, design.header, undefined, typedTitled(design)) : g);

/** A screen's tiles by the cells they hold of their own: what a filled one grew over is free for another. */
export const seated = (laid: LaidPage): LaidPage => ({ ...laid, tiles: laid.tiles.map((t) => (t.seat ? { ...t, span: t.seat[0], rows: t.seat[1] } : t)) });

/** A size clamped to the columns a board has (the compile's `shown_size`). */
const narrow = (size: Size, columns: number): Size => (columns >= 2 ? size : "1x1");


interface Piece {
  index: number; page: number; page_index: number; entity?: string;
  span: number; rows: number; low?: number; sheets: number; size: Size; shown: Size; short: boolean; fitted: Size;
  /** A split page's first tile; a sections page's tile's group; a grid page's tile's cell asked for, and got. */
  lead?: boolean; group?: string; at?: [number, number]; cell?: [number, number];
}

/** spec.py `_dense`: spec order, except that a tile that fits a line's gap moves up into it. */
function dense(tiles: Piece[], columns: number): Piece[] {
  const out: Piece[] = [], pending = [...tiles];
  let free = columns;
  while (pending.length) {
    const i = pending.findIndex((t) => t.span <= free);
    if (i < 0) { free = columns; continue; }
    const [pick] = pending.splice(i, 1);
    out.push(pick);
    free = free - pick.span || columns;
  }
  return out;
}

/** A page of a document on `g`: its columns, and each screen's tiles as they are shown there. */
function flowed(tiles: Piece[], g: Grid): { columns: number; screens: Piece[][] } {
  const order = dense(tiles, 2), { columns, pages, rows } = arrange(order, g);
  return { columns, screens: pages.map((ids) => ids.map((i) => ({ ...order[i], rows: rows[i] }))) };
}

/** spec.py `_fits`: whether the tiles' lines, each as tall as its tallest tile (a sections page's heading a line of its
 * own), fit `room` mm and the panel's GRID_ROWS; a split page's first tile is as tall as the page, the rest beside it. */
function fits(tiles: Piece[], columns: number, room: number, kind: Layout = "grid", rowMm = ROW_H): boolean {
  if (kind === "carousel") return true;
  if (tiles[0]?.lead) return fits(tiles.slice(1), columns - leadOf({ columns, focus: false }), room, kind, rowMm);
  const lines: number[] = [];
  let free = 0, group: string | undefined;
  for (const t of arranged(tiles, columns, kind)) {
    if (kind === "sections" && t.group !== group) { lines.push(SECTION_H); free = 0; }
    group = t.group;
    if (free < t.span) { lines.push(0); free = columns; }
    lines[lines.length - 1] = Math.max(lines[lines.length - 1], t.rows * rowMm + (t.rows - 1) * GAP);
    free -= t.span;
  }
  return lines.length <= GRID_ROWS && lines.reduce((s, h) => s + h, 0) + GAP * (lines.length - 1) <= room;
}

/**
 * spec.py `_fill`: pages in order; `skip`: a tile that doesn't fit is passed over for a later one that does.
 * A page's first tile always goes on it; a focus glass shows one tile a page. (spec.py also keeps a page to the
 * panel's widget budget: that's the component library's count, the compile's own; this leaves it out.)
 */
function fill(tiles: Piece[], columns: number, room: number, focus: boolean, skip: boolean, kind: Layout, rowMm: number): Piece[][] {
  const pages: Piece[][] = [];
  const rest = [...tiles];
  while (rest.length) {
    const chunk: Piece[] = [];
    let sheets = 0;
    for (const t of [...rest]) {
      if (chunk.length && (focus || sheets + t.sheets > MAX_SHEETS || !fits([...chunk, t], columns, room, kind, rowMm))) {
        if (skip) continue;
        break;
      }
      chunk.push(t);
      sheets += t.sheets;
      rest.splice(rest.indexOf(t), 1);
    }
    pages.push(chunk);
  }
  return pages;
}

/** spec.py `_paginate`: in order; a later tile moves up into a page's gap only when that takes fewer pages. */
function paginate(tiles: Piece[], columns: number, room: number, focus: boolean, dense: boolean, kind: Layout = "grid", rowMm = ROW_H): Piece[][] {
  const inOrder = fill(tiles, columns, room, focus, false, kind, rowMm);
  if (!dense) return inOrder;
  const packed = fill(tiles, columns, room, focus, true, kind, rowMm);
  return packed.length < inOrder.length ? packed : inOrder;
}

/** spec.py `_cells` (the widget budget left to the compile): a grid page's screens, each tile in a cell. One placed `at` a
 * free cell of the first screen keeps it; the rest, in design order, the first screen with a free cell they fit, at its
 * first such cell in reading order, else a new screen. Each screen in reading order. @req HA-50 */
function cells(tiles: Piece[], columns: number, rows: number): Piece[][] {
  type Screen = { held: Piece[]; occ: Set<string>; sheets: number };
  const screens: Screen[] = [{ held: [], occ: new Set(), sheets: 0 }];
  const shape = (t: Piece): [number, number] => [Math.min(t.span, columns), Math.min(t.rows, rows)];
  const free = (occ: Set<string>, c: number, r: number, w: number, h: number) => {
    if (c + w > columns || r + h > rows) return false;
    for (let x = 0; x < w; x++) for (let y = 0; y < h; y++) if (occ.has(`${c + x},${r + y}`)) return false;
    return true;
  };
  const take = (sc: Screen, t: Piece, c: number, r: number) => {
    const [w, h] = shape(t);
    for (let x = 0; x < w; x++) for (let y = 0; y < h; y++) sc.occ.add(`${c + x},${r + y}`);
    sc.held.push(t);
    sc.sheets += t.sheets;
    t.cell = [c, r];
  };
  const room = (sc: Screen, t: Piece) => !sc.held.length || sc.sheets + t.sheets <= MAX_SHEETS;
  const rest: Piece[] = [];
  for (const t of tiles) {
    if (t.at && free(screens[0].occ, t.at[0], t.at[1], ...shape(t)) && room(screens[0], t)) take(screens[0], t, t.at[0], t.at[1]);
    else rest.push(t);
  }
  for (const t of rest) {
    const [w, h] = shape(t);
    let done = false;
    for (const sc of screens) {
      if (!room(sc, t)) continue;
      for (let r = 0; r < rows && !done; r++) for (let c = 0; c < columns && !done; c++) if (free(sc.occ, c, r, w, h)) { take(sc, t, c, r); done = true; }
      if (done) break;
    }
    if (!done) { screens.push({ held: [], occ: new Set(), sheets: 0 }); take(screens.at(-1)!, t, 0, 0); }
  }
  return screens.map((sc) => [...sc.held].sort((a, b) => a.cell![1] - b.cell![1] || a.cell![0] - b.cell![0]));
}

/** spec.py `_order`: a split page's first tile, then the rest dense beside it; a sections page's dense group by group; else dense. */
function arranged(page: Piece[], columns: number, kind: Layout): Piece[] {
  if (page[0]?.lead) return [page[0], ...dense(page.slice(1), columns - leadOf({ columns, focus: false }))];
  if (kind !== "sections") return dense(page, columns);
  const runs: Piece[][] = [];
  for (const t of page) {
    if (!runs.length || runs.at(-1)!.at(-1)!.group !== t.group) runs.push([]);
    runs.at(-1)!.push(t);
  }
  return runs.flatMap((run) => dense(run, columns));
}

/** websocket.py `_placed`: a page's tiles in lines left to right, a line as tall as its tallest tile; a carousel's in one
 * line; a split page's first tile holds the left of every row; a sections page's group starts a line; a grid page's
 * tiles in the cells `cells` gave them. */
function place(page: Piece[], g: Grid, kind: Layout = "grid"): LaidTile[] {
  const out: LaidTile[] = [];
  let col = 0, row = 0, line = 0, left = 0;
  const wide = kind === "carousel" || kind === "bedside" ? Infinity : g.columns;
  let group: string | undefined;
  for (const t of g.focus || g.flow || kind === "carousel" || kind === "grid" ? page : arranged(page, g.columns, kind)) {
    const span = g.focus ? 1 : Math.min(t.span, g.columns);
    const begins = kind === "sections" && t.group !== group;
    group = t.group;
    if (col + span > wide || (begins && col > left)) { col = left; row += line; line = 0; }
    if (t.cell) [col, row] = t.cell;
    // A tile taller than the glass is made smaller by the compile (`short`), so none is taller than its page.
    const rows = g.focus ? 1 : g.flow || SCROLLING.includes(kind) ? t.rows : Math.min(t.rows, g.rows);
    out.push({
      index: t.index, page: t.page, page_index: t.page_index, tid: `t${t.index}`, entity: t.entity, col, row, span, rows,
      size: t.size, shown_size: t.shown, ...(t.short ? { short: true, fitted: t.fitted } : {}), ...(t.lead ? { lead: true } : {}),
    });
    if (t.lead) { col = left = span; continue; }
    col += span; line = Math.max(line, t.rows);
    if (col >= wide) { col = left; row += line; line = 0; }
  }
  return out;
}

/** A tile's shape as document.py makes it, for three columns and any height; `low`: its rows where a page is short of room. */
function flowShape(t: Page["tiles"][number], st: Parameters<typeof shape>[1], g: Grid) {
  const made = { ...g, columns: 3, columnMm: 33 }, s = shape(t, st, made, true, 99), flat = shape(t, st, made, true, 1);
  if (s.rows !== 2 || flat.rows !== 1 || flat.fitted !== s.fitted) return s;
  return t.size === "2x2" ? { ...s, rows: 3, low: 2 } : { ...s, low: 1 };
}

/**
 * The editor's own layout, drawn at once while the integration's compile (the authority) is on its way, and
 * all there is without it: the same rules as spec.py, so every glass pages by what it shows at once.
 */
export function localCompile(design: Design, board: Board, hass?: Hass): Compiled {
  const titled = typedTitled(design); // the titles a person typed: the answer of the integration may add one a device gives (HA-211)
  const g = gridFor(board, design.header, undefined, titled);
  const room = g.roomMm;
  const fit = g.rows;
  const findings: Finding[] = [];
  const tall: Record<string, Partial<Record<Size, number>>> = {};
  const picks = design.pages.map((p) => pickLayout(layoutOf(design, p), board, g));
  const kinds = kindsOf(design, board);
  const own = (k: Layout) => (k === "focus" || k === "list" || k === "bedside" || k === "flow" ? gridFor(board, design.header, k, titled) : g);
  picks.forEach(([to, why], pi) => {
    const asked = design.pages[pi].layout ?? design.layout;
    if (why) findings.push({ severity: "warning", code: "layout_fallback", page: pi, layout: asked ?? null, to, why, message: `${asked} is shown as ${to}: ${why}` });
  });
  let index = 0;
  const pieces = design.pages.map((page, pi) =>
    page.tiles.map((t, ti): Piece => {
      const gk = own(kinds[pi]);
      const st = t.entity ? hass?.states[t.entity] : undefined;
      // spec.py: a hero page's first tile is 2x2 across every column (HA-7); a split page's, 2x2 on its half where that is two
      // columns or more, else a 1x1 in its one; the rest built for the columns beside it.
      const split = kinds[pi] === "split", lead = split && ti === 0;
      const big = ti === 0 ? (kinds[pi] === "hero" ? gk.columns : lead && leadOf(gk) > 1 ? leadOf(gk) : 0) : 0;
      const gt = split && ti > 0 ? { ...gk, columns: gk.columns - leadOf(gk) } : lead ? { ...gk, columns: 1 } : gk;
      const size = big ? "2x2" : lead ? "1x1" : tileSize(t, st);
      const shown = gt.focus ? "1x1" : big || gt.flow ? size : narrow(size, gt.columns);
      const span = big || sizeSpan(shown)[0];
      // A bedside page's round key is its tile's one-row form, never made smaller (spec.py `_round_key`).
      // A drawing takes the rows it asks for; the compile gives it those it needs (spec.py drawn_cells).
      const s = isDrawing(t) ? { rows: t.rows ?? 1, sheets: 0, fitted: size, short: false } : kinds[pi] === "bedside" ? { rows: 1, sheets: 0, fitted: "1x1" as Size, short: false } : gt.flow ? flowShape(t, st, gt) : shape(big || lead ? { ...t, size } : t, st, gt, board.touch, fit);
      const sizes = gt.flow ? {} : tallSizes(t, st, gt, board.touch, fit);
      if (Object.keys(sizes).length) tall[String(index)] = sizes;
      if (t.entity && hass && !hass.states[t.entity]) {
        findings.push({ severity: "warning", code: "missing_entity", index, page: pi, message: t.entity });
      } else if ((page.layout ?? design.layout) !== "focus" && (lone(design.pages) ? sizeSpan(size)[0] > g.columns : shown !== size)) {
        // A page the design itself gives one tile at a time (a start design's) narrows nothing: the tile fills the glass.
        findings.push({ severity: "warning", code: "narrowed", index, page: pi, message: shown });
      }
      if (s.short) findings.push({ severity: "warning", code: "shortened", index, page: pi, message: s.fitted, size, fitted: s.fitted });
      return {
        index: index++, page: pi, page_index: ti, entity: t.entity, span, rows: gk.focus ? 1 : s.rows, ...("low" in s ? { low: s.low as number } : {}), sheets: s.sheets, size, shown, short: s.short, fitted: s.fitted,
        ...(lead ? { lead } : {}), ...(kinds[pi] === "sections" ? { group: sectionOf(t.entity) } : {}),
        ...(kinds[pi] === "grid" && !gk.focus && t.at ? { at: t.at } : {}),
      };
    }),
  );
  // spec.py `_grouped`: a sections page's tiles group by group, each in the order its first tile has.
  pieces.forEach((ps, pi) => {
    if (kinds[pi] !== "sections") return;
    const rank = new Map<string, number>();
    for (const p of ps) if (!rank.has(p.group!)) rank.set(p.group!, rank.size);
    ps.sort((a, b) => rank.get(a.group!)! - rank.get(b.group!)! || a.index - b.index);
  });
  const dense = board.touch;
  // An empty design page is a screen of its own (its empty text), as spec.py's `or [[]]`.
  // A scrolling page is one screen up to the panel's GRID_ROWS lines: the integration's node budget (the compile's own) cuts it too.
  const pages = design.pages.flatMap((page, pi) => {
    const gk = own(kinds[pi]), scrolls = SCROLLING.includes(kinds[pi]);
    const keys = kinds[pi] === "bedside" ? bedKeys(board) : 0; // a bedside page: a screen's keys at a time, each with the time
    const parts = keys ? Array.from({ length: Math.ceil(pieces[pi].length / keys) }, (_, j) => pieces[pi].slice(j * keys, (j + 1) * keys))
      : gk.flow ? flowed(pieces[pi], gk).screens
      : kinds[pi] === "grid" && !gk.focus ? cells(pieces[pi], gk.columns, gk.rows)
      : paginate(pieces[pi], gk.columns, scrolls ? Infinity : room, gk.focus, dense && kinds[pi] !== "sections", kinds[pi], gk.rowMm);
    const fill = !!page.fill && kinds[pi] === "grid" && !gk.focus;
    return (parts.length ? parts : [[]]).map((chunk) => ({ title: page.title, chunk, kind: kinds[pi], fill: fill && chunk.length > 0 }));
  });
  // A touch glass that pages draws its dots in their band under the grid; one without touch rotates its pages: no dots.
  const strip = pages.length > 1 && kinds.some((k) => k !== "bedside") && board.touch ? g.bottomMm : 0;
  const drawn = g;
  const natural: Layout = g.focus ? "focus" : "grid";
  const differs = pages.some(({ kind }) => kind !== natural);
  const layout: LaidPage[] = pages.map(({ title, chunk, kind, fill }, n) => {
    const columns = kind === "flow" ? flowed(pieces[chunk[0]?.page] ?? [], g).columns : undefined;
    const tiles = place(chunk, ["focus", "bedside", "list", "flow"].includes(kind) ? gridOfRows(own(kind), undefined, columns) : drawn, kind);
    const grown = fill ? grow(tiles.map((t) => [t.col, t.row, t.span, t.rows]), g.columns) : null;
    return {
      page: n, title, tiles: grown ? tiles.map((t, k) => ({ ...t, span: grown.tiles[k][2], rows: grown.tiles[k][3], seat: [t.span, t.rows] as [number, number] })) : tiles,
      ...(differs ? { layout: kind } : {}), ...(grown ? { rows: grown.rows } : {}), ...(columns ? { columns } : {}),
    };
  });
  let verdict: Verdict = g.focus ? "focus" : layout.length > design.pages.length ? "split" : "fits";
  if (verdict === "fits" && kinds.some((k) => SCROLLING.includes(k))) verdict = "scrolls";
  return { pages: layout.length, layout, findings, verdict, dots: strip || null, dotted: strip > 0, titled, rows_fit: fit, tall, sheets: pieces.flat().reduce((n, p) => n + p.sheets, 0) };
}

/**
 * Whether the board shows tile `index` at `size` as asked, else why not: wider than its columns, or taller
 * than the rows it shows (the compile's `tall`: the rows that size needs). The size picker offers only these.
 */
export function sizeFits(compiled: Compiled | null, g: Grid, index: number, size: Size): { ok: true } | { ok: false; why: "wide" } | { ok: false; why: "tall"; rows: number; fit: number } {
  if (g.flow) return { ok: true };
  if (g.focus ? size !== "1x1" : sizeSpan(size)[0] > g.columns) return { ok: false, why: "wide" };
  const rows = compiled?.tall?.[String(index)]?.[size];
  return rows ? { ok: false, why: "tall", rows, fit: compiled?.rows_fit ?? g.rows } : { ok: true };
}

/** The glass's cells a page leaves free, in reading order (a split page's first tile holds its columns of every row). */
export function freeCells(laid: LaidPage, columns: number, rows: number): { col: number; row: number }[] {
  const occ = new Set<string>();
  for (const t of laid.tiles) for (let r = 0; r < (t.lead ? rows : t.rows); r++) for (let c = 0; c < t.span; c++) occ.add(`${t.row + r},${t.col + c}`);
  const out: { col: number; row: number }[] = [];
  for (let row = 0; row < rows; row++) for (let col = 0; col < columns; col++) if (!occ.has(`${row},${col}`)) out.push({ col, row });
  return out;
}

/**
 * The free cells a renderer's flow can draw a cell in: a line is as tall as its tallest tile, so a free cell under a tall
 * tile's first row is no place a tile could go. Reading order.
 */
export function flowCells(laid: LaidPage, columns: number, rows: number): { col: number; row: number }[] {
  const covered = new Set<number>();
  for (const t of laid.tiles) if (!t.lead) for (let r = 1; r < t.rows; r++) covered.add(t.row + r);
  return freeCells(laid, columns, rows).filter((c) => !covered.has(c.row));
}

/**
 * The position in a design page (its tiles' order; its first tile is flat index `first`, it holds `n`) a new tile clicked
 * into `cell` of screen `laid` takes: right after the last tile, in design order, the screen shows before the cell, else
 * before the screen's first. A screen's tiles needn't be a run of the design (a later tile may have moved up), so counts
 * would be wrong.
 */
export function insertAt(laid: LaidPage, first: number, n: number, cell: { col: number; row: number }): number {
  const before = (t: LaidTile) => t.row < cell.row || (t.row === cell.row && t.col < cell.col);
  const own = laid.tiles.filter((t) => t.index >= first && t.index < first + n);
  const earlier = own.filter(before);
  if (earlier.length) return Math.max(...earlier.map((t) => t.index)) - first + 1;
  return own.length ? Math.min(...own.map((t) => t.index)) - first : n;
}

/** A grid page: its tiles sit in the cells they were given (HA-50), so any free cell takes a tile. */
export const placesFreely = (layout: Layout | undefined, focus: boolean) => !focus && (!layout || layout === "grid");

/**
 * The cells a tile added there is drawn in: on a grid page every free cell (the tile is given it); elsewhere, of the free
 * flow cells that take a tile at the same place in the order, the first (the flow puts a new tile at the first free cell
 * after the one before it), so a "+" is where its tile appears.
 */
export function landingCells(laid: LaidPage, columns: number, rows: number, first: number, n: number, free = false): { col: number; row: number }[] {
  if (free) return freeCells(laid, columns, rows);
  const seen = new Set<number>();
  return flowCells(laid, columns, rows).filter((c) => {
    const at = insertAt(laid, first, n, c);
    return !seen.has(at) && !!seen.add(at);
  });
}

/** The cell a scroller's flow puts one more tile in: after the last tile (a carousel's one line has no other end). */
export function trailingCell(laid: LaidPage, columns: number, kind: Layout): { col: number; row: number } {
  const last = laid.tiles.at(-1);
  if (!last) return { col: 0, row: 0 };
  const col = last.col + last.span;
  if (kind === "carousel" || col < columns) return { col, row: last.row };
  return { col: 0, row: last.row + Math.max(...laid.tiles.filter((t) => t.row === last.row).map((t) => t.rows)) };
}

/**
 * The tiles pulled forward to fill a gap (the compile moves a later tile up only when that saves a page): a
 * tile on screen k is one when a tile before it in the design sits on a later screen.
 */
export function movedUp(compiled: Compiled | null): Set<number> {
  const out = new Set<number>();
  if (!compiled) return out;
  const pages = compiled.layout;
  let least = Infinity; // the smallest design index on the screens after k
  for (let k = pages.length - 1; k >= 0; k--) {
    // A sections page orders its tiles by group, not to fill a gap: nothing on it is pulled forward.
    if (pages[k].layout !== "sections") for (const t of pages[k].tiles) if (t.index > least) out.add(t.index);
    for (const t of pages[k].tiles) least = Math.min(least, t.index);
  }
  return out;
}

/** The compiled pages that come from design page `p` (the first is editable; the rest continue it). A page past the
 * design's last is the editor's trailing new page (HA-3): no screen of its own. */
export function pagesOf(compiled: Compiled, design: Design, p: number): LaidPage[] {
  if (p >= design.pages.length) return [{ page: -1, tiles: [] }];
  let start = 0;
  for (let i = 0; i < p; i++) start += design.pages[i].tiles.length;
  const end = start + (design.pages[p]?.tiles.length ?? 0);
  const out = compiled.layout.filter((lp) => lp.tiles.some((t) => t.index >= start && t.index < end));
  if (!out.length) {
    // Each empty design page compiles to one empty screen, in order: the k-th empty page is the k-th empty screen.
    const k = design.pages.slice(0, p).filter((pg) => !pg.tiles.length).length;
    const empty = compiled.layout.filter((lp) => lp.tiles.length === 0)[k];
    return empty ? [empty] : [{ page: -1, title: design.pages[p]?.title, tiles: [] }];
  }
  return out;
}

/** The design page and its continuation (`sub`) that compiled page `n` is: where the editor stands to show it. */
export function designPageOf(compiled: Compiled, design: Design, n: number): { page: number; sub: number } | null {
  for (let p = 0; p < design.pages.length; p++) {
    const sub = pagesOf(compiled, design, p).findIndex((lp) => lp.page === n);
    if (sub >= 0) return { page: p, sub };
  }
  return null;
}

/** Flat index of design page `p`'s tile `i`, and back. */
export function flatIndex(design: Design, p: number, i: number): number {
  let n = 0;
  for (let k = 0; k < p; k++) n += design.pages[k].tiles.length;
  return n + i;
}

export function fromFlat(design: Design, index: number): { page: number; i: number } | null {
  let n = index;
  for (let p = 0; p < design.pages.length; p++) {
    if (n < design.pages[p].tiles.length) return { page: p, i: n };
    n -= design.pages[p].tiles.length;
  }
  return null;
}
