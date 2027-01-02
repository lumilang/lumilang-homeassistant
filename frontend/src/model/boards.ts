import type { Board, Panel } from "../api/types";

/* display.py BOARDS (the product boards) with the names the board files give; used until boards/list answers. */
export const FALLBACK_BOARDS: Board[] = [
  { id: "esp32_8048s070c", name: 'ESP32-8048S070 7"', w: 800, h: 480, dpi: 133, shape: "rect", touch: true, color: "rgb565", nodes: 200, product: true },
  { id: "dlc35010r", name: 'Elecrow CrowPanel 3.5"', w: 480, h: 320, dpi: 165, shape: "rect", touch: true, color: "rgb565", nodes: 200, price_usd: 27.12, product: true, recommended: true },
  { id: "esp32_2432s024", name: 'ESP32-2432S024 2.4"', w: 320, h: 240, dpi: 167, shape: "rect", touch: true, color: "rgb565", nodes: 100, product: true },
  { id: "amoled_143", name: 'AMOLED round 1.43"', w: 466, h: 466, dpi: 326, shape: "round", touch: true, color: "rgb565", nodes: 200, product: true },
  { id: "gc9a01", name: 'GC9A01 round 1.28"', w: 240, h: 240, dpi: 188, shape: "round", touch: true, color: "rgb565", nodes: 100, product: true },
];

export const DEFAULT_BOARD = "dlc35010r";

export const mm = (b: Board): [number, number] => b.mm ?? [(b.w / b.dpi) * 25.4, (b.h / b.dpi) * 25.4];
export const inches = (b: Board): number => b.diagonal_in ?? Math.hypot(b.w, b.h) / b.dpi;

/** Product boards, largest glass first (the board picker's order). */
export function productBoards(all: Board[]): Board[] {
  return all.filter((b) => b.product !== false).sort((a, b) => inches(b) - inches(a));
}

export function recommended(all: Board[]): string {
  return all.find((b) => b.recommended)?.id ?? (all.some((b) => b.id === DEFAULT_BOARD) ? DEFAULT_BOARD : all[0]?.id);
}

/** A glass of its own (HA-57): what a design stores as `board` in place of a catalogue id (designs.py `board_ref`). */
export interface Glass { w: number; h: number; dpi: number; shape?: "rect" | "round"; touch?: boolean; color?: string; nodes?: number; caps?: string[] }

/** The editor holds every board as an id: a glass of its own is `custom:` and its stored fields, whole, so a save
 * writes back exactly what was read. */
const CUSTOM = "custom:";
export const isCustom = (id: string | null | undefined): boolean => !!id && id.startsWith(CUSTOM);
export const customId = (g: Glass): string => CUSTOM + JSON.stringify(Object.fromEntries(Object.entries(g).sort(([a], [b]) => a.localeCompare(b))));
export function glassOf(id: string): Glass | null {
  if (!isCustom(id)) return null;
  try {
    const g = JSON.parse(id.slice(CUSTOM.length));
    return g && [g.w, g.h, g.dpi].every((v) => typeof v === "number" && v > 0) ? g : null;
  } catch {
    return null;
  }
}
/** The bounds the custom glass step takes (HA-57). */
export const CUSTOM_PX = [64, 4096] as const, CUSTOM_DPI = [50, 600] as const;

/** A custom glass as a board: touch and RGB565 unless it says otherwise, the default widget budget. */
export function customBoard(id: string, g: Glass): Board {
  const round = g.shape === "round";
  return { id, name: `${g.w} × ${g.h} · ${g.dpi} dpi${round ? " ◯" : ""}`, w: g.w, h: g.h, dpi: g.dpi, shape: round ? "round" : "rect", touch: g.touch !== false, color: g.color ?? "rgb565", nodes: g.nodes ?? 100, product: false, ...(g.caps ? { caps: g.caps } : {}) };
}

/** Every board reference as the API stores it (a catalogue id or a glass) to the editor's id, and back. */
export function boardsIn<T>(v: T): T { return walk(v, (b) => (b && typeof b === "object" && "w" in b ? customId(b as Glass) : b)) as T; }
export function boardsOut<T>(v: T): T { return walk(v, (b) => (typeof b === "string" && isCustom(b) ? glassOf(b) ?? b : b)) as T; }
function walk(v: unknown, fn: (board: unknown) => unknown): unknown {
  if (Array.isArray(v)) return v.map((x) => walk(x, fn));
  if (!v || typeof v !== "object") return v;
  return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, k === "board" ? fn(x) : walk(x, fn)]));
}

export function boardById(all: Board[], id: string | null | undefined): Board {
  const g = id ? glassOf(id) : null;
  if (g) return customBoard(id!, g);
  return all.find((b) => b.id === id) ?? all.find((b) => b.id === recommended(all)) ?? all[0];
}

/** The panels that show design `designId` on a glass of another size than `board`, the one it was designed for. */
export const otherSizes = (board: Board, panels: Panel[], designId: string | undefined): Panel[] =>
  panels.filter((p) => designId && p.design_id === designId && p.display?.w && p.display.h && !sameGlass(p.display, board));

