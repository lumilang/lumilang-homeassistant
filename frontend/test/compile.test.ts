// @vitest-environment node
/* The editor's own compiler (src/compile): its template readings against what HA renders (values.json, written by
 * tests/test_browser_compiler.py), and what the editor gets from it. Documents: CI's parity job (parity.check.ts). */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { D } from "../src/compile/data";
import { SpecError, compileDesign, contextOf, specOf, type CompilerInfo } from "../src/compile/index";
import { compileSpec, turnedTo } from "../src/compile/spec";
import { valuesOf } from "../src/compile/values";

const ROOT = join(__dirname, "../..");
const fx = JSON.parse(readFileSync(join(ROOT, "tests/fixtures/browser_compiler.json"), "utf8"));
const want = JSON.parse(readFileSync(join(__dirname, "values.json"), "utf8"));
const states = Object.fromEntries(fx.states.map((s: any) => [s.entity_id, s]));
const info: CompilerInfo = { texts: { ...D.tiles.TEXTS, ...fx.texts }, translations: fx.translations, temp_unit: fx.temp_unit, library: null, themes: { themes: {}, default: null, default_dark: null } };
const board = (id: string) => ({ id, name: id, color: "rgb565", ...D.boards[id] });

describe("the browser compiler", () => {
  it("turns the page a swipe's own set writes, wrapping, as the panel does (Try it's glass is its system layer)", () => {
    const spec = { pages: ["light.hall", "light.desk", "light.kitchen_ceiling"].map((entity) => ({ tiles: [{ entity }] })) };
    const s = compileSpec(spec, { ...D.boards.dlc35010r, caps: new Set<string>() }, contextOf(info, states));
    const { left, right } = s.document.on.swipe, n = s.pages, all = [...Array(n).keys()];
    expect(n).toBeGreaterThan(1);
    expect(all.map((p) => turnedTo(left, p))).toEqual(all.map((p) => (p + 1) % n));
    expect(all.map((p) => turnedTo(right, p))).toEqual(all.map((p) => (p + n - 1) % n));
    expect(turnedTo({ emit: "page.next" }, 0)).toBeNull();
  });

  for (const id of Object.keys(want)) {
    it(`reads every template as HA renders it, on ${id}`, () => {
      const [design, boardId] = id.includes(":") ? id.split(":") : ["every_kind", id]; // "camera_tiles:dlc35010r": another design
      const b = D.boards[boardId];
      const d = { ...b, caps: new Set<string>() };
      const spec = specOf(fx.designs[design]);
      const got: Record<string, unknown> = {};
      for (let page = 0, pages = 1; page < pages; page++) {
        const s = compileSpec(spec, d, contextOf(info, states), null, page);
        const templated = Object.fromEntries(Object.entries(s.bindings).filter(([, x]: any) => "template" in x && !x.template.includes("now()")));
        Object.assign(got, valuesOf(templated, s.evaluate, states));
        pages = s.pages;
      }
      expect(Object.fromEntries(Object.entries(got).sort(([a], [b]) => (a < b ? -1 : 1)))).toEqual(want[id]);
    });
  }

  it("leaves the big value and the date out of a one-row tile on a coarse glass, as the integration does (HA-240)", () => {
    const hum = { entity_id: "sensor.hum", state: "54", attributes: { friendly_name: "Outside Humidity", unit_of_measurement: "%" } };
    const all = { ...states, "sensor.hum": hum };
    const spec = { pages: [{ tiles: [{ tile: "clock" }, { entity: "sensor.hum" }] }] };
    const types = (dpi: number) => {
      const s = compileSpec(spec, { ...D.boards.dlc35010r, w: 480, h: 320, dpi, caps: new Set<string>() }, contextOf(info, all));
      return JSON.stringify(s.document).match(/"type":"(clock_time|clock|readout|reading)"/g)!.map((m) => m.slice(8, -1));
    };
    expect(types(96)).toEqual(["clock_time", "readout"]);
    expect(types(165)).toEqual(["clock", "reading"]);
  });

  it("leaves a room screen and a raw LumiLang tile to the integration", () => {
    const b = board("dlc35010r") as any;
    const room = { id: "r", name: "Room", rev: 1, panels: [], board: "dlc35010r", area_id: "kitchen", area: "kitchen", pages: [] };
    expect(() => compileDesign(room as any, b, info, { states } as any, 0, "dark")).toThrow(SpecError);
    const raw = { id: "f", name: "Raw", rev: 1, panels: [], board: "dlc35010r", pages: [{ tiles: [{ tile: "lumilang", node: { type: "label", text: "x" } }] }] };
    expect(() => compileDesign(raw as any, b, info, { states } as any, 0, "dark")).toThrow(SpecError);
  });

  it("keeps a name's $ as written (Python's format has no replacement patterns)", () => {
    const odd = { ...states, "lock.cash": { entity_id: "lock.cash", state: "locked", attributes: { friendly_name: "Cash $$ box $&" } } };
    const design = { id: "l", name: "L", rev: 1, panels: [], board: "dlc35010r", pages: [{ tiles: [{ entity: "lock.cash" }] }] };
    const { compiled } = compileDesign(design as any, board("dlc35010r") as any, info, { states: odd } as any, 0, "dark");
    expect(JSON.stringify(compiled.screen!.document)).toContain("Cash $$ box $&?");
  });

  it("answers as designs/compile does with preview: the page's screen with its values, the look's colours", () => {
    const design = { id: "k", name: "Kitchen", rev: 1, panels: [], ...fx.designs.kitchen };
    const { compiled, values } = compileDesign(design, board("dlc35010r") as any, info, { states } as any, 0, "dark");
    expect(compiled.screen!.page).toBe(0);
    expect(compiled.layout[0].tiles.map((t) => t.index)).toEqual([0, 1, 2, 3, 4, 5, 6].filter((i) => compiled.layout[0].tiles.some((t) => t.index === i)));
    expect((compiled.screen!.theme as any).mode).toBe("dark");
    expect(JSON.stringify(compiled.screen!.document)).toContain("#1c1c1c"); // the look's colours are in the document
    expect(values["t0.txt"]).toBe("80%");
    // HA's own value for a binding wins over the browser's reading of it.
    const known = compileDesign(design, board("dlc35010r") as any, info, { states } as any, 0, "dark", (b) => (b.template?.includes("brightness") ? "81%" : undefined));
    expect(known.values["t0.txt"]).toBe("81%");
  });

  it("draws the Glass look on e-paper with no backdrop and no gradient, flat on the page's colour, and on colour as before", () => {
    const spec = { ...specOf(fx.designs.kitchen), look: "glass" };
    const doc = (id: string) => compileSpec(spec, { ...D.boards[id], caps: new Set<string>() }, contextOf(info, states)).document;
    const paper = JSON.stringify(doc("nm-epd-420")), colour = JSON.stringify(doc("dlc35010r"));
    expect(paper).not.toMatch(/gradient|df_glow|"wall"/);
    expect(doc("nm-epd-420").root.style["background-color"]).toBeTruthy();
    expect(colour).toMatch(/gradient-to/);
    expect(colour).toMatch(/df_glow/);
  });

  it("leaves an e-paper board's colours to its renderer: tokens in the document, no theme, whatever the glass", () => {
    const design = { id: "k", name: "Kitchen", rev: 1, panels: [], ...fx.designs.kitchen };
    for (const glass of ["dark", "light"] as const) {
      const { compiled } = compileDesign(design, board("nm-epd-420") as any, info, { states } as any, 0, glass);
      expect(compiled.screen!.theme).toBeNull();
      expect(JSON.stringify(compiled.screen!.document)).toContain("surface-1"); // a token, not the look's hex
      expect(JSON.stringify(compiled.screen!.document)).not.toContain("#1c1c1c");
    }
  });
});
