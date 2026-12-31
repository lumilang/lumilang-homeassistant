import type { Board, Compiled, Design, LaidPage, LaidTile, Size } from "../api/types";
import type { Hass } from "../hass";
import { resizeTile, type Place } from "./design";
import { localCompile } from "./layout";

/** What a resize does to the screen it is on: the screen as it would be laid, and the tiles it moves or takes off. */
export interface ResizeFate {
  /** The design at that size, and its compile (with the screen to draw where `compile` gave it). */
  design: Design;
  compiled: Compiled;
  /** The screen after the resize (the tile is on it unless `away` holds it). */
  laid: LaidPage;
  /** Tiles that land in another cell than now, the resized one apart. */
  shifted: number[];
  /** Tiles that leave this screen for the next (the resized one too, when it no longer fits here). */
  away: number[];
}

const same = (a: LaidTile, b: LaidTile) => a.col === b.col && a.row === b.row && a.span === b.span && a.rows === b.rows;

/** The fate of tile `index` (at `at` in `design`) resized to `size`, on the screen `screen` now shows: the editor's own layout, the compile's rules. */
export function resizeFate(design: Design, board: Board, hass: Hass | undefined, at: Place, index: number, size: Size, screen: LaidPage,
  compile?: (d: Design) => Compiled | null): ResizeFate {
  // The browser's compile where it has one: it keeps each screen to the panel's widget budget, as the glass will.
  const resized = resizeTile(design, at, size);
  const next = compile?.(resized) ?? localCompile(resized, board, hass);
  const laid = next.layout.find((l) => l.page === screen.page) ?? { page: screen.page, tiles: [] };
  const now = new Map(screen.tiles.map((t) => [t.index, t]));
  const after = new Map(laid.tiles.map((t) => [t.index, t]));
  return {
    design: resized,
    compiled: next,
    laid,
    shifted: laid.tiles.filter((t) => t.index !== index && !(now.has(t.index) && same(now.get(t.index)!, t))).map((t) => t.index),
    away: screen.tiles.filter((t) => !after.has(t.index)).map((t) => t.index),
  };
}
