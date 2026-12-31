// @vitest-environment node
/* Edit layout's marks laid over a compiled document (src/editor/marks.ts): one grid of the tiles' and cells' own lines. */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { D } from "../src/compile/data";
import { compileDesign, type CompilerInfo } from "../src/compile/index";
import { LEVELS, NO_MARKS, cellKey, marked, onePage, withMarks, type MarkSpec } from "../src/editor/marks";
import { gridFor, landingCells } from "../src/model/layout";

const ROOT = join(__dirname, "../..");
const fx = JSON.parse(readFileSync(join(ROOT, "tests/fixtures/browser_compiler.json"), "utf8"));
const states = Object.fromEntries(fx.states.map((s: any) => [s.entity_id, s]));
const info: CompilerInfo = { texts: { ...D.tiles.TEXTS, ...fx.texts }, translations: fx.translations, temp_unit: fx.temp_unit, library: null, themes: { themes: {}, default: null, default_dark: null } };
const colours = { primary: "#111111", onPrimary: "#222222", hover: "#333333", warning: "#444444", error: "#555555", info: "#666666", line: "#777777", muted: "#888888", bg: "#999999" };

function compile(board: string, tiles: { entity: string }[]) {
  const b: any = { id: board, name: board, color: "rgb565", ...D.boards[board] };
  const design: any = { id: "k", name: "K", rev: 1, panels: [], board, pages: [{ tiles }] };
  const { compiled } = compileDesign(design, b, info, { states } as any, 0, "dark");
  const laid = compiled.layout.find((l) => l.page === compiled.screen!.page)!;
  const g = gridFor(b, undefined, undefined, false);
  const spec: MarkSpec = { columns: g.columns, columnMm: g.columnMm, rows: g.rows, rowMm: g.rowMm, roomMm: g.roomMm, pxMm: 25.4 / b.dpi, free: !g.focus, focus: g.focus, first: 0, n: tiles.length, cells: true, selected: null, severity: {}, moved: [], replacing: null, tags: { replace: "Replace" }, sizing: null, colours };
  return { doc: compiled.screen!.document as Record<string, any>, laid, spec, g };
}
const overlay = (d: Record<string, any>) => d.root.children[1].children.find((k: any) => k.id === "cg");

