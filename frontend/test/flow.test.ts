// @vitest-environment node
/* @req HA-311 */
/* The layout `flow` in the editor: every edit keeps its order on one page, the marks follow the panel's own columns, and
 * the integration puts the document together. */
import { describe, expect, it } from "vitest";
import type { Design } from "../src/api/types";
import { compileDesign } from "../src/compile/index";
import { marked, type MarkSpec } from "../src/editor/marks";
import { boardById, FALLBACK_BOARDS } from "../src/model/boards";
import * as ops from "../src/model/design";
import { gridFor, kindsOf, localCompile, pickLayout } from "../src/model/layout";
import { fakeHass } from "./fixtures";

const B = (id: string) => boardById(FALLBACK_BOARDS, id);
const hass = fakeHass();
const design = (n = 3): Design => ({
  id: "d", name: "K", board: "dlc35010r", rev: 1, panels: [], layout: "flow",
  pages: [{ title: "K", tiles: [{ entity: "light.kitchen_ceiling", size: "2x1" as const }, { entity: "sensor.hallway_temp" }, { entity: "climate.ecobee", size: "2x2" as const }].slice(0, n) }],
});
const names = (d: Design) => d.pages.map((p) => p.tiles.map((t) => t.entity));

describe("a design that is one document", () => {
  it("keeps every tile of a page on one screen, whatever the number", () => {
    const many = { ...design(), pages: [{ title: "K", tiles: Array(14).fill({ entity: "switch.coffee" }) }] };
    for (const b of ["dlc35010r", "esp32_8048s070c"]) expect(localCompile(many, B(b), hass).layout.map((l) => [l.layout, l.tiles.length])).toEqual([["flow", 14]]);
  });
  it("adds, moves, resizes and removes a tile and sends one to a second page", () => {
    let d = ops.addTile(design(2), 0, 1, { entity: "switch.coffee" });
    expect(names(d)).toEqual([["light.kitchen_ceiling", "switch.coffee", "sensor.hallway_temp"]]);
    d = ops.moveTile(d, { page: 0, i: 2 }, { page: 0, i: 0 });
    d = ops.addPage(d, "Two");
    d = ops.moveTile(d, { page: 0, i: 2 }, { page: 1, i: 0 });
    d = ops.resizeTile(d, { page: 0, i: 0 }, "2x1");
    expect(names(d)).toEqual([["sensor.hallway_temp", "light.kitchen_ceiling"], ["switch.coffee"]]);
    expect(localCompile(d, B("dlc35010r"), hass).layout.map((l) => l.tiles.map((t) => t.span))).toEqual([[2, 2], [1]]);
    expect(names(ops.removeTile(d, { page: 0, i: 0 }))).toEqual([["light.kitchen_ceiling"], ["switch.coffee"]]);
  });
  it("holds for every page, over a layout a page had of its own", () => {
    const d = design();
    d.pages.push({ title: "Two", layout: "list", tiles: [{ entity: "switch.coffee" }] });
    expect(kindsOf(d, B("dlc35010r"))).toEqual(["flow", "flow"]);
  });
  it("is shown as the grid where nothing scrolls, and nobody is warned", () => {
    expect(pickLayout("flow", { ...B("dlc35010r"), touch: false })).toEqual(["grid", null]);
    expect(pickLayout("flow", B("gc9a01"))).toEqual(["focus", null]);
  });
  it("is put together by the integration, not by the browser", () => {
    expect(() => compileDesign(design(), B("dlc35010r"), {} as any, hass as any, 0, undefined)).toThrow("integration");
  });
  it("marks a wide tile as wide as the panel makes it, by the panel's own size class", () => {
    const b = B("dlc35010r"), g = gridFor(b, undefined, "flow", false), laid = localCompile(design(), b, hass).layout[0];
    const when = { regular: { span: 2 }, wide: { span: 2 }, portrait: { span: 1 } };
    const doc = { root: { type: "col", children: [{ type: "row", id: "grid", scroll: "y", columns: 1, children: [
      { type: "slider", id: "t0", when, "min-height": "12mm" }, { type: "value", id: "t1" }, { type: "climate", id: "t2", when, "min-height": "26mm" }] }] } };
    const spec: MarkSpec = { columns: g.columns, columnMm: g.columnMm, rows: g.rows, rowMm: g.rowMm, roomMm: g.roomMm, pxMm: 25.4 / b.dpi, free: false, focus: false, layout: "flow", first: 0, n: 3, cells: true, selected: 0, severity: {}, moved: [], replacing: null, tags: { replace: "Replace" }, sizing: null,
      colours: { primary: "#1", onPrimary: "#1", hover: "#1", warning: "#1", error: "#1", info: "#1", line: "#1", muted: "#1", bg: "#1" } };
    const kids = (marked(doc, laid, spec, 0) as any).root.children[0].children;
    expect(kids.slice(0, 3).map((k: any) => [k.id, k.when, k.children[0].id, "when" in k.children[0]])).toEqual([["w0", when, "t0", false], ["w1", undefined, "t1", false], ["w2", when, "t2", false]]);
  });
});
