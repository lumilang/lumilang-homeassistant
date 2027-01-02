/* Edit layout's marks, drawn by the renderer itself: `marked` puts each tile of the compiled document in a box of its
 * place, the marks over it, and a "+" cell after the last one: one layout engine, no second geometry.
 * What a pointer does (a tile or cell under it, the bar a drop would take) is state the page patches (`mk_*` keys);
 * what the editor knows (selection, findings, a drag under way) is in classes, and changes the document. */
import type { LaidPage } from "../api/types";
import { cmp, pick } from "../compile/value";
import { freeCells, insertAt, placeOf, tileBox, type Grid } from "../model/layout";

export type Obj = Record<string, any>;

export interface MarkColours { primary: string; onPrimary: string; hover: string; warning: string; error: string; info: string; line: string; muted: string; bg: string }

export interface MarkSpec {
  /** The page's cells (document.py `_box`), and whether its tiles are placed in them: then every free one is a place. */
  grid: Grid;
  free: boolean;
  /** A glass of few inks (e-paper's black, white, red): a see-through fill comes out solid there, so places and bars
   * are drawn as outlines (HA-61: a see-through fill showed black spots there). */
  ink?: boolean;
  /** The page's first tile (flat index) and how many it has, for the places a drag can go. */
  first: number;
  n: number;
  cells: boolean;
  selected: number | null;
  severity: Record<number, "error" | "warning" | "info">;
  moved: number[];
  replacing: number | null;
  tags: { replace: string };
  /** The selected tile's resize grip; false on a drawing (HA-171). */
  grip?: boolean;
  /** A resize drag: the tile held, its words (the canvas says them on its edge), and whether the tile leaves the screen. The document drawn is the design as that size would leave it, so
   * the marks are those of the screen at rest, the held tile's apart. */
  sizing: { index: number; tag: string; leaves: boolean } | null;
  colours: MarkColours;
}

/**
 * The pointer-driven values: the tile and cell under it (or focused), the bar a drop would take, and a drag under way:
 * `mk_from` the moving tile's place on this page (-1: from elsewhere; NO_DRAG: none), `mk_lift` its flat index. A drag
 * is state, not a new document, so starting one costs the renderer a patch, not a render (HA-1).
 */
export interface MarkState { mk_tile: number; mk_cell: number; mk_bar: number; mk_from: number; mk_lift: number }
export const NO_DRAG = -9;
export const NO_MARKS: MarkState = { mk_tile: -1, mk_cell: -1, mk_bar: -1, mk_from: NO_DRAG, mk_lift: -1 };
/** Whether a drop at place `k` of the page moves anything, while a drag is under way: neither of the moving tile's own two. */
const slot = (k: number) => `mk_from == ${NO_DRAG} ? 0 : mk_from == ${k} ? 0 : mk_from == ${k - 1} ? 0 : 1`;
/** A cell's `mk_cell` value. */
export const cellKey = (col: number, row: number) => row * 10 + col;

/** How far the ladder goes when the renderer refuses a document that is too big: all, no extras, tiles only, none. */
export const LEVELS = 3;

const GRIP_MM = 4;
/** A tile of a round glass has round ends, as its corners lie outside the circle: how far in from a corner its line runs, by its height. */
const ROUND_IN = 0.17;
const mm = (v: number) => `${+v.toFixed(2)}mm`;

/** A round glass's tile is the whole glass: a line around its place would cross the clock and the texts, so the ring stands on the glass's own edge (styles.ts). */
const ON_EDGE: Obj = Object.fromEntries(["mk_t", "mk_hot", "mk_sel", "mk_over", "mk_leaves"].map((k) => [k, { "border-width": 0 }]));

