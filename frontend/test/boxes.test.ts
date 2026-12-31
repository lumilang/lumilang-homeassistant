// @vitest-environment node
/* The tiles' boxes from the renderer's own tree of the frame it drew (src/editor/boxes.ts). */
import { describe, expect, it } from "vitest";
import { boxesOf } from "../src/editor/boxes";
import { pageAt } from "../src/editor/PageDots";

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

describe("the name and the title the renderer drew (HA-213)", () => {
  it("takes the first label of a tile as its name and the first in the header band as the title", () => {
    const got = boxesOf([
      { name: "head", x: 0, y: 0, w: 400, h: 30 }, { type: "label", x: 10, y: 4, w: 120, h: 20 },
      { name: "t0", x: 10, y: 40, w: 200, h: 80 }, { type: "label", x: 60, y: 60, w: 100, h: 14 }, { type: "label", x: 60, y: 44, w: 100, h: 14 },
      { name: "t1", x: 220, y: 40, w: 200, h: 80 }, { type: "label", x: 270, y: 50, w: 90, h: 14 },
    ]);
    expect(got.names.get(0)).toEqual({ x: 60, y: 44, w: 100, h: 14 });
    expect(got.names.get(1)).toEqual({ x: 270, y: 50, w: 90, h: 14 });
    expect(got.title).toEqual({ x: 10, y: 4, w: 120, h: 20 });
  });
});

describe("the page dots in Edit layout (HA-60)", () => {
  /** @req HA-60 */
  it("are the drawn shapes in their band, left to right", () => {
    const b = boxesOf([{ name: "t0", x: 17, y: 76, w: 208, h: 78, depth: 4 }, { name: "dots", x: 16, y: 294, w: 447, h: 26, depth: 3 }, { name: "", type: "obj", x: 214, y: 302, w: 10, h: 10, depth: 4 }, { name: "", type: "obj", x: 194, y: 302, w: 10, h: 10, depth: 4 }, { name: "", type: "obj", x: 20, y: 296, w: 90, h: 20, depth: 2 }, { name: "", type: "obj", x: 20, y: 296, w: 90, h: 20, depth: 4 }]);
    expect(b.dots.map((d) => d.x)).toEqual([194, 214]);
  });
  it("give a tap to the nearest dot, and one past a finger's half width to the page before or after", () => {
    const dots = [100, 106, 112], turn = (x: number, at: number) => pageAt(x, dots, at, 3);
    expect([90, 102, 104, 111, 130].map((x) => turn(x, 1))).toEqual([0, 0, 1, 2, 2]);
    expect([turn(60, 2), turn(60, 0), turn(200, 1), turn(200, 2)]).toEqual([1, null, 2, null]);
  });
  it("step by the halves of a count, where there are too many pages for dots", () => {
    expect([pageAt(90, [100], 4, 12), pageAt(110, [100], 4, 12), pageAt(90, [100], 0, 12)]).toEqual([3, 5, null]);
  });
});
