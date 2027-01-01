import type { Board, Compiled, Design, Finding, Header, LaidPage, LaidTile } from "../api/types";
import { isDrawing } from "./drawing";
import type { Hass } from "../hass";
import { D } from "../compile/data";
import { mm } from "./boards";
import { shape, sizeSpan, tileSize } from "./tiles";

/* document.py's page, in millimetres: the edge, the two bands, and the gap, column and row its cells have there. */
export const PAD = 2.5, TOP = 4.5, BARE = 2.5, BOTTOM = 3.5, GAP = 2, COLUMN = 34, ROW_H = 12;
/* spec.py MAX_DOTS: past it the page dots become a count. */
export const MAX_DOTS = 8;
export interface Grid {
  columns: number;
  /** The rows the page is divided into: its screen's, or those its tiles take on a filled page. */
  rows: number;
  columnMm: number;
  rowMm: number;
  gapMm: number;
  gapRowMm: number;
  padMm: number;
  /** The header's band over the grid and the dots' band under it, and the room between them (mm). */
  topMm: number;
  bottomMm: number;
  roomMm: number;
  round: boolean;
  wMm: number;
  hMm: number;
}

const SHAPES = D.document.SHAPES;
/** document.py `size_class`: the largest grid a screen has room for. */
export function sizeClass(board: Pick<Board, "w" | "h" | "dpi" | "mm" | "shape">): string {
  const [w, h] = mm(board as Board);
  if (board.shape === "round") return "round";
  if (h < 20) return "tiny";
  const line = 381 / board.dpi + 1.5; // a line of text over the tiles, and the dots under them as high
  const columns = Math.max(1, Math.floor((w - 3) / COLUMN)), rows = Math.max(1, Math.floor((h - 2 * Math.max(line, 2.5) + GAP) / (ROW_H + GAP)));
  let best = "", most = 0;
  for (const [k, [c, r]] of Object.entries(SHAPES)) if (c <= columns && r <= rows && c * r > most) [best, most] = [k, c * r];
  return best;
}

/** The cells a page has on `board`. */
export function roomOf(board: Board): { columns: number; rows: number } {
  const [columns, rows] = SHAPES[sizeClass(board)];
  return { columns, rows };
}

/** document.py `_box`: the room of a page on `board` and its cells there; `of`: the rows it is divided into. */
export function gridFor(board: Board, of?: number, header?: Header | null): Grid {
  const [w, h] = mm(board), round = board.shape === "round", { columns, rows: lines } = roomOf(board), rows = of || lines;
  const [pad, top, bottom] = round ? [w * 0.1025, h * 0.155, h * 0.155] : [PAD, header === "none" ? BARE : TOP, BOTTOM];
  const room = h - top - bottom, x = (w - 2 * pad) / (columns * (COLUMN + GAP) - GAP), high = lines * (ROW_H + GAP), y = room / (high - GAP);
  return { columns, rows, columnMm: COLUMN * x, rowMm: (high / rows - GAP) * y, gapMm: GAP * x, gapRowMm: GAP * y, padMm: pad, topMm: top, bottomMm: bottom, roomMm: room, round, wMm: w, hMm: h };
}

interface Seat { page: number; col: number; row: number; span: number; rows: number; of: number; seat: [number, number] }

/** document.py `arrange`, for a page without headings: a tile with a cell of its own (`at`) keeps it where that is free,
 * each other one takes the first free cells in reading order; on a filled page they grow over the cells left free. @req HA-50 */
export function arrange(sizes: { span: number; rows: number; low?: number; at?: [number, number] }[], shape: string, fill = false): Seat[] {
  const [columns, lines] = SHAPES[shape], taken = new Set<number>(), out: Seat[] = [];
  // Asked for every cell of every page on each edit: cells as numbers, and nothing made for one that is taken.
  const claim = ({ page, col, row, span, rows }: Seat) => {
    const first = (page * lines + row) * columns + col;
    for (let k = 0; k < span * rows; k++) if (taken.has(first + (k % span) + Math.floor(k / span) * columns)) return false;
    for (let k = 0; k < span * rows; k++) taken.add(first + (k % span) + Math.floor(k / span) * columns);
    return true;
  };
  const take = (i: number, page: number, col: number, row: number): boolean => {
    const { span, rows, low } = sizes[i], seat: [number, number] = [Math.min(span, columns), Math.min((low! > 0 && (columns === 2 || lines === 1) ? low! : rows), lines)];
    const p = { page, col, row, span: seat[0], rows: seat[1], of: lines, seat };
    if (col + p.span > columns || row + p.rows > lines || !claim(p)) return false;
    out[i] = p;
    return true;
  };
  sizes.forEach(({ at }, i) => at && take(i, 0, ...at));
  sizes.forEach((_, i) => { for (let k = 0; !out[i]; k++) take(i, Math.floor(k / (columns * lines)), k % columns, Math.floor(k / columns) % lines); });
  if (!fill) return out;
  const end = (page: number) => Math.max(...out.filter((q) => q.page === page).map((q) => q.row + q.rows));
  for (const p of [...out].sort((a, b) => a.page - b.page || a.row - b.row || a.col - b.col)) {
    while (p.col + p.span < columns && claim({ ...p, col: p.col + p.span, span: 1 })) p.span++;
    while (p.row + p.rows < end(p.page) && claim({ ...p, row: p.row + p.rows, rows: 1 })) p.rows++;
  }
  for (const p of out) p.of = end(p.page);
  return out;
}