/** Which panel a design is looked at on: the one picked, else, where no panel showing it has the size it was designed for, the first that shows it, so the
 * editor counts the pages that hang on the wall. "": the size it was designed for. */
export function viewedOn(board: Board, panels: Panel[], designId: string | undefined, picked?: string): string {
  const others = otherSizes(board, panels, designId);
  if (picked === "" || others.some((p) => p.panel_id === picked)) return picked!;
  const own = panels.some((p) => p.design_id === designId && p.display?.w && p.display.h && sameGlass(p.display, board));
  return own ? "" : others[0]?.panel_id ?? "";
}

/** `board`, the one a design was made for, as a panel of that size showing it announces it: a catalogue board names no
 * features, the panel does (mdi icons, themes), and the dpi it draws at. `view`: a panel of another size to see it on. */
export function shownOn(board: Board, panels: Panel[], designId: string | undefined, view?: string): Board {
  const on = designId ? panels.filter((p) => p.design_id === designId && p.display?.w && p.display.h) : [];
  const d = (on.find((p) => p.panel_id === view) ?? on.find((p) => sameGlass(p.display!, board)))?.display;
  return d ? onGlass(board, d) : board;
}

/** `board` with the glass a panel announced: its own size, dpi and shape, under the board's name while it is that
 * board's size, else named by its own: a model's name beside another size names two panels. */
export function onGlass(board: Board, d: NonNullable<Panel["display"]>): Board {
  const caps = [...new Set([...(board.caps ?? []), ...(d.caps ?? [])])].sort();
  const shape = d.shape === "round" ? "round" : "rect";
  // The panel's own glass wins over the catalogue's (a 329 dpi panel of a 326 dpi model): the editor draws what it draws.
  const nodes = Math.max(d.nodes ?? 0, board.nodes); // a browser panel takes more widgets than a size alone says (HA-306)
  if (d.w === board.w && d.h === board.h && (d.dpi ?? board.dpi) === board.dpi && shape === board.shape && nodes === board.nodes) return caps.length ? { ...board, caps } : board;
  const glass: Glass = { w: d.w, h: d.h, dpi: d.dpi ?? board.dpi, shape, touch: board.touch, color: board.color, nodes, ...(caps.length ? { caps } : {}) };
  return { ...customBoard(customId(glass), glass), name: d.w === board.w && d.h === board.h ? board.name : customBoard("", glass).name };
}

/** The glass a screen file is drawn on: that of a panel showing it, as the panel announced it, else the one it was drawn
 * for. Undefined where neither is known: on any other glass its parts would lie elsewhere than on a panel. */
export function boardOfScreen(boards: Board[], panels: Panel[], screen: { file: string; board?: string | null } | undefined): Board | undefined {
  const on = panels.filter((p) => p.file === screen?.file);
  const p = on.find((x) => x.display?.w && x.display.h);
  if (p) return onGlass(boardById(boards, p.board), p.display!);
  const known = [...on.map((x) => x.board), screen?.board].find((id) => id && (glassOf(id) || boards.some((b) => b.id === id)));
  return known ? boardById(boards, known) : undefined;
}

/** Whether two glasses are one: width, height and round or not. */
const sameGlass = (a: { w: number; h: number; shape?: string }, b: { w: number; h: number; shape?: string }) =>
  a.w === b.w && a.h === b.h && (a.shape === "round") === (b.shape === "round");

/** A panel's glass in words: `480 × 320 px`, then `round` (in the reader's language) where it is round. */
export const glassWords = (d: { w: number; h: number; shape?: string }, round: string) => `${d.w} × ${d.h} px${d.shape === "round" ? `, ${round}` : ""}`;
/** What a browser panel nobody has opened yet is taken for until it says its size: a tablet on the wall. */
const TABLET: Glass = { w: 1280, h: 800, dpi: 96, shape: "rect" };

/** Whether a panel's glass is known, or as good as. */
export const hasGlass = (p: Panel): boolean => p.sized === false || !!(p.display?.w && p.display.h);

/** The board a panel draws on: its own where the catalogue has it, else a custom glass of what it announced. */
export function boardOfPanel(p: Panel, boards: Board[]): string {
  if (p.virtual && p.sized === false) return customId(TABLET);
  const d = p.display!;
  const own = boards.find((b) => b.id === p.board);
  // Its catalogue board only where that is the glass it announced (not a rotated or overridden one).
  if (own && sameGlass(own, d)) return own.id;
  return customId({ w: d.w, h: d.h, dpi: d.dpi ?? 160, shape: d.shape === "round" ? "round" : "rect", ...(p.virtual && d.nodes ? { nodes: d.nodes } : {}) });
}

/** Prices show only when every board has one: a missing price next to others reads as "free". */
export const allPriced = (boards: Board[]) => boards.every((b) => b.price_usd != null);
