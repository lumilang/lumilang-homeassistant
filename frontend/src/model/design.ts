import type { Design, Form, Page, Size, Tile } from "../api/types";
import { clone } from "../util";

/* Every edit is a pure function of the design. Undo keeps only what the user edits (Content): the server owns
 * `rev`, `panels`, `updated`, so an undo never rewinds them. */

export interface Place {
  page: number;
  i: number;
}

/** The fields a person edits; the rest of a design is the server's. */
export type Content = Pick<Design, "name" | "board" | "pages"> & Partial<Pick<Design, "title" | "theme" | "look" | "layout" | "header" | "area_id" | "pictures">>;
const FIELDS = ["name", "title", "board", "theme", "look", "layout", "header", "area_id", "pages", "library", "pictures"] as const;

export function content(d: Design): Content {
  const c: Record<string, unknown> = {};
  // `pictures` null is how HA reads a design nobody else made: no field, as in drafts kept without one.
  for (const k of FIELDS) if (d[k] !== undefined && !(k === "pictures" && d[k] === null)) c[k] = clone(d[k]);
  return c as Content;
}

/** `d` with `c`'s user fields (a field `c` lacks is dropped), keeping the server's. */
export function withContent(d: Design, c: Content): Design {
  const next: Record<string, unknown> = { ...d };
  for (const k of FIELDS) {
    if ((c as Record<string, unknown>)[k] === undefined) delete next[k];
    else next[k] = clone((c as Record<string, unknown>)[k]);
  }
  return next as unknown as Design;
}

/** What a kept draft changes of the saved design: tiles added, removed and changed (one of each for a tile of the same
 * device or widget that reads differently), whether the tiles only moved, and whether anything besides tiles differs. */
export function draftDiff(saved: Content, draft: Content): { added: number; removed: number; changed: number; moved: boolean; settings: boolean } {
  const tiles = (c: Content) => (c.pages ?? []).flatMap((p) => p.tiles);
  const left = tiles(saved);
  const fresh = tiles(draft).filter((t) => {
    const i = left.findIndex((o) => JSON.stringify(o) === JSON.stringify(t));
    if (i >= 0) left.splice(i, 1);
    return i < 0;
  });
  let changed = 0;
  const added = fresh.filter((t) => {
    const i = left.findIndex((o) => o.entity === t.entity && o.tile === t.tile);
    if (i >= 0) { left.splice(i, 1); changed++; }
    return i < 0;
  }).length;
  const rest = (c: Content) => JSON.stringify({ ...c, pages: (c.pages ?? []).map((p) => ({ ...p, tiles: [] })) });
  const moved = !added && !left.length && !changed && JSON.stringify((saved.pages ?? []).map((p) => p.tiles)) !== JSON.stringify((draft.pages ?? []).map((p) => p.tiles));
  return { added, removed: left.length, changed, moved, settings: rest(saved) !== rest(draft) };
}

/** The byte form a step is compared by: the user's fields, key order as stored. */
export const serialize = (d: Design | Content): string => JSON.stringify("id" in d ? content(d as Design) : d);

function withPages(d: Design, fn: (pages: Page[]) => void): Design {
  const next = clone(d);
  fn(next.pages);
  return next;
}

export const addTile = (d: Design, page: number, at: number, tile: Tile): Design =>
  withPages(d, (p) => p[page].tiles.splice(Math.max(0, Math.min(at, p[page].tiles.length)), 0, tile));

export const removeTile = (d: Design, at: Place): Design => withPages(d, (p) => p[at.page].tiles.splice(at.i, 1));

/** Move a tile to `to` (an insertion index in the target page's order before the move). */
export const moveTile = (d: Design, from: Place, to: Place): Design =>
  withPages(d, (p) => {
    const [t] = p[from.page].tiles.splice(from.i, 1);
    let i = to.i;
    if (from.page === to.page && from.i < to.i) i -= 1;
    p[to.page].tiles.splice(Math.max(0, Math.min(i, p[to.page].tiles.length)), 0, t);
  });

