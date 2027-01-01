import type { Design, LaidPage, Screen, Tile } from "../api/types";
import { D } from "../compile/data";
import type { Made } from "../model/kinds";
import { placeOf, type Grid } from "../model/layout";
import { atShape, onePage, type Obj } from "./marks";

const flat = (d: Design): Tile[] => d.pages.flatMap((p) => p.tiles);

/** spec.py `_still`: on a screen without touch nothing is there to press. */
const still = (v: unknown): any => (Array.isArray(v) ? v.filter((x) => x?.type !== "button").map(still)
  : v && typeof v === "object" ? Object.fromEntries(Object.entries(v).filter(([k]) => k !== "on" && k !== "drag").map(([k, x]) => [k, still(x)])) : v);

/**
 * The page `laid` of the design `after` an edit, made in the browser from the screen on the glass (`was`, of the design
 * `before`): the same tiles at their new places and sizes, a removed one gone, a new one a frame with its name. It stands
 * until Home Assistant's own screen comes. Null where the screen has no page to take it from. @req HA-1
 */
export function interim(was: Screen, before: Design, after: Design, laid: LaidPage, pages: number, g: Grid, touch: boolean, nameOf: (t: Tile) => string, make: (t: Tile, tid: string, icon?: string) => Made | null): Screen | null {
  const shape = laid.shape ?? "", old = flat(before), now = flat(after), of = new Map<number, number>(), to = new Map<number, number>();
  const pair = (same: (a: Tile, b: Tile) => boolean) => now.forEach((t, i) => {
    const k = of.has(i) ? -1 : old.findIndex((o, j) => !to.has(j) && same(o, t));
    if (k >= 0) { of.set(i, k); to.set(k, i); }
  });
  pair((o, t) => o === t);
  pair((o, t) => JSON.stringify(o) === JSON.stringify(t));
  pair((o, t) => !!t.entity && o.entity === t.entity); // the same device in another size
  // A tile's parts are named by its place in the design (`t3`, `t3.on`): the new place in all that is taken over, a removed one's out of the way.
  const named = (v: any) => v && JSON.parse(JSON.stringify(v).replace(/\bt(\d+)(?=[._"\\])/g, (_, k) => `t${to.get(+k) ?? 1000 + +k}`));
  const doc = was.document as Obj, all: Obj[] = (doc?.root?.children ?? []).filter((k: Obj) => /^grid\w*$/.test(k.id)).flatMap((k: Obj) => k.children ?? []);
  const nodes = new Map(all.map((n) => [n.id, atShape(n, shape)]));
  const on = (n: number) => { const page = onePage(doc, n, shape); return { page, grid: page?.root?.children?.find((k: Obj) => k.id === "grid") as Obj | undefined }; };
  const own = on(laid.page), { page, grid } = own.grid ? own : on(was.page); // a page it has none of yet: the frame of the one shown
  if (!grid || !laid.tiles.length) return null;
  // document.py `_place`: its slider beside its name in one row; its icon over its name on a round screen, or as it was.
  const turned = (t: LaidPage["tiles"][number], type: string, had?: Obj) => {
    const { root } = page.components?.[type] ?? D.kinds.components[type];
    if (g.round && (root.type === "box" || root.when?.round?.type === "box")) return undefined; // its parts have places of their own there
    const over = g.round || (t.span === 1 && had?.when?.landscape?.justify);
    const way = over ? { type: "col", align: "center", justify: "center" } : { type: t.low ? "row" : "col" };
    return { landscape: way, portrait: way };
  };
  const made: Made[] = [], used = new Set<string>();
  const children = laid.tiles.map((t) => {
    const at = placeOf(g, t), had = nodes.get(`t${of.get(t.index)}`), fresh = make(now[t.index], `t${t.index}`, had?.icon);
    const own = fresh && (fresh.node.type in D.kinds.components || fresh.node.type in (page.components ?? {})) ? fresh : null; // else nothing would draw it
    if (own) {
      const { type, id } = own.node, large = type + (/_(?:m|l|xl|xxl)(?:_n)?$/.exec(had?.type ?? "")?.[0] ?? ""); // on a large page (document.py `enlarged`) it stays large
      if (page.components?.[large]) Object.assign(own.node, { type: large }, large.endsWith("_n") && { num: `{${id}.num}`, unit: `{${id}.unit}` });
      made.push(own);
      used.add(own.node.type);
      return { ...own.node, ...at, ...(type in D.kinds.components ? { lines: 2, when: turned(t, type, had) } : {}) };
    }
    if (!had) return { type: "col", class: "tile", id: `t${t.index}`, ...at, justify: "center", children: [{ type: "label", class: "name", text: nameOf(now[t.index]) }] };
    const { hidden: _, ...node } = named(had);
    return { ...node, ...at };
  });
  const root = { ...page.root, children: page.root.children.map((k: Obj) => (k === grid ? { ...grid, type: "box", children } : named(k))) };
  const held = (v: Obj): Obj => (touch ? v : still(v));
  return { ...was, values: named(was.values), page: laid.page, state: { ...named(was.state), ...Object.assign({}, ...made.map((m) => m.state)), page: laid.page, last: pages - 1 }, document: {
      ...page, root: held(root), ...(touch ? { layers: [...named(page.layers ?? []), ...made.flatMap((m) => m.layers)] } : {}),
      classes: { ...D.kinds.classes, ...page.classes },
      components: { ...held(Object.fromEntries([...used].filter((k) => k in D.kinds.components).map((k) => [k, D.kinds.components[k]]))), ...page.components },
    } };
}
