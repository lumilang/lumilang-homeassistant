import type { Design, Layout, Page, Size, Tile } from "../api/types";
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

/** A tile given its cell on a grid page ([column, row], HA-50); `undefined` lets it take the first free one. */
export const placeTile = (d: Design, at: Place, cell: [number, number] | undefined): Design => updateTile(d, at, { at: cell });

/** A placeholder filled: `tile` in its cell.  @req HA-291 */
export const fillPlaceholder = (d: Design, at: Place, tile: Tile): Design =>
  withPages(d, (p) => { const was = p[at.page].tiles[at.i]; p[at.page].tiles[at.i] = { ...tile, ...(was.at ? { at: was.at } : {}) }; });

/** Swap the entity, keeping size, name override and actions (editor.md "Changing keeps size, name override and actions"). */
export const replaceEntity = (d: Design, at: Place, entity: string): Design => updateTile(d, at, { entity, features: undefined });

export const addPage = (d: Design, title: string): Design => withPages(d, (p) => p.push({ title, tiles: [] }));
export const renamePage = (d: Design, page: number, title: string): Design => withPages(d, (p) => (p[page].title = title));
/** A page's own layout over the design's; `undefined` gives it back to the design. */
export const setPageLayout = (d: Design, page: number, layout: Layout | undefined): Design =>
  withPages(d, (p) => {
    if (layout) p[page].layout = layout;
    else delete p[page].layout;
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

/** A 1-based page number (as `hold: {page}`, a page tile and `lumilang.page` hold one) after `removed` went. */
const renumber1 = (n: number, removed: number[]) => renumber(n - 1, removed) + 1;
/** An action sequence with each `lumilang.page` step's page renumbered. */
const renumberSteps = (v: unknown, removed: number[]) =>
  Array.isArray(v)
    ? v.map((st: any) => (st?.action === "lumilang.page" && typeof st.data?.page === "number" ? { ...st, data: { ...st.data, page: renumber1(st.data.page, removed) } } : st))
    : v;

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
    for (const p of pages)
      p.tiles = p.tiles.map((t) => {
        let x = t;
        if (x.hold && typeof x.hold === "object" && !Array.isArray(x.hold) && "page" in x.hold) x = { ...x, hold: { page: renumber1(x.hold.page, removed) } };
        if (Array.isArray(x.hold)) x = { ...x, hold: renumberSteps(x.hold, removed) as Tile["hold"] };
        if (Array.isArray(x.tap)) x = { ...x, tap: renumberSteps(x.tap, removed) as Tile["tap"] };
        if (x.tile === "page" && typeof x.page === "number") x = { ...x, page: renumber1(x.page, removed) };
        return x;
      });
  });
  return { design: next, removed };
}

export const duplicatePage = (d: Design, page: number, title: string): Design =>
  withPages(d, (p) => p.splice(page + 1, 0, { ...clone(p[page]), title }));
export const movePage = (d: Design, from: number, to: number): Design =>
  withPages(d, (p) => {
    const [x] = p.splice(from, 1);
    p.splice(to, 0, x);
  });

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
