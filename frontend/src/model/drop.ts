/* A tile dropped in a cell of a page (display-fleet HA-61): the drop the editor previews live while the tile is
 * dragged, and makes on release, so what was shown is what lands. */
import type { Design, LaidPage, Tile } from "../api/types";
import { clone } from "../util";
import { flatIndex, fromFlat, insertAt, seated } from "./layout";

export type Cell = [number, number];

/**
 * `what` (a tile of the design by flat index, or a new tile) put in `cell` (its top-left, [column, row]) of design page
 * `page`, whose screen before the drag is `laid`. The tiles it covers there give their cells up (their `at` goes, so
 * the compile seats them in the first free cells, onward to the next screen) and it goes before them in the page's
 * order, so the compile seats it first: the others make room. Its own old cells count as free, so a tile larger than
 * a cell moves onto cells it covers itself. The design the drop makes, and the tile's flat index in it.
 */
export function dropInCell(d: Design, laid: LaidPage, what: { from: number } | { tile: Tile }, page: number, cell: Cell, span: [number, number]): { design: Design; index: number } {
  const next = clone(d);
  const moving = "from" in what ? what.from : -1;
  const from = moving >= 0 ? fromFlat(d, moving) : null;
  const tile: Tile = { ...(from ? next.pages[from.page].tiles[from.i] : (what as { tile: Tile }).tile), at: cell };
  const first = flatIndex(d, page, 0), n = d.pages[page]?.tiles.length ?? 0;
  const [c0, r0] = cell, [w, h] = span;
  // The page's tiles drawn on this screen whose cells the dropped tile's rectangle takes, by their place in the page.
  const covered = new Set(seated(laid).tiles
    .filter((t) => t.index >= first && t.index < first + n && t.index !== moving)
    .filter((t) => t.col < c0 + w && c0 < t.col + t.span && t.row < r0 + h && r0 < t.row + t.rows)
    .map((t) => t.index - first));
  // Into free cells of its own page it keeps its place in the order (HA-50: a cell, not an order, was chosen).
  if (from && from.page === page && !covered.size) {
    next.pages[page].tiles[from.i] = tile;
    return { design: next, index: moving };
  }
  // Where it goes in the order: before the first tile it pushes on, else where a tile clicked into that cell would.
  let i = covered.size ? Math.min(...covered) : insertAt(laid, first, n, { col: c0, row: r0 });
  if (page >= next.pages.length) next.pages.push({ title: "", tiles: [], ...(next.pages.at(-1)?.fill ? { fill: true } : {}) });
  const tiles = next.pages[page].tiles;
  const pushed = tiles.map((t, k) => (covered.has(k) ? t : null));
  if (from) {
    next.pages[from.page].tiles.splice(from.i, 1);
    if (from.page === page) { pushed.splice(from.i, 1); if (from.i < i) i -= 1; }
  }
  for (const t of pushed) if (t) delete t.at;
  tiles.splice(Math.max(0, Math.min(i, tiles.length)), 0, tile);
  return { design: next, index: flatIndex(next, page, Math.max(0, Math.min(i, tiles.length - 1))) };
}

/** Where a drop lands, for the words under the pointer: the screen the dragged tile ends on, and whether a tile of the
 * aimed screen was pushed on to the next because that screen is full. */
export interface Landing { page: number; full: "self" | "push" | null }

/** `before` is the aimed screen as drawn, `after` the screens the drop would make, `index` the dragged tile's place in them. */
export function landingOf(before: LaidPage, after: LaidPage[], index: number, from: number | undefined): Landing | null {
  const on = after.find((l) => l.tiles.some((t) => t.index === index));
  if (!on) return null;
  if (on.page !== before.page) return { page: on.page, full: "self" };
  const here = from != null && before.tiles.some((t) => t.index === from);
  // One that comes onto the screen makes it one longer; if it isn't, another tile gave its place up.
  return { page: on.page, full: !here && on.tiles.length < before.tiles.length + 1 ? "push" : null };
}
