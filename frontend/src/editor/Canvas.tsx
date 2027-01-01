// @req HA-213
import type { ComponentChildren } from "preact";
import type { MutableRef } from "preact/hooks";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { SCROLLING, type Board, type Design, type Finding, type LaidPage, type LaidTile, type Screen } from "../api/types";
import { useApp } from "../context";
import { gridFor, gridOfRows, insertAt, placesFreely, tileBox, type Box } from "../model/layout";
import { Icon } from "../ui/Icon";
import { isDrawing } from "../model/drawing";
import { consumeClickSuppression } from "./drag";
import { Glass, fitScale } from "./Glass";
import { isPaper, keepPaperLook, paperLook, wholePixels } from "./paper";
import { HitTile } from "./HitTile";
import { PAGER_SMALL, Pager, pagerRoom, type PagerProps } from "../ui/Pager";
import { PageDots, PageDotsBelow } from "./PageDots";
import { InlineName, nameless, offerKey } from "./InlineName";
import { friendlyName } from "../hass";
import { cellKey, LEVELS, NO_DRAG, type MarkColours, type MarkSpec } from "./marks";
import { EdgeStroke, PagePan } from "./gesture";
import type { PictureState } from "./pictures";
import { asRead } from "../../../custom_components/lumilang/frontend/picture_links.js";
import { TryBar, TrySay, useTryControl } from "./tryControl";
import { PanelPreview, type Boxes, type PageTurn, type PreviewControl, type PreviewProps } from "./PanelPreview";

