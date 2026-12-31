/* Where the renderer put each tile of the frame it just drew: the virtual panel's `tree()` (display-fleet
 * lumilang/TREEDUMP.md's @@W records), by the tile's flat index (its node id is `t<index>`), and the grid holding them;
 * and the editor's own "+" cells (`c<col>_<row>`, marks.ts) with the grid they are laid in. */
import type { Box } from "../model/layout";

export interface Boxes { tiles: Map<number, Box>; /** The first text of each tile (its name) and of the header band (the page title), where the renderer drew them (HA-213). */ names: Map<number, Box>; title?: Box; grid?: Box; /** Cells by "col,row", and the grid they sit in. */ cells: Map<string, Box>; cellGrid?: Box; /** The page dots, left to right; of too many pages the count that stands for them, alone. */ dots: Box[] }

const TILE = /^t(\d+)$/, CELL = /^c(\d+)_(\d+)$/, GRID = /^grid\d*$/;

/** The tiles', cells' and grids' boxes among a frame's laid-out nodes. */
export function boxesOf(nodes: { name?: string; type?: string; hidden?: boolean; x: number; y: number; w: number; h: number; depth?: number }[]): Boxes {
  const boxes: Boxes = { tiles: new Map(), names: new Map(), cells: new Map(), dots: [] };
  for (const n of nodes) {
    const t = TILE.exec(n.name ?? ""), c = CELL.exec(n.name ?? ""), box = { x: n.x, y: n.y, w: n.w, h: n.h };
    if (t && !boxes.tiles.has(+t[1])) boxes.tiles.set(+t[1], box);
    if (c && !boxes.cells.has(`${c[1]},${c[2]}`)) boxes.cells.set(`${c[1]},${c[2]}`, box);
    if (GRID.test(n.name ?? "") && !boxes.grid) boxes.grid = box; // `grid<k>`: a page of a document of every page
    if (n.name === "cg" && !boxes.cellGrid) boxes.cellGrid = box;
  }
  // The name is the first label inside a tile (top, then left); the title the first inside the header band.
  const first = (inside: Box) => {
    let best: Box | undefined;
    for (const n of nodes) {
      if (n.type !== "label" || n.x < inside.x - 0.5 || n.y < inside.y - 0.5 || n.x + n.w > inside.x + inside.w + 0.5 || n.y + n.h > inside.y + inside.h + 0.5) continue;
      if (!best || n.y < best.y - 1 || (Math.abs(n.y - best.y) <= 1 && n.x < best.x)) best = { x: n.x, y: n.y, w: n.w, h: n.h };
    }
    return best;
  };
  for (const [i, b] of boxes.tiles) { const l = first(b); if (l) boxes.names.set(i, l); }
  // The band's own children: those listed after it, one level down. Edit layout's marks may be drawn over the band too.
  const from = nodes.findIndex((n) => n.name === "dots"), under = (nodes[from]?.depth ?? 0) + 1;
  const end = nodes.findIndex((n, k) => k > from && (n.depth ?? 0) < under);
  if (from >= 0) boxes.dots = nodes.slice(from + 1, end < 0 ? undefined : end).filter((n) => n.depth === under && !n.hidden)
    .map(({ x, y, w, h }) => ({ x, y, w, h })).sort((a, b) => a.x - b.x);
  const head = nodes.find((n) => n.name === "head");
  if (head) boxes.title = first({ x: head.x, y: head.y, w: head.w, h: head.h });
  return boxes;
}
