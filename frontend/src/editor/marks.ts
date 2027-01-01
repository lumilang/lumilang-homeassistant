/* Edit layout's marks, drawn by the renderer itself: `marked` puts each tile of the compiled document in a box of its
 * place, the marks over it, and a "+" cell after the last one: one layout engine, no second geometry.
 * What a pointer does (a tile or cell under it, the bar a drop would take) is state the page patches (`mk_*` keys);
 * what the editor knows (selection, findings, a drag under way) is in classes, and changes the document. */
import type { LaidPage } from "../api/types";
import { cmp, pick } from "../compile/value";
import { GAP, ROW_H, trailingCell } from "../model/layout";

export type Obj = Record<string, any>;

export interface MarkColours { primary: string; onPrimary: string; hover: string; warning: string; error: string; info: string; line: string; muted: string; bg: string }

export interface MarkSpec {
  /** The width of the page's tiles (mm). */
  gridMm: number;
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
const mm = (v: number) => `${+v.toFixed(2)}mm`;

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
  const extras = level < 1, columns = laid.columns ?? 1, columnMm = (s.gridMm - GAP * (columns - 1)) / columns;
  const tall = (rows: number) => mm(rows * ROW_H + (rows - 1) * GAP);
  const own = laid.tiles.filter((t) => t.index >= s.first && t.index < s.first + s.n).sort((a, b) => a.row - b.row || a.col - b.col);
  const last = own.at(-1)?.index;

  // The resize grip: a ring inside the tile's bottom-right corner (a child is clipped to its tile), filled while it is held.
  const grip = (held: boolean, lt: LaidPage["tiles"][number]): Obj => {
    const w = lt.span * columnMm + (lt.span - 1) * GAP, h = lt.rows * ROW_H + (lt.rows - 1) * GAP;
    const d = GRIP_MM, off = d / 2 + 0.8;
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
    const lit = slot(s.n); // a place in the order, not the moving tile's own
    return {
      type: "box", id: `c${c.col}_${c.row}`, span: 1, height: tall(1),
      class: ["mk_cell", pick(lit, "mk_slot"), pick(cmp("mk_cell", "==", cellKey(c.col, c.row)), "mk_cell_on")],
      children: [{ type: "label", text: "+", class: ["mk_plus", pick(lit, "mk_plus_slot")], at: [50, 50] }],
    };
  };
  const empty = !laid.tiles.length; // its text makes way for the "+", as wide as a column
  const wrapped: Obj[] = (empty ? [] : grid.children).map((k: Obj) => {
    const lt = laid.tiles.find((x) => `t${x.index}` === k.id);
    if (!lt) return k;
    const { span, "min-height": low, "max-height": high, ...rest } = k;
    return { type: "box", id: `w${lt.index}`, ...(span > 1 ? { span } : {}), height: k.height ?? tall(lt.rows), ...(low ? { "min-height": low } : {}), ...(high ? { "max-height": high } : {}), children: [{ ...rest, width: "fill", height: "fill" }, tileMark(lt)] };
  });
  // The "+" after the last tile, on the screen that holds it and in its line: a page is full once its last line is, as its
  // lines share the height (one more tile goes on the next: the canvas's "+" beside the glass).
  const at = trailingCell(laid, columns), end = empty ? undefined : grid.children.at(-1);
  if (s.cells && level < 2 && (!s.n || (at.col > 0 && laid.tiles.some((t) => t.index === s.first + s.n - 1))))
    wrapped.push({ ...cellMark(at), ...(end ? { height: end.height, "min-height": end["min-height"], "max-height": end["max-height"] } : {}) });
  const radius = doc.classes?.tile?.["border-radius"] ?? "2.5mm";
  return { ...doc, classes: { ...doc.classes, ...classes(s.colours, radius, s.ink) }, root: { ...root, children: kids.map((k, i) => (i === gi ? { ...grid, ...(empty ? { type: "row", columns, gap: mm(GAP), align: "start" } : {}), children: wrapped } : k)) } };
}

/** The state a marked document is sent with: the pointer's marks. */
export const withMarks = (state: Obj, m: MarkState): Obj => ({ ...state, ...m });