export interface Box { x: number; y: number; w: number; h: number }

/** Where a laid tile sits on the glass, in millimetres. */
export function tileBox(g: Grid, t: Pick<LaidTile, "col" | "row" | "span" | "rows">): Box {
  const [x, y] = [g.columnMm + g.gapMm, g.rowMm + g.gapRowMm];
  return { x: g.padMm + t.col * x, y: g.topMm + t.row * y, w: t.span * x - g.gapMm, h: t.rows * y - g.gapRowMm };
}

/** document.py `_box`: where a tile or a cell stands in its page's box, in %. */
export function placeOf(g: Grid, t: Pick<LaidTile, "col" | "row" | "span" | "rows">): { at: [number, number]; width: string; height: string } {
  const b = tileBox(g, t), wide = 100 / (g.wMm - 2 * g.padMm), high = 100 / g.roomMm;
  return { at: [+((b.x - g.padMm + b.w / 2) * wide).toFixed(2), +((b.y - g.topMm + b.h / 2) * high).toFixed(2)], width: `${(b.w * wide).toFixed(2)}%`, height: `${(b.h * high).toFixed(2)}%` };
}

/** spec.py `SECTIONS`: a tile's group, by its entity's domain. */
export const sectionOf = (entity?: string) => (D.spec.SECTIONS as Record<string, string>)[(entity ?? "").split(".")[0]] ?? "other";

/** Where tiles land, worked out at once while the integration's answer is on its way, by the same rules. */
export function localCompile(design: Design, board: Board, hass?: Hass): Compiled {
  const key = sizeClass(board), columns = SHAPES[key][0], findings: Finding[] = [], layout: LaidPage[] = [];
  let index = 0;
  design.pages.forEach((page, pi) => {
    const tiles = page.tiles.map((t, ti) => {
      const st = t.entity ? hass?.states[t.entity] : undefined, size = tileSize(t, st), { rows, low } = isDrawing(t) ? { rows: t.rows ?? 1, low: false } : shape(t, st);
      if (t.entity && hass && !st) findings.push({ severity: "warning", code: "missing_entity", index, page: pi, message: t.entity });
      return { index: index++, page: pi, page_index: ti, entity: t.entity, span: sizeSpan(size)[0], rows, low: size === "2x1" && low ? 1 : 0, at: t.at, size };
    });
    const seats = arrange(tiles, key, page.fill), first = layout.length;
    for (let n = Math.max(0, ...seats.map((p) => p.page)); n >= 0; n--) layout[first + n] = { page: first + n, title: page.title, shape: key, columns, tiles: [] };
    seats.forEach(({ page: n, of, ...at }, i) => {
      const { index, page, page_index, entity, size } = tiles[i], laid = layout[first + n];
      laid.rows = of;
      laid.tiles.push({ index, page, page_index, tid: `t${index}`, entity, size, shown_size: size, ...at, ...(tiles[i].low && at.seat[1] === 1 ? { low: true } : {}) });
    });
    for (const laid of layout.slice(first)) laid.tiles.sort((a, b) => a.row - b.row || a.col - b.col);
  });
  return { pages: layout.length, layout, findings };
}

/** The screen with its tiles at their own sizes, before they grew on a filled page: what a drop is worked out on. */
export const seated = (laid: LaidPage): LaidPage => ({ ...laid, tiles: laid.tiles.map((t) => (t.seat ? { ...t, span: t.seat[0], rows: t.seat[1] } : t)) });

/** Whether a page's tiles are placed in cells: not where it is in groups under headings, nor where it is one tile. */
export const placesFreely = (laid: LaidPage, board: Board) => {
  const { columns, rows } = roomOf(board);
  return columns * rows > 1 && (!laid.rows || laid.rows <= rows);
};

/** The cells with no tile. */
export function freeCells(laid: LaidPage, columns: number, rows: number): { col: number; row: number }[] {
  const has = (col: number, row: number) => laid.tiles.some((t) => col >= t.col && col < t.col + t.span && row >= t.row && row < t.row + t.rows);
  return Array.from({ length: columns * rows }, (_, k) => ({ col: k % columns, row: Math.floor(k / columns) })).filter((c) => !has(c.col, c.row));
}

/** Where a tile put in `cell` goes in its page's order (`first`: the page's first tile, `n`: how many it has). */
export function insertAt(laid: LaidPage, first: number, n: number, cell: { col: number; row: number }): number {
  const before = (t: LaidTile) => t.row < cell.row || (t.row === cell.row && t.col < cell.col);
  const own = laid.tiles.filter((t) => t.index >= first && t.index < first + n);
  const earlier = own.filter(before);
  if (earlier.length) return Math.max(...earlier.map((t) => t.index)) - first + 1;
  return own.length ? Math.min(...own.map((t) => t.index)) - first : n;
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
    for (const t of pages[k].tiles) if (t.index > least) out.add(t.index);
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
