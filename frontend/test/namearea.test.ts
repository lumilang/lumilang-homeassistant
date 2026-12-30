// Where a press on the selected tile's name edits it (HA-213).
import { describe, expect, it } from "vitest";
import { nameArea } from "../src/editor/Canvas";

describe("the name's press area", () => {
  it("is 44 px high on a tile that has room beside it", () => {
    expect(nameArea({ x: 20, y: 40, w: 100, h: 16 }, 80, { x: 10, y: 10, w: 200, h: 100 })).toEqual({ left: 16, top: 26, width: 88, height: 44 });
  });

  it("is the drawn name alone on a small tile, whose other presses hold, drag and resize it", () => {
    expect(nameArea({ x: 14, y: 22, w: 40, h: 12 }, 30, { x: 10, y: 10, w: 79, h: 27 })).toEqual({ left: 10, top: 22, width: 38, height: 12 });
  });

  it("never reaches over the tile beside it", () => {
    expect(nameArea({ x: 12, y: 12, w: 90, h: 16 }, 90, { x: 10, y: 10, w: 90, h: 100 })).toEqual({ left: 10, top: 10, width: 90, height: 32 });
  });
});
