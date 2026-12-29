// @vitest-environment node
/* @req HA-24 */
/* The layouts a design can choose (grid, scroll, carousel, focus): the browser's compile per board, the marks in a scroller, the model's ops. */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import type { Board, Design, Layout } from "../src/api/types";
import { LAYOUTS, SCROLLING } from "../src/api/types";
import { D } from "../src/compile/data";
import { compileDesign, type CompilerInfo } from "../src/compile/index";
import { poolOf } from "../src/compile/spec";
import { marked, type MarkSpec } from "../src/editor/marks";
import { FALLBACK_BOARDS, boardById } from "../src/model/boards";
import * as ops from "../src/model/design";
import { gridFor, kindsOf, lastScreenFull, localCompile, pagesOf, pickLayout, trailingCell } from "../src/model/layout";
import { fakeHass } from "./fixtures";

const B = (id: string) => boardById(FALLBACK_BOARDS, id);
const noTouch: Board = { ...B("dlc35010r"), id: "epd", touch: false };
const ENTITIES = ["light.kitchen_ceiling", "light.kitchen_counter", "switch.coffee", "lock.front_door", "fan.kitchen_hood", "cover.kitchen_blind", "script.good_morning", "sensor.hallway_temp"];
const design = (layout?: Layout, pageLayout?: Layout, n = ENTITIES.length): Design => ({
  id: "d", name: "K", board: "dlc35010r", rev: 1, panels: [], ...(layout ? { layout } : {}),
  pages: [{ title: "K", tiles: ENTITIES.slice(0, n).map((entity) => ({ entity })), ...(pageLayout ? { layout: pageLayout } : {}) }],
});
const hass = fakeHass();

describe("which layout a board shows", () => {
  it("keeps one the glass can have, and says why it can't give another", () => {
    expect(pickLayout(undefined, B("dlc35010r"))).toEqual(["grid", null]);
    for (const l of LAYOUTS) expect(pickLayout(l, B("esp32_8048s070c"))).toEqual([l, null]);
    expect(pickLayout("scroll", noTouch)).toEqual(["grid", "touch"]);
    expect(pickLayout("carousel", noTouch)).toEqual(["grid", "touch"]);
    expect(pickLayout("focus", noTouch)).toEqual(["focus", null]);
    expect(pickLayout("scroll", B("gc9a01"))).toEqual(["focus", "round"]);
    expect(pickLayout("grid", B("gc9a01"))).toEqual(["focus", null]);
    expect(pickLayout("carousel", B("esp32_2432s024"))).toEqual(["carousel", null]);
  });
  it("is the api's list, the compiler's own", () => {
    expect(LAYOUTS).toEqual(D.spec.LAYOUTS);
    expect(SCROLLING).toEqual(D.spec.SCROLLING);
  });
});

describe("a design's layout, compiled here", () => {
  it("chooses nothing: the same screens as before, with no layout named", () => {
    const c = localCompile(design(), B("dlc35010r"), hass);
    expect(c.layout.some((l) => l.layout)).toBe(false);
    expect(c.pages).toBeGreaterThan(1);
    expect(localCompile(design("grid"), B("dlc35010r"), hass).layout.map((l) => l.tiles)).toEqual(c.layout.map((l) => l.tiles));
  });
  for (const kind of SCROLLING) {
    it(`puts every tile of a ${kind} page on one screen`, () => {
      const c = localCompile(design(kind), B("dlc35010r"), hass);
      expect(c.pages).toBe(1);
      expect(c.layout[0].layout).toBe(kind);
      expect(c.layout[0].tiles).toHaveLength(ENTITIES.length);
      expect(c.verdict).toBe("scrolls");
      expect(lastScreenFull(c, B("dlc35010r"))).toBe(false);
    });
  }
  it("lays a carousel out in one line, at any width", () => {
    const c = localCompile(design("carousel"), B("esp32_8048s070c"), hass);
    expect(new Set(c.layout[0].tiles.map((t) => t.row))).toEqual(new Set([0]));
    let at = 0;
    for (const t of c.layout[0].tiles) { expect(t.col).toBe(at); at += t.span; }
  });
  it("shows focus, chosen, as one tile a screen on a wide glass, and on a round one as it always did", () => {
    const wide = localCompile(design("focus"), B("esp32_8048s070c"), hass);
    expect(wide.pages).toBe(ENTITIES.length);
    expect(wide.layout.every((l) => l.layout === "focus" && l.tiles.length === 1)).toBe(true);
    const round = localCompile(design(), B("gc9a01"), hass);
    expect(round.pages).toBe(ENTITIES.length);
    expect(round.layout.some((l) => l.layout)).toBe(false);
  });
  it("falls back honestly and says so where the board can't have the layout", () => {
    const c = localCompile(design("scroll"), noTouch, hass);
    expect(c.layout.some((l) => l.layout === "scroll")).toBe(false);
    expect(c.findings.map((f) => [f.code, f.why, f.to])).toEqual([["layout_fallback", "touch", "grid"]]);
    const r = localCompile(design("carousel"), B("gc9a01"), hass);
    expect(r.findings.filter((f) => f.code.startsWith("layout")).map((f) => [f.code, f.why, f.to])).toEqual([["layout_fallback", "round", "focus"]]);
    expect(localCompile(design("scroll"), B("dlc35010r"), hass).findings).toEqual([]);
  });
  it("lets a page choose its own layout over the design's", () => {
    const d = ops.setPageLayout(design("scroll"), 0, "grid");
    expect(kindsOf(d, B("dlc35010r"))).toEqual(["grid"]);
    expect(localCompile(d, B("dlc35010r"), hass).pages).toBeGreaterThan(1);
    expect(kindsOf(design("grid", "carousel"), B("dlc35010r"))).toEqual(["carousel"]);
    expect(ops.setPageLayout(d, 0, undefined).pages[0].layout).toBeUndefined();
  });
  it("keeps a scroller's dots away: no page strip on one screen, one where a grid page needs it", () => {
    const two = { ...design("scroll"), pages: [design("scroll").pages[0], { ...design().pages[0], layout: "grid" as Layout }] };
    const c = localCompile(two, B("dlc35010r"), hass);
    expect(c.pages).toBeGreaterThan(2);
    expect(pagesOf(c, two, 0)).toHaveLength(1);
    expect(pagesOf(c, two, 1).length).toBeGreaterThan(1);
  });
  it("names the cell one more tile would take in a scroller", () => {
    const c = localCompile(design("scroll", undefined, 3), B("dlc35010r"), hass);
    expect(trailingCell(c.layout[0], 2, "scroll")).toEqual({ col: 1, row: 1 });
    expect(trailingCell(localCompile(design("carousel", undefined, 3), B("dlc35010r"), hass).layout[0], 2, "carousel")).toEqual({ col: 3, row: 0 });
    expect(trailingCell({ page: 0, tiles: [] }, 2, "scroll")).toEqual({ col: 0, row: 0 });
  });
});

