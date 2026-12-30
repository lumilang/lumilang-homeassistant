/* The names an AI draft gives its tiles. A name the answer gives is the assistant's short name in the person's
 * language; it is kept only where it is a name of its own: two tiles of a page never carry one name for different
 * devices, and a tile never repeats the page's title. Where one is dropped the tile has none, and the compiler's own
 * rule names it (compile/spec.ts `ownNames`, HA-211). */
// @req HA-213
import type { Page, Tile } from "../api/types";

const key = (s: string | undefined) => (s ?? "").trim().toLowerCase();

/** `pages` with the answer's tile names that clash or repeat the page's title taken off; never one of the `typed` tiles',
 * whose name is the person's. */
export function tidyNames(pages: Page[], typed: ReadonlySet<Tile> = new Set()): Page[] {
  return pages.map((p) => {
    const count = new Map<string, Set<string>>();
    for (const t of p.tiles) if (t.name) count.set(key(t.name), new Set([...(count.get(key(t.name)) ?? []), t.entity ?? ""]));
    return {
      ...p,
      tiles: p.tiles.map((t) => {
        if (!t.name || typed.has(t)) return t;
        const clash = (count.get(key(t.name))?.size ?? 0) > 1 || key(t.name) === key(p.title);
        if (!clash) return t;
        const { name: _, ...rest } = t;
        return rest;
      }),
    };
  });
}
