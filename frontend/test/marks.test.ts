// @vitest-environment node
/* Edit layout's marks laid over a compiled document (src/editor/marks.ts): one grid of the tiles' and cells' own lines. */
import { describe, expect, it } from "vitest";
import { LEVELS, NO_MARKS, cellKey, marked, onePage, withMarks, type MarkSpec } from "../src/editor/marks";
import { boardById, FALLBACK_BOARDS } from "../src/model/boards";
import { freeCells, gridFor } from "../src/model/layout";
import drawn from "./drawn.json";

const screens = drawn.screens as Record<string, any>;
const colours = { primary: "#111111", onPrimary: "#222222", hover: "#333333", warning: "#444444", error: "#555555", info: "#666666", line: "#777777", muted: "#888888", bg: "#999999" };

function compile(name: string) {
  const { board, tiles, laid, document: doc } = screens[name];
  const g = gridFor(boardById(FALLBACK_BOARDS, board), laid);
  const spec: MarkSpec = { grid: g, free: true, first: 0, n: tiles.length, cells: true, selected: null, severity: {}, moved: [], replacing: null, tags: { replace: "Replace" }, sizing: null, colours };
  return { doc: doc as Record<string, any>, laid, spec, g };
}
const overlay = (d: Record<string, any>) => d.root.children.find((k: any) => k.id === "grid");

describe("marks over a compiled document", () => {
  it("puts each tile with its mark in its own place, and a '+' in every free cell", () => {
    for (const name of ["one", "one small", "two", "empty"]) {
      const { doc, laid, spec, g } = compile(name), kids = overlay(marked(doc, laid, { ...spec, selected: 0 }, 0)).children;
      expect(kids.map((k: any) => k.id)).toEqual([...laid.tiles.map((t: any) => `w${t.index}`), ...freeCells(laid, g.columns, g.rows).map((c) => `c${c.col}_${c.row}`)]);
    }
  });

  it("draws places as outlines on a few-ink glass, never a see-through fill that comes out solid (HA-61, e-paper)", () => {
    const { doc, laid, spec } = compile("one");
    const see = (cls: Record<string, any>) => Object.entries(cls).filter(([k, v]) => k.startsWith("mk_") && v["background-color"] && (v["background-opacity"] ?? 100) < 100).map(([k]) => k);
    expect(see(marked(doc, laid, spec, 0).classes)).toEqual(expect.arrayContaining(["mk_slot", "mk_cell_on", "mk_bar", "mk_lift"]));
    const ink = marked(doc, laid, { ...spec, ink: true }, 0).classes;
    expect(see(ink)).toEqual([]);
    expect(ink.mk_slot).toEqual({ "border-color": colours.primary, "border-width": 2 });
    expect(ink.mk_cell_on["border-width"]).toBeGreaterThan(ink.mk_slot["border-width"]);
  });

  it("draws no line across a round glass: its tile is the whole glass, and the ring would cross the clock and the texts", () => {
    const { doc, laid, spec } = compile("one");
    const rings = ["mk_t", "mk_hot", "mk_sel", "mk_over", "mk_leaves"], width = (round: boolean) => rings.map((k) => marked(doc, laid, { ...spec, grid: { ...spec.grid, round } }, 0).classes[k]["border-width"]);
    expect(width(true)).toEqual(rings.map(() => 0));
    expect(width(false).every((w) => w > 0)).toBe(true);
  });

  it("leaves the document as it is when it has no root, or when the renderer took no marks", () => {
    const { doc, laid, spec } = compile("one");
    expect(marked(doc, laid, spec, LEVELS)).toBe(doc);
    const bare = { lumilang: 1, id: "x" };
    expect(marked(bare, laid, spec, 0)).toBe(bare);
  });

  it("takes fewer marks at each level: no badges or grip, then no cells, then none", () => {
    const { doc, laid, spec } = compile("one");
    const s = { ...spec, selected: 0, severity: { 0: "error" as const } };
    const count = (level: number) => JSON.stringify(marked(doc, laid, s, level)).length;
    expect(count(0)).toBeGreaterThan(count(1));
    expect(count(1)).toBeGreaterThan(count(2));
    expect(overlay(marked(doc, laid, s, 2)).children).toHaveLength(laid.tiles.length);
  });

  it("keeps every tile whole under a resize drag, on the densest page too, and marks only the held one (HA-22)", () => {
    for (const name of ["two", "many"]) {
      const { doc, laid, spec } = compile(name);
      if (name === "many") expect(laid.tiles.length).toBe(24);
      const at = (sizing: MarkSpec["sizing"], level = 0) => marked(doc, laid, { ...spec, selected: 0, sizing }, level);
      const rest = at(null), held = at({ index: 0, tag: "2×1", leaves: false });
      for (let level = 0; level < LEVELS; level++) expect(overlay(at({ index: 0, tag: "2×1", leaves: false }, level)).children.flatMap((k: any) => k.children?.[0]?.id ?? [])).toEqual(laid.tiles.map((x: any) => `t${x.index}`));
      expect(at({ index: 0, tag: "", leaves: false }, LEVELS)).toBe(doc);
      // The same marks as the screen at rest, so letting go changes none; the words are the canvas's (HitTile).
      expect(overlay(held).children.slice(1)).toEqual(overlay(rest).children.slice(1));
      expect(JSON.stringify(held)).not.toContain("2×1");
      const cls = (sizing: MarkSpec["sizing"]) => JSON.stringify(overlay(at(sizing)).children[0].children[1].class);
      expect(cls({ index: 0, tag: "", leaves: true })).toContain("mk_leaves");
    }
  });

  it("gives the pointer's marks as state, and a cell a number that says where it is", () => {
    expect(withMarks({ a: 1 }, { ...NO_MARKS, mk_cell: cellKey(2, 1) })).toEqual({ a: 1, mk_tile: -1, mk_cell: 12, mk_bar: -1, mk_from: -9, mk_lift: -1 });
  });
});