describe("marks over a compiled document", () => {
  for (const board of ["dlc35010r", "esp32_2432s024"]) {
    it(`draws a mirror of each tile and a "+" cell in each free flow cell, in reading order (${board})`, () => {
      const { doc, laid, spec, g } = compile(board, [{ entity: "light.kitchen" }]);
      const out = marked(doc, laid, { ...spec, selected: 0 }, 0);
      const cg = overlay(out);
      const free = landingCells(laid, g.columns, g.rows, 0, laid.tiles.length, spec.free);
      expect(cg.children.filter((k: any) => k.id).map((k: any) => k.id)).toEqual(free.map((c) => `c${c.col}_${c.row}`));
      expect(cg.children).toHaveLength(laid.tiles.length + free.length);
      expect(out.root.children[0]).toEqual(doc.root);
      expect(out.classes.mk_sel).toBeTruthy();
    });
  }

  it("keeps an empty page's room free under the cells, so that the dots stay at the glass's foot (HA-60)", () => {
    const { doc, laid, spec } = compile("dlc35010r", []);
    const [base, over] = marked(doc, laid, spec, 0).root.children;
    expect(base.children.map((k: any) => k.height)).toEqual([doc.root.children[0].height, "fill", doc.root.children[2].height]);
    expect(JSON.stringify(base)).not.toContain(info.texts.empty);  // the cells stand where its text is
    expect(over.children.map((k: any) => k.id === "cg")).toEqual([false, true, false]);
  });

  it("draws places as outlines on a few-ink glass, never a see-through fill that comes out solid (HA-61, e-paper)", () => {
    const { doc, laid, spec } = compile("dlc35010r", [{ entity: "light.kitchen" }]);
    const see = (cls: Record<string, any>) => Object.entries(cls).filter(([k, v]) => k.startsWith("mk_") && v["background-color"] && (v["background-opacity"] ?? 100) < 100).map(([k]) => k);
    expect(see(marked(doc, laid, spec, 0).classes)).toEqual(expect.arrayContaining(["mk_slot", "mk_cell_on", "mk_bar", "mk_lift"]));
    const ink = marked(doc, laid, { ...spec, ink: true }, 0).classes;
    expect(see(ink)).toEqual([]);
    expect(ink.mk_slot).toEqual({ "border-color": colours.primary, "border-width": 2 });
    expect(ink.mk_cell_on["border-width"]).toBeGreaterThan(ink.mk_slot["border-width"]);
  });

  it("puts no line around a tile that fills the glass, and its finding in the glass's corner, off its values", () => {
    const { doc, laid, spec } = compile("dlc35010r", [{ entity: "light.kitchen" }]);
    const s = { ...spec, focus: true, cells: false, severity: { [laid.tiles[0].index]: "warning" as const } };
    const [, over, corner] = marked(doc, laid, s, 0).root.children;
    expect(JSON.stringify(over)).not.toMatch(/"mk_t"|mk_bad/);
    expect(corner).toMatchObject({ align: "end", children: [{ text: "!", class: ["mk_bad_warning"] }] });
    expect(marked(doc, laid, { ...s, round: true }, 0).root.children[2].align).toBe("center");
    expect(JSON.stringify(marked(doc, laid, { ...s, selected: laid.tiles[0].index }, 0))).toContain("mk_sel"); // the one chosen still shows
  });

  it("leaves the document as it is when it has no root, or when the renderer took no marks", () => {
    const { doc, laid, spec } = compile("dlc35010r", [{ entity: "light.kitchen" }]);
    expect(marked(doc, laid, spec, LEVELS)).toBe(doc);
    const bare = { lumilang: 1, id: "x" };
    expect(marked(bare, laid, spec, 0)).toBe(bare);
  });

  it("takes fewer marks at each level: no badges or grip, then no cells, then none", () => {
    const { doc, laid, spec } = compile("dlc35010r", [{ entity: "light.kitchen" }]);
    const s = { ...spec, selected: 0, severity: { 0: "error" as const } };
    const count = (level: number) => JSON.stringify(marked(doc, laid, s, level)).length;
    expect(count(0)).toBeGreaterThan(count(1));
    expect(count(1)).toBeGreaterThan(count(2));
    expect(overlay(marked(doc, laid, s, 2)).children).toHaveLength(laid.tiles.length);
  });

  it("keeps every tile whole under a resize drag, on the densest page too, and marks only the held one (HA-22)", () => {
    const switches = fx.states.filter((x: any) => /^(switch|light|script|scene)\./.test(x.entity_id)).map((x: any) => ({ entity: x.entity_id, size: "1x1" }));
    const many = Array.from({ length: 30 }, (_, i) => switches[i % switches.length]);
    for (const [board, tiles] of [["dlc35010r", [{ entity: "light.kitchen" }, { entity: "switch.coffee" }]], ["esp32_8048s070c", many]] as [string, any][]) {
      const { doc, laid, spec } = compile(board, tiles);
      if (tiles === many) expect(laid.tiles.length).toBe(24);
      const at = (sizing: MarkSpec["sizing"], level = 0) => marked(doc, laid, { ...spec, selected: 0, sizing }, level);
      const rest = at(null), held = at({ index: 0, tag: "2×1", bad: false, leaves: false });
      for (let level = 0; level < LEVELS; level++) expect(at({ index: 0, tag: "2×1", bad: true, leaves: false }, level).root.children[0]).toEqual(doc.root);
      expect(at({ index: 0, tag: "", bad: false, leaves: false }, LEVELS)).toBe(doc);
      // The same marks as the screen at rest, so letting go changes none; the words are the canvas's (HitTile).
      expect(overlay(held).children.slice(1)).toEqual(overlay(rest).children.slice(1));
      expect(JSON.stringify(held)).not.toContain("2×1");
      const cls = (sizing: MarkSpec["sizing"]) => JSON.stringify(overlay(at(sizing)).children[0].class);
      expect(cls({ index: 0, tag: "", bad: true, leaves: false })).toContain("mk_size_bad");
      expect(cls({ index: 0, tag: "", bad: false, leaves: true })).toContain("mk_leaves");
    }
  });

  it("gives the pointer's marks as state, and a cell a number that says where it is", () => {
    expect(withMarks({ a: 1 }, { ...NO_MARKS, mk_cell: cellKey(2, 1) })).toEqual({ a: 1, mk_tile: -1, mk_cell: 12, mk_bar: -1, mk_from: -9, mk_lift: -1 });
  });
});

describe("a document of every page", () => {
  it("is marked as the page laid alone: its grid named grid, the other pages gone", () => {
    const b: any = { id: "dlc35010r", name: "dlc35010r", color: "rgb565", ...D.boards.dlc35010r };
    const tiles = fx.states.filter((s: any) => s.entity_id.startsWith("light.")).slice(0, 2).map((s: any) => ({ entity: s.entity_id }));
    const design: any = { id: "k", name: "K", rev: 1, panels: [], board: "dlc35010r", header: "title", pages: [{ title: "A", tiles }, { title: "B", tiles }] };
    const { compiled } = compileDesign(design, b, info, { states } as any, 1, "dark");
    const doc = compiled.screen!.document as Record<string, any>;
    expect(compiled.screen!.state.page).toBe(1);
    expect(doc.root.children.filter((k: any) => /^grid\d$/.test(k.id)).length).toBe(2);
    const one = onePage(doc, 1);
    expect(JSON.stringify(one)).not.toContain("page != ");
    expect(one.root.children.map((k: any) => k.id).filter(Boolean)).toEqual(["head", "grid", "dots"]);
    expect(one.root.children[0].children.map((k: any) => k.text)).toEqual(["B"]);
    expect(onePage(fx, 0)).toBe(fx); // not a compiled screen: as it is
  });
});
