import type { Board, InstallBoard, Panel } from "../api/types";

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

/** An editor board as the install dialog lists one, for an integration that has no `install/boards` yet. */
export function installBoardOf(b: Board): InstallBoard {
  return { id: b.id, name: b.name, vendor: b.vendor, chip: null, px: [b.w, b.h], mm: mm(b), diagonal_in: inches(b), shape: b.shape, touch: b.touch, kind: b.kind ?? "lcd", experimental: false, note: b.note };
}

/** What the install dialog's list is asked: text matches name, vendor, chip, resolution or inches ("4.0", "480x480"). */
export interface BoardQuery { text?: string; chip?: string }

/** The one place the install dialog gets boards from: the integration, which asks the fleet API and falls back to the boards compiled into the panel image (HA-85). */
export interface BoardSource {
  listBoards(query?: BoardQuery): Promise<InstallBoard[]>;
  fetchSetup(id: string): Promise<InstallBoard | null>;
}

const hay = (b: InstallBoard) => [b.name, b.vendor, b.chip, b.px && `${b.px[0]}x${b.px[1]}`, b.diagonal_in && `${b.diagonal_in}`, b.kind, b.shape].filter(Boolean).join(" ").toLowerCase();

export function searchBoards(all: InstallBoard[], q: BoardQuery = {}): InstallBoard[] {
  const words = (q.text ?? "").toLowerCase().split(/\s+/).filter(Boolean);
  return all.filter((b) => words.every((w) => hay(b).includes(w.replace("×", "x"))) && (!q.chip || (b.chip ?? "").toLowerCase() === q.chip.toLowerCase()));
}

export function boardSource(api: { installBoards?(query?: string): Promise<InstallBoard[]>; installSetup?(id: string): Promise<InstallBoard | null> }, fallback: () => InstallBoard[]): BoardSource {
  const all = async (q?: string) => api.installBoards?.(q).catch(fallback) ?? fallback();
  return {
    listBoards: async (query) => searchBoards(await all(query?.text), query),
    fetchSetup: async (id) => (api.installSetup ? api.installSetup(id).catch(() => null) : (await all()).find((b) => b.id === id) ?? null),
  };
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

/** `board` as a panel showing design `designId` announces it: a catalogue board names no features, the panel does (mdi
 * icons, themes), and its glass (size, dpi, shape) is the one it draws on: the editor draws on that glass too. The
 * catalogue board is the fallback for a design no panel shows. */
export function shownOn(board: Board, panels: Panel[], designId: string | undefined): Board {
  const d = designId ? panels.find((p) => p.design_id === designId && p.display?.w && p.display.h)?.display : undefined;
  if (!d) return board;
  const caps = [...new Set([...(board.caps ?? []), ...(d.caps ?? [])])].sort();
  const shape = d.shape === "round" ? "round" : "rect";
  // The panel's own glass wins over the catalogue's (a 329 dpi panel of a 326 dpi model): the editor draws what it draws.
  if (d.w === board.w && d.h === board.h && (d.dpi ?? board.dpi) === board.dpi && shape === board.shape) return caps.length ? { ...board, caps } : board;
  const glass: Glass = { w: d.w, h: d.h, dpi: d.dpi ?? board.dpi, shape, touch: board.touch, color: board.color, nodes: board.nodes, ...(caps.length ? { caps } : {}) };
  return { ...customBoard(customId(glass), glass), name: board.name };
}

/** Whether two glasses are one: width, height and round or not. */
const sameGlass = (a: { w: number; h: number; shape?: string }, b: { w: number; h: number; shape?: string }) =>
  a.w === b.w && a.h === b.h && (a.shape === "round") === (b.shape === "round");

/** The panels a design is shown on whose announced glass differs from `board`'s, when that is every one of them. */
export function panelsOffGlass(design: { panels: string[] }, board: Board, panels: Panel[]): (Panel & { display: NonNullable<Panel["display"]> })[] {
  const shown = panels.filter((p) => design.panels.includes(p.panel_id) && p.display?.w && p.display.h) as (Panel & { display: NonNullable<Panel["display"]> })[];
  return shown.length && !shown.some((p) => sameGlass(p.display, board)) ? shown : [];
}
/** A panel's glass in words: `480 × 320 px`, then `round` (in the reader's language) where it is round. */
export const glassWords = (d: { w: number; h: number; shape?: string }, round: string) => `${d.w} × ${d.h} px${d.shape === "round" ? `, ${round}` : ""}`;
/** The board a panel draws on: its own where the catalogue has it, else a custom glass of what it announced. */
export function boardOfPanel(p: Panel, boards: Board[]): string {
  const d = p.display!;
  const own = boards.find((b) => b.id === p.board);
  // Its catalogue board only where that is the glass it announced (not a rotated or overridden one).
  if (own && sameGlass(own, d)) return own.id;
  return customId({ w: d.w, h: d.h, dpi: d.dpi ?? 160, shape: d.shape === "round" ? "round" : "rect" });
}

/** Prices show only when every board has one: a missing price next to others reads as "free". */
export const allPriced = (boards: Board[]) => boards.every((b) => b.price_usd != null);
