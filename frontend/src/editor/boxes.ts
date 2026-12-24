/* Where the renderer put each tile of the frame it just drew: the virtual panel's `tree()` (display-fleet
 * lumilang/TREEDUMP.md's @@W records), by the tile's flat index (its node id is `t<index>`), and the grid holding them;
 * and the editor's own "+" cells (`c<col>_<row>`, marks.ts) with the grid they are laid in. */
import type { Box } from "../model/layout";

export interface Boxes { tiles: Map<number, Box>; grid?: Box; /** Cells by "col,row", and the grid they sit in. */ cells: Map<string, Box>; cellGrid?: Box }

const TILE = /^t(\d+)$/, CELL = /^c(\d+)_(\d+)$/, GRID = /^grid\d*$/;

/** The tiles', cells' and grids' boxes among a frame's laid-out nodes. */
export function boxesOf(nodes: { name?: string; x: number; y: number; w: number; h: number }[]): Boxes {
  const boxes: Boxes = { tiles: new Map(), cells: new Map() };
  for (const n of nodes) {
    const t = TILE.exec(n.name ?? ""), c = CELL.exec(n.name ?? ""), box = { x: n.x, y: n.y, w: n.w, h: n.h };
    if (t && !boxes.tiles.has(+t[1])) boxes.tiles.set(+t[1], box);
    if (c && !boxes.cells.has(`${c[1]},${c[2]}`)) boxes.cells.set(`${c[1]},${c[2]}`, box);
    if (GRID.test(n.name ?? "") && !boxes.grid) boxes.grid = box; // `grid<k>`: a page of a document of every page
    if (n.name === "cg" && !boxes.cellGrid) boxes.cellGrid = box;
  }
  return boxes;
}
