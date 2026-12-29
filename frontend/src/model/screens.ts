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

/** Where the tiles the selected one belongs to are: the page and the first and last tile of the run of tiles made from the
 * same drawn screen around tile `i` of page `page`. The same saved screen can stand on several pages, or twice on one, so
 * the place is the selection's, never the first page that holds the drawn screen. */
export function whereMade(pages: Page[], from: string, page: number, i: number): { page: number; first: number; last: number } | null {
  const tiles = pages[page]?.tiles;
  if (!tiles || madeOf(tiles[i]) !== from) return null;
  let first = i, last = i;
  while (first > 0 && madeOf(tiles[first - 1]) === from && sameMake(tiles[first - 1], tiles[i])) first--;
  while (last < tiles.length - 1 && madeOf(tiles[last + 1]) === from && sameMake(tiles[last + 1], tiles[i])) last++;
  return { page, first, last };
}
const sameMake = (a: Tile, b: Tile): boolean => a.made?.at === b.made?.at;

/** The pages with the selected drawing's tiles (see `whereMade`) taken out and the new ones (`next`'s) put where the first
 * was. What the person set on the first drawing, its name, size and cell, stays; every other tile and page stays as it is. */
export function changedPage(pages: Page[], from: string, next: Page, page: number, i: number): Page[] {
  const where = whereMade(pages, from, page, i);
  if (!where) return pages;
  return pages.map((p, n) => {
    if (n !== where.page) return p;
    const old = p.tiles[where.first];
    const keep = (t: Tile): Tile => (t.tile === "lumilang" && old.tile === "lumilang"
      ? { ...t, ...(old.name ? { name: old.name } : {}), ...(old.at ? { at: old.at } : {}), ...(old.size ? { size: old.size } : {}) } : t);
    return { ...p, tiles: [...p.tiles.slice(0, where.first), ...next.tiles.map(keep), ...p.tiles.slice(where.last + 1)] };
  });
}