/** The colours the marks take from the page (CSS on the glass, resolved to the hex a document holds). */
const hex = (v: number[]) => `#${v.map((x) => Math.round(Math.max(0, Math.min(255, x))).toString(16).padStart(2, "0")).join("")}`;
/** Stand-ins for a colour the page does not define (HA's defaults). */
const FALLBACK: MarkColours = { primary: hex([3, 169, 244]), onPrimary: hex([255, 255, 255]), hover: hex([2, 136, 209]), warning: hex([255, 152, 0]), error: hex([219, 68, 55]), info: hex([3, 155, 229]), line: hex([77, 77, 77]), muted: hex([158, 158, 158]), bg: hex([18, 18, 18]) };
function resolveColours(glass: HTMLElement): MarkColours {
  const probe = document.createElement("span");
  glass.append(probe);
  const rgb = (expr: string): [number, number, number] | null => {
    probe.style.color = "";
    probe.style.color = expr;
    const c = getComputedStyle(probe).color;
    const m = /^rgba?\(\s*([\d.]+)[ ,]+([\d.]+)[ ,]+([\d.]+)/.exec(c);
    if (m) return [+m[1], +m[2], +m[3]];
    const q = /^color\(srgb ([\d.]+) ([\d.]+) ([\d.]+)/.exec(c); // what color-mix() computes to
    return q ? [+q[1] * 255, +q[2] * 255, +q[3] * 255] : null;
  };
  const get = (expr: string, fb: string) => { const v = rgb(expr); return v ? hex(v) : fb; };
  const primary = rgb("var(--primary-color)"), bg = rgb("var(--g-bg)");
  const out: MarkColours = {
    primary: primary ? hex(primary) : FALLBACK.primary,
    onPrimary: get("var(--text-primary-color)", FALLBACK.onPrimary),
    hover: primary && bg ? hex(primary.map((x, i) => x * 0.55 + bg[i] * 0.45)) : FALLBACK.hover,
    warning: get("var(--warning-color)", FALLBACK.warning),
    error: get("var(--error-color)", FALLBACK.error),
    info: get("var(--info-color)", FALLBACK.info),
    line: get("color-mix(in srgb, var(--g-fg) 30%, var(--g-bg))", FALLBACK.line),
    muted: get("var(--g-muted)", FALLBACK.muted),
    bg: bg ? hex(bg) : FALLBACK.bg,
  };
  probe.remove();
  return out;
}

/** Where a drag would land: before position `i` of design page `page`, or onto tile `replace`. */
export interface DropTarget {
  page: number;
  i: number;
  over?: number;
  /** A free cell ("col,row") the drop lands in. */
  cell?: string;
}

export interface CanvasApi {
  hit(x: number, y: number): DropTarget | null;
  /** During a drag: -1 or 1 where the pointer is held at the glass's left or right edge (a page turns there, HA-60). */
  edge(x: number, y: number): -1 | 0 | 1;
  /** A cell's size and the gap between cells on the glass, in CSS px (a dragged tile is drawn at its size, HA-61). */
  cellPx(): { w: number; h: number; gap: number };
}

export interface CanvasProps {
  design: Design;
  board: Board;
  laid: LaidPage;
  /** A page of the screen has a title: the grid keeps air around it (HA-212). Required: a grid of its own would lose it. */
  titled: boolean;
  /** Every page the screen compiles to. */
  pages: number;
  /** The design page shown, and the flat index of its first tile. */
  page: number;
  firstIndex: number;
  /** Try it: the compiled page its session starts on (a page the glass turned to itself is not one: the session goes on). */
  tryPage?: number;
  /** Try it's design where it differs from `design`: without the pages with nothing on them, as a panel shows it (HA-240). */
  tryDesign?: Design;
  /** How many pages with nothing on them Try it leaves out. */
  skipped?: number;
  /** The glass turned a page (its swipe, a step or a dot): the editor shows the page the glass does. */
  onPage?: (turn: PageTurn) => void;
  mode: "edit" | "try";
  light: boolean;
  oneToOne: boolean;
  selected: number | null;
  /** The tile the canvas's single Tab stop is on (roving tabindex). */
  focused: number | null;
  findings: Map<number, Finding>;
  /** Tiles pulled forward from later in the design to fill a gap (their index), marked in Edit layout. */
  moved: Set<number>;
  drop: DropTarget | null;
  /** A drag under way, or a tile picked up by keyboard: every place it can go is shown (`from`: the tile moving). */
  slots: { from?: number } | null;
  replacing: number | null;
  lifted: number | null;
  sizing: MarkSpec["sizing"];
  /** The page has no screen to draw (the trailing new page without the browser's compiler): the editor's hint, no renderer. */
  blank: boolean;
  /** Edit layout: the latest screen that compiled, with its page's layout. */
  drawn: { screen: Screen; laid: LaidPage } | null;
  canvasRef: (api: CanvasApi | null) => void;
  /** Edit layout's renderer, for the editor to show a compiled screen from the edit's own handler. */
  previewRef?: (c: PreviewControl | null) => void;
  onSelect: (index: number | null) => void;
  onTileDown: (index: number, e: PointerEvent) => void;
  onHandleDown: (index: number, e: PointerEvent, s: number) => void;
  onRemove?: (index: number) => void;
  /** A tile's name typed on the glass (undefined: back to the generated one), and the page's title (HA-213). */
  onName?: (index: number, name: string | undefined, of: string) => void;
  onPageTitle?: (title: string, page: number) => void;
  /** Set while a name is edited on the glass: ends the field and keeps what it holds. */
  endName?: MutableRef<(() => void) | null>;
  /** The shown page's own title (typed; empty when it has none). */
  pageTitle?: string;
  /** The tile just added (its place now): its rename control says so in words, and nothing opens by itself. */
  offered?: number | null;
  /** The phone's Rename key: edit this tile's name now (`n` makes the same request a new one). */
  renameNow?: { index: number; n: number } | null;
  onTileKey: (index: number, e: KeyboardEvent) => void;
  /** A "+" cell: the position in the page's order a new tile takes, and the cell itself ([column, row]). */
  onCell: (at: number, anchor: DOMRect, cell: [number, number]) => void;
  /** "Add with AI" beside "Add a device": it takes the person to the AI line; `aiFirst`: the design is empty, so it leads. */
  /** The AI's draft, answer or error: shown in the add buttons' place, which keeps its height. */
  aside?: ComponentChildren;
  onAi?: () => void;
  aiFirst?: boolean;
  /** A full page's "+" beside the glass: one more tile at the end of the page. */
  onMore?: (anchor: DOMRect) => void;
  /** The renderer drew tiles but its tree dump named none: nothing on the glass can be hit, and the editor says so. */
  onNoTiles?: (none: boolean) => void;
  /** The page drag's neighbours and turn (UI-98, HA-60). */
  pan?: { prev: boolean; next: boolean; turn: (step: 1 | -1) => void } | null;
  /** A page of the screen in words ("Page 2 of 3: Lights"), for its dot. */
  pageLabel?: (page: number) => string;
  /** The page keys beside the glass. */
  pager: Omit<PagerProps, "children" | "small" | "room" | "tall" | "note">;
  /** Try it's page keys: the session's own turn, as a swipe on the glass. */
  tryTurn?: PreviewProps["turner"];
  /** The edge a drag is held at, lit until the page turns. */
  edgeLit?: -1 | 0 | 1;
  /** The pictures on the glass that did not load, with their reasons (HA-170); empty when they all show. */
  onPictures?: (failed: PictureState[]) => void;
  /** Which cameras of the page have no picture and why; "" when all have. */
  pictureNote?: string;
  /** The linked pictures' fetcher, those of the home that wait for a press, and the press (picture_links.js). */
  pictures?: PreviewProps["pictures"];
  held?: string[];
  onLoadPictures?: (links: string[]) => void;
  onLeavePictures?: (links: string[]) => void;
}

/** Where a press on the selected tile's name edits it, in px: 44 px for a finger (TOUCH.md) where the tile has as much again to
 * be held, dragged and resized by, else the drawn name alone; never beyond the tile, whose neighbours keep their presses. */
export function nameArea(name: Box, width: number, tile: Box): { left: number; top: number; width: number; height: number } {
  const high = Math.max(name.h, tile.h >= 88 ? 44 : 0), wide = Math.max(width, tile.w >= 88 ? 44 : 0) + 8;
  const left = Math.max(tile.x, name.x - 4), top = Math.max(tile.y, name.y + (name.h - high) / 2);
  return { left, top, width: Math.min(name.x - 4 + wide, tile.x + tile.w) - left, height: Math.min(name.y + (name.h + high) / 2, tile.y + tile.h) - top };
}

/**
 * Edit layout's canvas. What shows on the glass — the tiles, their outlines, the selection, badges, the "+" cells, the bar a
 * drop would take — is the renderer's (marks.ts); this holds the renderer's boxes for the tiles and cells, as transparent
 * targets for the pointer, the keyboard and a screen reader, and tells the renderer what the pointer is over.
 */
export function Canvas(p: CanvasProps) {
  const { hass, t } = useApp();
  const stage = useRef<HTMLDivElement>(null);
  const glass = useRef<HTMLDivElement | null>(null);
  const [room, setRoom] = useState({ w: 600, h: 400 });
  useLayoutEffect(() => {
    const el = stage.current;
    if (!el) return;
    // The room is what the stage's own padding leaves (less on a phone, where the glass is limited by the width).
    const measure = () => {
      const cs = getComputedStyle(el), pad = (a: string, b: string) => (parseFloat(a) || 24) + (parseFloat(b) || 24);
      setRoom({ w: el.clientWidth - pad(cs.paddingLeft, cs.paddingRight), h: el.clientHeight - pad(cs.paddingTop, cs.paddingBottom) });
    };
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    measure();
    return () => ro.disconnect();
  }, []);
  const { layout: kind, rows: filled, columns } = p.drawn?.laid ?? p.laid;
  const scrolls = !!kind && SCROLLING.includes(kind);
  const g = gridOfRows(gridFor(p.board, p.design.header, kind, p.titled), filled, columns);
  const free = placesFreely(kind, g.focus); // a grid page: any free cell is a place, its tiles keep their order
  const paper = isPaper(p.board);
  // The page keys and the row under the glass keep their room, so the glass is one size on every page, in Edit layout and in Try it.
  const small = room.w < PAGER_SMALL, turns = p.pages > 1 || p.pager.at > 0, keys = pagerRoom(small, turns, true);
  const fit = Math.min(fitScale(p.board, room.w - keys.w, room.h - keys.h), 14);
  const px = paper && !p.oneToOne ? wholePixels(p.board, g.wMm, fit) : null; // CSS px per panel pixel; never below one device pixel (the stage scrolls)
  const s = p.oneToOne ? 96 / 25.4 : px ? (px * p.board.w) / g.wMm : fit;
  const [look, setLook] = useState(paperLook);
  const flat = p.design.pages.flatMap((pg) => pg.tiles);
  // Edit layout on the panel's renderer: the targets are where it drew the tiles and cells, for the screen it shows (so
  // they match the glass while the next edit compiles).
  const [shown, setShown] = useState<{ laid: LaidPage; boxes: Map<number, Box>; names: Map<number, Box>; title: Box | null; cells: Map<string, Box>; clipped: Set<number>; dots: Box[]; level: number } | null>(null);
  useEffect(() => setShown(null), [p.blank, p.board.id]);
  const onDrawn = (_screen: Screen, drawnLaid: LaidPage, px: Boxes, level: number) => {
    // No boxes for tiles it drew: its tree dump is unusable, so there is nothing to hit.
    const none = !px.tiles.size && !!drawnLaid.tiles.length;
    p.onNoTiles?.(none);
    if (none) return;
    const kx = g.wMm / p.board.w, ky = g.hMm / p.board.h;
    const mm = (b: Box) => ({ x: b.x * kx, y: b.y * ky, w: b.w * kx, h: b.h * ky });
    // A cell is one the renderer drew inside its grid (a row past the last it holds scrolls out of it).
    const within = (b: Box, o: Box, e = 0.5) => b.x >= o.x - e && b.y >= o.y - e && b.x + b.w <= o.x + o.w + e && b.y + b.h <= o.y + o.h + e;
    // A scroller's tiles sit in its own grid: what is scrolled out is no target, what is half out is only its visible part.
    const view = drawnLaid.layout && SCROLLING.includes(drawnLaid.layout) ? px.grid : undefined;
    const cut = (b: Box): Box | null => {
      if (!view) return b;
      const x = Math.max(b.x, view.x), y = Math.max(b.y, view.y), r = Math.min(b.x + b.w, view.x + view.w), d = Math.min(b.y + b.h, view.y + view.h);
      return r - x > 0.5 && d - y > 0.5 ? { x, y, w: r - x, h: d - y } : null;
    };
    const clipped = new Set<number>();
    const boxes = new Map<number, Box>();
    for (const [i, b] of px.tiles) {
      const c = cut(b);
      if (!c) continue;
      if (!within(b, view ?? b, p.board.dpi / 25.4)) clipped.add(i); // a millimetre out is in view: a relaid scroller rests a pixel or two off
      boxes.set(i, mm(c));
    }
    const cells = new Map([...px.cells].filter(([, b]) => within(b, view ?? px.cellGrid ?? b)).map(([k, b]) => [k, mm(b)] as [string, Box]));
    const names = new Map([...px.names].filter(([i]) => boxes.has(i)).map(([i, b]) => [i, mm(b)] as [number, Box]));
    setShown({ laid: drawnLaid, boxes, names, title: px.title ? mm(px.title) : null, cells, clipped, dots: px.dots.map(mm), level });
  };
  // The renderer's boxes are for the screen it drew: while the next screen (another page) is still being drawn they are the
  // old screen's, and a tap there would select a tile of the page that is gone. They are kept only for the screen shown.
  const live = shown && (!p.drawn || shown.laid.page === p.drawn.laid.page) ? shown : null;
  const laid = p.blank ? p.laid : live?.laid ?? { page: 0, tiles: [] };
  const boxes = live?.boxes ?? new Map<number, Box>();
  const pageTiles = laid.tiles;

  // A tile being moved: its own two places on this page are no move at all.
  const pageLen = p.design.pages[p.page]?.tiles.length ?? 0;
  // Only a tile of the design page shown is offered: its boxes can be the last page's while the compile of this one is on its way.
  const placed = pageTiles.flatMap((lt) => { const b = boxes.get(lt.index); return b && lt.index >= p.firstIndex && lt.index < p.firstIndex + pageLen ? [{ lt, b }] : []; });
  // The targets stand in the order the tiles are read. While a grip is held they keep the order they had: an element moved
  // in the page loses the pointer it holds, and a finger's drag would end there.
  const order = useRef<number[]>([]);
  if (!p.sizing) order.current = placed.map(({ lt }) => lt.index);
  else {
    const at = (i: number) => { const k = order.current.indexOf(i); return k < 0 ? order.current.length : k; };
    placed.sort((x, y) => at(x.lt.index) - at(y.lt.index));
  }
  const fromLocal = p.slots?.from != null ? p.slots.from - p.firstIndex : null;
  const moves = (i: number) => free || fromLocal == null || fromLocal < 0 || fromLocal >= pageLen || (i !== fromLocal && i !== fromLocal + 1);
  // The trailing new page (HA-3) offers its first cell on every glass, drawn by the renderer from the browser's compile;
  // without one, a single cell of the editor's own.
  const trailing = p.page >= p.design.pages.length;
  const cells = p.mode !== "edit" ? []
    : p.blank ? (trailing ? [{ col: 0, row: 0, b: tileBox(g, { col: 0, row: 0, span: 1, rows: 1 }) }] : [])
    : [...(live?.cells ?? [])].map(([k, b]) => { const [col, row] = k.split(",").map(Number); return { col, row, b }; });
  // A page with no free cell still takes one more tile (it continues on the next screen): a "+" beside the glass.
  // Kept (unseen) while the glass is tried, so that it does not move when Try it starts: a tap lands where the tile was.
  const more = !!p.onMore && (!trailing || p.blank) && (p.blank || pageTiles.length > 0 || !!p.aiFirst);
  const unseen = p.mode !== "edit";
  // A scroller has one "+", after its last tile.
  const insertOf = (cell: { col: number; row: number }) => (trailing ? 0 : scrolls || g.flow ? pageLen : insertAt(laid, p.firstIndex, pageLen, cell));
  // Hit testing for drags: a free cell under the pointer, else the insertion point between tiles (order is what is
  // being chosen).
  const hit = (x: number, y: number): DropTarget | null => {
    const el = glass.current;
    if (!el) return null;
    const r = el.getBoundingClientRect();
    const pad = 24;
    if (x < r.left - pad || x > r.right + pad || y < r.top - pad || y > r.bottom + pad) return null;
    const mx = (x - r.left) / s, my = (y - r.top) / s;
    const inCell = cells.find((c) => mx >= c.b.x && mx <= c.b.x + c.b.w && my >= c.b.y && my <= c.b.y + c.b.h && moves(insertOf(c)));
    if (inCell) return { page: p.page, i: insertOf(inCell), cell: `${inCell.col},${inCell.row}` };
    const under = placed.find(({ b }) => mx >= b.x && mx <= b.x + b.w && my >= b.y && my <= b.y + b.h);
    // A grid page (HA-61): every cell is a place, a taken one too (its tile makes room) and the dragged tile's own.
    if (free && !scrolls && p.slots) {
      for (let row = 0; row < g.rows; row++) for (let col = 0; col < g.columns; col++) {
        const b = tileBox(g, { col, row, span: 1, rows: 1 });
        if (mx >= b.x - 1 && mx <= b.x + b.w + 1 && my >= b.y - 1 && my <= b.y + b.h + 1)
          return { page: p.page, i: insertOf({ col, row }), cell: `${col},${row}`, over: under?.lt.index };
      }
    }
    const local = (lt: LaidTile) => lt.index - p.firstIndex;
    // Dropped on a tile of its own page, whichever half of it: it takes that tile's place, and the others close up.
    const from = (p.slots?.from ?? -1) - p.firstIndex;
    if (under && from >= 0 && from < (p.design.pages[p.page]?.tiles.length ?? 0)) return { page: p.page, i: local(under.lt) + (from < local(under.lt) ? 1 : 0), over: under.lt.index };
    if (!placed.length) return { page: p.page, i: p.design.pages[p.page]?.tiles.length ?? 0 };
    // The tile nearest the pointer, and which side of it.
    const near = under ?? placed.reduce((best, cur) => {
      const d = (o: typeof cur) => Math.hypot(Math.max(o.b.x - mx, 0, mx - o.b.x - o.b.w), Math.max(o.b.y - my, 0, my - o.b.y - o.b.h));
      return d(cur) < d(best) ? cur : best;
    });
    const after = mx > near.b.x + near.b.w / 2;
    const middle = under && Math.abs(mx - (near.b.x + near.b.w / 2)) < near.b.w * 0.3;
    return { page: p.page, i: local(near.lt) + (after ? 1 : 0), over: middle ? near.lt.index : undefined };
  };
  /** The strip at each side of the glass (and just past it) where a dragged tile turns the page. */
  const edge = (x: number, y: number): -1 | 0 | 1 => {
    const el = glass.current;
    if (!el) return 0;
    const r = el.getBoundingClientRect();
    const strip = Math.max(16, r.width * 0.08);
    // Held at a page key the page turns as at the glass's edge.
    for (const key of stage.current?.querySelectorAll<HTMLElement>(".page-key") ?? []) {
      const k = key.getBoundingClientRect();
      if (x >= k.left && x <= k.right && y >= k.top && y <= k.bottom) return key.dataset.turn === "1" ? 1 : -1;
    }
    if (y < r.top || y > r.bottom) return 0;
    return x < r.left + strip && x > r.left - 48 ? -1 : x > r.right - strip && x < r.right + 48 ? 1 : 0;
  };
  const cellPx = () => ({ w: g.columnMm * s, h: g.rowMm * s, gap: 2 * s });
  useLayoutEffect(() => {
    p.canvasRef({ hit, edge, cellPx });
    return () => p.canvasRef(null);
  });

  // The renderer's: the marks it draws over the screen (a document too big for it takes fewer; past the last, none).
  const [colours, setColours] = useState(FALLBACK);
  // HA's primary colour is among them, and a theme may set another one for dark mode.
  useLayoutEffect(() => { if (glass.current) setColours(resolveColours(glass.current)); }, [p.light, paper, p.board.id, hass.themes?.darkMode]);
  const drawnTiles = p.drawn?.laid.tiles ?? [];
  const onDrawnPage = (i: number) => drawnTiles.some((lt) => lt.index === i);
  const marks: MarkSpec | null = p.mode !== "edit" || p.blank ? null : {
    columns: g.columns, columnMm: g.columnMm, rows: g.rows, rowMm: g.rowMm, roomMm: g.roomMm, pxMm: 25.4 / p.board.dpi, free,
    ink: !/^rgb/.test(p.board.color),
    focus: g.focus, layout: kind, first: p.firstIndex, n: pageLen, cells: true, selected: p.selected,
    round: p.board.shape === "round",
    severity: Object.fromEntries([...p.findings].filter(([i]) => onDrawnPage(i)).map(([i, f]) => [i, f.severity])),
    moved: [...p.moved].filter(onDrawnPage),
    grip: !(p.selected != null && isDrawing(flat[p.selected])),
    replacing: p.replacing, tags: { replace: t("editor.replace") }, sizing: p.sizing, colours,
  };
  // What the pointer is over is state the renderer draws from: a tile or cell under it (or keyboard-focused), and while a
  // drag is under way the tile it is over, the cell it would land in, the bar it would take.
  const [hover, setHover] = useState<{ tile?: number; cell?: string }>({});
  const control = useRef<PreviewControl | null>(null);
  const setControl = useCallback((c: PreviewControl | null) => { control.current = c; p.previewRef?.(c); }, [p.previewRef]);
  const dropCell = p.drop?.cell ? p.drop.cell.split(",").map(Number) : null;
  const overTile = p.drop ? p.drop.over ?? -1 : hover.tile ?? -1;
  const overCell = dropCell ? cellKey(dropCell[0], dropCell[1]) : !p.drop && hover.cell ? cellKey(...(hover.cell.split(",").map(Number) as [number, number])) : -1;
  const litBar = p.drop && p.drop.over == null && !p.drop.cell && p.drop.page === p.page ? p.drop.i : -1;
  const from = !p.slots ? NO_DRAG : fromLocal != null && fromLocal >= 0 && fromLocal < pageLen ? fromLocal : -1;
  const lift = p.lifted ?? -1;
  useEffect(() => control.current?.mark({ mk_tile: overTile, mk_cell: overCell, mk_bar: litBar, mk_from: from, mk_lift: lift }), [overTile, overCell, litBar, from, lift]);

  // The wheel over a scroller drags it on the renderer (a carousel follows either axis), one drag at a time.
  const wheel = useRef({ busy: false, dx: 0, dy: 0 });
  const onWheel = (e: WheelEvent) => {
    const el = glass.current, c = control.current;
    if (!scrolls || !el || !c || p.mode !== "edit") return;
    e.preventDefault();
    const r = el.getBoundingClientRect(), ppm = p.board.w / g.wMm; // panel px per mm
    const toPx = (v: number) => (v / s) * ppm;
    const w = wheel.current;
    w.dx += kind === "carousel" ? toPx(Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY) : 0;
    w.dy += kind === "carousel" ? 0 : toPx(e.deltaY);
    if (w.busy) return;
    const at = { x: ((e.clientX - r.left) / s) * ppm, y: ((e.clientY - r.top) / s) * ppm };
    w.busy = true;
    (async () => {
      while (w.dx || w.dy) {
        const [dx, dy] = [w.dx, w.dy];
        w.dx = w.dy = 0;
        await c.scroll(at.x, at.y, dx, dy);
      }
      w.busy = false;
    })();
  };

  // The new page after the last has no renderer, so no system layer: its glass is dragged and swiped here (HA-60).
  const blankStroke = useRef<{ edge: EdgeStroke; pan: PagePan; id: number } | null>(null);
  const blankPx = (e: PointerEvent): [number, number] => {
    const r = glass.current!.getBoundingClientRect();
    return [((e.clientX - r.left) / (r.width || 1)) * p.board.w, ((e.clientY - r.top) / (r.height || 1)) * p.board.h];
  };
  const blankDown = (e: PointerEvent) => {
    if (!p.blank || !p.pan || !glass.current || (e.target as Element).closest?.(".cell")) return;
    const geo = { w: p.board.w, h: p.board.h, dpi: p.board.dpi, round: p.board.shape === "round" };
    const [x, y] = blankPx(e);
    const s0 = { edge: new EdgeStroke(geo), pan: new PagePan(geo), id: e.pointerId };
    s0.edge.feed(x, y, true, e.timeStamp);
    s0.pan.feed(x, y, true, e.timeStamp);
    blankStroke.current = s0;
  };
  const blankMove = (e: PointerEvent) => {
    const st = blankStroke.current;
    if (!st || st.id !== e.pointerId) return;
    const [x, y] = blankPx(e);
    st.edge.feed(x, y, true, e.timeStamp);
    st.pan.feed(x, y, true, e.timeStamp);
  };
  const blankUp = (e: PointerEvent) => {
    const st = blankStroke.current;
    blankStroke.current = null;
    if (!st || st.id !== e.pointerId || !p.pan) return;
    const [x, y] = blankPx(e);
    st.edge.feed(x, y, false, e.timeStamp);
    st.pan.feed(x, y, false, e.timeStamp);
    const swipe = st.edge.swipe;
    const step = swipe === "left" ? 1 : swipe === "right" ? -1 : st.pan.step;
    if (step && (step > 0 ? p.pan.next : p.pan.prev)) p.pan.turn(step);
  };

  // Try it: a tap acts on the person's devices once they said so; until then it is named (tryControl.tsx, HA-34).
  const tried = useTryControl(stage, p.mode === "try", p.tryDesign ?? p.design);
  // A picture that did not load says why on the glass, in both modes (HA-170).

  const total = flat.length;
  // A name edited where it stands (HA-213): one field at a time, over the tile or the header's band.
  const [editing, setEditing] = useState<{ tile: number; of: string; start: string } | { page: number; start: string } | null>(null);
  // What the field was opened on and with: the design may change, and the page turn, while it is open.
  const openTile = (i: number) => { if (flat[i]) setEditing({ tile: i, of: offerKey(flat[i]), start: flat[i].name ?? shownName(i) }); };
  const openTitle = () => setEditing({ page: p.page, start: p.pageTitle || shownTitle() });
  useEffect(() => setEditing(null), [p.page, p.mode, p.blank]);
  const backToTile = (i: number) => (glass.current?.querySelector(`.tile[data-index="${i}"]`) as HTMLElement | null)?.focus();
  const generatedOf = (i: number): string => {
    const x = flat[i];
    if (!x) return "";
    if (x.entity) return friendlyName(hass, x.entity);
    if (!x.name) return shownName(i); // what the compile names it: the page it opens, a widget's kind
    return (x.tile === "page" && p.design.pages[(x.page ?? 0) - 1]?.title) || "";
  };
  /** The text the glass shows as a tile's name (the compile's: the typed one, or the entity's own where the whole is cut). */
  const shownName = (i: number): string => {
    let found: string | undefined;
    const walk = (n: any): void => {
      if (found !== undefined || !n || typeof n !== "object") return;
      if (Array.isArray(n)) { n.forEach(walk); return; }
      if (n.id === `t${i}` && typeof n.name === "string") { found = n.name; return; }
      Object.values(n).forEach(walk);
    };
    walk(p.drawn?.screen.document);
    return found ?? flat[i]?.name ?? (flat[i]?.entity ? friendlyName(hass, flat[i].entity!) : "");
  };
  const shownTitle = (): string => { const at = p.drawn?.laid.page; const ts = (p.drawn?.screen as { titles?: (string | null)[] } | undefined)?.titles; return p.pageTitle || (at != null ? ts?.[at] : null) || ""; };
  useEffect(() => { if (p.renameNow && p.mode === "edit") openTile(p.renameNow.index); }, [p.renameNow?.n]);
  const gridW = g.columns * g.columnMm + (g.columns - 1) * 2;
  // The width of a text of `n` letters drawn in `mm`-high lines, by the average letter (compile NAME_EM).
  const textMm = (n: number, lineMm: number, lines = 1) => (lines > 1 ? Infinity : n * 0.5 * lineMm / 1.2);
  const bandOn = p.mode === "edit" && !p.blank && p.design.header === "title" && p.page < p.design.pages.length && !!p.onPageTitle && !g.focus;
  const radius = Math.min(3, g.rowMm * 0.2);
  const plain = (live?.level ?? 0) >= LEVELS;
  // The page dots as targets: kept while the page they turned to is still being drawn, so the keyboard's focus stays.
  const drawnDots = p.mode === "edit" && !p.blank && !p.slots && !p.sizing && p.onPage && shown ? shown.dots : [];
  const dots = p.pages > 1 && (drawnDots.length === p.pages || drawnDots.length === 1) ? {
    dots: drawnDots.map((b) => ({ x: b.x * s, y: b.y * s, w: b.w * s, h: b.h * s })), width: g.wMm * s, at: Math.max(0, p.laid.page), pages: p.pages,
    onPage: (value: number) => p.onPage!({ verb: "page.show", value }),
  } : null;

  return (
    <>
    <div class={`stage${g.wMm * s < 420 ? " small" : ""}${plain ? " plain" : ""}${p.edgeLit ? ` edge${p.edgeLit < 0 ? "-l" : "-r"}` : ""}`} data-marks={live?.level} ref={stage} onPointerDown={(e) => { if (e.target === e.currentTarget || (e.target as Element).matches?.(".pager, .pager-in, .pager-of, .pager-at, .pager-line, .pg-at")) p.onSelect(null); }}
      onPointerDownCapture={blankDown} onPointerMove={blankMove} onPointerUp={blankUp} onPointerCancel={() => (blankStroke.current = null)}>
      {paper && !p.blank && (
        <label class="papertoggle"><input type="checkbox" checked={look} onChange={(e) => { const on = (e.currentTarget as HTMLInputElement).checked; setLook(on); keepPaperLook(on); }} />{t("editor.paper_look")}</label>
      )}
      {p.mode === "try" && <TrySay control={tried} />}
      <Pager {...p.pager} small={small} room={turns} tall note={p.mode === "edit" && !pageTiles.length && (p.blank || live) ? t(trailing ? "editor.page_new_hint" : "editor.hint.empty") : undefined}>
      <Glass board={p.board} s={s} px={px ?? undefined} light={p.light || paper} mode={p.mode} glassRef={(el) => (glass.current = el)} onWheel={onWheel}
        over={dots && <PageDotsBelow {...dots} height={g.hMm * s} />}>
        {!p.blank && (p.mode === "try"
          ? <PanelPreview key="try" session={tried.session(p.tryDesign ?? p.design, p.board, p.tryPage ?? 0, p.pager.at)} board={p.board} onWouldRun={tried.onWouldRun} onNote={tried.onNote} onPage={p.onPage} turner={p.tryTurn} onPictures={p.onPictures} pictures={p.pictures} />
          : <PanelPreview key="edit" board={p.board} screen={p.drawn?.screen} laid={p.drawn?.laid} marks={marks} onDrawn={onDrawn} control={setControl} onPage={p.onPage} scrolls={scrolls} pan={p.pan} onPictures={p.onPictures} pictures={p.pictures} />)}
        {paper && look && !p.blank && <><div class="paper" aria-hidden="true" /><div class="ink" aria-hidden="true" /></>}
        {dots && <PageDots {...dots} name={t("editor.dots")} label={(k) => p.pageLabel?.(k) ?? t("editor.page_n", { n: k + 1 })} />}
        {p.mode === "edit" && placed.map(({ lt, b }) => {
          const tile = flat[lt.index];
          if (!tile) return null;
          const f = p.findings.get(lt.index);
          const name = tile.name || hass.states[tile.entity ?? ""]?.attributes?.friendly_name || tile.entity || (isDrawing(tile) ? t("drawing.name") : "");
          return (
            <HitTile
              key={lt.index}
              index={lt.index}
              box={b}
              radius={radius}
              s={s}
              label={t("editor.tile_label", { name, size: lt.size.replace("x", "×"), n: lt.index + 1, total })}
              selected={p.selected === lt.index}
              tabbable={p.focused === lt.index}
              title={live?.clipped.has(lt.index) ? t("editor.scrolled_edge") : f?.message}
              clipped={live?.clipped.has(lt.index)}
              fixed={isDrawing(tile)}
              sizing={p.sizing?.index === lt.index ? { ...p.sizing, left: b.x + b.w / 2 <= g.wMm / 2 } : undefined}
              moved={p.moved.has(lt.index) ? t("editor.moved_up") : undefined}
              onPointerDown={(e) => p.onTileDown(lt.index, e)}
              // Selects on a click that wasn't the end of a drag.
              onClick={(e) => {
                e.stopPropagation();
                if (consumeClickSuppression()) return;
                p.onSelect(lt.index);
              }}
              onKeyDown={(e) => {
                if (e.key === "F2" && p.onName && !nameless(tile)) { e.preventDefault(); e.stopPropagation(); if (p.selected !== lt.index) p.onSelect(lt.index); openTile(lt.index); return; }
                p.onTileKey(lt.index, e);
              }}
              onRename={p.onName && !nameless(tile) ? () => openTile(lt.index) : undefined}
              renameLabel={t("editor.rename_tile", { name })}
              offered={p.offered === lt.index ? t("editor.rename_offer") : undefined}
              onHandleDown={(e) => { e.stopPropagation(); p.onHandleDown(lt.index, e, s); }}
              onRemove={p.onRemove && (() => p.onRemove!(lt.index))}
              removeLabel={t("editor.remove_tile", { name })}
              onHover={(on, keyboard) => setHover((h) => (on ? { ...h, tile: lt.index } : h.tile === lt.index || keyboard ? { ...h, tile: undefined } : h))}
            />
          );
        })}
        {p.mode === "edit" && p.selected != null && !editing && !p.sizing && (() => {
          // The selected tile's name is marked as one that can be changed: a dotted line under it, a click edits there.
          const nb = live?.names.get(p.selected), tile = flat[p.selected];
          const on = placed.find(({ lt }) => lt.index === p.selected);
          if (!nb || !tile || nameless(tile) || !p.onName || !on) return null;
          const text = shownName(p.selected), lineMm = (17 * 25.4) / p.board.dpi, lines = Math.max(1, Math.round(nb.h / lineMm));
          const est = textMm(text.length, nb.h / lines * 1.2, lines), w = Math.min(nb.w, Math.max(est, 4));
          // The line is drawn only where the estimate of the text's width is sure to lie inside the drawn label: a wrapped, long or
          // oddly set name gets the click area and no line, rather than a line in the wrong place.
          const sure = lines === 1 && est <= nb.w * 0.8;
          const onGlass = (b: Box) => ({ x: b.x * s, y: b.y * s, w: b.w * s, h: b.h * s }), idx = p.selected;
          return (
            <button type="button" class={sure ? "name-hit" : "name-hit bare"} aria-label={t("editor.rename_tile", { name: text })} title={t("editor.rename_tile", { name: text })}
              style={nameArea(onGlass(nb), w * s, onGlass(on.b))}
              onPointerDown={(e) => { e.stopPropagation(); p.onTileDown(idx, e); }} /* the tile is dragged by its name too */
              onClick={(e) => { e.stopPropagation(); if (!consumeClickSuppression()) openTile(idx); }}>
              <span style={{ width: Math.max(w * s, 20), height: nb.h * s }} />
            </button>
          );
        })()}
        {bandOn && !(editing && "page" in editing) && live?.title && (() => {
          // The page title: dotted under its text, and a small pencil directly behind it, inside the header band.
          const tb = live.title, text = shownTitle(), est = text.length * 0.42 * tb.h, w = Math.min(tb.w, Math.max(est, 6));
          const sure = est <= tb.w * 0.8 && p.board.shape !== "round"; // else: no line, and the pencil stands at the label's end, not behind a guessed text end
          const hh = Math.max(tb.h * s, 28), at = tb.x * s + w * s;
          return (
            <>
              {text && <button type="button" class={sure ? "name-hit title" : "name-hit title bare"} aria-label={t("editor.rename_page")} title={t("editor.rename_page")}
                style={{ left: tb.x * s - 4, top: tb.y * s + (tb.h * s - hh) / 2, width: w * s + 8, height: hh }}
                onPointerDown={(e) => e.stopPropagation()} onClick={(e) => { e.stopPropagation(); openTitle(); }}><span style={{ width: w * s, height: tb.h * s }} /></button>}
              <button class="band-pen" type="button" aria-label={t("editor.rename_page")} title={t("editor.rename_page")}
                style={{ left: Math.min(sure ? at + 4 : (tb.x + tb.w) * s - 28, (g.padMm + gridW) * s - 28), top: tb.y * s + (tb.h * s - 28) / 2 }}
                onPointerDown={(e) => e.stopPropagation()} onClick={(e) => { e.stopPropagation(); openTitle(); }}><Icon name="pencil" /></button>
            </>
          );
        })()}
        {p.mode === "edit" && editing && "tile" in editing && placed.some(({ lt }) => lt.index === editing.tile) && (() => {
          // Where the name stands: the field starts at the name and takes the tile's width, in a legible size.
          const { lt, b } = placed.find(({ lt }) => lt.index === editing.tile)!;
          const typed = flat[lt.index]?.name, generated = generatedOf(lt.index), there = shownName(lt.index), nb = live?.names.get(lt.index);
          const h = Math.max(34, (nb?.h ?? 0) * s + 8), left = (nb?.x ?? b.x + 2) * s - 6, top = nb ? nb.y * s + (nb.h * s - h) / 2 : b.y * s + (b.h * s - h) / 2;
          const want = Math.max((b.x + b.w) * s - Math.max(left, b.x * s) - 4, 170), width = Math.min(want, g.wMm * s - 8);
          return <InlineName key={`n${lt.index}`} box={{ left: Math.max(4, Math.min(Math.max(left, b.x * s), g.wMm * s - width - 4)), top: Math.max(top, 0), width, height: h }}
            end={p.endName} value={editing.start} placeholder={generated} label={t("editor.rename_tile", { name: typed || there })}
            onDone={(v, byKey) => {
              setEditing(null);
              if (byKey) backToTile(lt.index); // at once: the next key may already be on its way
              if (v == null || v === editing.start) return; // thrown away, or left as it was
              // Empty: the generated name is back. Anything the person typed is kept as typed, even where it equals the generated
              // one: the name then stays when the generated one changes.
              const next = v.trim() || undefined;
              if (next !== typed) p.onName?.(editing.tile, next, editing.of);
            }} />;
        })()}
        {p.mode === "edit" && editing && "page" in editing && editing.page === p.page && bandOn && (() => {
          const tb = live?.title, h = 34;
          const left = tb ? tb.x * s - 6 : g.padMm * s, top = tb ? tb.y * s + (tb.h * s - h) / 2 : Math.max(0, (g.topMm * s - h) / 2);
          return <InlineName key="page" box={{ left, top: Math.max(0, top), width: (g.padMm + gridW) * s - left, height: h }}
            end={p.endName} value={editing.start} placeholder={t("inspector.page_title")} label={t("editor.rename_page")}
            onDone={(v) => { setEditing(null); if (v == null || v === editing.start) return; p.onPageTitle?.(v.trim(), editing.page); }} />;
        })()}
        {cells.map((c) => {
          const key = `${c.col},${c.row}`;
          const on = () => setHover((h) => ({ ...h, cell: key }));
          const off = () => setHover((h) => (h.cell === key ? { ...h, cell: undefined } : h));
          return (
            <button class={`cell${p.blank ? " blank" : ""}`} data-cell={key} style={{ left: c.b.x * s, top: c.b.y * s, width: c.b.w * s, height: c.b.h * s }} aria-label={t("editor.add_cell")}
              onPointerEnter={on} onPointerLeave={off} onFocus={(e) => (e.currentTarget as HTMLElement).matches(":focus-visible") && on()} onBlur={off}
              onClick={(e) => p.onCell(insertOf(c), (e.currentTarget as HTMLElement).getBoundingClientRect(), [c.col, c.row])}>
              {p.blank && <Icon name="plus" />}
            </button>
          );
        })}
      </Glass>
      </Pager>
    </div>
    {/* A row of its own: over the design it covered the page's name and "Add page".  @req HA-170 */}
    {(p.pictureNote || !!p.held?.length) && <div class={`would-run picture-fault${p.held?.length ? " asks" : ""}`} role="status" aria-live="polite">
      {p.pictureNote}
      {!!p.held?.length && <div class="held">{t("picture.held", { address: p.held.map(asRead).join(", ") })} <button type="button" class="btn text" onClick={() => p.onLoadPictures?.(p.held!)}>{t("picture.load")}</button> <button type="button" class="btn text" onClick={() => p.onLeavePictures?.(p.held!)}>{t("picture.leave")}</button></div>}
    </div>}
    {/* One slot of one height in every state, outside the glass's room: the add buttons, or the AI's draft, answer or
        error in their place. What is shown changes; the glass does not move, and nothing is drawn over anything. */}
    <div class="addslot">
      {more && (
        <div class={`addrow${unseen || p.aside ? " unseen" : ""}`} aria-hidden={unseen || !!p.aside || undefined} inert={unseen || !!p.aside || undefined}>
          {p.aiFirst && p.onAi && <button class="cell more ai first" onClick={p.onAi}><Icon name="creation" /><span>{t("ailine.add")}</span></button>}
          <button class="cell more" title={t("editor.add_more")}
            onClick={(e) => p.onMore!((e.currentTarget as HTMLElement).getBoundingClientRect())}>
            <Icon name="plus" /><span>{t("editor.add_more_short")}</span>
          </button>
          {!p.aiFirst && p.onAi && <button class="cell more ai" onClick={p.onAi}><Icon name="creation" /><span>{t("ailine.add")}</span></button>}
        </div>
      )}
      {p.aside}
      {p.mode === "try" && <TryBar control={tried} more={p.skipped ? t("editor.try.skipped", { n: p.skipped }) : ""} />}
    </div>
    </>
  );
}
