// Where a dropped tile lands, and what it pushes on (display-fleet HA-61).
import { describe, expect, it } from "vitest";
import type { LaidPage, LaidTile } from "../src/api/types";
import { landingOf } from "../src/model/drop";

const laidOf = (tiles: [number, number, number, number, number][]): LaidPage => ({
  page: 0, tiles: tiles.map(([index, col, row, span, rows]) => ({ index, page: 0, page_index: index, col, row, span, rows, size: span > 1 ? (rows > 1 ? "2x2" : "2x1") : "1x1", shown_size: "1x1" }) as LaidTile),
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