export const updateTile = (d: Design, at: Place, patch: Partial<Tile>): Design =>
  withPages(d, (p) => {
    const t = { ...p[at.page].tiles[at.i], ...patch } as Tile;
    for (const k of Object.keys(patch) as (keyof Tile)[]) if (patch[k] === undefined) delete t[k];
    p[at.page].tiles[at.i] = t;
  });

export const resizeTile = (d: Design, at: Place, size: Size): Design => updateTile(d, at, { size });

/** A tile given its cell ([column, row], HA-50); `undefined` lets it take the first free one. */
export const placeTile = (d: Design, at: Place, cell: [number, number] | undefined): Design => updateTile(d, at, { at: cell });

/** A placeholder filled: `tile` in its cell.  @req HA-292 */
export const fillPlaceholder = (d: Design, at: Place, tile: Tile): Design =>
  withPages(d, (p) => { const was = p[at.page].tiles[at.i]; p[at.page].tiles[at.i] = { ...tile, ...(was.at ? { at: was.at } : {}) }; });

/** Swap the entity, keeping size, name override and actions (editor.md "Changing keeps size, name override and actions"). */
export const replaceEntity = (d: Design, at: Place, entity: string): Design => updateTile(d, at, { entity, features: undefined });

/** A page more, filled by its tiles where the page before it is: a lone tile is then as large on every page. */
export const addPage = (d: Design, title: string): Design => withPages(d, (p) => p.push({ title, tiles: [], ...(p.at(-1)?.fill ? { fill: true } : {}) }));
export const renamePage = (d: Design, page: number, title: string): Design => withPages(d, (p) => (p[page].title = title));

/** How a page's tiles stand (HA-311): in the grid, in one of the forms, or as keys under a large clock, which it then gets. */
export type PageForm = Form | "grid" | "keys";
export const formOf = (p: Page): PageForm => (p.keys ? "keys" : p.form ?? "grid");
export const formPage = (d: Design, page: number, form: PageForm): Design =>
  withPages(d, (p) => {
    const at = p[page];
    delete at.form; delete at.keys;
    if (form !== "grid" && form !== "keys") at.form = form;
    if ((form === "wide" || form === "tall") && at.tiles[0] && !at.tiles[0].node) at.tiles[0] = { ...at.tiles[0], size: "2x2" };
    if (form !== "keys") return;
    at.keys = true;
    at.tiles = at.tiles.map((t) => (t.entity ? { ...t, size: "1x1" } : t));
    if (!at.tiles.some((t) => t.tile === "clock")) at.tiles.unshift({ tile: "clock", size: "2x2" });
  });
export const deletePage = (d: Design, page: number): Design =>
  withPages(d, (p) => {
    p.splice(page, 1);
    if (!p.length) p.push({ title: d.name, tiles: [] });
  });
/** A page index after pages `removed` (ascending) went: later ones move up, one that went points at the page before. */
const renumber = (n: number, removed: number[]) => {
  const k = removed.filter((r) => r < n).length;
  return removed.includes(n) ? Math.max(0, n - k - 1) : n - k;
};

/** What points at a page (`hold: {page}`, a page tile's `page`, a `lumilang.page` step: 1-based) after page n became `to(n)`. */
function relink(pages: Page[], to: (n: number) => number): void {
  const to1 = (n: number) => to(n - 1) + 1;
  const steps = (v: unknown[]) => v.map((st: any) => (st?.action === "lumilang.page" && typeof st.data?.page === "number" ? { ...st, data: { ...st.data, page: to1(st.data.page) } } : st));
  for (const p of pages)
    p.tiles = p.tiles.map((t) => {
      let x = t;
      if (x.hold && typeof x.hold === "object" && !Array.isArray(x.hold) && "page" in x.hold) x = { ...x, hold: { page: to1(x.hold.page) } };
      if (Array.isArray(x.hold)) x = { ...x, hold: steps(x.hold) as Tile["hold"] };
      if (Array.isArray(x.tap)) x = { ...x, tap: steps(x.tap) as Tile["tap"] };
      if (x.tile === "page" && typeof x.page === "number") x = { ...x, page: to1(x.page) };
      return x;
    });
}

