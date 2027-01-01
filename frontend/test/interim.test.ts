import { describe, expect, it } from "vitest";
import type { Design, LaidPage, Screen, Tile } from "../src/api/types";
import { interim } from "../src/editor/interim";
import { boardById, FALLBACK_BOARDS } from "../src/model/boards";
import { gridFor } from "../src/model/layout";

/** The screen Home Assistant made of three tiles, and the page the browser lays out after an edit. */
const tile = (entity: string, size = "1x1") => ({ entity, size }) as Tile;
const design = (...tiles: Tile[]) => ({ id: "d", board: "b", pages: [{ tiles }] }) as unknown as Design;
const a = tile("light.a"), b = tile("light.b"), c = tile("light.c");
const node = (i: number) => ({ type: "col", id: `t${i}`, span: 1, height: "50%", hidden: "{floor(page) != 1}", children: [{ type: "label", text: `{t${i}.name}` }], on: { tap: `t${i}.tap` } });
const was = { page: 0, state: { page: 0, last: 1, "t2.name": "C" }, document: { root: { type: "col", children: [{ type: "col", id: "grid0", children: [0, 1, 2].map(node) }] } } } as unknown as Screen;
const laid = (...at: [number, number, number, number?, number?][]) => ({ page: 0, columns: 2, shape: "regular", rows: 3, tiles: at.map(([index, col, row, span = 1, rows = 1]) => ({ index, col, row, span, rows })) }) as unknown as LaidPage;
const after = (d: Design, l: LaidPage, touch = true) => interim(was, design(a, b, c), d, l, 1, gridFor(boardById(FALLBACK_BOARDS, "dlc35010r")), touch, (t) => `new ${t.entity}`, () => null)!;
const kids = (s: Screen) => (s.document as any).root.children[0].children;

describe("an edit on the glass before Home Assistant answers (HA-1)", () => {
  it("a removed tile is gone, the tiles after it keep their parts under their new names", () => {
    const s = after(design(a, c), laid([0, 0, 0], [1, 1, 0]));
    expect(kids(s).map((n: any) => [n.id, n.children[0].text, n.on.tap])).toEqual([["t0", "{t0.name}", "t0.tap"], ["t1", "{t1.name}", "t1.tap"]]);
    expect(s.state).toMatchObject({ "t1.name": "C", last: 0 });
  });
  it("a moved tile and a larger one are at their places, each in its cells", () => {
    const moved = after(design(c, a, b), laid([0, 0, 0], [1, 1, 0], [2, 0, 1]));
    expect(moved.state).toMatchObject({ "t0.name": "C" });
    const sized = after(design(a, tile("light.b", "2x2"), c), laid([0, 0, 0], [1, 0, 1, 2, 2], [2, 1, 0]));
    expect(kids(sized).map((n: any) => [n.id, n.at, n.height])).toEqual([["t0", [24.29, 15], "30.00%"], ["t1", [50, 67.5], "65.00%"], ["t2", [75.71, 15], "30.00%"]]);
    expect(kids(sized)[0].hidden).toBeUndefined();
  });
  it("a new tile of a component the browser does not hold is its frame too, never nothing", () => {
    const made = (type: string) => interim(was, design(a, b, c), design(a, b, c, tile("sensor.d")), laid([0, 0, 0], [1, 1, 0], [2, 0, 1], [3, 1, 1]), 1, gridFor(boardById(FALLBACK_BOARDS, "dlc35010r")), true,
      () => "D", (_, tid) => (tid === "t3" ? { node: { id: tid, type }, state: {}, layers: [] } as never : null))!;
    expect(["readout", "history_line"].map((type) => kids(made(type))[3].type)).toEqual(["readout", "col"]);
  });
  it("a tile made anew on a page of large tiles stays as large", () => {
    const doc = was.document as any, big = { ...was, document: { ...doc, components: { reading_xl_n: { root: {} } }, root: { ...doc.root, children: [{ ...doc.root.children[0], children: [0, 1, 2].map((i) => ({ ...node(i), type: "reading_xl_n" })) }] } } } as Screen;
    const s = interim(big, design(a, b, c), design(a, b, c), laid([0, 0, 0]), 1, gridFor(boardById(FALLBACK_BOARDS, "dlc35010r")), true, () => "", (_, tid) => ({ node: { id: tid, type: "reading" }, state: {}, layers: [] }) as never)!;
    expect(kids(s)[0]).toMatchObject({ type: "reading_xl_n", num: "{t0.num}", unit: "{t0.unit}", lines: 2 });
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