function classes(c: MarkColours, radius: string, ink = false): Obj {
  const all: Obj = {
    mk_t: { "border-color": c.line, "border-width": 1, "border-radius": radius },
    mk_sel: { "border-color": c.primary, "border-width": 3 },
    mk_hot: { "border-color": c.hover, "border-width": 2 },
    mk_over: { "border-color": c.primary, "border-width": 3 },
    mk_lift: { "background-color": c.bg, "background-opacity": 65 },
    mk_cell: { "border-color": c.line, "border-width": 1, "border-radius": radius },
    mk_slot: { "border-color": c.primary, "background-color": c.primary, "background-opacity": 10 },
    mk_cell_on: { "border-color": c.primary, "background-color": c.primary, "background-opacity": 30 },
    mk_plus: { color: c.muted, font: "title" },
    mk_plus_slot: { color: c.primary },
    mk_bar: { "background-color": c.primary, "background-opacity": 35 },
    mk_bar_on: { "background-opacity": 100 },
    mk_grip: { "background-color": c.bg, "border-color": c.primary, "border-width": 2, "border-radius": "2.5mm" },
    mk_grip_on: { "background-color": c.primary },
    mk_leaves: { "border-color": c.warning, "border-width": 3 },
    mk_bad_error: { "background-color": c.error, color: c.onPrimary, font: "caption", "border-radius": "2mm", "text-align": "center" },
    mk_bad_warning: { "background-color": c.warning, color: c.onPrimary, font: "caption", "border-radius": "2mm", "text-align": "center" },
    mk_bad_info: { "background-color": c.info, color: c.onPrimary, font: "caption", "border-radius": "2mm", "text-align": "center" },
    mk_moved: { "background-color": c.primary, color: c.onPrimary, font: "caption", "border-radius": "2mm", "text-align": "center" },
    mk_tag: { "background-color": c.primary, color: c.onPrimary, font: "caption", "border-radius": "1mm", "text-align": "center" },
  };
  if (!ink) return all;
  // A few-ink glass dithers nothing: a 10-35 % fill is a solid block. Outlines carry the same meaning, in full contrast.
  return {
    ...all,
    mk_slot: { "border-color": c.primary, "border-width": 2 },
    mk_cell_on: { "border-color": c.primary, "border-width": 4 },
    mk_bar: { "border-color": c.primary, "border-width": 1 },
    mk_bar_on: { "background-color": c.primary, "background-opacity": 100 },
    mk_lift: { "border-color": c.primary, "border-width": 3 },
  };
}

/** A node as the size class `shape` has it. Its direction stays the panel's to settle: written here, it would take a
 * component's name away. */
export function atShape(n: Obj, shape: string): Obj {
  if (!n.when?.[shape]) return n;
  const { type, ...at } = n.when[shape];
  return { ...n, ...at, when: { ...n.when, [shape]: type && { type } } };
}

const OTHER = /^\{floor\(page\) != (\d+)\}$/, BEYOND = /^\{(?:floor\(page\) < (\d+))?(?: \|\| )?(?:floor\(page\) >= (\d+))?\}$/;
/**
 * A document of every page (spec.py `_paged_document`) as page `page` alone, the shape the marks are laid over: the
 * other pages' nodes gone, this page's grid named `grid` and its focus holder unwrapped, each node at its place for the
 * size class `shape`. Any other document as it is.
 */
export function onePage(doc: Obj, page: number, shape = ""): Obj {
  const on = (n: Obj): number | null => {
    const hidden = typeof n?.hidden === "string" ? n.hidden : "", m = OTHER.exec(hidden), range = BEYOND.exec(hidden);
    return m ? +m[1] : range ? (page >= +(range[1] ?? 0) && page < +(range[2] ?? Infinity) ? page : -1) : null; // a page of a document goes on over a range, the first and the last open to one side
  };
  const walk = (n: Obj): Obj[] => {
    if (!n || typeof n !== "object" || Array.isArray(n)) return [n];
    n = atShape(n, shape);
    const k = on(n);
    if (k !== null && k !== page) return [];
    const { hidden, ...rest } = n;
    const out: Obj = k === null ? n : rest;
    if (k !== null && out.type === "col" && out.id === undefined && Array.isArray(out.children)) return out.children;
    const named = /^grid\d\w*$/.test(out.id) ? { ...out, id: "grid" } : out;
    return [out.children ? { ...named, children: out.children.flatMap(walk) } : named];
  };
  return doc?.root ? { ...doc, root: walk(doc.root)[0] } : doc;
}

/** The components `root` is made of, those they are made of included: what other pages and the option sheets need is only
 * read and laid out again at every edit. @req HA-1 */
function needed(root: Obj, all: Obj = {}): Obj {
  const used: Obj = {};
  const take = (v: any): void => {
    if (!v || typeof v !== "object") return;
    const own = typeof v.type === "string" && !used[v.type] && all[v.type];
    if (own) take(used[v.type] = own);
    Object.values(v).forEach(take);
  };
  take(root);
  return used;
}

/**
 * The document `doc` (compiled for `laid`) with the editor's marks over it, as far as `level` allows: 0 all, 1 without
 * the extras (badges, tags, bars), 2 the tiles' outlines only, 3 none. A document that isn't a compiled screen's
 * (no root) goes back as it is.
 */
