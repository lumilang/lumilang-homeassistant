/* Edit layout's marks, drawn by the renderer itself: `marked` lays a second grid over the compiled document, made of
 * the same lines as the tiles' (a box per tile, the same span and height; the free cells between them), so a mark
 * lands where the tile it marks is drawn and a "+" cell where a new tile would go: one layout engine, no second geometry.
 * What a pointer does (a tile or cell under it, the bar a drop would take) is state the page patches (`mk_*` keys);
 * what the editor knows (selection, findings, a drag under way) is in classes, and changes the document. */
import { SCROLLING, type Layout, type LaidPage } from "../api/types";
import { cmp, pick } from "../compile/value";
import { GAP, GRID_ROWS, insertAt, landingCells, trailingCell } from "../model/layout";

type Obj = Record<string, any>;

export interface MarkColours { primary: string; onPrimary: string; hover: string; warning: string; error: string; info: string; line: string; muted: string; bg: string }

export interface MarkSpec {
  /** Grid columns and the rows it shows (the cells' ranges). */
  columns: number;
  columnMm: number;
  rows: number;
  /** A row's height, and the room the rows share between the header's and the dots' bands (mm); a pixel (mm). */
  rowMm: number;
  roomMm: number;
  pxMm: number;
  /** A grid page: its tiles sit at their cells' centres in a box (spec.py `_content`), every free cell a place (HA-50). */
  free: boolean;
  /** A glass of few inks (e-paper's black, white, red): a see-through fill comes out solid there, so places and bars
   * are drawn as outlines (HA-61: a see-through fill showed black spots there). */
  ink?: boolean;
  /** A focus glass: one tile fills it, no grid. */
  focus: boolean;
  /** The page's layout: a scroller's marks sit in the tiles' own scroller (a second one would scroll on its own). */
  layout?: Layout;
  /** The page's first tile (flat index) and how many it has, for the places a drag can go. */
  first: number;
  n: number;
  cells: boolean;
  selected: number | null;
  severity: Record<number, "error" | "warning" | "info">;
  moved: number[];
  replacing: number | null;
  tags: { replace: string };
  /** A resize drag: the screen as it would be laid (the tile's target span among it), the tiles that move, the tile's words, and whether the glass refuses it. */
  /** The selected tile's resize grip; false on a drawing (HA-171). */
  grip?: boolean;
  sizing: { index: number; laid: LaidPage; shifted: number[]; names: Record<number, string>; tag: string; bad: boolean } | null;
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
/** spec.py `_pct`: a centre, in % of the grid's box. */
const pct = (v: number) => Math.floor(v * 100 + 0.5) / 100;
const asList = (c: unknown): unknown[] => (Array.isArray(c) ? c : c == null ? [] : [c]);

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
    mk_size: { "border-color": c.primary, "border-width": 3, "background-color": c.primary, "background-opacity": 15 },
    mk_size_bad: { "border-color": c.error, "border-width": 3, "background-color": c.error, "background-opacity": 15 },
    mk_shift: { "border-color": c.warning, "border-width": 2 },
    mk_bad_error: { "background-color": c.error, color: c.onPrimary, font: "caption", "border-radius": "2mm", "text-align": "center" },
    mk_bad_warning: { "background-color": c.warning, color: c.onPrimary, font: "caption", "border-radius": "2mm", "text-align": "center" },
    mk_bad_info: { "background-color": c.info, color: c.onPrimary, font: "caption", "border-radius": "2mm", "text-align": "center" },
    mk_moved: { "background-color": c.primary, color: c.onPrimary, font: "caption", "border-radius": "2mm", "text-align": "center" },
    mk_veil: { "background-color": c.bg, "background-opacity": 92 },
    mk_name: { color: c.muted, font: "caption", "text-align": "center" },
    mk_tag_bad: { "background-color": c.error },
    mk_tag: { "background-color": c.primary, color: c.onPrimary, font: "caption", "border-radius": "1mm", "text-align": "center" },
    mk_ghost: { opacity: 0 },
  };
  if (!ink) return all;
  // A few-ink glass dithers nothing: a 10-35 % fill is a solid block. Outlines carry the same meaning, in full contrast.
  return {
    ...all,
    mk_slot: { "border-color": c.primary, "border-width": 2 },
    mk_cell_on: { "border-color": c.primary, "border-width": 4 },
    mk_bar: { "border-color": c.primary, "border-width": 1 },
    mk_bar_on: { "background-color": c.primary, "background-opacity": 100 },
    mk_size: { "border-color": c.primary, "border-width": 3 },
    mk_size_bad: { "border-color": c.error, "border-width": 3 },
    mk_lift: { "border-color": c.primary, "border-width": 3 },
    mk_veil: { "background-color": c.bg, "background-opacity": 100 },
  };
}

