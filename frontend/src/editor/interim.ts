import type { Design, LaidPage, Screen, Tile } from "../api/types";
import { D } from "../compile/data";
import type { Made } from "../model/kinds";
import { GAP, ROW_H } from "../model/layout";
import { atShape, onePage, type Obj } from "./marks";

const flat = (d: Design): Tile[] => d.pages.flatMap((p) => p.tiles);
const tall = (rows: number) => rows * ROW_H + (rows - 1) * GAP;

/** spec.py `_still`: on a screen without touch nothing is there to press. */
const still = (v: unknown): any => (Array.isArray(v) ? v.filter((x) => x?.type !== "button").map(still)
  : v && typeof v === "object" ? Object.fromEntries(Object.entries(v).filter(([k]) => k !== "on" && k !== "drag").map(([k, x]) => [k, still(x)])) : v);

/**
 * The page `laid` of the design `after` an edit, made in the browser from the screen on the glass (`was`, of the design
 * `before`): the same tiles at their new places and sizes, a removed one gone, a new one a frame with its name. It stands
 * until Home Assistant's own screen comes. Null where the screen has no page to take it from. @req HA-1
 */
export function interim(was: Screen, before: Design, after: Design, laid: LaidPage, pages: number, shape: string, touch: boolean, nameOf: (t: Tile) => string, make: (t: Tile, tid: string, icon?: string) => Made | null): Screen | null {
  const old = flat(before), now = flat(after), of = new Map<number, number>(), to = new Map<number, number>();
  const pair = (same: (a: Tile, b: Tile) => boolean) => now.forEach((t, i) => {
    const k = of.has(i) ? -1 : old.findIndex((o, j) => !to.has(j) && same(o, t));
    if (k >= 0) { of.set(i, k); to.set(k, i); }
  });
  pair((o, t) => o === t);
  pair((o, t) => JSON.stringify(o) === JSON.stringify(t));
  pair((o, t) => !!t.entity && o.entity === t.entity); // the same device in another size
  // A tile's parts are named by its place in the design (`t3`, `t3.on`): everywhere the new place, a removed one's out of the way.
  const s: Screen = JSON.parse(JSON.stringify(was).replace(/\bt(\d+)(?=[._"\\])/g, (_, k) => `t${to.get(+k) ?? 1000 + +k}`));
  const doc = s.document as Obj, all: Obj[] = (doc?.root?.children ?? []).filter((k: Obj) => /^grid\d*$/.test(k.id)).flatMap((k: Obj) => k.children ?? []);
  const nodes = new Map(all.map((n) => [n.id, atShape(n, shape)]));
  const on = (n: number) => { const page = onePage(doc, n, shape); return { page, grid: page?.root?.children?.find((k: Obj) => k.id === "grid") as Obj | undefined }; };
  const own = on(laid.page), { page, grid } = own.grid ? own : on(was.page); // a page it has none of yet: the frame of the one shown
  if (!grid || !laid.tiles.length) return null;
  const lines = new Map<number, number>();
  for (const t of laid.tiles) lines.set(t.row, Math.max(lines.get(t.row) ?? 0, tall(t.rows)));
  const total = [...lines.values()].reduce((a, b) => a + b, GAP * (lines.size - 1));
  const made: Made[] = [], used = new Set<string>();
  const children = laid.tiles.map((t) => {
    const share = `${Math.floor((100 * lines.get(t.row)!) / total)}%`, had = nodes.get(`t${t.index}`), own = make(now[t.index], `t${t.index}`, had?.icon);
    const at = { span: t.span, height: share, "max-height": `${1.5 * tall(t.rows)}mm` };
    if (own) {
      made.push(own);
      used.add(own.node.type);
      return { ...own.node, ...at, ...(own.node.type in D.kinds.components ? { lines: 2 } : {}) };
    }
    if (!had) return { type: "col", class: "tile", id: `t${t.index}`, ...at, justify: "center", children: [{ type: "label", class: "name", text: nameOf(now[t.index]) }] };
    const { hidden: _, ...node } = had;
    return { ...node, span: t.span, ...(/%$/.test(node.height ?? "") ? { height: share } : {}) };
  });
  const root = { ...page.root, children: page.root.children.map((k: Obj) => (k === grid ? { ...grid, columns: laid.columns, children } : k)) };
  const held = (v: Obj): Obj => (touch ? v : still(v));
  return { ...s, page: laid.page, state: { ...s.state, ...Object.assign({}, ...made.map((m) => m.state)), page: laid.page, last: pages - 1 }, document: {
      ...page, root: held(root), ...(touch ? { layers: [...(page.layers ?? []), ...made.flatMap((m) => m.layers)] } : {}),
      classes: { ...D.kinds.classes, ...page.classes },
      components: { ...held(Object.fromEntries([...used].filter((k) => k in D.kinds.components).map((k) => [k, D.kinds.components[k]]))), ...page.components },
    } };
}
