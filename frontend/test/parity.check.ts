/* The editor's compiler (src/compile) against designs/compile: every fixture design on every board, page by page, for
 * each glass. The document must be the same text the editor would send (JSON.stringify of the parsed answer); the
 * layout, findings, state, bindings and entity values equal. Goldens: scripts/browser_compiler.py --parity <dir>. */
import { SOFT_CAP } from "../src/compile/styles";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { D } from "../src/compile/data";
import { contextOf, specOf } from "../src/compile/index";
import * as looks from "../src/compile/looks";
import { compileSpec, layoutOf, type Display } from "../src/compile/spec";
import { valuesOf } from "../src/compile/values";

const DIR = process.env.PARITY;
if (!DIR) throw new Error("PARITY=<dir> is required: python scripts/browser_compiler.py --parity <dir> writes it");
const ROOT = join(__dirname, "../..");
const fx = JSON.parse(readFileSync(join(ROOT, "tests/fixtures/browser_compiler.json"), "utf8"));
const pinned = readFileSync(join(ROOT, "custom_components/lumilang/library.py"), "utf8").match(/^LIB_HA_VERSION = "([^"]+)"/m)![1];
const lib = JSON.parse(readFileSync(join(ROOT, `custom_components/lumilang/vendor/ha-${pinned}.lib.json`), "utf8"));
const states = Object.fromEntries(fx.states.map((s: any) => [s.entity_id, s]));
const ctxOf = (name: string) => contextOf({ texts: { ...D.tiles.TEXTS, ...fx.texts, ...fx.design_texts[name] }, translations: fx.translations, temp_unit: fx.temp_unit,
  library: { version: lib.version, sha256: "", components: lib.components, classes: lib.classes }, themes: { themes: {}, default: null, default_dark: null }, scripts: fx.scripts, outlines: fx.outlines }, states, fx.registry);
const GLASSES: Record<string, any> = { dark: looks.message(null, "dark"), light: looks.message(null, "light"), seed: { seed: "#009ac7" } };

function display(board: string): Display {
  const [id, caps] = board.split("+");
  const b = D.boards[id];
  return { w: b.w, h: b.h, dpi: b.dpi, shape: b.shape, touch: b.touch, color: b.color, nodes: b.nodes, caps: new Set(caps ? [...D.library.CAPS, "mdi", SOFT_CAP] : b.caps) };
}

const canon = (v: unknown) => JSON.stringify(v);
const files = readdirSync(DIR).filter((f) => f.endsWith(".json"));

describe("the browser's compile is designs/compile's", () => {
  it("has goldens for every fixture design", () => expect(files.map((f) => f.slice(0, -5)).sort()).toEqual(Object.keys(fx.designs).sort()));
  for (const f of files) {
    const name = f.slice(0, -5);
    it(name, () => {
      const runs = JSON.parse(readFileSync(join(DIR, f), "utf8"));
      const spec = specOf(fx.designs[name]), ctx = ctxOf(name);
      let screens = 0;
      for (const run of runs) {
        const d = display(run.board);
        const where = `${name} on ${run.board}, glass ${run.glass}`;
        run.screens.forEach((want: any, page: number) => {
          const got = compileSpec(spec, d, ctx, null, page, run.glass ? GLASSES[run.glass] : null);
          expect(canon(got.document), `${where}, page ${page}: document`).toBe(canon(want.document));
          expect(got.state, `${where}, page ${page}: state`).toEqual(want.state);
          expect(got.bindings, `${where}, page ${page}: bindings`).toEqual(want.bindings);
          const entityOnly = Object.fromEntries(Object.entries(got.bindings).filter(([, b]: any) => !("template" in b) && !("camera" in b)));
          expect(valuesOf(entityOnly, {}, states as any), `${where}, page ${page}: values`).toEqual(want.values);
          if (page === 0) {
            const { findings, ...layout } = layoutOf(spec, got, d, ctx, (e) => e in states);
            const { findings: wantFindings, ...wantLayout } = run.answer;
            expect(layout, `${where}: layout`).toEqual(wantLayout);
            expect(findings, `${where}: findings`).toEqual(wantFindings);
          }
          screens++;
        });
      }
      expect(screens).toBeGreaterThan(0);
    });
  }
});
