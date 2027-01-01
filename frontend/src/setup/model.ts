/* A new design's setup (docs/ux/journey.md §2, display-fleet HA-48): what it chooses, the defaults it starts from, and the
 * design those choices make. Nothing here is sent anywhere before Finish. */
import type { Board, Compiled, Design, Layout, Page, Shown, Size, Tile } from "../api/types";
import { SCROLLING } from "../api/types";
import type { Hass } from "../hass";
import { areaOf, friendlyName } from "../hass";
import { gridFor, typedTitled, localCompile, MAX_SHEETS, pagesOf, pickLayout, seated, sectionOf } from "../model/layout";
import { features, newTile, sizeSpan } from "../model/tiles";
import { ALL_FEATURED, readyFor } from "./featured";
import type { Remix } from "./remix";
import { STANDARD } from "../compile/styles";

/** The board step's answers; `panel_id`, the user's own panel the display goes on at Finish (none: a model only). */
export interface Start { name: string; board: string; area_id: string | null; panel_id?: string | null; auto?: boolean;
  /** "Design with AI" was pressed at the board step (HA-172). */
  ai?: boolean;
  /** What the panel shows now, which the design starts from (HA-299): its tiles stay as they are until removed. */
  from?: Shown;
  /** The name of that panel, which the devices step is then all there is to. */
  panel_name?: string }

/** What the setup has chosen: the board step's answers, a layout, a style (a look: spec.py's or `custom:<id>`), the
 * devices in the order they were added, and the style's colours remixed into a theme (made on Finish, worn instead). */
export interface Choice extends Start {
  layout: Layout; theme: string; picked: string[]; remix?: Remix | null; look?: string;
  /** A promoted design to start from (featured.ts), or `ai`: the editor's AI sheet makes it (HA-58). */
  start?: string | null;
}

/** The look a choice is drawn in: a remix is a custom theme, whose document is the panel's look (editor.md "Themes"). */
export const lookFor = (c: Pick<Choice, "theme" | "remix">): string => (c.remix ? "panel" : c.theme);

export const DEFAULT_STYLE = "ha";

/** Widgets the setup proposes that are no device (tiles.py `NO_ENTITY`): picked as `tile:<kind>`, on the first page. */
export const PROPOSED = ["clock", "energy"] as const;
export const TILE = "tile:";
export const tileKind = (id: string): string | null => (id.startsWith(TILE) ? id.slice(TILE.length) : null);
export const BUILTIN_STYLES = ["ha", "ha_light", "ha_dark", "panel"] as const;

/** The layout a new design starts on: one document for every touch screen (HA-311); the grid where nothing scrolls, which
 * a round or narrow glass shows one tile a screen by itself (one tile at a time is no choice any more, HA-58). */
export const naturalLayout = (board: Board): Layout => (board.touch && !gridFor(board, undefined, undefined, false).focus ? "flow" : "grid");

/** The style a new design starts on: the one in Home Assistant's light or dark mode, else the one that follows it. */
export const styleFor = (hass: Pick<Hass, "themes">): string =>
  hass.themes?.darkMode === true ? "ha_dark" : hass.themes?.darkMode === false ? "ha_light" : DEFAULT_STYLE;

export const initialChoice = (s: Start, board: Board, theme: string = DEFAULT_STYLE): Choice => ({
  ...s, layout: s.from ? s.from.layout ?? "grid" : naturalLayout(board), theme: s.from?.theme ?? theme, picked: [...new Set((s.from?.pages ?? []).flatMap((p) => p.tiles.flatMap((x) => pickOf(x) ?? [])))],
  ...(s.from?.look ? { look: s.from.look } : {}),
});

/** What the devices step knows a tile by: its device, or a proposed widget; null for any other, which it leaves alone. */
const pickOf = (x: Tile): string | null => x.entity ?? ((PROPOSED as readonly string[]).includes(x.tile ?? "") ? `${TILE}${x.tile}` : null);

/** The pages a design started from, without what was removed; what was added goes on its room's page, else a new one. */
function pagesKept(from: Page[], c: Pick<Choice, "name" | "area_id" | "picked">, hass: Hass): Page[] {
  const had = new Set(from.flatMap((p) => p.tiles.map(pickOf)));
  const pages = from.map((p) => ({ ...p, tiles: p.tiles.filter((x) => { const id = pickOf(x); return !id || c.picked.includes(id); }) }));
  const roomsOf = from.map((p) => new Set(p.tiles.map((x) => x.entity && areaOf(hass, x.entity))));
  for (const page of pagesFrom({ ...c, picked: c.picked.filter((id) => !had.has(id)) }, hass)) {
    if (!page.tiles.length) continue;
    const room = page.tiles.find((x) => x.entity)?.entity;
    const at = room ? roomsOf.findIndex((r) => r.has(areaOf(hass, room))) : 0;
    if (pages[at]) pages[at].tiles.push(...page.tiles);
    else pages.push(page);
  }
  // A tile that opens a page names it by its place: an emptied page stays then, or the tile would open another.
  const full = pages.some((p) => p.tiles.some((x) => x.tile === "page")) ? pages : pages.filter((p) => p.tiles.length);
  return full.length ? full : [{ ...(pages[0] ?? {}), tiles: [] }];
}

