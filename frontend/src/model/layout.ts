import type { Board, Compiled, Design, Finding, LaidPage, LaidTile, Page, Size } from "../api/types";
import { isDrawing } from "./drawing";
import type { Hass } from "../hass";
import { D } from "../compile/data";
import { mm } from "./boards";
import { shape, sizeSpan, tileSize } from "./tiles";

/* document.py's page, in millimetres: the edge, the two bands, the gap and a tile's row; the canvas draws the panel with it. */
export const PAD = 2.5, TOP = 5.5, BOTTOM = 3.5, GAP = 2, ROW_H = 12;
/* spec.py MAX_DOTS: past it the page dots become a count. */
export const MAX_DOTS = 8;
export interface Grid {
  columns: number;
  columnMm: number;
  rowMm: number;
  padMm: number;
  /** The header's band over the grid and the dots' band under it, and the room between them (mm). */
  topMm: number;
  bottomMm: number;
  roomMm: number;
  round: boolean;
  wMm: number;
  hMm: number;
  dpi: number;
}

/** The room a page has on `board`, in `columns`: the square inside a round one. */
export function gridFor(board: Board, columns = 1): Grid {
  const [w, h] = mm(board), round = board.shape === "round";
  const [pad, top, bottom] = round ? [w * 0.11, h * 0.14, h * 0.14] : [PAD, TOP, BOTTOM];
  return { columns, columnMm: (w - 2 * pad - GAP * (columns - 1)) / columns, rowMm: ROW_H, padMm: pad, topMm: top, bottomMm: bottom, roomMm: h - top - bottom, round, wMm: w, hMm: h, dpi: board.dpi };
}

const SHAPES = D.document.SHAPES;
/** document.py `size_class`. */
export const sizeClass = ({ wMm: w, hMm: h, round }: Pick<Grid, "wMm" | "hMm" | "round">) =>
  round || h < 20 ? "round" : h > w ? (w < 72 ? "portrait" : h >= 135 ? "upright" : "regular") : w > 100 && h >= 62 ? (h >= 80 ? "large" : "wide") : h >= 48 ? "regular" : "compact";

/** The most columns a page has on `board`, and the lines of one row its room holds. */
export function roomOf(board: Board): { columns: number; rows: number } {
  const [columns, room, one] = SHAPES[sizeClass(gridFor(board))];
  return { columns, rows: Math.floor((room + GAP) / (one + GAP)) };
}

/** document.py `arrange` (`_packed`), for tiles without headings in the document's order: the columns a page of them has
 * on this board, and the tiles of each of its screens, with the rows they have there. @req HA-311 */
export function arrange(sizes: { span: number; rows: number; low?: number }[], g: Pick<Grid, "wMm" | "hMm" | "round">): { columns: number; pages: number[][]; rows: number[] } {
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

export interface Box { x: number; y: number; w: number; h: number }

/** Where a laid tile sits on the glass, in millimetres. */
export function tileBox(g: Grid, t: Pick<LaidTile, "col" | "row" | "span" | "rows">): Box {
  const x = g.padMm + t.col * (g.columnMm + GAP);
  const y = g.topMm + t.row * (g.rowMm + GAP);
  return { x, y, w: t.span * g.columnMm + (t.span - 1) * GAP, h: t.rows * g.rowMm + (t.rows - 1) * GAP };
}

/** spec.py `SECTIONS`: a tile's group, by its entity's domain. */
export const sectionOf = (entity?: string) => (D.spec.SECTIONS as Record<string, string>)[(entity ?? "").split(".")[0]] ?? "other";

interface Piece { index: number; page: number; page_index: number; entity?: string; span: number; rows: number; low?: number; size: Size }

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

/** A screen's tiles in lines left to right, a line as tall as its tallest tile (websocket.py `_placed`). */
function place(tiles: Piece[], columns: number): LaidTile[] {
  let col = 0, row = 0, line = 0;
  return tiles.map((t) => {
    const span = Math.min(t.span, columns);
    if (col + span > columns) { col = 0; row += line; line = 0; }
    const at = { index: t.index, page: t.page, page_index: t.page_index, tid: `t${t.index}`, entity: t.entity, col, row, span, rows: t.rows, size: t.size, shown_size: t.size };
    col += span;
    line = Math.max(line, t.rows);
    return at;
  });
}

/** A tile's rows as document.py makes it; `low`: where a page is short of room. */
function rowsOf(t: Page["tiles"][number], st: Parameters<typeof shape>[1]): { rows: number; low?: number } {
  if (isDrawing(t)) return { rows: t.rows ?? 1 };
  const { rows, low } = shape(t, st);
  return rows !== 2 || !low ? { rows } : t.size === "2x2" ? { rows: 3, low: 2 } : { rows, low: 1 };
}

/** Where tiles land, worked out at once while the integration's answer is on its way, by the same rules. */
export function localCompile(design: Design, board: Board, hass?: Hass): Compiled {
  const g = gridFor(board), findings: Finding[] = [], layout: LaidPage[] = [];
  let index = 0;
  design.pages.forEach((page, pi) => {
    const pieces = page.tiles.map((t, ti): Piece => {
      const st = t.entity ? hass?.states[t.entity] : undefined, size = tileSize(t, st);
      if (t.entity && hass && !st) findings.push({ severity: "warning", code: "missing_entity", index, page: pi, message: t.entity });
      return { index: index++, page: pi, page_index: ti, entity: t.entity, span: sizeSpan(size)[0], ...rowsOf(t, st), size };
    });
    const order = dense(pieces, 2), { columns, pages, rows } = arrange(order, g);
    for (const ids of pages.length ? pages : [[]]) layout.push({ page: layout.length, title: page.title, columns, tiles: place(ids.map((i) => ({ ...order[i], rows: rows[i] })), columns) });
  });
  return { pages: layout.length, layout, findings };
}

/** The cell one more tile goes in: after the last tile. */
export function trailingCell(laid: LaidPage, columns: number): { col: number; row: number } {
  const last = laid.tiles.at(-1);
  if (!last) return { col: 0, row: 0 };
  const col = last.col + last.span;
  if (col < columns) return { col, row: last.row };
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
