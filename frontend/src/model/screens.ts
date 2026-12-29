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

/** Where the tiles of drawn screen `from` are: the page and the first tile's place in it. */
export function whereMade(pages: Page[], from: string): { page: number; at: number } | null {
  for (let i = 0; i < pages.length; i++) {
    const at = pages[i].tiles.findIndex((t) => madeOf(t) === from);
    if (at >= 0) return { page: i, at };
  }
  return null;
}

/** The pages with the tiles of drawn screen `from` taken out and the new ones (`next`'s) put where the first was. What the
 * person set on the first drawing, its name, size and cell, stays; every other tile of the page stays as it is. */
export function changedPage(pages: Page[], from: string, next: Page): Page[] {
  const where = whereMade(pages, from);
  if (!where) return pages;
  return pages.map((p, i) => {
    if (i !== where.page) return p;
    const old = p.tiles[where.at];
    const keep = (t: Tile): Tile => (t.tile === "lumilang" && old.tile === "lumilang"
      ? { ...t, ...(old.name ? { name: old.name } : {}), ...(old.at ? { at: old.at } : {}), ...(old.size ? { size: old.size } : {}) } : t);
    const rest = p.tiles.filter((t) => madeOf(t) !== from);
    const before = p.tiles.slice(0, where.at).filter((t) => madeOf(t) !== from).length;
    return { ...p, tiles: [...rest.slice(0, before), ...next.tiles.map(keep), ...rest.slice(before)] };
  });
}
