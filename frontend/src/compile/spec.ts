/* spec.py `compile_spec` and websocket.py `layout`: a design's page as the document a panel is sent, and the editor's
 * answer around it. frontend/test/parity.test.ts holds it to the Python compiler's output. @req HA-1 */
import type { Layout } from "../api/types";
import { D } from "./data";
import { energyTile, type EnergySetup } from "./energy";
import { face, mdiCapable, mdiName, pick, pickMdi } from "./icons";
import * as looks from "./looks";
import { draw as outlined } from "./vector";
import * as styles from "./styles";
import { capitalize, format, get, has, type Json, type Obj } from "./py";
import { grow, lone } from "./fill";
import { calc, loneKey, pick as pickValue, read } from "./value";
import {
  ALIASES, BUILDERS, CHIP_MM, CLASSES, COMPONENTS, GLYPH_EM, LABEL_PX, NAME_EM, NAME_TWO_LINES_PX, NO_ENTITY, PREFIX, ROUNDS, ROWS, SIZES, WAIT_KINDS, WHILE_CAP, WHILE_CLASSES,
  barless, defaultKind, defaultSize, libraryTile, marked, ownOf, pictured, tile as makeTile, waited, type Build, type Entity, type Evaluate, type Tile,
  isCamera, settleCamera,
} from "./tiles";

const S = D.spec;
const { PAD, GAP, ROW_H, BAND_INSET, SCROLL_LANE, TILE_PAD, EDGE_ZONE, TILE_MIN_W, FOCUS_W, MAX_COLUMNS, MAX_DOTS, CAPTION_PX, MAX_SHEETS, LAYER_WIDGETS } = S as Record<string, number>;
/** spec.py `HEADERS`, `CHROME`: what the header's band shows, and the widgets each charges besides the tiles. @req HA-50 */
export const HEADERS = S.HEADERS as Header[];
/** spec.py `HEAD_FONTS`: the header's font, the largest role (px) that leaves the grid its rows. */
const HEAD_FONTS = S.HEAD_FONTS as [string, number][];
const CHROME = S.CHROME as Record<Header, number>;
export type Header = "status" | "title" | "none";

/** display.py `Display.paper`: e-paper, where a gradient comes out as black blobs. */
export const isPaper = (d: { color: string }): boolean => D.paper.includes(d.color);

/** A glass: display.py `Display`. */
export interface Display { w: number; h: number; dpi: number; shape: string; nodes: number; touch: boolean; color: string; caps: Set<string> }
export const mmOf = (d: Display): [number, number] => [(d.w / d.dpi) * 25.4, (d.h / d.dpi) * 25.4];

/** The pinned `ha` library (library.py). */
export interface Library { version: string; sha256: string; components: Obj; classes: Obj }

/** What the compiler reads from HA (spec.py `Context`). */
export interface Context {
  entities: Record<string, Entity>;
  translations: Record<string, string>;
  temp_unit: string;
  texts: Record<string, string>;
  library: Library | null;
  /** A script's own {service, fields} by entity id (spec.py Context.scripts): a script tile's control follows its field. */
  scripts?: Record<string, Obj>;
  /** Outlines by icon name (spec.py Context.outlines); none: every icon is one of the panel's own. */
  outlines?: Record<string, string>;
  /** A demo Energy setup: only the setup's cards have one; elsewhere an energy tile is the integration's. */
  energy?: EnergySetup;
  /** What this context has worked out already (a context lives as long as hass.states does). */
  memo?: { labels: Map<string, Record<string, string>>; tiles: Map<string, Tile>; tall: Map<string, Record<string, number>> };
}

const memoOf = (ctx: Context) => (ctx.memo ??= { labels: new Map(), tiles: new Map(), tall: new Map() });

export class SpecError extends Error {}

export function entityOf(ctx: Context, id: string): Entity {
  if (has(ctx.entities, id)) return ctx.entities[id];
  return { entity_id: id, name: capitalize(id.split(".").slice(1).join(".").replace(/_/g, " ")), attributes: {} };
}

export function labelsOf(ctx: Context) {
  const memo = memoOf(ctx).labels;
  return (domain: string, deviceClass: string | null | undefined): Record<string, string> => {
    const k = `${domain} ${deviceClass}`;
    let out = memo.get(k);
    if (out) return { ...out };
    out = {};
    for (const group of ["_", deviceClass]) {
      const prefix = `component.${domain}.entity_component.${group}.state.`;
      for (const [key, v] of Object.entries(ctx.translations)) if (key.startsWith(prefix)) out[key.slice(prefix.length)] = v;
    }
    memo.set(k, out);
    return { ...out };
  };
}

/** spec.py `Grid`: the glass's tile cells; `rows` share the room between the header's band and the dots'. */
export interface Grid {
  columns: number; column_mm: number; pad_mm: number; focus: boolean;
  rows: number; row_mm: number; top_mm: number; bottom_mm: number; room_mm: number; px_mm: number; head: string;
}
export type { Layout };
export const LAYOUTS = S.LAYOUTS as Layout[];
export const SCROLLING = S.SCROLLING as Layout[];
/** spec.py `_line`: one line of a `px` font at this dpi, mm. */
const line = (dpi: number, px = CAPTION_PX) => Math.ceil(((px * 1.25) / dpi) * 25.4 * 10) / 10;
/** A grid of `columns` cells `column_mm` wide and nothing else: a round key's, a lead's (spec.py's defaults). */
const plain = (columns: number, column_mm: number, pad_mm: number): Grid =>
  ({ columns, column_mm, pad_mm, focus: false, rows: 1, row_mm: ROW_H, top_mm: 0, bottom_mm: 0, room_mm: 0, px_mm: 0, head: "caption" });
