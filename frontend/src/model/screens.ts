/* A drawn screen (one an AI drew from a sentence and the person kept) as a page of a design, and a drawing in it
 * changed with AI.  @req HA-174 */
import type { Page, Tile } from "../api/types";

/** What `draft.py` names a drawn screen: the id of the design it was kept as. */
export const DRAWN_ID = /^d[0-9a-f]{16}$/;
export const isDrawnScreen = (d: { id: string }): boolean => DRAWN_ID.test(d.id);

/** The drawn screen a tile came from, if an AI drew it. */
export const madeOf = (t?: Tile): string | undefined => t?.made?.draft;

/** The design's pages with the drawn screen's page after them; a design with no tile yet takes it alone. */
export function withScreenPage(pages: Page[], page: Page): Page[] {
  return pages.some((p) => p.tiles.length) ? [...pages, page] : [page];
}

/** An earlier version of a drawing in place of the page that holds one now; where there is none, as a page of its own.  @req HA-321 */
export function withDrawing(pages: Page[], drawn: Page): Page[] {
  const at = pages.findIndex((p) => p.tiles.some((t) => madeOf(t)));
  return at < 0 ? withScreenPage(pages, drawn) : pages.map((p, n) => (n === at ? drawn : p));
}

/** Where the selected drawing's tiles are: the page it stands on and the place of the first tile on it made from the same
 * drawn screen. The same saved screen can be added more than once, each time as a page of its own, so the place is the
 * selection's page and never the first page that holds the drawn screen. */
export function whereMade(pages: Page[], from: string, page: number, i: number): { page: number; at: number } | null {
  const tiles = pages[page]?.tiles;
  if (!tiles || madeOf(tiles[i]) !== from) return null;
  return { page, at: tiles.findIndex((t) => madeOf(t) === from) };
}

/** The pages with the tiles of the selected drawing's screen taken out of its page and the new ones (`next`'s) put where
 * the first was. What the person set on the selected drawing, its name, size and cell, stays; every other tile of that page
 * and every other page stays as it is, also another page made from the same drawn screen. */
export function changedPage(pages: Page[], from: string, next: Page, page: number, i: number): Page[] {
  const where = whereMade(pages, from, page, i);
  if (!where) return pages;
  return pages.map((p, n) => {
    if (n !== where.page) return p;
    const old = p.tiles[i];
    const keep = (t: Tile): Tile => (t.tile === "lumilang" && old.tile === "lumilang"
      ? { ...t, ...(old.name ? { name: old.name } : {}), ...(old.at ? { at: old.at } : {}), ...(old.size ? { size: old.size } : {}) } : t);
    const rest = p.tiles.filter((t) => madeOf(t) !== from);
    const before = p.tiles.slice(0, where.at).filter((t) => madeOf(t) !== from).length;
    return { ...p, tiles: [...rest.slice(0, before), ...next.tiles.map(keep), ...rest.slice(before)] };
  });
}