/** Design page `page` as one page for each screen it takes, `screens` being the places in it of each one's tiles; and where
 * the tile of a flat index is then. So a tile taken from one of them, or put on one, leaves the others as they are. @req HA-60 */
export function partPage(d: Design, page: number, screens: number[][]): { design: Design; at: (flat: number) => number } {
  const first = d.pages.slice(0, page).reduce((n, p) => n + p.tiles.length, 0), order = screens.map((s) => [...s].sort((a, b) => a - b));
  const design = withPages(d, (pages) => {
    const own = pages[page];
    pages.splice(page, 1, ...order.map((s, k) => ({ ...(k && (own.form === "wide" || own.form === "tall") ? { ...own, form: undefined } : own), tiles: s.map((i) => (k ? { ...own.tiles[i], at: undefined } : own.tiles[i])) })));
    relink(pages, (n) => (n > page ? n + screens.length - 1 : n));
  });
  const now = order.flat();
  return { design, at: (flat) => (now.includes(flat - first) ? first + now.indexOf(flat - first) : flat) };
}

/**
 * Every page with no tiles removed (HA-60: an empty page disappears when the display is previewed), keeping at least
 * one page; a tile's `hold: {page}`, a page tile's `page` and a `lumilang.page` step (all 1-based) follow the
 * pages they point at, one pointing at a removed page the page before it. `removed` is the indexes that went.
 */
export function dropEmptyPages(d: Design): { design: Design; removed: number[] } {
  let removed = d.pages.flatMap((p, i) => (p.tiles.length ? [] : [i]));
  if (removed.length === d.pages.length) removed = removed.slice(1);
  if (!removed.length) return { design: d, removed };
  const next = withPages(d, (pages) => {
    for (const i of [...removed].reverse()) pages.splice(i, 1);
    relink(pages, (n) => renumber(n, removed));
  });
  return { design: next, removed };
}

/** The one way to change a design's own fields (name, board, theme, room); `undefined` removes one. */
export function patchDesign(d: Design, patch: Partial<Content>): Design {
  const next = clone(d) as unknown as Record<string, unknown>;
  for (const [k, v] of Object.entries(patch)) {
    if (v === undefined) delete next[k];
    else next[k] = clone(v);
  }
  return next as unknown as Design;
}

/** Where each entity already sits, for the palette's "On page 1". */
export function placements(d: Design): Map<string, number[]> {
  const m = new Map<string, number[]>();
  d.pages.forEach((p, pi) => p.tiles.forEach((t) => t.entity && m.set(t.entity, [...(m.get(t.entity) ?? []), pi])));
  return m;
}

/** Undo/redo over the user's fields: 100 steps, for the editor session. */
export class History {
  private past: string[] = [];
  private future: string[] = [];
  constructor(private limit = 100) {}

  push(before: Design | Content) {
    this.past.push(serialize(before));
    if (this.past.length > this.limit) this.past.shift();
    this.future = [];
  }
  undo(current: Design | Content): Content | null {
    const s = this.past.pop();
    if (s == null) return null;
    this.future.push(serialize(current));
    return JSON.parse(s);
  }
  redo(current: Design | Content): Content | null {
    const s = this.future.pop();
    if (s == null) return null;
    this.past.push(serialize(current));
    return JSON.parse(s);
  }
  get canUndo() { return this.past.length > 0; }
  get canRedo() { return this.future.length > 0; }
  get depth() { return this.past.length; }
}