describe("a document of every page", () => {
  it("is marked as the page laid alone: its grid named grid, the other pages gone", () => {
    const { document: doc, state } = screens["two pages"];
    expect(state.page).toBe(1);
    expect(doc.root.children.filter((k: any) => /^grid\d$/.test(k.id)).length).toBe(2);
    const one = onePage(doc, 1);
    expect(JSON.stringify(one)).not.toContain("page != ");
    expect(one.root.children.map((k: any) => k.id).filter(Boolean)).toEqual(["head", "grid", "dots"]);
    expect(one.root.children[0].children.map((k: any) => k.text)).toEqual(["B"]);
    const at = (n: number, regular: number) => ({ id: `t${n}`, hidden: `{floor(page) != ${n}}`, when: { regular: { hidden: `{floor(page) != ${regular}}`, height: "30%" } } });
    const parts = [["0", "{floor(page) < 0 || floor(page) >= 2}"], ["2", "{floor(page) < 2 || floor(page) >= 4}"]].map(([k, hidden]) => ({ id: `grid0_${k}`, hidden, children: [{ id: `t${k}`, hidden: `{floor(page) != ${k}}` }] }));
    expect(onePage({ root: { children: parts } }, 2).root.children).toEqual([{ id: "grid", children: [{ id: "t2" }] }]); // a long design page is several grids
    const sized = onePage({ root: { children: [{ id: "grid0", children: [at(1, 0), at(3, 1)] }] } }, 1, "regular");
    expect(sized.root.children[0].children).toEqual([{ id: "t3", height: "30%", when: {} }]); // its place on this glass
    const row = onePage({ root: { type: "dimmer", when: { regular: { type: "row", span: 2 } } } }, 0, "regular").root;
    expect(row).toEqual({ type: "dimmer", span: 2, when: { regular: { type: "row" } } }); // a component keeps its name
    const other = { id: "x" };
    expect(onePage(other, 0)).toBe(other); // not a compiled screen: as it is
  });
});
