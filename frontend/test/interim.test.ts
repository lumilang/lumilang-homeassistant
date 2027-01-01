import { describe, expect, it } from "vitest";
import type { Design, LaidPage, Screen, Tile } from "../src/api/types";
import { interim } from "../src/editor/interim";

/** The screen Home Assistant made of three tiles, and the page the browser lays out after an edit. */
const tile = (entity: string, size = "1x1") => ({ entity, size }) as Tile;
const design = (...tiles: Tile[]) => ({ id: "d", board: "b", pages: [{ tiles }] }) as unknown as Design;
const a = tile("light.a"), b = tile("light.b"), c = tile("light.c");
const node = (i: number) => ({ type: "col", id: `t${i}`, span: 1, height: "50%", hidden: "{floor(page) != 1}", children: [{ type: "label", text: `{t${i}.name}` }], on: { tap: `t${i}.tap` } });
const was = { page: 0, state: { page: 0, last: 1, "t2.name": "C" }, document: { root: { type: "col", children: [{ type: "col", id: "grid0", children: [0, 1, 2].map(node) }] } } } as unknown as Screen;
const laid = (...at: [number, number, number, number?, number?][]) => ({ page: 0, columns: 2, tiles: at.map(([index, col, row, span = 1, rows = 1]) => ({ index, col, row, span, rows })) }) as unknown as LaidPage;
const after = (d: Design, l: LaidPage, touch = true) => interim(was, design(a, b, c), d, l, 1, "regular", touch, (t) => `new ${t.entity}`, () => null)!;
const kids = (s: Screen) => (s.document as any).root.children[0].children;

describe("an edit on the glass before Home Assistant answers (HA-1)", () => {
  it("a removed tile is gone, the tiles after it keep their parts under their new names", () => {
    const s = after(design(a, c), laid([0, 0, 0], [1, 1, 0]));
    expect(kids(s).map((n: any) => [n.id, n.children[0].text, n.on.tap])).toEqual([["t0", "{t0.name}", "t0.tap"], ["t1", "{t1.name}", "t1.tap"]]);
    expect(s.state).toMatchObject({ "t1.name": "C", last: 0 });
  });
  it("a moved tile and a larger one are at their places, each in its line's share of the height", () => {
    const moved = after(design(c, a, b), laid([0, 0, 0], [1, 1, 0], [2, 0, 1]));
    expect(moved.state).toMatchObject({ "t0.name": "C" });
    const sized = after(design(a, tile("light.b", "2x2"), c), laid([0, 0, 0], [1, 0, 1, 2, 2], [2, 0, 3]));
    expect(kids(sized).map((n: any) => [n.id, n.span, n.height])).toEqual([["t0", 1, "22%"], ["t1", 2, "48%"], ["t2", 1, "22%"]]);
    expect(kids(sized)[0].hidden).toBeUndefined();
  });
  it("on a screen without touch nothing is there to press", () => {
    expect(JSON.stringify(after(design(c, a, b), laid([0, 0, 0], [1, 1, 0], [2, 0, 1]), false).document)).not.toMatch(/"on"|"button"|layers/);
  });
  it("a new tile is a frame with its name; a page with nothing on it has no picture", () => {
    const s = after(design(a, b, c, tile("light.d")), laid([0, 0, 0], [1, 1, 0], [2, 0, 1], [3, 1, 1]));
    expect(kids(s)[3]).toMatchObject({ id: "t3", class: "tile", children: [{ text: "new light.d" }] });
    expect(after(design(), laid())).toBeNull();
  });
});
