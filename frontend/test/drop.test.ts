// A tile dropped in a cell of a page (display-fleet HA-61): it takes the cell, the tiles there make room.
import { describe, expect, it } from "vitest";
import type { Design, LaidPage, LaidTile } from "../src/api/types";
import { dropInCell, landingOf } from "../src/model/drop";
import { FALLBACK_BOARDS } from "../src/model/boards";
import { addTile } from "../src/model/design";
import { localCompile, placesFreely, roomOf } from "../src/model/layout";

const laidOf = (tiles: [number, number, number, number, number][]): LaidPage => ({
  page: 0, tiles: tiles.map(([index, col, row, span, rows]) => ({ index, page: 0, page_index: index, col, row, span, rows, size: span > 1 ? (rows > 1 ? "2x2" : "2x1") : "1x1", shown_size: "1x1" }) as LaidTile),
});
const d = (n: number): Design => ({ id: "x", name: "X", board: "esp32_8048s070c", rev: 1, panels: [], pages: [{ title: "A", tiles: Array.from({ length: n }, (_, k) => ({ entity: `light.l${k}` })) }] });

describe("dropInCell", () => {
  it("is for a page of several cells: where a tile is the page, a drop gives it its place in the order", () => {
    const on = (id: string) => placesFreely(laidOf([[0, 0, 0, 1, 1]]), FALLBACK_BOARDS.find((b) => b.id === id)!);
    expect([on("dlc35010r"), on("gc9a01")]).toEqual([true, false]);
  });
  it("moves a 2x2 tile one column over, onto cells it covers itself", () => {
    const design = d(1);
    design.pages[0].tiles[0] = { entity: "light.l0", size: "2x2", at: [0, 0] };
    const { design: next, index } = dropInCell(design, laidOf([[0, 0, 0, 2, 2]]), { from: 0 }, 0, [1, 0], [2, 2]);
    expect(next.pages[0].tiles).toEqual([{ entity: "light.l0", size: "2x2", at: [1, 0] }]);
    expect(index).toBe(0);
  });
  it("takes the cell of the tile it lands on, goes before it, and that tile gives its cell up", () => {
    const design = d(3);
    design.pages[0].tiles = [{ entity: "light.l0", at: [0, 0] }, { entity: "light.l1", at: [1, 0] }, { entity: "light.l2", at: [2, 0] }];
    const laid = laidOf([[0, 0, 0, 1, 1], [1, 1, 0, 1, 1], [2, 2, 0, 1, 1]]);
    const { design: next, index } = dropInCell(design, laid, { from: 2 }, 0, [0, 0], [1, 1]);
    expect(next.pages[0].tiles.map((t) => [t.entity, t.at])).toEqual([["light.l2", [0, 0]], ["light.l0", undefined], ["light.l1", [1, 0]]]);
    expect(index).toBe(0);
  });
  it("a wide tile pushes on every tile its row takes; a new tile from the palette does the same", () => {
    const design = d(2);
    design.pages[0].tiles = [{ entity: "light.l0", at: [0, 1] }, { entity: "light.l1", at: [1, 1] }];
    const laid = laidOf([[0, 0, 1, 1, 1], [1, 1, 1, 1, 1]]);
    const { design: next } = dropInCell(design, laid, { tile: { entity: "cover.c", size: "2x1" } }, 0, [0, 1], [2, 1]);
    expect(next.pages[0].tiles.map((t) => [t.entity, t.at])).toEqual([["cover.c", [0, 1]], ["light.l0", undefined], ["light.l1", undefined]]);
  });
  it("into a free cell, it keeps the others' cells and takes its place in the order by the cell", () => {
    const design = d(2);
    design.pages[0].tiles = [{ entity: "light.l0", at: [0, 0] }, { entity: "light.l1", at: [0, 1] }];
    const laid = laidOf([[0, 0, 0, 1, 1], [1, 0, 1, 1, 1]]);
    const { design: next, index } = dropInCell(design, laid, { tile: { entity: "switch.s" } }, 0, [1, 0], [1, 1]);
    expect(next.pages[0].tiles.map((t) => [t.entity, t.at])).toEqual([["light.l0", [0, 0]], ["switch.s", [1, 0]], ["light.l1", [0, 1]]]);
    expect(index).toBe(1);
  });
  it("moved into free cells of its own page, it keeps its place in the order", () => {
    const design = d(2);
    design.pages[0].tiles = [{ entity: "light.l0", at: [0, 0] }, { entity: "light.l1", at: [1, 0] }];
    const { design: next, index } = dropInCell(design, laidOf([[0, 0, 0, 1, 1], [1, 1, 0, 1, 1]]), { from: 0 }, 0, [3, 2], [1, 1]);
    expect(next.pages[0].tiles.map((t) => [t.entity, t.at])).toEqual([["light.l0", [3, 2]], ["light.l1", [1, 0]]]);
    expect(index).toBe(0);
  });
});

describe("landingOf", () => {
  const screen = (page: number, n: number, first = 0): LaidPage => ({ ...laidOf(Array.from({ length: n }, (_, k) => [first + k, k, 0, 1, 1] as [number, number, number, number, number])), page });
  it("a tile that fits stays on the screen aimed at", () => {
    expect(landingOf(screen(0, 3), [screen(0, 4)], 1, undefined)).toEqual({ page: 0, full: null });
  });
  it("a tile that lands on a later screen says the page is full", () => {
    expect(landingOf(screen(0, 4), [screen(0, 4), screen(1, 1, 4)], 4, undefined)).toEqual({ page: 1, full: "self" });
  });
  it("a tile that lands here and pushes another on says which one moves on", () => {
    expect(landingOf(screen(0, 4), [screen(0, 4), screen(1, 1, 4)], 1, undefined)).toEqual({ page: 0, full: "push" });
  });
  it("a tile moved within its own screen pushes nothing", () => {
    expect(landingOf(screen(0, 4), [screen(0, 4)], 0, 3)).toEqual({ page: 0, full: null });
  });
});

describe("landingOf on the editor's own layout", () => {
  const board = FALLBACK_BOARDS.find((b) => b.id === "dlc35010r")!;
  const n = roomOf(board).columns * roomOf(board).rows;
  const full = { ...d(n), board: board.id };
  it("a tile dropped first on a full screen pushes the last one on, and a tile dropped last goes on", () => {
    const before = localCompile(full, board).layout[0];
    expect(before.tiles).toHaveLength(n);
    const first = addTile(full, 0, 0, { entity: "light.new" });
    expect(landingOf(before, localCompile(first, board).layout, 0, undefined)).toEqual({ page: 0, full: "push" });
    const last = addTile(full, 0, n, { entity: "light.new" });
    expect(landingOf(before, localCompile(last, board).layout, n, undefined)).toEqual({ page: 1, full: "self" });
  });
});