/** The rows a panel's grid of `columns` lays `kids` in: a child whose span does not fit the rest of a line starts the next. */
export function gridLines(kids: Obj[], columns: number): number {
  let lines = 0, free = 0;
  for (const k of kids) {
    const span = Math.min(k.span ?? 1, columns);
    if (free < span) { lines++; free = columns; }
    free -= span;
  }
  return lines;
}

/** A node that takes the place of a root child of the compiled document and draws nothing. */
function spacer(k: Obj): Obj {
  if (typeof k.height === "string" && k.height !== "fill") return { type: "box", width: k.width ?? "fill", height: k.height };
  const { type, width, text, "text-align": textAlign, font } = k;
  return { type: type === "label" ? "label" : "box", width: width ?? "fill", text, "text-align": textAlign, font, class: [...asList(k.class), "mk_ghost"] };
}

const OTHER = /^\{floor\(page\) != (\d+)\}$/;
/**
 * A document of every page (spec.py `_paged_document`) as page `page` alone, the shape the marks are laid over: the
 * other pages' nodes gone, this page's grid named `grid` and its focus holder unwrapped. Any other document as it is.
 */
export function onePage(doc: Obj, page: number): Obj {
  const on = (n: Obj): number | null => { const m = OTHER.exec(typeof n?.hidden === "string" ? n.hidden : ""); return m ? +m[1] : null; };
  const walk = (n: Obj): Obj[] => {
    if (!n || typeof n !== "object" || Array.isArray(n)) return [n];
    const k = on(n);
    if (k !== null && k !== page) return [];
    const { hidden, ...rest } = n;
    const out: Obj = k === null ? n : rest;
    if (k !== null && out.type === "col" && out.id === undefined && Array.isArray(out.children)) return out.children;
    if (k !== null && out.id === `grid${page}`) out.id = "grid";
    return [out.children ? { ...out, children: out.children.flatMap(walk) } : out];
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
  doc = onePage(doc, laid.page);
  const root = doc.root;
  const kids: Obj[] = root.children ?? [];
  const gi = kids.findIndex((k) => k.id === "grid");
  const focus = s.focus;
  const grid: Obj = gi >= 0 ? kids[gi] : {};
  const wrap = !!s.layout && SCROLLING.includes(s.layout) && !!grid.children?.length;
  // A mark that fills the box holding it: a focus glass's, or a wrapper's around a scroller's tile.
  const fill = focus || wrap;
  const extras = level < 1;
  const tall = (rows: number) => mm(rows * s.rowMm + (rows - 1) * GAP);
  const wide = s.columns * s.columnMm + (s.columns - 1) * GAP;
  // A grid page's mark at a cell, as spec.py `_content` places a tile there: its centre and its size a pixel short.
  const atCell = (col: number, row: number, span: number, rows: number, rowMm = s.rowMm): Obj => {
    const w = span * s.columnMm + (span - 1) * GAP, h = rows * rowMm + (rows - 1) * GAP;
    const x = col * (s.columnMm + GAP) + w / 2, y = row * (rowMm + GAP) + h / 2;
    return { width: mm(w - s.pxMm), height: mm(h - s.pxMm), at: [pct((x / wide) * 100), pct((y / s.roomMm) * 100)] };
  };
  // An empty grid page has no box yet: its cells go where its text is, in a box as wide as the grid would be (its text's
  // box is the glass's whole width, so it can wrap).
  const empty = gi < 0 ? kids.find((k) => k.class === "state") : undefined;
  const boxed = s.free && !focus && (grid.type === "box" || !!empty);
  const own = laid.tiles.filter((t) => t.index >= s.first && t.index < s.first + s.n).sort((a, b) => a.row - b.row || a.col - b.col);
  const last = own.at(-1)?.index;

  // The resize grip: a ring inside the tile's bottom-right corner (a child is clipped to its tile), filled while it is held.
  const grip = (held: boolean, lt: LaidPage["tiles"][number]): Obj => {
    const w = focus ? s.columnMm : lt.span * s.columnMm + (lt.span - 1) * GAP, h = lt.rows * s.rowMm + (lt.rows - 1) * GAP;
    const d = GRIP_MM, off = d / 2 + 0.8;
    return { type: "box", class: held ? ["mk_grip", "mk_grip_on"] : ["mk_grip"], at: [+(100 - (off / w) * 100).toFixed(1), +(100 - (off / h) * 100).toFixed(1)], width: mm(d), height: mm(d) };
  };
  // A resize drag: the tile at its target span among the tiles as they would be laid (or where it stays, when it leaves the screen).
  const z = s.sizing;
  const leaves = !!z && !z.laid.tiles.some((t) => t.index === z.index);
  const rowsThen = z?.laid.rows, rowThen = rowsThen ? (s.roomMm - GAP * (rowsThen - 1)) / rowsThen : s.rowMm; // a filled screen's rows change with its tiles
  const sizeMark = (lt: LaidPage["tiles"][number]): Obj => {
    const target = lt.index === z!.index;
    const cls = target ? ["mk_t", z!.bad ? "mk_size_bad" : leaves ? "mk_shift" : "mk_size"] : ["mk_t", ...(!leaves && z!.shifted.includes(lt.index) ? ["mk_shift"] : [])];
    const kids = target
      ? [{ type: "label", text: z!.tag, class: z!.bad ? ["mk_tag", "mk_tag_bad"] : ["mk_tag"], at: [50, 50] }, ...(level < 2 ? [grip(true, lt)] : [])]
      : level < 2 ? [{ type: "label", text: z!.names[lt.index] ?? "", class: ["mk_name"], at: [50, 50], width: "fill" }] : [];
    const size = fill ? { width: "fill", height: "fill" } : boxed ? atCell(lt.col, lt.row, lt.span, lt.rows, leaves ? s.rowMm : rowThen) : { ...(lt.span > 1 ? { span: lt.span } : {}), height: tall(lt.rows) };
    return { type: "box", id: `m${lt.index}`, ...size, class: cls, ...(kids.length ? { children: kids } : {}) };
  };

  const tileMark = (lt: LaidPage["tiles"][number], node: Obj | undefined): Obj => {
    const i = lt.index;
    const cls: unknown[] = ["mk_t", pick(cmp("mk_tile", "==", i), "mk_hot")];
    if (s.selected === i) cls.push("mk_sel");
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
    if (level < 2 && s.selected === i && s.grip !== false) kids.push(grip(false, lt));
    const size = fill ? { width: "fill", height: "fill" }
      : boxed ? (node?.at ? { width: node.width, height: node.height, at: node.at } : atCell(lt.col, lt.row, lt.span, lt.rows))
      : { ...(lt.span > 1 || node?.span > 1 ? { span: node?.span ?? lt.span } : {}), height: node?.height ?? tall(lt.rows) };
    return { type: "box", ...size, class: cls, ...(kids.length ? { children: kids } : {}) };
  };

  const cellMark = (c: { col: number; row: number }): Obj => {
    // A grid page's free cell is a place whatever is moving; elsewhere a place in the order, not the moving tile's own.
    const lit = boxed ? `mk_from == ${NO_DRAG} ? 0 : 1` : slot(wrap ? s.n : insertAt(laid, s.first, s.n, c));
    // A strip's "+" is a card as wide as a column; an empty carousel page has no strip, its "+" is a grid cell like any page's.
    const size = focus ? { width: "fill", height: "fill" } : boxed ? atCell(c.col, c.row, 1, 1)
      : wrap && s.layout === "carousel" ? { width: mm(s.columnMm), height: tall(1) } : { span: 1, height: tall(1) };
    return {
      type: "box", id: `c${c.col}_${c.row}`, ...size,
      class: ["mk_cell", pick(lit, "mk_slot"), pick(cmp("mk_cell", "==", cellKey(c.col, c.row)), "mk_cell_on")],
      children: [{ type: "label", text: "+", class: ["mk_plus", pick(lit, "mk_plus_slot")], at: [50, 50] }],
    };
  };

  if (wrap) {
    const cards: Obj[] = grid.children;
    const carousel = s.layout === "carousel";
    // A tile in the scroller: a box of the span (or width) it had, holding the tile and the marks over it.
    const around = (lt: LaidPage["tiles"][number], inner: Obj, ...over: Obj[]): Obj => {
      const { span, ...rest } = inner;
      const size = carousel ? { width: z ? mm(lt.span * s.columnMm + (lt.span - 1) * GAP) : inner.width } : { ...(lt.span > 1 || span > 1 ? { span: z ? lt.span : span } : {}) };
      return { type: "box", id: `w${lt.index}`, ...size, height: z ? tall(lt.rows) : inner.height ?? tall(lt.rows), children: [{ ...rest, width: "fill", height: "fill" }, ...over] };
    };
    const hold = (i: number) => cards.find((k) => k.id === `t${i}`);
    const laidOf = (k: Obj) => laid.tiles.find((lt) => `t${lt.index}` === k.id);
    const wrapped: Obj[] = z
      ? (leaves ? laid : z.laid).tiles.flatMap((lt) => { const n = hold(lt.index); return n ? [around(lt, n, { type: "box", width: "fill", height: "fill", class: ["mk_veil"] }, sizeMark(lt))] : []; })
      : cards.map((k) => { const lt = laidOf(k); return lt ? around(lt, k, tileMark(lt, k)) : k; });
    // The "+" after the last tile, on the screen that holds it, where the panel's grid has a row for it (a full screen
    // takes one more tile on the next: the canvas's "+" beside the glass).
    const plus = !z && s.cells && level < 2 && (!s.n || laid.tiles.some((t) => t.index === s.first + s.n - 1)) ? cellMark(trailingCell(laid, s.columns, s.layout!)) : null;
    if (plus && (carousel || gridLines([...wrapped, plus], grid.columns ?? s.columns) <= GRID_ROWS)) wrapped.push(plus);
    const radius = doc.classes?.tile?.["border-radius"] ?? "2.5mm";
    return { ...doc, classes: { ...doc.classes, ...classes(s.colours, radius, s.ink) }, root: { ...root, children: kids.map((k, i) => (i === gi ? { ...grid, children: wrapped } : k)) } };
  }

  // A tile's node: in the grid, or in the grid beside a split page's first tile.
  const nodeOf = (i: number): Obj | undefined => {
    const own = (grid.children ?? kids) as Obj[];
    return own.find((k) => k.id === `t${i}`) ?? own.flatMap((k) => (Array.isArray(k.children) ? k.children : [])).find((k: Obj) => k.id === `t${i}`);
  };
  const items: { col: number; row: number; node: Obj; lead?: boolean }[] = z
    ? (leaves ? laid : z.laid).tiles.map((lt) => ({ col: lt.col, row: lt.row, node: sizeMark(lt), lead: lt.lead }))
    : laid.tiles.map((lt) => ({ col: lt.col, row: lt.row, node: tileMark(lt, nodeOf(lt.index)), lead: lt.lead }));
  if (!z && s.cells && level < 2) for (const c of landingCells(laid, s.columns, s.rows, s.first, s.n, boxed)) items.push({ ...c, node: cellMark(c) });
  items.sort((a, b) => a.row - b.row || a.col - b.col);
  if (!items.length) return doc;

  const nodes = items.map((x) => x.node);
  // A split page's first tile holds the left of the page, as tall as it; the rest's marks and cells lie in the grid beside it.
  const lead = focus ? undefined : items.find((x) => x.lead);
  const marksGrid = (): Obj => {
    if (boxed) return { type: "box", id: "cg", width: grid.width ?? (empty ? mm(wide) : "fill"), height: "fill", children: nodes };
    if (!lead) return { type: "row", id: "cg", width: "fill", height: "fill", columns: grid.columns ?? s.columns, gap: grid.gap ?? mm(GAP), scroll: "y", children: nodes };
    const lt = (z && !leaves ? z.laid : laid).tiles.find((t) => t.lead)!;
    const { span: _, ...first } = lead.node;
    const rest = items.filter((x) => x !== lead).map((x) => x.node);
    return {
      type: "row", id: "cg", width: "fill", height: "fill", gap: grid.gap ?? mm(GAP), children: [
        { ...first, width: mm(lt.span * s.columnMm + (lt.span - 1) * GAP), height: "fill" },
        ...(rest.length ? [{ type: "row", width: "fill", height: "fill", columns: s.columns - lt.span, gap: grid.gap ?? mm(GAP), scroll: "y", children: rest }] : []),
      ],
    };
  };
  // A focus page's marks fill the room between the header's and the dots' bands, as its tile does.
  const band = (k: Obj) => k.id === "head" || k.id === "dots";
  const flow = focus
    ? kids.some(band) ? kids.map((k) => (band(k) ? spacer(k) : { type: "col", width: k.class === "state" ? mm(wide) : k.width ?? "fill", height: "fill", children: nodes })) : nodes
    : kids.map((k, i) => (i === gi || (gi < 0 && k.class === "state") ? marksGrid() : spacer(k)));
  if (gi < 0 && !focus && !kids.some((k) => k.class === "state")) return doc;
  const radius = doc.classes?.tile?.["border-radius"] ?? "2.5mm";
  const over = { type: "col", width: "fill", height: "fill", padding: root.padding, gap: root.gap, align: root.align, children: flow };
  // An empty page's own text sits where the cells go.
  // Under a resize's veil a grid page's tiles are only their boxes: drawn whole, a dense page and the preview over it
  // pass the renderer's widget pool (a 7" holds 24 tiles a screen).
  const veiled = (k: Obj): Obj => ({ ...k, children: k.children.map((t: Obj) => ({ type: "box", id: t.id, width: t.width, height: t.height, at: t.at })) });
  const base = gi < 0 && !focus ? { ...root, children: kids.map((k) => (k.class === "state" ? { ...k, text: "" } : k)) }
    : z && boxed ? { ...root, children: kids.map((k, i) => (i === gi ? veiled(k) : k)) } : root;
  return { ...doc, classes: { ...doc.classes, ...classes(s.colours, radius, s.ink) }, root: { type: "box", width: "fill", height: "fill", children: z ? [base, { type: "box", width: "fill", height: "fill", class: ["mk_veil"] }, over] : [base, over] } };
}

/** The state a marked document is sent with: the pointer's marks. */
export const withMarks = (state: Obj, m: MarkState): Obj => ({ ...state, ...m });