/** Section groups (spec.py `SECTIONS`) in the order a sections page shows them, for the catalogue's kinds. */
export const KINDS = ["lights", "switches", "climate", "covers", "security", "media", "scenes", "sensors", "other"] as const;
export type Kind = (typeof KINDS)[number];
export const kindOf = (entity: string): Kind => sectionOf(entity) as Kind;

/**
 * The devices the layout and style cards are drawn with before any are picked: the room's (else the house's), one of each
 * kind first in the order a sections page shows them (a light, a switch, the heating…), so every layout has something
 * of its own to show. At most `n`.
 */
export function sampleOf(hass: Hass, area: string | null, ids: string[], n = 6): string[] {
  const inRoom = area ? ids.filter((id) => areaOf(hass, id) === area) : [];
  const pool = inRoom.length >= 3 ? inRoom : ids;
  const rank = (id: string) => KINDS.indexOf(kindOf(id));
  const sorted = [...pool].sort((a, b) => rank(a) - rank(b));
  const seen = new Set<Kind>(), out: string[] = [];
  for (const id of sorted) if (out.length < n && !seen.has(kindOf(id))) { seen.add(kindOf(id)); out.push(id); }
  for (const id of sorted) if (out.length < n && !out.includes(id)) out.push(id);
  return out;
}

/**
 * The pages the picked devices fill: one per room, in the order each room's first device was added, titled with the
 * room; the design's own room (or, without one, the design's name) is the first page, and takes the devices with no room.
 */
export function pagesFrom(c: Pick<Choice, "name" | "area_id" | "picked">, hass: Hass): Page[] {
  const first = c.area_id ?? "";
  const title = (k: string) => (k ? hass.areas?.[k]?.name ?? c.name : c.name);
  const pages = new Map<string, Page>([[first, { title: title(first), tiles: [] }]]);
  for (const id of c.picked) {
    const kind = tileKind(id);
    if (kind) { pages.get(first)!.tiles.push({ tile: kind }); continue; }
    const a = areaOf(hass, id);
    const k = a && hass.areas?.[a] ? a : first;
    if (!pages.has(k)) pages.set(k, { title: title(k), tiles: [] });
    pages.get(k)!.tiles.push(newTile(id, hass.states[id]));
  }
  const out = [...pages.values()].filter((p, i) => i === 0 || p.tiles.length);
  return out[0].tiles.length || out.length === 1 ? out : out.slice(1);
}

/** The layouts whose pages hold more than one small room: not those that give a page's first tile the glass. */
const SHARED: Layout[] = ["grid", "scroll", "carousel", "list", "sections"];

/** A page with this few tiles has room for a light's slider: more sliders leave a finger little to swipe a page by. */
const FEW = 3;

const dims = (hass: Hass) => (t: Tile) => features(hass.states[t.entity ?? ""]).some((f) => f.key === "brightness");

/**
 * A room's page as the glass is best used: neighbouring rooms that each take at most half a screen share one while they
 * fit it ("Pantry · Study"), and a grid page fills the glass: its few lights with their slider where that costs no screen, its
 * biggest tiles lower where that saves one.
 */
export function arrange(pages: Page[], base: Design, hass: Hass, board: Board, layout: Layout): Page[] {
  // A page that scrolls: each room its own, its few lights with their slider.
  if (layout === "flow") return pages.map((p) => (p.tiles.filter(dims(hass)).length > FEW ? p : { ...p, tiles: p.tiles.map((t) => (dims(hass)(t) ? { ...t, size: "2x1" } : t)) }));
  const grid = gridFor(board, base.header, undefined, typedTitled(base));
  if (grid.focus || !SHARED.includes(layout)) return pages;
  // Beside another page, so its dots take their band.
  const others = pages.length > 1 ? [{ tiles: [] }] : [];
  const screens = (tiles: Tile[]) => localCompile({ ...base, layout: "grid", pages: [{ tiles, fill: true }, ...others] }, board, hass).layout.filter((s) => s.tiles.length);
  const small = (tiles: Tile[]) => {
    const [first, ...more] = screens(tiles);
    return !more.length && 2 * seated(first).tiles.reduce((cells, t) => cells + t.span * t.rows, 0) <= grid.columns * grid.rows;
  };
  const out: (Page & { shares: boolean })[] = [];
  for (const page of pages) {
    const last = out.at(-1), shares = small(page.tiles);
    if (last?.shares && shares && screens([...last.tiles, ...page.tiles]).length === 1) {
      out[out.length - 1] = { ...last, title: `${last.title} · ${page.title}`, tiles: [...last.tiles, ...page.tiles] };
    } else out.push({ ...page, shares });
  }
  const sheets = (all: { tiles: Tile[] }[]) => localCompile({ ...base, layout: "grid", pages: all.map((p) => ({ tiles: p.tiles })) }, board, hass).sheets ?? 0;
  const done: Page[] = out.map(({ shares: _, ...page }) => page);
  // The panel turns its pages itself while they bring no more sheets than one document takes.
  const turns = (k: number, tiles: Tile[]) => sheets(done.map((p, i) => (i === k ? { tiles } : p))) <= Math.max(MAX_SHEETS, sheets(done));
  const holes = (tiles: Tile[]) => screens(tiles).some((s) => s.tiles.reduce((cells, t) => cells + t.span * t.rows, 0) < (s.rows ?? 1) * grid.columns);
  done.forEach((page, k) => {
    if (pickLayout(layout, board, grid)[0] !== "grid") return;
    const sized = (from: Size, when: (t: Tile) => boolean) => page.tiles.map((t): Tile => (t.size === from && when(t) ? { ...t, size: "2x1" } : t));
    const now = screens(page.tiles).length;
    const wide = sized("1x1", dims(hass)), low = sized("2x2", () => true);
    const tiles = screens(low).length < now && turns(k, low) ? low
      : grid.columns > 1 && page.tiles.length <= FEW && screens(wide).length === now && turns(k, wide) ? wide : page.tiles;
    // Big tiles a row apart can close a cell in that no tile reaches: seated first, they start in the same rows.
    const big = [...tiles].sort((a, b) => sizeSpan(b.size ?? "1x1")[1] - sizeSpan(a.size ?? "1x1")[1]);
    done[k] = { ...page, fill: true, tiles: holes(tiles) && !holes(big) && screens(big).length <= screens(tiles).length ? big : tiles };
  });
  return done;
}