export function marked(doc: Obj, laid: LaidPage, s: MarkSpec, level: number): Obj {
  if (!doc?.root || level >= 3) return doc;
  doc = onePage(doc, laid.page, laid.shape);
  const root = doc.root;
  const kids: Obj[] = root.children ?? [];
  const gi = kids.findIndex((k) => k.id === "grid"), grid: Obj = kids[gi];
  if (!grid?.children?.length) return doc;
  const extras = level < 1, g = s.grid;
  const own = laid.tiles.filter((t) => t.index >= s.first && t.index < s.first + s.n).sort((a, b) => a.row - b.row || a.col - b.col);
  const last = own.at(-1)?.index;

  // The resize grip: a ring inside the tile's bottom-right corner (a child is clipped to its tile), filled while it is held.
  const grip = (held: boolean, lt: LaidPage["tiles"][number]): Obj => {
    const { w, h } = tileBox(g, lt);
    const d = GRIP_MM, off = g.round ? h * ROUND_IN : d / 2 + 0.8;
    return { type: "box", class: held ? ["mk_grip", "mk_grip_on"] : ["mk_grip"], at: [+(100 - (off / w) * 100).toFixed(1), +(100 - (off / h) * 100).toFixed(1)], width: mm(d), height: mm(d) };
  };
  const tileMark = (lt: LaidPage["tiles"][number]): Obj => {
    const i = lt.index;
    const cls: unknown[] = ["mk_t", pick(cmp("mk_tile", "==", i), "mk_hot")];
    if (s.selected === i) cls.push("mk_sel");
    const z = s.sizing?.index === i ? s.sizing : null;
    if (z?.leaves) cls.push("mk_leaves");
    if (s.replacing === i) cls.push("mk_over");
    cls.push(pick(cmp("mk_lift", "==", i), "mk_lift"));
    const kids: Obj[] = [];
    if (extras) {
      const sev = s.severity[i];
      if (sev) kids.push({ type: "label", text: "!", class: [`mk_bad_${sev}`], at: [92, 16], width: "4mm", height: "4mm" });
      if (s.moved.includes(i)) kids.push({ type: "label", text: "^", class: ["mk_moved"], at: [8, 16], width: "4mm", height: "4mm" });
      if (s.replacing === i) kids.push({ type: "label", text: s.tags.replace, class: ["mk_tag"], at: [50, 50] });
      if (i >= s.first && i < s.first + s.n) {
        const bar = (k: number, x: number): Obj => ({ type: "box", class: [pick(slot(k), "mk_bar"), pick(`${slot(k)} ? mk_bar == ${k} : 0`, "mk_bar_on")], at: [x, 50], width: "1.6mm", height: "fill" });
        kids.push(bar(i - s.first, 0));
        if (i === last) kids.push(bar(i - s.first + 1, 100));
      }
    }
    if (level < 2 && s.selected === i && s.grip !== false) kids.push(grip(!!z, lt));
    return { type: "box", width: "fill", height: "fill", class: cls, ...(kids.length ? { children: kids } : {}) };
  };

  const cellMark = (c: { col: number; row: number }): Obj => {
    // A free cell is a place whatever is moving; where it only says the order, not the moving tile's own.
    const lit = s.free ? `mk_from == ${NO_DRAG} ? 0 : 1` : slot(insertAt(laid, s.first, s.n, c));
    return {
      type: "box", id: `c${c.col}_${c.row}`, ...placeOf(g, { ...c, span: 1, rows: 1 }),
      class: ["mk_cell", pick(lit, "mk_slot"), pick(cmp("mk_cell", "==", cellKey(c.col, c.row)), "mk_cell_on")],
      children: [{ type: "label", text: "+", class: ["mk_plus", pick(lit, "mk_plus_slot")], at: [50, 50] }],
    };
  };
  const empty = !laid.tiles.length; // its text makes way for the "+" cells
  const wrapped: Obj[] = (empty ? [] : grid.children).map((k: Obj) => {
    const lt = laid.tiles.find((x) => `t${x.index}` === k.id);
    if (!lt) return k;
    const { at, width, height, ...rest } = k;
    return { type: "box", id: `w${lt.index}`, at, width, height, children: [{ ...rest, width: "fill", height: "fill" }, tileMark(lt)] };
  });
  if (s.cells && level < 2 && (empty || s.free)) wrapped.push(...freeCells(laid, g.columns, g.rows).map(cellMark));
  const radius = g.round ? mm(g.rowMm / 2) : doc.classes?.tile?.["border-radius"] ?? "2.5mm";
  const { layers: _, components, ...page } = doc; // no finger opens a sheet here
  return { ...page, components: needed(root, components), classes: { ...doc.classes, ...classes(s.colours, radius, s.ink), ...(g.round ? ON_EDGE : {}) }, root: { ...root, children: kids.map((k, i) => (i === gi ? { ...grid, type: "box", children: wrapped } : k)) } };
}

/** The state a marked document is sent with: the pointer's marks. */
export const withMarks = (state: Obj, m: MarkState): Obj => ({ ...state, ...m });
