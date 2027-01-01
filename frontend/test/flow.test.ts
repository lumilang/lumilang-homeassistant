// @vitest-environment node
/* @req HA-311 */
/* A design that is one document, in the editor: every edit keeps its order on one page, the marks follow the panel's own columns, and
 * the integration puts the document together. */
import { describe, expect, it } from "vitest";
import type { Design } from "../src/api/types";
import { marked, type MarkSpec } from "../src/editor/marks";
import { fitScale } from "../src/editor/Glass";
import { boardById, FALLBACK_BOARDS } from "../src/model/boards";
import * as ops from "../src/model/design";
import { arrange, gridFor, localCompile } from "../src/model/layout";
import { fakeHass } from "./fixtures";
import { readFileSync } from "node:fs";

const ARRANGED = JSON.parse(readFileSync(new URL("../../tests/fixtures/arranged.json", import.meta.url), "utf8")); // tests/test_document.py writes it

const MARKED = JSON.parse(readFileSync(new URL("../../tests/fixtures/marked.json", import.meta.url), "utf8"));

const B = (id: string) => boardById(FALLBACK_BOARDS, id);
const hass = fakeHass();
const design = (n = 3): Design => ({
  id: "d", name: "K", board: "dlc35010r", rev: 1, panels: [],
  pages: [{ title: "K", tiles: [{ entity: "light.kitchen_ceiling", size: "2x1" as const }, { entity: "sensor.hallway_temp" }, { entity: "climate.ecobee", size: "2x2" as const }].slice(0, n) }],
});
const names = (d: Design) => d.pages.map((p) => p.tiles.map((t) => t.entity));

describe("a design that is one document", () => {
  it("lays its marks over the tiles of the page shown, on every page and size", () => {
    for (const { page, columns, tiles, root } of MARKED) {
      const g = gridFor(B("dlc35010r"), 2);
      const laid = { page, columns, tiles: tiles.map((index: number) => ({ index, span: 1, rows: 1, col: 0, row: 0 })) };
      const spec = { gridMm: g.wMm - 2 * g.padMm, first: tiles[0] ?? 0, n: tiles.length, cells: true, selected: null, severity: {}, moved: [], replacing: null, tags: { replace: "R" }, sizing: null, colours: {} } as unknown as MarkSpec;
      const said = JSON.stringify(marked({ root, classes: {} }, laid as never, spec, 0).root);
      expect([...said.matchAll(/"id":"t(\d+)"/g)].map((m) => +m[1])).toEqual(tiles);
      if (!tiles.length) expect(said).toMatch(/"id":"c\d+_\d+"/); // an empty page has its "+"
    }
  });
  it("pages by the screen's size class, as the integration does", () => {
    for (const { mm: [wMm, hMm], sizes, columns, pages } of ARRANGED) {
      expect(arrange(sizes.map(([span, rows, low]: number[]) => ({ span, rows, low })), { wMm, hMm, round: false })).toMatchObject({ columns, pages });
    }
    const many = { ...design(), pages: [{ title: "K", tiles: Array(14).fill({ entity: "switch.coffee" }) }] };
    expect(["dlc35010r", "esp32_8048s070c"].map((b) => localCompile(many, B(b), hass).layout.map((l) => [l.columns, l.tiles.length])))
      .toEqual([[[2, 6], [2, 6], [2, 2]], [[4, 14]]]);
  });
  it("is shown whole in a phone's window, whatever glass it is for", () => {
    for (const [w, h, dpi] of [[320, 240, 143], [480, 320, 165], [800, 480, 133], [1280, 800, 96]]) {
      const b = { ...B("dlc35010r"), w, h, dpi, mm: undefined }, g = gridFor(b, 2), px = fitScale(b, 290, 300);
      expect([px * (g.wMm + 6) <= 290, px * (g.hMm + 6) <= 300, px > 0]).toEqual([true, true, true]);
    }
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
  it("marks each tile where the panel's own page has it", () => {
    const b = B("dlc35010r"), laid = localCompile(design(), b, hass).layout[1], g = gridFor(b, laid.columns);
    const on = (k: number) => `{floor(page) != ${k}}`, room = { height: "64%", "min-height": "26mm" };
    const doc = { root: { type: "col", children: [{ type: "row", id: "grid0", scroll: "y", columns: 2, children: [
      { type: "slider", id: "t0", span: 2, hidden: on(0), ...room }, { type: "reading", id: "t1", span: 1, hidden: on(0), ...room }, { type: "climate", id: "t2", span: 2, hidden: on(1), ...room }] },
      { type: "row", id: "grid1", hidden: "{floor(page) < 2 || floor(page) >= 3}", children: [] }] } };
    const spec: MarkSpec = { gridMm: g.wMm - 2 * g.padMm, first: 0, n: 3, cells: true, selected: 0, severity: {}, moved: [], replacing: null, tags: { replace: "Replace" }, sizing: null,
      colours: { primary: "#1", onPrimary: "#1", hover: "#1", warning: "#1", error: "#1", info: "#1", line: "#1", muted: "#1", bg: "#1" } };
    const kids = (marked(doc, laid, spec, 0) as any).root.children;
    expect(kids.map((k: any) => k.id)).toEqual(["grid"]);
    expect(kids[0].children.map(({ id, span, height }: any) => [id, span, height])).toEqual([["w2", 2, "64%"]]); // the line is full: no "+"
  });
});