describe("a design's layout, stored", () => {
  it("is kept by patchDesign and dropped when unset", () => {
    expect(ops.patchDesign(design(), { layout: "carousel" }).layout).toBe("carousel");
    expect("layout" in ops.patchDesign(design("scroll"), { layout: undefined })).toBe(false);
  });
});

describe("marks in a scroller", () => {
  const fx = JSON.parse(readFileSync(join(__dirname, "../..", "tests/fixtures/browser_compiler.json"), "utf8"));
  const states = Object.fromEntries(fx.states.map((s: any) => [s.entity_id, s]));
  const info: CompilerInfo = { texts: { ...D.tiles.TEXTS, ...fx.texts }, translations: fx.translations, temp_unit: fx.temp_unit, library: null, themes: { themes: {}, default: null, default_dark: null } };
  const colours = { primary: "#111111", onPrimary: "#222222", hover: "#333333", warning: "#444444", error: "#555555", info: "#666666", line: "#777777", muted: "#888888", bg: "#999999" };
  for (const id of Object.keys(D.boards).filter((k) => FALLBACK_BOARDS.some((b) => b.id === k))) {
    it(`cuts no page past the panel's widget pool on ${id} (spec.py's own test, display-fleet-ha #16)`, () => {
      const b: any = { id, name: id, color: "rgb565", ...D.boards[id] };
      for (const layout of ["grid", "scroll"]) {
        const d: any = { id: "k", name: "K", rev: 1, panels: [], board: id, layout, pages: [{ tiles: Array(60).fill({ entity: "cover.kitchen_blind", size: "2x1" }) }] };
        const pages = compileDesign(d, b, info, { states } as any, 0, "dark").compiled.pages;
        for (let page = 0; page < pages; page++) {
          const doc = compileDesign(d, b, info, { states } as any, page, "dark").compiled.screen!.document as Record<string, any>;
          const comps = doc.components ?? {};
          const pool = poolOf(doc.root, comps) + (doc.layers ?? []).reduce((s: number, x: any) => s + poolOf(x.root, comps) + 3 * 416, 0);
          expect(pool, `${layout} page ${page + 1} of ${pages}`).toBeLessThanOrEqual(84800);
        }
      }
    });
  }
  for (const kind of SCROLLING) {
    it(`wraps each tile of a ${kind} in the tiles' own scroller, and draws no second one`, () => {
      const b: any = { id: "dlc35010r", name: "x", color: "rgb565", ...D.boards.dlc35010r };
      const d: any = { id: "k", name: "K", rev: 1, panels: [], board: "dlc35010r", layout: kind, pages: [{ tiles: ENTITIES.slice(0, 5).map((entity) => ({ entity })) }] };
      const { compiled } = compileDesign(d, b, info, { states } as any, 0, "dark");
      const laid = compiled.layout.find((l) => l.page === compiled.screen!.page)!;
      const g = gridFor(b, undefined, undefined, false);
      const spec: MarkSpec = { columns: g.columns, columnMm: g.columnMm, rows: g.rows, rowMm: g.rowMm, roomMm: g.roomMm, pxMm: 25.4 / b.dpi, free: false, focus: false, layout: kind, first: 0, n: 5, cells: true, selected: 0, severity: {}, moved: [], replacing: null, tags: { replace: "Replace" }, sizing: null, colours };
      const doc = compiled.screen!.document as Record<string, any>;
      const out = marked(doc, laid, spec, 0);
      const json = JSON.stringify(out);
      expect(json.match(/"scroll":"[xy]"/g)?.length).toBe(JSON.stringify(doc).match(/"scroll":"[xy]"/g)?.length);
      expect(json).toContain('"id":"t0"');
      expect(json).toContain('"id":"t4"');
      expect(json).not.toContain('"id":"cg"');
    });
  }
});