/** The design the choices stand for (`base`: the one designs/create made, or a stand-in for drawing). A layout the board
 * shows anyway is left unset, as a design that chooses nothing; HA's look is the default and is left as created. */
export function designOf(c: Choice, base: Design, hass: Hass, board: Board, devices: string[] = c.picked): Design {
  const f = ALL_FEATURED.find((x) => x.id === c.start && readyFor(x, hass));
  // Its pages fill the glass, each in its own layout; `flow` would hold for every page.
  const layout = f?.pages && c.layout === "flow" ? "grid" : c.layout;
  const rooms = (d: Design) => (c.from ? pagesKept(c.from.pages, { ...c, picked: devices }, hass) : arrange(pagesFrom({ ...c, picked: devices }, hass), d, hass, board, layout));
  const d: Design = { ...base, name: c.name, board: c.board, area_id: c.area_id, pages: devices.length || c.from ? rooms(base) : base.pages };
  if (c.from?.header) d.header = c.from.header;
  if (c.from?.pictures) d.pictures = c.from.pictures; // none allowed ([]) goes along too (HA-287)
  // A promoted design: its pages first, each in its own layout, then the devices added on pages of their own.
  if (f?.pages) {
    const own = f.pages(hass, c.area_id, Object.keys(hass.states)).map((p) => (f.layout ? { ...p, layout: f.layout } : p));
    d.pages = [...own, ...(devices.length ? rooms(base) : [])];
  }
  // A Clock tile shows the time: the line over the grid shows the page's title instead, so the time is not there twice.
  if (!base.header && !c.from && d.pages.some((p) => p.tiles.some((x) => x.tile === "clock"))) d.header = "title";
  if (layout !== "grid") d.layout = layout;
  else delete d.layout;
  if (c.theme !== DEFAULT_STYLE || base.theme) d.theme = c.theme;
  if (c.look && c.look !== STANDARD) d.look = c.look;
  else delete d.look;
  return d;
}

/** A stand-in design for drawing a choice before anything exists. */
export const draft = (c: Choice): Design => ({ id: "setup", name: c.name, board: c.board, area_id: c.area_id, rev: 0, panels: [], pages: [{ title: c.name, tiles: [] }] });

/** One page of the design as the compile cuts it: its screens, and whether its last screen takes no more. */
export interface PageFill { page: number; title: string; tiles: number; screens: number; full: boolean }

/**
 * Each design page's screens, and whether one more device would start another (`compile` the compile the glass shows:
 * the grid's rows, a scroller's widget budget). The probe is a copy of the page's last tile at the smallest size.
 */
export function fillOf(design: Design, compile: (d: Design) => Compiled): PageFill[] {
  const now = compile(design);
  return design.pages.map((p, i) => {
    const screens = pagesOf(now, design, i).length;
    const last = p.tiles.at(-1);
    let full = false;
    if (last) {
      const probe: Design = { ...design, pages: design.pages.map((q, k) => (k === i ? { ...q, tiles: [...q.tiles, { ...last, size: "1x1" }] } : q)) };
      full = pagesOf(compile(probe), probe, i).length > screens;
    }
    return { page: i, title: p.title ?? "", tiles: p.tiles.length, screens, full };
  });
}

/** Whether a page in `layout` scrolls (its screens are cut only by the widget budget). */
export const scrolls = (layout: Layout | undefined) => !!layout && SCROLLING.includes(layout);

export const nameOf = (hass: Hass, id: string) => friendlyName(hass, id);