/** spec.py `TITLE_AIRS`: the room a page title is given around its line, mm, the most first. */
const TITLE_AIRS = S.TITLE_AIRS as number[];
export function gridOf(d: Display, header?: Header | null, titled = false): Grid {
  const [w, h] = mmOf(d);
  let pad = d.touch ? Math.max(PAD, EDGE_ZONE - TILE_PAD) : PAD;
  if (d.shape === "round") pad = (Math.min(w, h) - Math.min(w, h) / Math.SQRT2) / 2;
  const usable = w - 2 * pad;
  const columns = Math.max(1, Math.min(MAX_COLUMNS, Math.floor((usable + GAP) / (TILE_MIN_W + GAP))));
  const focus = d.shape === "round" || usable < FOCUS_W;
  const band = line(d.dpi) + 2 * BAND_INSET;
  const headed = (header || HEADERS[0]) !== "none";
  let top = headed ? Math.max(pad, band) : pad, head = "caption";
  const bottom = d.touch ? Math.max(pad, band) : pad;
  const rowsIn = (room: number) => (focus ? 1 : Math.max(1, Math.floor((room + GAP) / (ROW_H + GAP))));
  const rows = rowsIn(h - top - bottom);
  // spec.py: a screen with a page title leaves air around the title's line, from what the rows leave over  @req HA-212.
  const airs = titled && header === "title" ? TITLE_AIRS : [];
  find: for (const air of headed ? [...airs, 0] : []) {
    for (const [role, px] of HEAD_FONTS) {
      const deep = Math.max(pad, line(d.dpi, px) + air);
      if (rowsIn(h - deep - bottom) === rows) { [top, head] = [deep, role]; break find; }
    }
  }
  const room = h - top - bottom;
  const row_mm = focus ? room : (room - GAP * (rows - 1)) / rows;
  const cell = (usable - GAP * (columns - 1)) / columns;
  return { columns, column_mm: cell, pad_mm: pad, focus, rows, row_mm, top_mm: top, bottom_mm: bottom, room_mm: room, px_mm: 25.4 / d.dpi, head };
}
/** spec.py `Grid.focused`: the grid of a page that shows one tile at a time, one column as wide as the glass allows. */
const focused = (g: Grid): Grid => (g.focus ? g : { ...g, columns: 1, column_mm: gridWidth(g, g.columns), focus: true, rows: 1, row_mm: g.room_mm });
/** spec.py `Grid.listed`: a list page's one column, as wide as the grid's columns together. */
const listed = (g: Grid): Grid => (g.focus ? g : { ...g, columns: 1, column_mm: gridWidth(g, g.columns) });
/** spec.py `Grid.lead`: a split page's first tile's columns, half the grid's; 0 where one column has no beside. */
const leadOf = (g: Grid) => (g.focus ? 0 : Math.floor(g.columns / 2));
/** spec.py `Grid.beside`: the grid beside a split page's first tile. */
const beside = (g: Grid): Grid => ({ ...g, columns: g.columns - leadOf(g) });
/** spec.py `Grid.tall`: `rows` of the grid's shared rows and the gaps between them, mm. */
export const gridTall = (g: Grid, rows: number) => rows * g.row_mm + (rows - 1) * GAP;
/** spec.py `pick`: the layout a page gets on `d`, and why it is not the one asked for: `round`, `narrow` or `touch`. */
export function pickLayout(asked: string | null | undefined, g: Grid, d: Display): [Layout, string | null] {
  if (g.focus && asked !== "bedside") return ["focus", asked && asked !== "grid" && asked !== "focus" ? (d.shape === "round" ? "round" : "narrow") : null];
  if (asked && SCROLLING.includes(asked as Layout) && !d.touch) return ["grid", "touch"];
  if (asked === "split" && !leadOf(g)) return ["grid", "narrow"];
  return [(asked as Layout) || "grid", null];
}
const mm = (v: number) => `${Math.floor(v * 10) / 10}mm`;
const slug = (text: string | null | undefined) => (text || "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 24) || "screen";
/** spec.py `_two_lines`: a second name line only where it fits and no word of the name is wider than the line. */
const twoLines = (rows: number, dpi: number, name = "", widthMm = Infinity) => {
  const tall = rows > 1 || ((ROW_H - 2 * TILE_PAD) * dpi) / 25.4 >= NAME_TWO_LINES_PX;
  const linePx = ((widthMm - 2 * TILE_PAD - CHIP_MM - GAP) * dpi) / 25.4;
  const widest = Math.max(0, ...name.split(/\s+/).map((word) => word.length)) * GLYPH_EM * LABEL_PX;
  return tall && widest <= linePx;
};

/** spec.py `_name_lines`: the lines the component of a node gives its name: the `max-lines` of its `name` label, or the
 * `lines` it was asked for where that is a parameter (a reading's name is one line, beside its big value). */
function nameLines(node: Obj): number {
  if (node.type === "reading" || node.type === "reading_toned") return 1; // spec.py READING_TYPES: its second line is the short name's room
  const comp = get(COMPONENTS, node.type) ?? {};
  const found: Json[] = [];
  const walk = (n: Json): void => {
    if (Array.isArray(n)) n.forEach(walk);
    else if (n && typeof n === "object") {
      if (n.class === "name" && n.type === "label") found.push(has(n, "max-lines") ? n["max-lines"] : 1);
      Object.values(n).forEach(walk);
    }
  };
  walk(comp.root);
  let lines: Json = found.length ? found[0] : 1;
  if (lines && typeof lines === "object" && !Array.isArray(lines)) lines = get(node, lines.param as string, get(comp.params ?? {}, lines.param as string, 1));
  return typeof lines === "number" && Number.isInteger(lines) && lines > 0 ? lines : 1;
}

/** spec.py `_cut`: a name longer than the lines it is given beside the chip, which the glass would end in an ellipsis. */
const cutOf = (name: string, lines: number, widthMm: number, dpi: number) => {
  const linePx = ((widthMm - 2 * TILE_PAD - CHIP_MM - GAP) * dpi) / 25.4;
  return [...name].length * NAME_EM * LABEL_PX > lines * linePx;
};

/** spec.py `_own_names`: the names a page's tiles show where a tile's own name stands for its full one, and the title a
 * page without one is given (HA-211). A name a person typed stays; the tiles of one device on a page show their own
 * names when any of them is cut, a lone tile that is cut does; two that would read alike keep their full names. */
function ownNames(page: Obj[], tiles: Tile[], ctx: Context, title: string | null, header: string): [Map<number, string>, string | null] {
  const found = new Map<number, Entity>();
  page.forEach((t, k) => {
    if (t.entity && !t.name && !(t.tile && NO_ENTITY.includes(t.tile)) && !t.node) {
      const e = entityOf(ctx, t.entity);
      if (ownOf(e)) found.set(k, e);
    }
  });
  const byDevice = new Map<string, number[]>();
  for (const [k, e] of found) byDevice.set(e.device_id ?? "", [...(byDevice.get(e.device_id ?? "") ?? []), k]);
  let chosen = new Map<number, string>();
  for (const [k, e] of found) if (byDevice.get(e.device_id ?? "")!.some((j) => tiles[j].cut)) chosen.set(k, ownOf(e)!);
  const label = (k: number): string => String(chosen.get(k) || page[k].name || (page[k].entity ? entityOf(ctx, page[k].entity).name : "")).toLowerCase();
  for (;;) { // where own names would read alike every tile of those devices keeps its full name
    const alike = [...chosen.keys()].filter((k) => page.some((_, j) => j !== k && label(j) === label(k)));
    if (!alike.length) break;
    const apart = new Set(alike.map((k) => found.get(k)!.device_id));
    chosen = new Map([...chosen].filter(([k]) => !apart.has(found.get(k)!.device_id)));
  }
  const devices = new Set(page.map((t) => (t.entity ? entityOf(ctx, t.entity).device_id ?? null : null)));
  const one = devices.size === 1 && !devices.has(null) && page.every((t) => t.entity);
  const device = chosen.size && one ? found.get([...chosen.keys()][0])!.device ?? null : null;
  const shown = header === "title" ? title || device : null; // no other header draws a page's title, typed or not
  const standing = new Map([...chosen].filter(([k]) => shown && shown.toLowerCase().includes((found.get(k)!.device ?? "").toLowerCase())));
  return [standing, standing.size ? shown : title];
}

/** `_tile`, remembered per context: a tile's build depends only on these (and the entities, which the context holds);
 * nothing downstream writes to a built tile. */
function buildTile(t: Obj, tid: string, grid: Grid, ctx: Context, titles: (string | null)[], touch = true, mdi = false, dpi = 160, rowsFit = 99, lib: Set<string> = new Set(), big = 0, plain = false, room = 0): Tile {
  const k = JSON.stringify([t, tid, grid, t.tile === "page" || t.tile === "clock" ? titles : 0, touch, mdi, dpi, rowsFit, [...lib], big, plain, room]);
  const memo = memoOf(ctx).tiles;
  let built = memo.get(k);
  if (!built) {
    built = buildTileNow(t, tid, grid, ctx, titles, touch, mdi, dpi, rowsFit, lib, big, plain, room);
    if (memo.size > 4000) memo.clear();
    memo.set(k, built);
  }
  return built;
}

/* spec.py DRAWN_LINE, DRAWN_HIGH, DRAWN_GAP, ROWS_DRAWN: a drawn tile's least size on the glass, px (the pinned
 * renderer's line of each font role, its widgets' own heights, its gap between children).  @req HA-171 */
const DRAWN_LINE: Record<string, number> = { caption: 15, label: 16, body: 20, title: 26, numeral: 46, display: 63, icon: 23 };
const DRAWN_HIGH: Record<string, number> = { slider: 14, bar: 14, toggle: 28 };
const DRAWN_GAP = 11, ROWS_DRAWN = 12;
// spec.py: the parts of one node, the nodes deep and the px a drawing is reckoned with.
const DRAWN_MOST = 512, DRAWN_DEEP = 40, DRAWN_FAR = 100_000;

/** spec.py `_length`: px as a number, or "7mm"; null for `fill`, `%` and `hug`. */
const lengthOf = (v: Json, dpi: number): number | null => {
  const near = (px: number) => Math.min(Math.max(px, 0), DRAWN_FAR);
  if (typeof v === "number") return Number.isNaN(v) ? null : near(v);
  if (typeof v !== "string" || !v.endsWith("mm")) return null;
  const n = Number(v.slice(0, -2));
  return v.length > 2 && !Number.isNaN(n) ? near((n * dpi) / 25.4) : null;
};

/** spec.py `_shown`: a node's children that take room, a `repeat`'s written out: at most DRAWN_MOST, never a copy. */
const takingRoom = (node: Obj, deep = 0): Obj[] => {
  const out: Obj[] = [];
  for (const kid of (Array.isArray(node.children) ? node.children : []) as Json[]) {
    if (out.length >= DRAWN_MOST) break;
    if (!kid || typeof kid !== "object" || Array.isArray(kid) || kid.hidden === true) continue;
    if (typeof kid.hidden === "string" && LOCK_COPY.test(kid.hidden)) continue;
    if (kid.type !== "repeat") { out.push(kid as Obj); continue; }
    const inner = deep < DRAWN_DEEP ? takingRoom(kid as Obj, deep + 1) : [];
    if (!inner.length) continue;
    const times = Math.max(0, Math.min(Number.isInteger(kid.count) ? (kid.count as number) : 1, 64, Math.floor(DRAWN_MOST / inner.length) + 1));
    for (let i = 0; i < times; i++) for (const k of inner) out.push(k);
  }
  return out.slice(0, DRAWN_MOST);
};

/** spec.py LOCK_COPY: the dimmed copy of a key that locks takes the live key's place. */
const LOCK_COPY = /^\{(\(.*\) \|\| )?\w+_works==0\}$/;
const KEYS_MOST = 4, MOMENTS_MOST = 512;
const HIDDEN_ASKS = /^(?:(!?)([A-Za-z_][\w.]*)|([A-Za-z_][\w.]*)\s*([!=]=)\s*(-?\d+(?:\.\d+)?|'[^'{]*'))$/;
const HIDDEN_DEEP = /[^|(\s]\s*\(|\)\s*[^|)\s]|\?/;
type Ask = [key: string, oneOf: boolean, these: Set<string | number>];

/** spec.py `_shown_for`: what must hold for a part to show; a `hidden` that is not plain says nothing. */
function shownFor(kid: Obj): Ask[] {
  const cond = kid.hidden;
  if (typeof cond !== "string" || !cond.startsWith("{") || !cond.endsWith("}") || HIDDEN_DEEP.test(cond.slice(1, -1))) return [];
  const out: Ask[] = [];
  for (const term of cond.slice(1, -1).replace(/[()]/g, " ").split("||")) {
    const asks = term.split("&&").map((part) => HIDDEN_ASKS.exec(part.trim())), [first] = asks;
    if (asks.length === 1 && first?.[2]) out.push([first[2], !first[1], new Set([0, "''"])]);
    else if (first && asks.every((a) => a?.[3] && a[3] === first[3] && (asks.length === 1 || a[4] === "!="))) {
      out.push([first[3]!, first[4] === "!=", new Set(asks.map((a) => (a![5]!.startsWith("'") ? a![5]! : Number(a![5]))))]);
    }
  }
  return out;
}

/** spec.py `_moments`: `kids` as they show together, for each key that chooses between them. */
function moments(node: Obj, kids: Obj[]): Obj[][][] {
  if (!kids.length) return [];
  const asks = new Map((node.children as Json[]).map((k) => [k as Obj, k && typeof k === "object" ? shownFor(k as Obj) : []]));
  const values = new Map<string, Set<string | number>>();
  for (const of of asks.values()) for (const [key, oneOf, these] of of) if (oneOf) values.set(key, new Set([...(values.get(key) ?? []), ...these]));
  return [...values.keys()].sort().slice(0, KEYS_MOST).filter((key) => values.get(key)!.size * kids.length <= MOMENTS_MOST).map((key) =>
    [...values.get(key)!, null].map((v) => kids.filter((k) => (asks.get(k) ?? []).every(([on, oneOf, these]) => on !== key || these.has(v as string) === oneOf))));
}

/** spec.py `_laid`: the size `kids` take beside each other as `node` lays them out. */
function laid(node: Obj, kids: Obj[], of: Map<Obj, [number, number]>, dpi: number): [number, number] {
  const sizes = kids.map((k) => of.get(k)!);
  const gap = lengthOf(node.gap, dpi) ?? DRAWN_GAP;
  const wide = sizes.map((s) => s[0]), high = sizes.map((s) => s[1]), sum = (v: number[]) => v.reduce((a, b) => a + b, 0);
  const kind = node.type, columns = node.columns;
  if (!kids.length) {
    const style = node.style && typeof node.style === "object" && !Array.isArray(node.style) ? node.style : {};
    const font = String(style.font || node.font);
    return [0, kind === "label" ? get(DRAWN_LINE, font, 20)! : get(DRAWN_HIGH, String(kind), 0)!];
  }
  if (kind === "row" && Number.isInteger(columns) && columns > 0) {
    const lines = Array.from({ length: Math.ceil(sizes.length / columns) }, (_, i) => sizes.slice(i * columns, (i + 1) * columns));
    return [Math.max(...lines.map((l) => sum(l.map((s) => s[0])) + gap * (l.length - 1))),
      sum(lines.map((l) => Math.max(...l.map((s) => s[1])))) + gap * (lines.length - 1)];
  }
  if (kind === "row") return [sum(wide) + gap * (kids.length - 1), Math.max(...high)];
  if (kind === "col") return [Math.max(...wide), sum(high) + gap * (kids.length - 1)];
  return [Math.max(...wide), Math.max(...high)];
}

/** spec.py `drawn_size`: the width and height below which a drawn node's parts are cut, px. */
export function drawnSize(node: Obj, dpi: number, deep = 0): [number, number] {
  if (deep > DRAWN_DEEP) return [0, 0];
  const kids = takingRoom(node, deep), of = new Map<Obj, [number, number]>();
  // Each distinct child once, however often a repeat shows it.
  for (const k of kids) if (!of.has(k)) of.set(k, drawnSize(k, dpi, deep + 1));
  let [w, h] = laid(node, kids, of, dpi);
  for (const at of moments(node, kids)) {
    const most = at.filter((some) => some.length).map((some) => laid(node, some, of, dpi));
    [w, h] = [Math.min(w, Math.max(0, ...most.map((s) => s[0]))), Math.min(h, Math.max(0, ...most.map((s) => s[1])))];
  }
  const pad = lengthOf(node.padding, dpi) || 0;
  [w, h] = [w + 2 * pad, h + 2 * pad];
  w = lengthOf(node.width, dpi) ?? w;
  h = lengthOf(node.height, dpi) ?? h;
  return [Math.min(Math.max(w, lengthOf(node["min-width"], dpi) || 0), DRAWN_FAR), Math.min(Math.max(h, lengthOf(node["min-height"], dpi) || 0), DRAWN_FAR)];
}

/** spec.py `drawn_cells`: the rows and columns a drawn node needs, and whether even the whole glass is too small. */
function drawnCells(node: Obj, grid: Grid, dpi: number): [number, number, boolean] {
  const [w, h] = drawnSize(node, dpi), ppm = dpi / 25.4;
  const span = grid.columns < 2 || w <= grid.column_mm * ppm ? 1 : 2;
  let rows = 1;
  while (rows < ROWS_DRAWN && h > gridTall(grid, rows) * ppm) rows += 1;
  return [rows, span, rows > grid.rows || w > (span * grid.column_mm + (span - 1) * GAP) * ppm];
}

/** spec.py `_apart`: two tiles that use one value name for different things are refused: the later would take its
 * place. Actions are HA's to compile, and it refuses those. */
function apart(tiles: Tile[]): void {
  const seen = new Map<string, string>();
  for (const [name, read] of tiles.flatMap((t) => Object.entries(t.bindings))) {
    const said = JSON.stringify(read);
    if (!seen.has(name)) seen.set(name, said);
    else if (seen.get(name) !== said) throw new SpecError(`two drawings use the value name "${name}" for different things; put them in separate designs`);
  }
}

/** spec.py `_scrolled`: a drawing taller than the whole glass keeps its height and is swiped up to, in place. */
function scrolled(node: Obj, high: number): Obj {
  const inner: Obj = { type: "col", width: "fill", height: Math.ceil(high), gap: 0, children: node.children };
  if (node.type === "col") {
    for (const k of ["align", "gap", "padding"]) if (k in node) inner[k] = node[k];
  } else {
    const { id: _, span: __, ...own } = node;
    inner.children = [own];
  }
  return { ...node, type: "col", scroll: "y", justify: "start", children: [inner] };
}

/** `big`: a hero's or a split page's first tile, drawn 2x2 across this many columns; `plain`: its one-row form. */
function buildTileNow(t: Obj, tid: string, grid: Grid, ctx: Context, titles: (string | null)[], touch: boolean, mdi: boolean, dpi: number, rowsFit: number, lib: Set<string>, big: number, plain: boolean, room: number): Tile {
  let kind: string | undefined = t.tile;
  if (kind === "lumilang") {
    // spec.py `_tile`: on a focus page a node that does not fill its cell sits in the middle, inside a round face.
    const fills = t.node?.height === "fill" ? { width: "fill", height: "fill" } : {};
    const node: Obj = grid.focus ? { type: "col", align: "center", justify: "center", ...fills, children: [{ ...t.node }] }
      : "id" in t.node ? { type: "col", width: "fill", height: "fill", gap: 0, children: [{ ...t.node }] } : { ...t.node };
    node.id = tid; // the tile the editor selects and moves  @req HA-171
    const wide = (t.size || "1x1") !== "1x1" || drawnCells(t.node, grid, dpi)[1] > 1;
    if (wide && !grid.focus) node.span = Math.min(2, grid.columns);
    return { ...makeTile(node, { ...(t.bindings || {}) }), rows: t.rows ?? 1 };
  }
  let entity: Entity;
  if (kind && NO_ENTITY.includes(kind)) {
    const n = get(t, "page", 0);
    let name: string | null = n > 0 && n <= titles.length ? titles[n - 1] : null;
    name = name || (kind === "page" ? format(ctx.texts.page, { n }) : "");
    entity = { entity_id: `screen.${kind}`, name, icon: `ph:${kind === "clock" ? "clock" : "arrow-right"}`, attributes: {} };
  } else {
    entity = entityOf(ctx, t.entity);
    kind = kind || defaultKind(entity.entity_id.split(".")[0]);
    kind = get(ALIASES, kind, kind)!;
  }
  const asked = big ? "2x2" : t.size || defaultSize(kind!, entity);
  let size = asked;
  if (grid.focus && (kind === "climate" || kind === "media" || kind === "camera")) size = "2x2";
  if (grid.focus && KEYS.includes(kind!)) size = "1x1";
  const span = big || Math.min(parseInt(size[0], 10), grid.columns);
  const domain = entity.entity_id.split(".")[0];
  const b: Build = {
    tid, entity, size, name: face(t.name || entity.name),
    icon: mdi ? pickMdi(t.icon || entity.icon, domain, entity.device_class, ctx.outlines) : pick(t.icon || entity.icon, domain, entity.device_class),
    tap: get(t, "tap", "toggle"), touch, labels: labelsOf(ctx), temp_unit: ctx.temp_unit, texts: ctx.texts, opts: t, rows_fit: rowsFit,
    script: ctx.scripts?.[entity.entity_id] ?? null, width_mm: gridWidth(grid, span), dpi,
    room_mm: grid.focus ? grid.room_mm : 0, row_mm: grid.row_mm, gap_mm: GAP, plain, page: grid.focus && grid.column_mm >= FOCUS_W,
  };
  // spec.py `_tile`: an energy tile fills a focus page's room, and the room of a glass that shows one row (setup cards only).
  const fill = kind === "energy" && (grid.focus || rowsFit < 2) ? room : 0;
  const builder = kind === "energy" ? (bb: Build) => energyTile(bb, ctx.energy!, fill, dpi) : BUILDERS[kind!];
  let built = builder(b, span);
  let short = false;
  // A round face: nothing fits below the name, but a card (spec.py CARDS), which has no key to press; on a wider one,
  // only keys that fit across the tile (the round 1.43" face holds two).
  const narrow = grid.column_mm < FOCUS_W || keysMm(built.node) > (b.width_mm ?? 0) - 2 * TILE_PAD;
  if (grid.focus && narrow && built.rows > 1 && !D.tiles.CARDS.includes(built.node.type)) {
    [b.size, b.plain] = ["1x1", true];
    [built, short] = [builder(b, span), true];
  }
  while (!grid.focus) {
    const oneRow = touch && grid.columns === 2 && b.size === "2x1";
    if ((oneRow || built.rows > rowsFit) && built.rows === 2 && has(ROWS, built.node.type)) {
      if (!besideFits(built.node.type, gridWidth(grid, span)) && !b.plain) { // its keys would leave no name
        [b.size, b.plain] = ["1x1", true];
        [built, short] = [builder(b, span), true];
        continue;
      }
      built.node.type = ROWS[built.node.type];
      built.rows = 1;
      short = short || !oneRow;
    }
    if (built.rows <= rowsFit || b.size === "1x1") break;
    b.size = b.size === "2x2" ? "2x1" : "1x1";
    built = builder(b, span);
    short = true;
  }
  built.short = short;
  built.fitted = b.size;
  if (span > 1) built.node.span = span;
  built.node.height = grid.focus ? "fill" : mm(fill || gridTall(grid, built.rows));
  if (has(get(COMPONENTS, built.node.type)?.params ?? {}, "lines") && twoLines(grid.focus ? 2 : built.rows, dpi, b.name, b.width_mm)) built.node.lines = 2; // a focus cell is the page's height
  built.cut = cutOf(b.name, nameLines(built.node), b.width_mm ?? 0, dpi);
  if (lib.size && !grid.focus) libraryTile(kind!, b, built, lib);
  if (touch && WAIT_KINDS.includes(kind!) && !Array.isArray(b.tap)) built.state[`${b.tid}.busy`] = 0;
  built.size = asked;
  return built;
}

/** spec.py `size_fits`: each size's rows for a tile, for the sizes taller than the glass's grid rows. */
export function sizeFits(t: Obj, d: Display, ctx: Context, header?: Header | null): Record<string, number> {
  const memo = memoOf(ctx).tall;
  const k = JSON.stringify([t, d.w, d.h, d.dpi, d.shape, d.touch, header ?? null]);
  let tall = memo.get(k);
  if (!tall) memo.set(k, (tall = sizeFitsNow(t, d, ctx, header)));
  return tall;
}

function sizeFitsNow(t: Obj, d: Display, ctx: Context, header?: Header | null): Record<string, number> {
  const grid = gridOf(d, header);
  if (!d.touch || grid.focus || ["lumilang", "page", "clock"].includes(t.tile)) return {};
  const tall: Record<string, number> = {};
  for (const size of SIZES) {
    const built = buildTile({ ...t, size }, "t0", grid, ctx, [], true, false, d.dpi);
    if (built.rows > grid.rows) tall[size] = built.rows;
  }
  return tall;
}

export const gridWidth = (g: Pick<Grid, "column_mm">, span: number) => span * g.column_mm + (span - 1) * GAP;

/** spec.py `_beside`: whether a component's feature fits beside its name, the name keeping NAME_MIN_MM. */
const FEATURE_MM = parseFloat(CLASSES.feature.width);
const TARGET_GAP_MM = 2; // TOUCH.md rule 3: between two tappable edges

/** spec.py `_keys_mm`: the widest row of feature keys in a tile, side by side with TOUCH.md's gap between them; a key a
 * param of the instance hides (`{no_dock > 0}`) is not there. */
function keysMm(node: Obj): number {
  let widest = 0;
  const hidden = (key: Obj) => { const flag = /^\{(\w+) > 0\}$/.exec(String(key.hidden ?? "")); return !!flag && (Number(node[flag[1]]) || 0) > 0; };
  const walk = (n: Json): void => {
    if (Array.isArray(n)) { n.forEach(walk); return; }
    if (n === null || typeof n !== "object") return;
    const o = n as Obj;
    if (o.type === "row") {
      const keys = ((o.children ?? []) as Obj[]).filter((c) => c && typeof c === "object" && c.class === "feature" && !hidden(c)).length;
      widest = Math.max(widest, keys * FEATURE_MM + Math.max(0, keys - 1) * TARGET_GAP_MM);
    }
    walk(o.children);
  };
  walk(has(COMPONENTS, node.type) ? get(COMPONENTS, node.type).root : node);
  return widest;
}

export function besideFits(component: string, widthMm: number): boolean {
  const inner = widthMm - 2 * TILE_PAD;
  const need: number = get(D.tiles.BESIDE_MM, component, D.tiles.SLIDER_SHARE * inner);
  return inner - D.tiles.CHIP_MM - 2 * GAP - need >= D.tiles.NAME_MIN_MM;
}
const spanOf = (t: Tile): number => t.node.span ?? 1;

function dense(tiles: Tile[], columns: number): Tile[] {
  const out: Tile[] = [], pending = [...tiles];
  let free = columns;
  while (pending.length) {
    const i = pending.findIndex((t) => spanOf(t) <= free);
    if (i < 0) { free = columns; continue; }
    const [pick1] = pending.splice(i, 1);
    out.push(pick1);
    free = free - spanOf(pick1) || columns;
  }
  return out;
}

/** spec.py `_stacked`; `page`, a glass wider than a round face: the name in `title` (HA-46). */
function stacked(component: Obj, page = false): Obj {
  if (!page) component = { ...component, root: barless(component.root) }; // a round face's: no height for a scale
  const root = { ...component.root };
  if (root.type !== "row") return component;
  // A setpoint beside the name has no room under it: the state line and the sheet carry it (spec.py `_stacked`).
  const text = (x: Obj) => ({ ...x, ...(x.type === "label" ? { "text-align": "center" } : { justify: "center" }), ...(page && x.class === "name" ? { class: "big" } : {}) });
  const kids = root.children.filter((kid: Obj) => kid.class !== "big").map((kid: Obj) =>
    kid.class == null && kid.type === "col" ? { ...kid, width: "fill", children: kid.children.map(text) } : kid);
  return { ...component, root: { ...root, type: "col", justify: "center", children: kids } };
}

function still(v: Json): Json {
  if (Array.isArray(v)) return v.filter((x) => !(x && typeof x === "object" && x.type === "button")).map(still);
  if (v && typeof v === "object") {
    const out: Obj = {};
    for (const [k, x] of Object.entries(v)) if (k !== "on" && k !== "drag") out[k] = still(x);
    return out;
  }
  return v;
}

const readOnly = (t: Tile): Tile => makeTile(still(t.node), t.bindings, { evaluate: t.evaluate, rows: t.rows, state: t.state, goto: t.goto, size: t.size });

/** spec.py `_fits` of the tiles `idx` (spans and rows by tile): whether their dense lines, rows `rowMm` tall, fit `room` mm. */
function fitsIdx(idx: number[], span: number[], rows: number[], columns: number, room: number, rowMm: number): boolean {
  const pending = idx.slice();
  let free = columns, lineFree = 0, line = -1, total = 0, lines = 0;
  while (pending.length) {
    let j = 0;
    while (j < pending.length && span[pending[j]] > free) j++;
    if (j === pending.length) { free = columns; continue; }
    const t = pending[j];
    pending.splice(j, 1);
    free = free - span[t] || columns;
    // `_fits` walks the dense order: a tile that doesn't fit what is left of its line starts a new one.
    if (lineFree < span[t]) {
      if (lines) total += line * rowMm + (line - 1) * GAP;
      lines++;
      line = 0;
      lineFree = columns;
    }
    line = Math.max(line, rows[t]);
    lineFree -= span[t];
  }
  if (lines) total += line * rowMm + (line - 1) * GAP;
  return lines <= GRID_ROWS && total + GAP * (lines - 1) <= room + 1e-6; // spec.py `_fits`: the rows fill the room exactly
}

/** spec.py `_fits` where `fitsIdx` can't: a sections page, a heading a line of its own. */
function fitsTiles(tiles: Tile[], grid: Grid, room: number, kind: Layout, lay: Lay): boolean {
  const begins = kind === "sections" ? starts(tiles, lay.heads) : new Set<Tile>();
  const lines: number[] = [];
  let free = 0;
  for (const t of order(tiles, kind, grid, lay)) {
    if (begins.has(t)) { lines.push(SECTION_H); free = 0; }
    if (free < spanOf(t)) { lines.push(0); free = grid.columns; }
    lines[lines.length - 1] = Math.max(lines[lines.length - 1], gridTall(grid, t.rows));
    free -= spanOf(t);
  }
  return lines.length <= GRID_ROWS && lines.reduce((a, b) => a + b, 0) + GAP * (lines.length - 1) <= room + 1e-6;
}

/** spec.py `_fill`: a cost and the budget are [widgets, pool bytes], and a page stays under both. A split page's first
 * tile (in `leads`) is as tall as the page: the rest fit beside it. */
function fill(tiles: Tile[], costs: [number, number][], grid: Grid, room: number, budget: [number, number], skip: boolean, kind: Layout, lay: Lay): Tile[][] {
  const span = tiles.map(spanOf), rows = tiles.map((t) => t.rows);
  const fits = (idx: number[]) => kind === "carousel" || (lay.leads.has(tiles[idx[0]])
    ? fitsIdx(idx.slice(1), span, rows, beside(grid).columns, room, grid.row_mm)
    : kind === "sections" ? fitsTiles(idx.map((i) => tiles[i]), grid, room, kind, lay) : fitsIdx(idx, span, rows, grid.columns, room, grid.row_mm));
  const pages: Tile[][] = [];
  let rest = tiles.map((_, i) => i);
  while (rest.length) {
    const chunk: number[] = [];
    const left: number[] = [];
    let nodes = 0, pool = 0, sheets = 0, stopped = false;
    for (const i of rest) {
      const t = tiles[i];
      if (stopped || (chunk.length && (nodes + costs[i][0] > budget[0] || pool + costs[i][1] > budget[1] || sheets + t.layers.length > MAX_SHEETS || !fits([...chunk, i])))) {
        if (!skip) stopped = true;
        left.push(i);
        continue;
      }
      chunk.push(i);
      nodes += costs[i][0];
      pool += costs[i][1];
      sheets += t.layers.length;
    }
    pages.push(chunk.map((i) => tiles[i]));
    rest = left;
  }
  return pages;
}
function paginate(tiles: Tile[], costs: [number, number][], grid: Grid, room: number, budget: [number, number], isDense = true, kind: Layout = "grid", lay: Lay = NO_LAY): Tile[][] {
  const inOrder = fill(tiles, costs, grid, room, budget, false, kind, lay);
  if (!isDense) return inOrder;
  const packed = fill(tiles, costs, grid, room, budget, true, kind, lay);
  return packed.length < inOrder.length ? packed : inOrder;
}

/** spec.py `_cells`: a grid page's screens, each tile in a cell (`lay.cells`): one placed `at` a free cell of the first
 * screen keeps it; the rest, in spec order, the first screen with a free cell they fit, its first such cell in reading
 * order, else a new screen. A screen stays under the budget. Each screen's tiles in reading order. @req HA-50 */
function cells(tiles: Tile[], costs: [number, number][], grid: Grid, budget: [number, number], lay: Lay): Tile[][] {
  const cols = grid.columns, rows = grid.rows;
  type Screen = { held: Tile[]; occ: Set<string>; spent: [number, number, number] };
  const screens: Screen[] = [{ held: [], occ: new Set(), spent: [0, 0, 0] }];
  const shape = (t: Tile): [number, number] => [Math.min(spanOf(t), cols), Math.min(t.rows, rows)];
  const free = (occ: Set<string>, c: number, r: number, w: number, h: number) => {
    if (c + w > cols || r + h > rows) return false;
    for (let x = 0; x < w; x++) for (let y = 0; y < h; y++) if (occ.has(`${c + x},${r + y}`)) return false;
    return true;
  };
  const room = (sc: Screen, i: number) => !sc.held.length
    || (sc.spent[0] + costs[i][0] <= budget[0] && sc.spent[1] + costs[i][1] <= budget[1] && sc.spent[2] + tiles[i].layers.length <= MAX_SHEETS);
  const take = (sc: Screen, i: number, c: number, r: number) => {
    const t = tiles[i], [w, h] = shape(t);
    for (let x = 0; x < w; x++) for (let y = 0; y < h; y++) sc.occ.add(`${c + x},${r + y}`);
    sc.held.push(t);
    sc.spent = [sc.spent[0] + costs[i][0], sc.spent[1] + costs[i][1], sc.spent[2] + t.layers.length];
    lay.cells.set(t, [c, r]);
  };
  const rest: number[] = [];
  tiles.forEach((t, i) => {
    const at = lay.ats.get(t);
    if (at && free(screens[0].occ, at[0], at[1], ...shape(t)) && room(screens[0], i)) take(screens[0], i, at[0], at[1]);
    else rest.push(i);
  });
  for (const i of rest) {
    const [w, h] = shape(tiles[i]);
    let placed = false;
    for (const sc of screens) {
      if (!room(sc, i)) continue;
      for (let r = 0; r < rows && !placed; r++) for (let c = 0; c < cols && !placed; c++) if (free(sc.occ, c, r, w, h)) { take(sc, i, c, r); placed = true; }
      if (placed) break;
    }
    if (!placed) {
      screens.push({ held: [], occ: new Set(), spent: [0, 0, 0] });
      take(screens.at(-1)!, i, 0, 0);
    }
  }
  const at = (t: Tile) => lay.cells.get(t)!;
  return screens.map((sc) => [...sc.held].sort((a, b) => at(a)[1] - at(b)[1] || at(a)[0] - at(b)[0]));
}

/** lumilang.py `count_nodes`: widgets a node builds, its component instances written out. */
export function countNodes(node: Json, components: Obj): number {
  if (!node || typeof node !== "object" || Array.isArray(node)) return 0;
  if (node.type === "repeat") return (node.count ?? 0) * (node.children || []).reduce((s: number, c: Json) => s + countNodes(c, components), 0);
  const comp = get(components, node.type);
  let own = comp && typeof comp === "object" ? countNodes(comp.root, components) : 1;
  if ((node.type === "button" || node.type === "arc") && has(node, "text")) own += 1;
  if (node.type === "shapes") return own; // draws its children itself (UI-59)
  return own + (node.children || []).reduce((s: number, c: Json) => s + countNodes(c, components), 0);
}

const cost = (t: Tile, components: Obj) => countNodes(t.node, components) + t.layers.reduce((s, x) => s + countNodes(x.root, {}) + LAYER_WIDGETS, 0);

const dotsCost = (pages: number) => (pages > MAX_DOTS ? 1 : pages);
/** spec.py `_dots`: where this page sits among the screen's pages, a dot each; a count past MAX_DOTS (the band's rest). */
function dots(pages: number, page: number): Obj {
  if (pages > MAX_DOTS) return { justify: "center", children: [{ type: "label", class: "state", width: "fill", "text-align": "center", text: `${page + 1} / ${pages}` }] };
  const ds = Array.from({ length: pages }, (_, k) => ({ type: "box", class: k === page ? "page_dot_on" : "page_dot" }));
  return { justify: "center", gap: "1.5mm", children: ds };
}

const PAGE_KEY = "page";
/** spec.py `SHOWN`: HA's push carries a fraction no earlier one had, so it replaces a tap's local value. */
const SHOWN = `floor(${PAGE_KEY})`;
/** spec.py `_turn`: a swipe's page, written on the panel; page.show reports it, `from` the key. */
function turn(by: number, pages: number): Obj {
  const last = pages - 1, k = SHOWN;
  const to = by > 0 ? `${k} >= ${last} ? 0 : ${k} + 1` : `${k} <= 0 ? ${last} : ${k} - 1`;
  return { set: { [PAGE_KEY]: calc(to) }, emit: "page.show" };
}
/** The page `turn`'s set writes from `page`, as the panel's system layer does on a swipe (the editor's glass is that
 * layer); null for any other action. `last`: the last page, where the screen's state says it. */
export function turnedTo(act: Obj | undefined, page: number, last = 0): number | null {
  const m = /^\{floor\(page\) (>=|<=) (\d+) \? (\d+) : floor\(page\) [+-] 1\}$/.exec((act?.set?.[PAGE_KEY] ?? "").replaceAll("last", String(last)));
  if (!m) return null;
  const k = Math.floor(page);
  return m[1] === ">=" ? (k >= +m[2] ? +m[3] : k + 1) : k <= +m[2] ? +m[3] : k - 1;
}
const onPage = (k: number): string => calc(`${SHOWN} != ${k}`);
/** spec.py `_head`: the header's band over the grid: the panel's time, the page's title (each page's), or nothing. @req HA-50 */
function head(grid: Grid, lay: Lay, titles: (string | null)[], paged: boolean): Obj {
  const band: Obj = { type: "row", id: "head", width: mm(gridWidth(grid, grid.columns)), height: mm(grid.top_mm), align: "center", ...(lay.round ? { justify: "center" } : {}) };
  if (lay.header === "status") return { ...band, children: [S.STATUS] };
  if (lay.header === "title") {
    const ln: Obj = { type: "label", class: "status", width: "fill", "max-lines": 1, ...(lay.round ? { "text-align": "center" } : {}) };
    return { ...band, children: titles.map((t, k) => ({ ...ln, text: t || "", ...(paged ? { hidden: onPage(k) } : {}) })) };
  }
  return band;
}
/** spec.py `_foot`: the dots' band under the grid, the dots in it or nothing. */
function foot(grid: Grid, ds: Obj | null): Obj {
  const band: Obj = { type: "row", id: "dots", width: mm(gridWidth(grid, grid.columns)), height: mm(grid.bottom_mm) };
  if (!ds) return band;
  const { id: _i, width: _w, ...rest } = ds;
  return { ...band, align: "center", ...rest };
}
/** spec.py `_paged_dots`: the lit dot (or the count) follows the page key; they only show where the screen is. */
function pagedDots(pages: number): Obj {
  if (pages > MAX_DOTS) {
    return { justify: "center", children: Array.from({ length: pages }, (_, k) => ({ type: "label", class: "state", width: "fill", "text-align": "center", text: `${k + 1} / ${pages}`, hidden: onPage(k) })) };
  }
  return { justify: "center", gap: "1.5mm", children: Array.from({ length: pages }, (_, k) => ({ type: "box", class: pickValue(`${SHOWN} == ${k}`, "page_dot_on", "page_dot") })) };
}
const pct = (v: number) => Math.floor(v * 100 + 0.5) / 100;

// library.py `Library.inline`: the `ha_` components among `used` and the classes they name, renamed.
function classRef(v: Json, known: Set<string>): Json {
  if (typeof v === "string") return known.has(v) ? PREFIX + v : v;
  if (Array.isArray(v)) return v.map((x) => classRef(x, known));
  if (v && typeof v === "object" && (has(v, "then") || has(v, "else"))) {
    const out: Obj = {};
    for (const [k, x] of Object.entries(v)) out[k] = k === "then" || k === "else" ? classRef(x, known) : x;
    return out;
  }
  return v;
}
function rename(v: Json, known: Set<string>): Json {
  if (Array.isArray(v)) return v.map((x) => rename(x, known));
  if (v && typeof v === "object") {
    const out: Obj = {};
    for (const [k, x] of Object.entries(v)) out[k] = k === "class" ? classRef(x, known) : rename(x, known);
    return out;
  }
  return v;
}
function classNames(v: Json, out: Set<string>): void {
  if (typeof v === "string" && v.startsWith(PREFIX)) out.add(v);
  else if (Array.isArray(v)) v.forEach((x) => classNames(x, out));
  else if (v && typeof v === "object") for (const k of ["then", "else"]) if (has(v, k)) classNames(v[k], out);
}
function classesIn(v: Json, out: Set<string>): void {
  if (Array.isArray(v)) v.forEach((x) => classesIn(x, out));
  else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) (k === "class" ? classNames : classesIn)(x, out);
}
function inline(lib: Library, used: Set<string>): [Obj, Obj] {
  const names = [...used].filter((n) => n.startsWith(PREFIX)).map((n) => n.slice(PREFIX.length)).filter((n) => has(lib.components, n)).sort();
  const known = new Set(Object.keys(lib.classes));
  const components: Obj = {};
  // `example` is the library's documentation: lumilanglib leaves it out of a resolved component, the checker refuses it.
  for (const n of [...new Set(names)]) components[PREFIX + n] = rename(Object.fromEntries(Object.entries(lib.components[n]).filter(([k]) => k !== "example")), known);
  // The library's rows leave their text at a taller cell's top.
  for (const c of Object.values(components) as Obj[]) if (c.root.type === "row") for (const part of c.root.children ?? []) if (part.type === "col" && !has(part, "justify")) part.justify = "center";
  const reached = new Set<string>();
  Object.values(components).forEach((c) => classesIn(c, reached));
  const classes: Obj = {};
  for (const c of [...reached].sort()) classes[c] = lib.classes[c.slice(PREFIX.length)];
  return [components, classes];
}

function asMdi(doc: Obj): Obj {
  const classes = doc.classes || {};
  for (const name of ["glyph", "lit"]) {
    if (has(classes, name) && has(classes[name], "color")) classes[name] = { ...classes[name], tint: classes[name].color };
  }
  const walk = (v: Json): Json => {
    if (Array.isArray(v)) return v.map(walk);
    if (!v || typeof v !== "object") return v;
    if (v.type === "label" && Array.isArray(v.class) && v.class.includes("glyph") && has(v, "text")) {
      const rest: Obj = {};
      for (const [k, x] of Object.entries(v)) if (k !== "type" && k !== "text") rest[k] = x;
      const lone = loneKey(v.text);
      return { ...rest, type: "image", src: lone ? { $: lone } : v.text, alt: "icon" };
    }
    const out: Obj = {};
    for (const [k, x] of Object.entries(v)) out[k] = walk(x);
    return out;
  };
  return walk(doc);
}

/** spec.py `Lay`: each split page's first tile (as tall as the page), a sections page's tile's heading, a bedside page's
 * measures and the line under each of its keys. */
interface Lay {
  leads: Set<Tile>; heads: Map<Tile, string>; names: Record<string, string>; bed: Bed | null; captions: Map<Tile, Json>;
  /** A grid page's tile: the cell it asks for, and the cell it got (spec.py `_cells`). */
  ats: Map<Tile, [number, number]>; cells: Map<Tile, [number, number]>;
  /** A filled page's tile: the columns and rows it grew to; a filled screen's first tile: the screen's grid. */
  grown: Map<Tile, [number, number]>; filled: Map<Tile, Grid>;
  header: Header; round: boolean;
}
const NO_LAY: Lay = { leads: new Set(), heads: new Map(), names: {}, bed: null, captions: new Map(), ats: new Map(), cells: new Map(), grown: new Map(), filled: new Map(), header: "status", round: false };

/** spec.py's bedside page (HA-47): a screen's keys, their diameter, the time's shape and what it reads. */
const FILLS = S.FILLS as Layout[], KEYS = S.KEYS as string[], READS = S.READS as string[];
const { BEDSIDE_KEYS, CLOCK_ASPECT, PAIR_ASPECT } = S as Record<string, number>;
const KEY_MM = S.KEY_MM as [number, number];
/** spec.py `Bed`: a bedside page on one glass, in millimetres. */
interface Bed { width: number; height: number; key: number; keys: number; caption: number }
function bedOf(d: Display, g: Grid): Bed {
  const [width, height] = mmOf(d).map((v) => v - 2 * g.pad_mm);
  const key = Math.max(KEY_MM[0], Math.min(KEY_MM[1], (width - 2 * GAP) / BEDSIDE_KEYS, height * 0.3));
  const keys = Math.max(1, Math.min(BEDSIDE_KEYS, Math.floor((width + GAP) / (key + GAP))));
  const caption = d.shape === "round" ? 0 : Math.ceil(((14 * 1.25) / d.dpi) * 25.4 * 10) / 10 + 1; // its line, and the 1 mm above it
  return { width, height, key, keys, caption };
}
/** spec.py `Bed.clock`: the time as large as the room above the keys holds it, in one row or the hours over the minutes. */
function clock(bed: Bed, keyed: boolean): Obj[] {
  const room = bed.height - (keyed ? bed.key + bed.caption + GAP : 0);
  const one = Math.min(bed.width / CLOCK_ASPECT, room), two = Math.min(bed.width / PAIR_ASPECT, (room - GAP) / 2);
  if (two > one) return [S.HOURS, S.MINUTES].map((g) => ({ ...g, width: mm(two * PAIR_ASPECT), height: mm(two) }));
  return [{ ...S.CLOCK, width: mm(one * CLOCK_ASPECT), height: mm(one) }];
}
/** spec.py `_round_key`: a bedside page's tile as a round key, and the line under it. */
function roundKey(t: Obj, tid: string, bed: Bed, ctx: Context, titles: (string | null)[], touch: boolean, mdi: boolean, dpi: number): [Tile, Json] {
  const width = bed.width / bed.keys;
  const built = { ...buildTile({ ...t, size: "1x1" }, tid, plain(1, width, 0), ctx, titles, touch, mdi, dpi, 99, new Set(), 0, true) };
  const form = get(ROUNDS, built.node.type);
  if (form) {
    const { height: _h, lines: _l, ...rest } = built.node;
    built.node = { ...rest, type: form };
  }
  const kind: string = t.tile || defaultKind(String(t.entity ?? "").split(".")[0]);
  return [built, READS.includes(get(ALIASES, kind, kind)!) ? read(`${tid}.txt`) : built.node.name ?? ""];
}
/** spec.py `_bedside`: a bedside screen, the panel's own time over its keys. @req HA-47 */
function bedside(tiles: Tile[], lay: Lay, gridId: string): Obj {
  const bed = lay.bed!;
  const kids = clock(bed, tiles.length > 0);
  const cells = tiles.map((t) => {
    const line = { type: "label", class: "state", width: "fill", "text-align": "center", "max-lines": 1 };
    const caption = bed.caption ? [{ ...line, "text-overflow": "ellipsis", text: lay.captions.get(t) }] : [];
    return { type: "col", width: "fill", align: "center", gap: "1mm", children: [t.node, ...caption] };
  });
  if (cells.length) kids.push({ type: "row", width: "fill", children: cells });
  return { type: "col", id: gridId, width: "fill", height: "fill", align: "center", justify: "center", gap: mm(GAP), children: kids };
}
/** spec.py `_bedded`: a document with a bedside screen, the globals its time reads and its segments' and keys' classes. */
function bedded(doc: Obj, bed: Bed): Obj {
  const key = { width: mm(bed.key), height: mm(bed.key), "border-radius": mm(bed.key / 2) };
  return { ...doc, classes: { ...doc.classes, ...S.SEG_CLASSES, round_key: key }, globals: { ...S.CLOCK_GLOBALS } };
}
/** spec.py's: a heading's line (mm), what a sections screen keeps back, a panel grid's most rows (lumilang/SPEC.md). */
const { SECTION_H, HEAD_RESERVE, GRID_ROWS } = S as Record<string, number>;
/** spec.py `SECTIONS`: a sections page's groups, by entity domain; the rest is `other`. */
const SECTIONS = S.SECTIONS as Record<string, string>;
/** spec.py `_heading`: a section's heading, a caption line across the grid. */
const heading = (text: string, columns: number): Obj => ({ type: "label", class: "state", height: mm(SECTION_H), text, ...(columns > 1 ? { span: columns } : {}) });
/** spec.py `_starts`: the tiles of a sections page that begin a group on it. */
function starts(tiles: Tile[], heads: Map<Tile, string>): Set<Tile> {
  const out = new Set<Tile>();
  let before: string | undefined;
  for (const t of tiles) {
    const head = heads.get(t);
    if (head !== undefined && head !== before) out.add(t);
    before = head;
  }
  return out;
}
/** spec.py `_order`: a page's tiles as the panel lays them. */
function order(tiles: Tile[], kind: Layout, grid: Grid, lay: Lay): Tile[] {
  if (kind === "carousel" || kind === "grid" || grid.focus) return tiles;
  if (tiles.length && lay.leads.has(tiles[0])) return [tiles[0], ...dense(tiles.slice(1), beside(grid).columns)];
  if (kind === "sections") {
    const runs: Tile[][] = [];
    for (const t of tiles) {
      if (!runs.length || lay.heads.get(t) !== lay.heads.get(runs.at(-1)!.at(-1)!)) runs.push([]);
      runs.at(-1)!.push(t);
    }
    return runs.flatMap((run) => dense(run, grid.columns));
  }
  return dense(tiles, grid.columns);
}
/** spec.py `_grouped`: a sections page's tiles group by group; a group's first tile carries its heading's cost. */
function grouped(tiles: Tile[], costs: [number, number][], heads: Map<Tile, string>, names: Record<string, string>, columns: number): [Tile[], [number, number][]] {
  const ranks = new Map<string, number>();
  for (const t of tiles) if (!ranks.has(heads.get(t)!)) ranks.set(heads.get(t)!, ranks.size);
  const idx = tiles.map((_, i) => i).sort((a, b) => ranks.get(heads.get(tiles[a])!)! - ranks.get(heads.get(tiles[b])!)! || a - b);
  const out = idx.map((i) => tiles[i]);
  const firsts = starts(out, heads);
  return [out, idx.map((i): [number, number] => {
    const t = tiles[i];
    return firsts.has(t) ? [costs[i][0] + 1, costs[i][1] + poolOf(heading(names[heads.get(t)!], columns), {}) + 64] : costs[i];
  })];
}

/** spec.py `_focus_w`: a focus page's tile, the glass's width less a pixel; a round face's, its inscribed square four
 * pixels short each way (as tall), so no corner leaves the disc. */
const focusW = (grid: Grid, lay: Lay) => mm(gridWidth(grid, grid.columns) - (lay.round ? 4 : 1) * grid.px_mm);

/** spec.py `_content`: a page's tiles as the glass lays them. */
function content(tiles: Tile[], grid: Grid, kind: Layout, empty: string, gridId = "grid", lay: Lay = NO_LAY): Obj[] {
  if (kind === "bedside") return [bedside(tiles, lay, gridId)];
  const width = mm(gridWidth(grid, grid.columns));
  if (tiles.length && lay.leads.has(tiles[0])) {
    const { span: _, ...node } = tiles[0].node, rest = tiles.slice(1);
    const kids: Obj[] = [{ ...node, width: mm(gridWidth(grid, leadOf(grid))), height: "fill" }];
    if (rest.length) kids.push({ type: "row", width: "fill", height: "fill", columns: beside(grid).columns, gap: mm(GAP), scroll: "y", children: rest.map((t) => t.node) });
    return [{ type: "row", id: gridId, width, height: "fill", gap: mm(GAP), children: kids }];
  }
  if (grid.focus && tiles.length) return tiles.map((t) => ({ ...t.node, width: focusW(grid, lay), ...(lay.round ? { height: mm(grid.room_mm - 4 * grid.px_mm) } : {}) }));
  if (kind === "carousel" && tiles.length) {
    // One strip, a snap to each tile: a card is as wide as its cells, so `100%` (the strip) never sizes it.
    // No taller than the strip less its scrollbar's lane (spec.py): a card the room's height overflows it.
    const high = grid.room_mm - SCROLL_LANE;
    const cards = tiles.map((t) => { const { span: _, ...node } = t.node; return { ...node, width: mm(gridWidth(grid, spanOf(t))), height: mm(Math.min(gridTall(grid, t.rows), high)) }; });
    return [{ type: "row", id: gridId, width, height: "fill", align: "center", gap: mm(GAP), scroll: "x", "scroll-snap": "child", children: cards }];
  }
  if (kind === "grid" && tiles.length) {
    // Each tile's centre at its cell's, in % of the grid's box: a tile spans rows as well as columns. @req HA-50
    grid = lay.filled.get(tiles[0]) ?? grid;
    const wide = gridWidth(grid, grid.columns), high = grid.room_mm;
    const kids = tiles.map((t) => {
      const [col, row] = lay.cells.get(t)!, [columns, rows] = lay.grown.get(t) ?? [spanOf(t), t.rows];
      const w = gridWidth(grid, columns), h = gridTall(grid, rows);
      const x = col * (grid.column_mm + GAP) + w / 2, y = row * (grid.row_mm + GAP) + h / 2;
      const { span: _, ...node } = t.node;
      return { ...node, width: mm(w - grid.px_mm), height: mm(h - grid.px_mm), at: [pct((x / wide) * 100), pct((y / high) * 100)] };
    });
    return [{ type: "box", id: gridId, width, height: "fill", children: kids }];
  }
  if (tiles.length) {
    const begins = kind === "sections" ? starts(tiles, lay.heads) : new Set<Tile>();
    const children = tiles.flatMap((t) => (begins.has(t) ? [heading(lay.names[lay.heads.get(t)!], grid.columns), t.node] : [t.node]));
    return [{ type: "row", id: gridId, width, height: "fill", columns: grid.columns, gap: mm(GAP), scroll: "y", children }];
  }
  // As tall as a page of tiles, so that the dots' band stays at the glass's foot.
  const note = { type: "label", class: "state", width: "fill", "text-align": "center", "max-lines": 6, text: empty };
  return [{ type: "col", class: "state", width: "fill", height: "fill", children: [note] }];
}

/** spec.py `_filled`: a filled screen's grid, its tiles grown right, then down, over the cells left free. */
function fillScreen(tiles: Tile[], grid: Grid, lay: Lay): void {
  const boxes = grow(tiles.map((t) => [...lay.cells.get(t)!, Math.min(spanOf(t), grid.columns), Math.min(t.rows, grid.rows)]), grid.columns);
  tiles.forEach((t, k) => lay.grown.set(t, [boxes.tiles[k][2], boxes.tiles[k][3]]));
  lay.filled.set(tiles[0], { ...grid, rows: boxes.rows, row_mm: (grid.room_mm - GAP * (boxes.rows - 1)) / boxes.rows });
}

/** spec.py `_seat_mm`: a placed tile's width and height on the glass, as `content` draws it. */
function seatMm(t: Tile, kind: Layout, grid: Grid, lay: Lay, screen: Tile[]): [number, number] {
  if (lay.leads.has(t)) return [gridWidth(grid, leadOf(grid) || 1), grid.room_mm];
  if (grid.focus) return [gridWidth(grid, grid.columns), grid.room_mm];
  if (kind === "grid") grid = lay.filled.get(screen[0]) ?? grid;
  const [columns, rows] = lay.grown.get(t) ?? [Math.min(spanOf(t), grid.columns), t.rows];
  const high = gridTall(grid, rows);
  return [gridWidth(grid, columns), kind === "carousel" ? Math.min(high, grid.room_mm - SCROLL_LANE) : high];
}

/** spec.py `_shell`: the document around a screen's nodes; `banded`: the header's band, the content, the dots' band. */
function shell(docId: string, children: Obj[], tiles: Tile[], grid: Grid, touch: boolean, dotted: boolean, swipe: boolean | Obj, looksWhile: boolean, lib: [Obj, Obj], banded = true): Obj {
  const used = new Set(tiles.map((t) => t.node.type));
  const inset = banded ? { align: "center", gap: 0 } : { padding: mm(grid.pad_mm), gap: mm(GAP) };
  const doc: Obj = {
    lumilang: 1,
    id: docId,
    classes: { ...(looksWhile ? WHILE_CLASSES : CLASSES), title: { font: "title", color: "fg" }, status: { ...S.HEADER_CLASS.status, font: grid.head }, ...(dotted ? S.PAGE_DOTS : {}), ...((D.tiles.CHART_COMPONENTS as string[]).some((name) => used.has(name)) ? D.tiles.CHART_CLASSES : {}) },
    root: { type: "col", width: "fill", height: "fill", ...inset, style: { "background-color": "bg" }, children },
  };
  const own: Obj = {};
  for (const [k, v] of Object.entries(COMPONENTS)) if (used.has(k)) own[k] = grid.focus ? stacked(v, grid.column_mm >= FOCUS_W) : v;
  const shown = pictured(own, tiles.map((t) => t.node));
  const components: Obj = { ...(looksWhile ? waited(shown) as Obj : shown), ...lib[0] };
  Object.assign(doc.classes, lib[1]);
  if (Object.keys(components).length) doc.components = touch ? components : still(components);
  const layers = tiles.flatMap((t) => t.layers);
  if (layers.length) doc.layers = layers;
  if (swipe) doc.on = { swipe: typeof swipe === "object" ? swipe : { left: { emit: "page.next" }, right: { emit: "page.prev" } } };
  return doc;
}
/** spec.py `_timed`: a document whose header shows the panel's time, with the globals it reads. */
const timed = (doc: Obj, lay: Lay): Obj => (lay.header === "status" ? { ...doc, globals: { ...S.CLOCK_GLOBALS } } : doc);

const GROUND = ["background-color", "gradient-to", "gradient-via", "gradient-via-at", "gradient-direction", "gradient-shape"];
const FRAME = ["border-radius", "border-width", "opacity", "background-opacity", "fill-pattern"];
const INKS: Record<string, string> = { accent: "on-accent", "accent-container": "on-accent-container", bg: "fg", "surface-1": "fg", "surface-2": "fg", "surface-3": "fg" };
/** spec.py `_ink`: the colour of a text read on every colour of a ground, null where no one colour is. */
function ink(ground: Obj): string | null {
  const inks = new Set<string | null>();
  for (const k of ["background-color", "gradient-to", "gradient-via"]) {
    if (!(k in ground)) continue;
    const value = String(ground[k]), picked = value.includes("{") ? [...value.matchAll(/([=!]= ?)?'([^']*)'/g)].filter((m) => !m[1]).map((m) => m[2]) : [value];
    for (const colour of picked.length ? picked : [""]) {
      if (/^#[0-9a-fA-F]{6}$/.test(colour)) {
        const [r, g, b] = [1, 3, 5].map((i) => (parseInt(colour.slice(i, i + 2), 16) / 255) ** 2.2);
        inks.add(0.2126 * r + 0.7152 * g + 0.0722 * b > 0.2 ? "#000000" : "#ffffff");
      } else inks.add(INKS[colour] ?? null);
    }
  }
  return inks.size === 1 ? [...inks][0] : null;
}
/** spec.py `_grounded`: a page that is one drawing with a ground of its own: the drawing without it, and the ground for the whole glass.  @req HA-270 */
function grounded(c: Obj[], lay: Lay): [Obj[], Obj | null] {
  const kids = c.length === 1 ? c[0].children : null;
  const drawn = Array.isArray(kids) && kids.length === 1 && kids[0].height === "fill" ? kids[0] : null, look = drawn?.style, colour = look?.["background-color"];
  if (typeof colour !== "string" || FRAME.some((k) => k in look)) return [c, null];
  const ground = Object.fromEntries(GROUND.filter((k) => k in look).map((k) => [k, look[k]]));
  if (lay.header !== "none" && ink(ground) === null) return [c, null];
  const style = Object.fromEntries(Object.entries(look).filter(([k]) => !GROUND.includes(k)));
  return [[{ ...c[0], children: [{ ...drawn, style }] }], ground];
}

function documentOf(docId: string, title: string | null, tiles: Tile[], grid: Grid, kind: Layout, pages: number, empty: string, touch: boolean, page: number | null, looksWhile: boolean, lib: [Obj, Obj], lay: Lay = NO_LAY): Obj {
  let c = content(tiles, grid, kind, empty, "grid", lay), ground: Obj | null = null;
  const dotted = page !== null && pages > 1;
  const swipe = pages > 1 && touch; // a carousel's too: its strip's drag starts inside the glass
  if (kind === "bedside") return shell(docId, c, tiles, grid, touch, false, swipe, looksWhile, lib, false);
  if (grid.focus && pages === 1) [c, ground] = grounded(c, lay);
  const children = [head(grid, lay, [title], false), ...c, foot(grid, dotted ? dots(pages, page!) : null)];
  const doc = shell(docId, children, tiles, grid, touch, dotted, swipe, looksWhile, lib);
  if (ground) {
    doc.root.style = ground;
    if (lay.header !== "none") doc.classes.status.color = ink(ground);
  }
  return timed(doc, lay);
}

/** spec.py `_paged_document`: every page in one document, the page shown a local state key. */
function pagedDocument(docId: string, pages: [string | null, Tile[], Layout][], grids: Record<Layout, Grid>, grid: Grid, empty: string, touch: boolean, strip: number, looksWhile: boolean, lib: [Obj, Obj], lay: Lay = NO_LAY): Obj {
  const n = pages.length;
  const bare = pages.some(([, , k]) => k === "bedside"); // a bedside screen is the glass's alone: no bands
  const children: Obj[] = bare ? [] : [head(grid, lay, pages.map(([t]) => t), true)];
  pages.forEach(([, tiles, kind], k) => {
    let c = content(tiles, grid.focus ? grid : grids[kind], kind, empty, `grid${k}`, lay);
    if (grid.focus) c = [{ type: "col", width: focusW(grid, lay), height: "fill", children: c }];
    children.push({ ...c[0], hidden: onPage(k) });
  });
  const dotted = Boolean(strip) && !bare;
  if (!bare) children.push(foot(grid, dotted ? pagedDots(n) : null));
  const tiles = pages.flatMap(([, ts]) => ts);
  const doc = shell(docId, children, tiles, grid, touch, dotted, touch && { left: turn(1, n), right: turn(-1, n) }, looksWhile, lib, !bare);
  return bare ? doc : timed(doc, lay);
}

/** spec.py `_outlined`: the document's icons as outlines where the panel's bitmap is no match. @req HA-280 */
function withOutlines(doc: Obj, spec: Obj, d: Display, ctx: Context): Obj {
  if (!ctx.outlines) return doc;
  const near: Record<string, string> = {};
  for (const p of pagesOf(spec)) for (const t of p.tiles) if (has(t, "entity")) {
    const e = entityOf(ctx, t.entity), icon = t.icon || e.icon;
    near[mdiName(icon)] = pickMdi(icon, e.entity_id.split(".")[0], e.device_class).slice(4);
  }
  return outlined(doc, ctx.outlines, d.dpi, d.nodes > 100, near);
}

/** spec.py `_all_pages`: every page in one document, or null and why the panel can't hold them. */
function allPages(docId: string, pages: [string | null, Tile[], Layout][], grids: Record<Layout, Grid>, d: Display, empty: string, strip: number, looksWhile: boolean, lib: [Obj, Obj], lay: Lay): [Obj | null, string | null] {
  const focus = new Set(pages.map(([, , k]) => grids[k].focus));
  if (focus.size > 1) return [null, "focus pages beside others"];
  const sheets = pages.reduce((s, [, ts]) => s + ts.reduce((a, t) => a + t.layers.length, 0), 0);
  if (sheets > MAX_SHEETS) return [null, `${sheets} sheets across the pages; a document takes ${MAX_SHEETS}`];
  const grid = grids[[...focus][0] ? "focus" : "grid"];
  const doc = pagedDocument(docId, pages, grids, grid, empty, d.touch, strip, looksWhile, lib, lay);
  const comps = doc.components || {};
  const nodes = countNodes(doc.root, comps) + (doc.layers || []).reduce((s: number, x: Obj) => s + countNodes(x.root, comps) + LAYER_WIDGETS, 0);
  if (nodes > d.nodes) return [null, `every page together is ${nodes} widgets; this panel takes ${d.nodes}`];
  const pool = poolOf(doc.root, comps) + (doc.layers || []).reduce((s: number, x: Obj) => s + poolOf(x.root, comps) + 3 * 416, 0);
  if (pool > POOL_BYTES) return [null, `every page together charges ${pool} B of the panel's widget pool; it has ${POOL_BYTES}`];
  const values = treeValues(doc), most = d.nodes > 100 ? 1600 : 800;
  if (values > most) return [null, `every page together is ${values} values to hold parsed; the panel keeps ${most}`];
  return [doc, null];
}

/** spec.py `POOL_BYTES`, `NODE_BYTES`, `_pool` and `_values`: what a document of every page costs the panel. */
const POOL_BYTES = 84800;
const CHROME_BYTES = 640;
const NODE_BYTES: Record<string, number> = { spacer: 384, row: 416, col: 416, box: 416, shapes: 416, label: 512, button: 640, bar: 704, arc: 736, toggle: 800, slider: 804, scale: 896 };
export function poolOf(node: Json, components: Obj): number {
  if (!node || typeof node !== "object" || Array.isArray(node)) return 0;
  if (node.type === "repeat") return (node.count ?? 0) * (node.children || []).reduce((s: number, k: Json) => s + poolOf(k, components), 0);
  const comp = get(components, node.type);
  let own: number;
  if (comp && typeof comp === "object") own = poolOf(comp.root, components);
  else {
    const text = node.text, kind = node.type;
    own = NODE_BYTES[kind] ?? 804;
    const line = text === undefined || text === null ? 0 : typeof text === "string" ? new TextEncoder().encode(text).length + 1 : 64;
    own += kind === "label" ? line : (kind === "button" || kind === "arc") && text !== undefined && text !== null ? 512 + line : 0;
  }
  const kids: Json[] = node.type === "shapes" ? [] : node.children || []; // a group draws its own (UI-59)
  return own + (has(node, "columns") ? 64 * kids.length : 0) + kids.reduce((s: number, k: Json) => s + poolOf(k, components), 0);
}
/** spec.py `_pool_cost`: the pool a tile charges the panel, its sheets included. */
const poolCost = (t: Tile, components: Obj): number => poolOf(t.node, components) + t.layers.reduce((s: number, x: Obj) => s + poolOf(x.root, components) + 3 * 416, 0);
const treeValues = (v: Json): number => (Array.isArray(v) ? 1 + v.reduce((s: number, x: Json) => s + treeValues(x), 0) : v && typeof v === "object" ? 1 + Object.values(v).reduce((s: number, x) => s + treeValues(x as Json), 0) : 1);

/** A compiled screen: spec.py `compile_spec`'s, plus each binding's `evaluate` for the templates. */
export interface Screen {
  document: Obj;
  bindings: Obj;
  evaluate: Record<string, Evaluate>;
  state: Obj;
  pages: number;
  page: number;
  starts: number[];
  dots: number | null;
  titles: (string | null)[];
  /** A page has a title, so the grid has air for it (spec.py `titled`, HA-212). */
  titled: boolean;
  /** Each compiled page's layout, where any is not the glass's own. */
  layouts?: Layout[];
  /** The rows of each filled screen, by its number. */
  filled?: Record<number, number>;
  /** Every page in the one document, turned by the page key on the glass; else why not (more than one page). */
  local?: boolean;
  why?: string;
  /** `lead`: a split page's first tile; `section`: a tile that begins a sections page's group. */
  placed: { index: number; span: number; rows: number; size: string | null; short?: boolean; fitted?: string | null; lead?: boolean; drawn?: { rows: number; span: number }; too_big?: "scroll" | "cut"; section?: boolean; seat?: [number, number]; col?: number; row?: number }[][];
}

// spec.py _part: as written on the first screen, `Title (2)` from the second; an untitled page's screens are numbered.
const partTitle = (title: string | null, part: number) => (!title ? String(part) : part === 1 ? title : `${title} (${part})`);
export const pagesOf = (spec: Obj): Obj[] => spec.pages ?? [{ title: spec.title, tiles: spec.tiles ?? [] }];

export function compileSpec(spec: Obj, d: Display, ctx: Context, theme: string | null = null, page = 0, colours: Obj | null = null, style: string | null = null, mode: string | null = null, titled = false, given?: (string | null)[]): Screen {
  const drawn: string = spec.look || style || styles.STANDARD;
  const hdr: Header = spec.header || HEADERS[0];
  titled = titled || pagesOf(spec).some((p) => !!p.title);
  const base = gridOf(d, hdr, titled);
  const grids: Record<Layout, Grid> = { grid: base, scroll: base, carousel: base, focus: focused(base), hero: base, list: listed(base), split: base, sections: base, bedside: focused(base), flow: base };
  const mdi = mdiCapable(d.caps);
  const budget = d.nodes - CHROME[hdr] - (drawn === styles.GLASS && !isPaper(d) ? styles.BACKDROP_NODES : 0);
  const room = base.room_mm;
  const typed = pagesOf(spec).map((p) => p.title ?? null);
  const titles = given ? [...given] : [...typed];
  const lib = ctx.library !== null && D.library.CAPS.every((c) => d.caps.has(c)) && d.touch ? ctx.library : null;
  const components: Obj = { ...COMPONENTS };
  if (lib) for (const [k, c] of Object.entries(lib.components)) components[PREFIX + k] = c;
  const libParams = new Set<string>(lib ? Object.keys(lib.components.tile?.params || {}) : []);
  let n = 0;
  const index = new Map<Tile, number>();
  const built: [string | null, Tile[], [number, number][], Layout][] = [];
  const bed = bedOf(d, base);
  const drawnLeast = new Map<Tile, { rows: number; span: number }>(), tooBig = new Map<Tile, "scroll" | "cut">();
  const lay: Lay = { leads: new Set(), heads: new Map(), names: {}, bed, captions: new Map(), ats: new Map(), cells: new Map(), grown: new Map(), filled: new Map(), header: hdr, round: d.shape === "round" };
  for (const [pi, p] of pagesOf(spec).entries()) {
    const picked = pickLayout(p.layout || spec.layout, base, d)[0], kind = picked === "grid" && lone(pagesOf(spec) as { tiles: unknown[] }[]) ? "focus" : picked;
    const grid = grids[kind];
    let ts: Tile[] = [], costs: [number, number][] = [];
    // spec.py: a split page's first tile is 2x2 on its half where that is two columns or more, else a 1x1 in its one.
    const cells = p.tiles.map((t: Obj, k: number) => {
      const lead = kind === "split" && k === 0;
      const big = kind === "hero" && k === 0 ? grid.columns : lead && leadOf(grid) > 1 ? leadOf(grid) : 0;
      const own = kind === "split" && k ? beside(grid) : lead ? { ...grid, columns: 1 } : grid;
      return { lead, big, own, asked: lead && !big ? { ...t, size: "1x1" } : t };
    });
    const first = n;
    const build = (k: number, name?: string): Tile => {
      const { big, own, asked } = cells[k];
      return buildTile(name ? { ...asked, name } : asked, `t${first + k}`, own, ctx, titles, d.touch, mdi, d.dpi, base.rows, libParams, big, false, base.room_mm);
    };
    const made = kind === "bedside" ? [] : cells.map((_: unknown, k: number) => build(k));
    if (made.length) { // a cut name is shown as the entity's own, the device's once as the page's title  @req HA-211
      const [chosen, named] = ownNames(p.tiles, made, ctx, titles[pi], hdr);
      titles[pi] = named;
      for (const [k, name] of chosen) made[k] = build(k, name);
    }
    for (const [k, t] of p.tiles.entries()) {
      const { lead, own } = cells[k];
      let caption: Json = null, tl: Tile;
      if (kind === "bedside") [tl, caption] = roundKey(t, `t${n}`, bed, ctx, titles, d.touch, mdi, d.dpi);
      else tl = made[k];
      if (!d.touch) tl = readOnly(tl);
      if (isCamera(tl)) tl = { ...tl }; // settled once it is placed: the remembered tile stays as built
      if (t.tile === "lumilang") {
        const [need, span, cut] = drawnCells(t.node, own, d.dpi);
        tl = { ...tl }; // the built tile is remembered: never changed
        if (kind !== "bedside") { // the editor compiles no card
          tl.rows = Math.max(tl.rows, need); // never cut  @req HA-171
          drawnLeast.set(tl, { rows: need, span });
          if (cut) {
            const how = d.touch && need > own.rows ? "scroll" : "cut";
            tooBig.set(tl, how);
            if (how === "scroll") tl.node = scrolled(tl.node, drawnSize(t.node, d.dpi)[1]);
          }
        }
        if (!SCROLLING.includes(kind)) tl.rows = Math.min(tl.rows, own.rows); // @req HA-160
      }
      if (kind === "bedside") lay.captions.set(tl, caption);
      if (lead) lay.leads.add(tl);
      if (kind === "grid" && Array.isArray(t.at)) lay.ats.set(tl, [t.at[0], t.at[1]]);
      if (kind === "sections") {
        const group = get(SECTIONS, String(t.entity ?? "").split(".")[0], "other")!;
        lay.heads.set(tl, group);
        lay.names[group] = ctx.texts[`section_${group}`] || D.tiles.TEXTS[`section_${group}`];
      }
      index.set(tl, n);
      n += 1;
      const c = grid.focus ? 1 : cost(tl, components);
      if (c > budget) throw new SpecError(`tile ${t.entity || t.tile} alone needs ${c} widgets; this panel takes ${budget}`);
      ts.push(tl);
      costs.push([c, grid.focus ? 0 : poolCost(tl, components)]);
    }
    if (kind === "sections") [ts, costs] = grouped(ts, costs, lay.heads, lay.names, grid.columns);
    built.push([titles[pi], ts, costs, kind]);
  }
  if (!given && hdr === "title" && titles.some((t) => t) && (!titled || titles.some((t, k) => t !== typed[k]))) return compileSpec(spec, d, ctx, theme, page, colours, style, mode, true, titles); // spec.py: a second pass that knows every page's title
  // A scrolling page is cut by the node budget alone: what the glass shows at once does not bound it.
  const paginateAll = (r: number, bud: number): [[string | null, Tile[], Layout][], Map<number, number>] => {
    const out: [string | null, Tile[], Layout][] = [];
    const starts = new Map<number, number>();
    built.forEach(([title, ts, costs, kind], k) => {
      starts.set(k + 1, out.length);
      const scrolls = SCROLLING.includes(kind);
      const pool = POOL_BYTES - (d.nodes - bud) * CHROME_BYTES; // the widgets kept back for the chrome and the dots, at a button's price each
      // A sections screen that starts inside a group repeats its heading: kept back; its order is kept.
      const keep = kind === "sections" ? [1, HEAD_RESERVE] : [0, 0];
      // A bedside page: its keys, a screen's worth at a time, each screen with the time.
      const most: [number, number] = [(kind === "focus" ? 1 : bud) - keep[0], pool - keep[1]];
      let parts = kind === "bedside" ? Array.from({ length: Math.ceil(ts.length / bed.keys) }, (_, j) => ts.slice(j * bed.keys, (j + 1) * bed.keys))
        : kind === "grid" ? cells(ts, costs, grids[kind], most, lay) // each tile in a cell: the one it asks for, else the first free
        : paginate(ts, costs, grids[kind], scrolls ? Infinity : r, most, d.touch && kind !== "sections", kind, lay);
      if (!parts.length) parts = [[]];
      parts.forEach((chunk, j) => out.push([parts.length > 1 ? partTitle(title, j + 1) : title, chunk, kind]));
    });
    return [out, starts];
  };
  let [pages, first] = paginateAll(room, budget);
  let strip = 0;
  if (pages.length > 1 && d.touch && pages.some(([, , k]) => k !== "bedside")) {
    // The dots sit in their own band, but cost nodes; more pages can mean more dots, so settle it.
    const most = Math.max(0, ...built.filter(([, , , k]) => k !== "bedside").flatMap(([, , costs]) => costs.map(([c]) => c)));
    let reserve = 0, need: number;
    while ((need = dotsCost(pages.length)) > reserve && most <= budget - need) {
      reserve = need;
      strip = base.bottom_mm;
      [pages, first] = paginateAll(room, budget - reserve);
    }
    if (reserve < dotsCost(pages.length)) {
      [pages, first] = paginateAll(room, budget);
      strip = 0;
    }
  }
  page = Math.max(0, Math.min(page, pages.length - 1));
  const [title, , kind] = pages[page];
  const grid = grids[kind];
  for (const [, ts] of built) for (const t of ts) if (t.goto !== null && d.touch && !first.has(t.goto)) throw new SpecError(`a page tile shows page ${t.goto}; the spec has ${first.size}`);
  const fills = new Set(pagesOf(spec).flatMap((p, k) => (p.fill && built[k][3] === "grid" ? built[k][1] : [])));
  for (const [, ts] of pages) if (ts.length && fills.has(ts[0])) fillScreen(ts, grids.grid, lay);
  for (const [, ts, k] of pages) if (k !== "bedside") for (const t of ts) settleCamera(t, ...seatMm(t, k, grids[k], lay, ts), mmOf(d), d.dpi);
  const docId = `ha_${slug(spec.title || pages[0][0])}`;
  const empty = spec.empty || ctx.texts.empty;
  const looksWhile = d.caps.has(WHILE_CAP);
  const inl = (ts: Tile[]): [Obj, Obj] => (lib ? inline(lib, new Set(ts.map((t) => t.node.type as string).filter((x) => x.startsWith(PREFIX)))) : [{}, {}]);
  const laid: [string | null, Tile[], Layout][] = pages.map(([t, ts, k]) => [t, order(ts, k, grids[k], lay), k]);
  let shown = laid.flatMap(([, ts]) => ts);
  apart(shown);
  let document: Obj | null = null, why: string | null = null;
  if (pages.length > 1) [document, why] = allPages(docId, laid, grids, d, empty, strip, looksWhile, inl(shown), lay);
  if (document && ctx.outlines && Object.keys(ctx.outlines).length) { // an outline is more values than the image it stands for
    const copy = JSON.parse(JSON.stringify(document));
    const values = treeValues(withOutlines(mdi ? asMdi(copy) : copy, spec, d, ctx)), most = d.nodes > 100 ? 1600 : 800;
    if (values > most) [document, why] = [null, `every page together is ${values} values to hold parsed; the panel keeps ${most}`];
  }
  if (document === null) {
    shown = laid[page][1];
    document = documentOf(docId + (pages.length > 1 ? `_${page + 1}` : ""), title, shown, grid, kind, pages.length, empty, d.touch, strip ? page : null, looksWhile, inl(shown), lay);
  }
  if ((why === null && pages.length > 1 ? laid : [laid[page]]).some(([, , k]) => k === "bedside")) document = bedded(document, bed);
  else if (shown.some((t) => t.node.type === "clock")) document = { ...document, globals: { ...S.CLOCK_GLOBALS } }; // its time is the panel's
  document = styles.apply(marked(document, ctx.texts.decimal), drawn, mode || colours?.mode || "dark", looksWhile, isPaper(d), d.caps.has(styles.SOFT_CAP));
  if (mdi) document = asMdi(document);
  document = withOutlines(document, spec, d, ctx);
  // A look's colours are a whole derived theme (styles.py): worn as a custom theme is, never as HA's own.
  document = looks.apply(document, drawn !== styles.STANDARD ? "panel" : spec.theme || theme || looks.DEFAULT_THEME, colours);
  const bindings: Obj = {}, evaluate: Record<string, Evaluate> = {};
  const state: Obj = why === null && pages.length > 1 ? { [PAGE_KEY]: page } : {};
  for (const t of shown) {
    Object.assign(bindings, t.bindings);
    Object.assign(state, t.state);
    Object.assign(evaluate, t.evaluate);
  }
  return {
    document, bindings, evaluate, state, pages: pages.length, page,
    starts: [...first.keys()].sort((a, b) => a - b).map((k) => first.get(k)!),
    dots: strip || null,
    titles: pages.map(([t]) => t),
    titled,
    placed: laid.map(([, p, k]) => {
      const begins = k === "sections" ? starts(p, lay.heads) : new Set<Tile>();
      return p.map((t) => ({
        index: index.get(t)!, span: FILLS.includes(k) ? 1 : lay.grown.get(t)?.[0] ?? spanOf(t), rows: FILLS.includes(k) ? 1 : lay.grown.get(t)?.[1] ?? t.rows, size: t.size,
        ...(t.short ? { short: true, fitted: t.fitted } : {}), ...(lay.leads.has(t) ? { lead: true } : {}),
        ...(drawnLeast.has(t) ? { drawn: drawnLeast.get(t) } : {}), ...(tooBig.has(t) ? { too_big: tooBig.get(t) } : {}), ...(begins.has(t) ? { section: true } : {}),
        ...(lay.grown.has(t) ? { seat: [Math.min(spanOf(t), base.columns), t.rows] as [number, number] } : {}),
        ...(k === "grid" ? { col: lay.cells.get(t)![0], row: lay.cells.get(t)![1] } : {}),
      }));
    }),
    ...(pages.some(([, , k]) => k !== (base.focus ? "focus" : "grid")) ? { layouts: pages.map(([, , k]) => k) } : {}),
    ...(lay.filled.size ? { filled: Object.fromEntries(laid.flatMap(([, p], n) => (p.length && lay.filled.has(p[0]) ? [[n, lay.filled.get(p[0])!.rows]] : []))) } : {}),
    ...(pages.length > 1 ? { local: why === null, ...(why ? { why } : {}) } : {}),
  };
}

/** websocket.py `_placed`. */
function placedOn(page: Screen["placed"][number], grid: Grid, where: [number, number][], kind: Layout = "grid"): Obj[] {
  const tiles: Obj[] = [];
  let col = 0, row = 0, line = 0, left = 0;
  const columns = kind === "carousel" || kind === "bedside" ? Infinity : kind === "focus" || kind === "list" ? 1 : grid.columns;
  for (const p of page) {
    const span = Math.min(p.span, grid.columns);
    if (col + span > columns || (p.section && col > left)) { col = left; row += line; line = 0; }
    if (p.col !== undefined) [col, row] = [p.col, p.row!]; // a grid page's: the cell the compile gave it
    const idx = p.index;
    tiles.push({
      index: idx, page: where[idx][0], page_index: where[idx][1], col, row, span, rows: p.rows, size: p.size || "1x1", shown_size: `${span}x${p.rows}`,
      ...(p.short ? { short: true, fitted: p.fitted } : {}), ...(p.lead ? { lead: true } : {}), ...(p.seat ? { seat: p.seat } : {}),
    });
    if (p.lead) { col = left = span; continue; }
    col += span;
    line = Math.max(line, p.rows);
    if (col >= columns) { col = left; row += line; line = 0; }
  }
  return tiles;
}

/** Python's truth: an empty list or mapping is false. */
const truthy = (v: Json) => (Array.isArray(v) ? v.length > 0 : v && typeof v === "object" ? Object.keys(v).length > 0 : !!v);

const CAMERA_SLOTS = 4; // websocket.py CAMERA_SLOTS: the pictures a panel loads at a time

function hints(exists: (e: string) => boolean, tiles: Obj[], where: [number, number][]): Obj[] {
  const out: Obj[] = [];
  const cameras: Record<number, number> = {}; // a page's camera tiles so far
  tiles.forEach((t, index) => {
    const at = { index, page: where[index][0] };
    const entity = t.entity;
    if (entity && !exists(entity)) out.push({ severity: "warning", code: "missing_entity", message: `${entity} does not exist`, ...at });
    if (entity && String(entity).startsWith("camera.") && (t.tile == null || t.tile === "camera")) {
      cameras[at.page] = (cameras[at.page] ?? 0) + 1;
      if (cameras[at.page] > CAMERA_SLOTS) out.push({ severity: "warning", code: "camera_limit", message: `a panel loads ${CAMERA_SLOTS} pictures at a time: ${entity} may show none`, ...at });
    }
    if (truthy(t.hold)) out.push({ severity: "info", code: "hold_pending", message: "a hold runs once the tile library (FMT-5) is in; taps work now", ...at });
    if (truthy(t.while)) out.push({ severity: "info", code: "while_pending", message: "looks show once panels run UI-66's `while`", ...at });
    const features = t.features;
    if (truthy(features) && features.includes("color") && !features.includes("brightness")) {
      out.push({ severity: "warning", code: "features_unmet", message: "colour is shown with brightness on a light: without it the tile is a plain toggle", ...at });
    }
    if (t.features != null && String(entity || "").split(".")[0] !== "light") {
      out.push({ severity: "info", code: "features_pending", message: "shown features apply to lights for now; other tiles show all they have", ...at });
    }
  });
  return out;
}

/** websocket.py `_layouts`: what to say of a page's layout here: one this board can't have, one the node budget cut. */
function layoutFindings(spec: Obj, screen: Screen, grid: Grid, d: Display): Obj[] {
  const starts = [...screen.starts, screen.pages];
  const out: Obj[] = [];
  pagesOf(spec).forEach((page, p) => {
    const asked = page.layout || spec.layout;
    const [kind, why] = pickLayout(asked, grid, d);
    const at = { page: p, layout: asked ?? null };
    if (why) {
      const message = {
        touch: `${asked} needs touch, which this board has none of: the page shows one screen at a time`,
        round: `${asked} needs a rectangular glass: a round one shows one tile at a time`,
        narrow: `${asked} needs a wider glass: this one shows ${kind === "focus" ? "one tile at a time" : "one column"}`,
      }[why]!;
      out.push({ severity: "warning", code: "layout_fallback", to: kind, why, message, ...at });
    } else if (SCROLLING.includes(kind) && starts[p + 1] - starts[p] > 1) {
      const cut = starts[p + 1] - starts[p], shown = screen.placed[starts[p]].length;
      out.push({ severity: "warning", code: "layout_budget", pages: cut, tiles: shown, message: `${kind} holds about ${shown} tiles here (the panel's widget budget, or its 16 grid rows): the page is cut into ${cut}`, ...at });
    }
  });
  return out;
}

/** websocket.py `layout` (designs/compile's answer) for a screen compiled from `spec`; the screen stays whole. */
export function layoutOf(spec: Obj, screen: Screen, d: Display, ctx: Context, exists: (e: string) => boolean) {
  const grid = gridOf(d, spec.header);
  const tiles: [number, number, Obj][] = [];
  pagesOf(spec).forEach((p, pi) => p.tiles.forEach((t: Json, i: number) => tiles.push([pi, i, typeof t === "object" ? t : { entity: t }])));
  const where = tiles.map(([p, i]) => [p, i] as [number, number]);
  const kinds = screen.layouts ?? screen.placed.map(() => (grid.focus ? "focus" : "grid") as Layout);
  const layout = screen.placed.map((pp, n) => {
    const placed = placedOn(pp, grid, where, kinds[n]);
    for (const t of placed) t.entity = tiles[t.index][2].entity ?? null;
    return { page: n, title: screen.titles[n], tiles: placed, ...(screen.layouts ? { layout: kinds[n] } : {}), ...(screen.filled?.[n] ? { rows: screen.filled[n] } : {}) };
  });
  const findings = [...hints(exists, tiles.map(([, , t]) => t), where), ...layoutFindings(spec, screen, grid, d)];
  for (const t of layout.flatMap((p) => p.tiles)) {
    if (t.short) {
      const asked = t.size, fitted = t.fitted;
      const message = asked === fitted ? `shown ${fitted} with its feature beside its name on this board` : `shown ${fitted} on this board: ${asked} is taller than the screen`;
      findings.push({ severity: "warning", code: "shortened", index: t.index, page: t.page, size: asked, fitted, message });
    }
    if (parseInt(t.size[0], 10) > grid.columns && (pagesOf(spec)[where[t.index][0]].layout ?? spec.layout) !== "focus") {
      const n = grid.columns;
      findings.push({ severity: "warning", code: "narrowed", index: t.index, page: t.page, columns: n, message: `shown ${n} column${n > 1 ? "s" : ""} wide on this board` });
    }
  }
  const drawn: Record<string, { rows: number; span: number }> = {}; // websocket.py layout: each drawing's least cells
  screen.placed.forEach((pp, p) => {
    for (const t of pp) {
      if (t.drawn) drawn[String(t.index)] = t.drawn;
      if (t.too_big) {
        const message = t.too_big === "scroll" ? "this drawing is taller than the screen: swipe it to see the rest" : "this drawing is bigger than the screen: part of it is cut off";
        findings.push({ severity: "warning", code: `drawing_${t.too_big}`, index: t.index, page: p, message });
      }
    }
  });
  let verdict = grid.focus ? "focus" : screen.pages > Math.max(1, pagesOf(spec).length) ? "split" : "fits";
  if (verdict === "fits" && kinds.some((k) => SCROLLING.includes(k))) verdict = "scrolls";
  const tall: Record<string, Record<string, number>> = {};
  tiles.forEach(([, , t], i) => { const x = sizeFits(t, d, ctx, spec.header); if (Object.keys(x).length) tall[String(i)] = x; });
  return {
    verdict, columns: grid.columns, pages: screen.pages, dotted: screen.dots !== null, titled: screen.titled,
    rows_fit: grid.rows, tall, drawn, layout, findings,
  };
}
