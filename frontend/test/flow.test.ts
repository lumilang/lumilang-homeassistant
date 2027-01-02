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
import { arrange, gridFor, headerOf, localCompile, sizeClass } from "../src/model/layout";
import { formOf, formPage } from "../src/model/design";
import { shape } from "../src/model/tiles";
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
    for (const { page, shape, tiles, root } of MARKED) {
      const grid = gridFor(Object.values(FALLBACK_BOARDS).find((b) => sizeClass(b) === shape) ?? { ...B("dlc35010r"), w: 480, h: 800, dpi: 133, mm: undefined });
      const laid = { page, shape, tiles: tiles.map((index: number) => ({ index, span: 1, rows: 1, col: 0, row: 0 })) };
      const spec = { grid, free: true, first: tiles[0] ?? 0, n: tiles.length, cells: true, selected: null, severity: {}, moved: [], replacing: null, tags: { replace: "R" }, sizing: null, colours: {} } as unknown as MarkSpec;
      const said = JSON.stringify(marked({ root, classes: {} }, laid as never, spec, 0).root);
      expect([...said.matchAll(/"id":"t(\d+)"/g)].map((m) => +m[1]).sort()).toEqual([...tiles].sort());
      if (!tiles.length) expect(said).toMatch(/"id":"c\d+_\d+"/); // an empty page has its "+"
    }
  });
  it("gives each tile the cells the integration does, on every size of screen", () => {
    for (const { mm: [w, h], round, sizes, at, fill, keys, form, places } of ARRANGED) {
      const shape = sizeClass({ w: 10 * w, h: 10 * h, dpi: 254, shape: round ? "round" : "rect" });
      const seats = arrange(sizes.map(([span, rows, low]: number[], i: number) => ({ span, rows, low, at: at[i] ?? undefined })), shape, fill, keys, form);
      expect(seats.map((p) => [p.page, p.col, p.row, p.span, p.rows, p.cols, p.of, ...p.seat])).toEqual(places);
    }
    const many = { ...design(), pages: [{ title: "K", tiles: Array(14).fill({ entity: "switch.coffee" }) }] };
    expect(["dlc35010r", "esp32_8048s070c"].map((b) => localCompile(many, B(b), hass).layout.map((l) => [l.columns, l.tiles.length])))
      .toEqual([[[2, 6], [2, 6], [2, 2]], [[4, 14]]]);
  });
  it("gives a page another form, and back (HA-311)", () => {
    const sizes = (d: Design) => d.pages[0].tiles.map((t) => t.size), at = (d: Design) => localCompile(d, B("esp32_8048s070c"), hass).layout.map((l) => l.tiles.map((t) => [t.page_index, t.col, t.row, t.span, t.rows]));
    const tall = formPage(design(), 0, "tall"), keys = formPage(design(), 0, "keys");
    expect([formOf(design().pages[0]), formOf(tall.pages[0]), formOf(keys.pages[0])]).toEqual(["grid", "tall", "keys"]);
    expect(at(tall)[0][0]).toEqual([0, 0, 0, 2, 6]);
    expect(at(formPage(design(), 0, "one"))).toEqual([0, 1, 2].map((n) => [[n, 0, 0, 1, 1]]));
    expect(keys.pages[0].tiles[0]).toEqual({ tile: "clock", size: "2x2" });
    expect(sizes(keys)).toEqual(["2x2", "1x1", "1x1", "1x1"]);
    expect(formPage(keys, 0, "grid").pages[0]).not.toHaveProperty("keys");
    expect(formPage(tall, 0, "grid").pages[0]).not.toHaveProperty("form");
  });
  it("takes the rows the integration gives each device of the example house, before it answers (HA-315)", () => {
    const read = (name: string) => JSON.parse(readFileSync(new URL(`../../tests/fixtures/${name}.json`, import.meta.url), "utf8"));
    const { states } = read("browser_compiler");
    const wrong = read("rows").filter(([tile, rows, low]: any) => {
      const mine = shape(tile, states.find((s: any) => s.entity_id === tile.entity));
      return mine.rows !== rows || (!!mine.low && tile.size === "2x1") !== !!low;
    });
    expect(wrong).toEqual([]);
  });
  it("is shown whole in a phone's window, whatever glass it is for", () => {
    for (const [w, h, dpi] of [[320, 240, 143], [480, 320, 165], [800, 480, 133], [1280, 800, 96]]) {
      const b = { ...B("dlc35010r"), w, h, dpi, mm: undefined }, g = gridFor(b), px = fitScale(b, 290, 300);
      expect([px * (g.wMm + 6) <= 290, px * (g.hMm + 6) <= 300, px > 0]).toEqual([true, true, true]);
    }
  });
  it("leaves no room for a header over pages that are all a large clock, whatever header is saved", () => {
    const d = design(), night = { ...d, header: "status" as const, pages: d.pages.map((p) => ({ ...p, keys: true })) };
    expect([headerOf(d), headerOf({ ...d, header: "title" }), headerOf(night), headerOf({ ...night, pages: [...night.pages, ...d.pages] })]).toEqual([undefined, "title", "none", "status"]);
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
  it("marks each tile where the panel's own page has it, with a \"+\" in each free cell", () => {
    const b = B("dlc35010r"), laid = localCompile(design(), b, hass).layout[1];
    const at = (k: number) => ({ at: [50, 31.67], width: "100.00%", height: "63.33%", hidden: `{floor(page) != ${k}}` });
    const doc = { root: { type: "col", children: [{ type: "box", id: "grid0", children: [{ type: "slider", id: "t0", ...at(0) }, { type: "reading", id: "t1", ...at(0) }, { type: "climate", id: "t2", ...at(1) }] },
      { type: "box", id: "grid1", hidden: "{floor(page) < 2 || floor(page) >= 3}", children: [] }] } };
    const spec = { grid: gridFor(b, laid), free: true, first: 0, n: 3, cells: true, selected: 0, severity: {}, moved: [], replacing: null, tags: { replace: "Replace" }, sizing: null, colours: {} } as unknown as MarkSpec;
    const kids = (marked(doc, laid, spec, 0) as any).root.children;
    expect(kids.map((k: any) => k.id)).toEqual(["grid"]);
    expect(kids[0].children.map(({ id, at, height }: any) => [id, at, height])).toEqual([["w2", [50, 31.67], "63.33%"], ["c0_2", [24.43, 84.88], "29.75%"], ["c1_2", [75.5, 84.88], "29.75%"]]);
    // Only what this page is made of goes to the renderer: no component of another page, no option sheet.
    const components = { reading: { root: { type: "row" } }, climate: { root: { type: "col", children: [{ type: "keys" }] } }, keys: { root: { type: "row" } } };
    const sent = marked({ ...doc, components, layers: [{ id: "sheets" }] }, laid, spec, 0);
    expect([Object.keys(sent.components).sort(), sent.layers]).toEqual([["climate", "keys"], undefined]);
  });
});
