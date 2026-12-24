// @vitest-environment node
/* The tiles' boxes from the renderer's own tree of the frame it drew (src/editor/boxes.ts). */
import { describe, expect, it } from "vitest";
import { boxesOf } from "../src/editor/boxes";

describe("tile boxes from the frame's tree", () => {
  it("takes each tile's own node and the grid, not their parts", () => {
    const b = boxesOf([
      { name: "grid", x: 17, y: 76, w: 446, h: 204 }, { name: "t0", x: 17, y: 76, w: 208, h: 78 },
      { name: "t1", x: 238, y: 76, w: 208, h: 78 }, { name: "t1.more", x: 250, y: 90, w: 49, h: 49 }, { x: 0, y: 0, w: 480, h: 320 },
    ]);
    expect([...b.tiles.keys()]).toEqual([0, 1]);
    expect(b.tiles.get(1)).toEqual({ x: 238, y: 76, w: 208, h: 78 });
    expect(b.grid).toEqual({ x: 17, y: 76, w: 446, h: 204 });
  });

  it("takes the marks' cells by column and row, and the grid they sit in", () => {
    const b = boxesOf([{ name: "cg", x: 17, y: 76, w: 446, h: 204 }, { name: "c1_0", x: 238, y: 76, w: 208, h: 78 }, { name: "c0_1", x: 17, y: 160, w: 208, h: 78 }]);
    expect([...b.cells.keys()]).toEqual(["1,0", "0,1"]);
    expect(b.cellGrid).toEqual({ x: 17, y: 76, w: 446, h: 204 });
    expect(b.tiles.size).toBe(0);
  });
});
