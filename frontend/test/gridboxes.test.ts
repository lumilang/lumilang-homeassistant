// @vitest-environment node
/* The editor's grid of empty fields (model/layout.ts `gridFor`) and the drawn screen (compile/spec.ts) are one grid: on
 * every board, with a page title and without, the box of a tile the editor lays out is the box the compiler draws
 * (HA-212). The "+" cell of a page is placed by the first, the tile beside it by the second. */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { D } from "../src/compile/data";
import { contextOf, type CompilerInfo } from "../src/compile/index";
import { compileSpec, layoutOf } from "../src/compile/spec";
import { gridFor, localCompile, tileBox, typedTitled } from "../src/model/layout";

const fx = JSON.parse(readFileSync(join(__dirname, "../../tests/fixtures/browser_compiler.json"), "utf8"));
const states = Object.fromEntries(fx.states.map((s: any) => [s.entity_id, s]));
const info: CompilerInfo = { texts: { ...D.tiles.TEXTS, ...fx.texts }, translations: fx.translations, temp_unit: fx.temp_unit, library: null, themes: { themes: {}, default: null, default_dark: null } };
const ctx = contextOf(info, states);
const boards: Record<string, any> = { ...D.boards, square_480: { ...D.boards.dlc35010r, w: 480, h: 480, shape: "rect" } };
const mmOf = (v: unknown) => parseFloat(String(v));
const tiles = ["light.hall", "light.desk", "sensor.hallway_temp", "sensor.humidity", "switch.coffee", "fan.ceiling", "light.kitchen_ceiling"].map((entity) => ({ entity }));

function nodes(doc: any, out: any[] = []): any[] {
  if (Array.isArray(doc)) doc.forEach((n) => nodes(n, out));
  else if (doc && typeof doc === "object") {
    if (/^t\d+$/.test(String(doc.id)) && doc.at) out.push(doc);
    Object.values(doc).forEach((v) => nodes(v, out));
  }
  return out;
}

describe("the editor's grid is the drawn screen's", () => {
  for (const [id, b] of Object.entries(boards)) {
    for (const titled of [false, true]) {
      it(`${id}${titled ? ", a page with a title" : ", no title"}`, () => {
        const d = { ...b, caps: new Set<string>() };
        const spec = { header: "title", pages: [{ ...(titled ? { title: "Workshop printer" } : {}), tiles }] };
        const screen = compileSpec(spec, d, ctx);
        const answer = layoutOf(spec, screen, d, ctx, (e) => e in states), laid = answer.layout[0];
        const grid = gridFor({ ...b, id, name: id } as any, "title", laid.layout, !!answer.titled);
        if (grid.focus) return; // a focus glass holds one tile as tall as its room: no cells
        const drawn = nodes(screen.document);
        const near = (got: number, want: number, what: string, tol = 0.2) => expect(Math.abs(got - want), `${id}: ${what} ${got} against ${want}`).toBeLessThan(tol); // a pixel
        // The band over the grid is the editor's `topMm`; each tile is at its cell's centre, in percent of the grid's box.
        const head = (function find(n: any): any { if (Array.isArray(n)) { for (const x of n) { const f = find(x); if (f) return f; } } else if (n && typeof n === "object") { if (n.id === "head") return n; for (const v of Object.values(n)) { const f = find(v); if (f) return f; } } return null; })(screen.document);
        near(mmOf(head.height), grid.topMm, "the band over the grid");
        const gridW = grid.columns * grid.columnMm + (grid.columns - 1) * 2;
        let seen = 0;
        for (const t of laid.tiles) {
          const node = drawn.find((n) => n.id === `t${t.index}`);
          if (!node) continue;
          const box = tileBox(grid, t as any);
          const cx = ((box.x - grid.padMm + box.w / 2) / gridW) * 100, cy = ((box.y - grid.topMm + box.h / 2) / grid.roomMm) * 100;
          near(node.at[0], cx, `tile ${t.index} centre across, % of the grid`, 0.6);
          near(node.at[1], cy, `tile ${t.index} (row ${t.row}) centre down, % of the grid`, 0.6);
          near(mmOf(node.height), box.h, `tile ${t.index} height, mm`, 0.3);
          seen++;
        }
        expect(seen).toBeGreaterThan(0);
      });
    }
  }
});

describe("the editor's grid while the integration's answer is pending is the answer's grid (HA-212)", () => {
  for (const [id, b] of Object.entries(boards)) {
    it(`${id}: a typed title is known to the local compile, so the fields do not jump when the answer arrives`, () => {
      const board = { ...b, id, name: id } as any, d = { ...b, caps: new Set<string>() };
      const design = { id: "x", name: "x", rev: 1, panels: [], header: "title", pages: [{ title: "Workshop printer", tiles }] } as any;
      expect(typedTitled(design)).toBe(true);
      const local = localCompile(design, board);
      const spec = { header: "title", pages: [{ title: "Workshop printer", tiles }] };
      const answer = layoutOf(spec, compileSpec(spec, d, ctx), d, ctx, (e) => e in states);
      expect(local.titled, id).toBe(!!answer.titled);
      expect(local.rows_fit, id).toBe(answer.rows_fit);
    });
  }
});
