/* A thermostat's target as the panel writes it in a language with a decimal comma: each text is worked out here.  @req HA-310 */
import { describe, expect, it } from "vitest";
import { D } from "../src/compile/data";
import { marked as documentMarked } from "../src/compile/tiles";
import { read, tenths } from "../src/compile/value";

const T = D.tiles;
/** What a panel shows for `text` with these values: every `{...}` is an expression of numbers, texts and these functions. */
function shown(text: string, values: Record<string, unknown>): string {
  const names = { abs: Math.abs, floor: Math.floor, round: (x: number) => Math.floor(x + 0.5), pad: (x: number, n: number) => String(x).padStart(n, "0"), ...values };
  return text.replace(/\{([^}]*)\}/g, (_, code) => String(new Function(...Object.keys(names), `return ${code}`)(...Object.values(names))));
}
const marked = (text: string) => T.MARKED[text].replaceAll(T.MARK, ",");
const named = (part: string) => Object.keys(T.MARKED).find((t) => t.includes(part))!;

describe("a target in a language with a decimal comma", () => {
  it.each([[21.5, "21,5"], [21, "21"], [20.9999, "21"], [21.25, "21,25"], [21.05, "21,05"], [0, "0"], [-0.5, "-0,5"], [-18, "-18"], [-18.5, "-18,5"]])("%s in a tile is %s", (sp, want) => {
    expect(shown(marked("{sp}"), { sp })).toBe(want);
    expect(shown(marked("{sp}°"), { sp })).toBe(`${want}°`);
  });

  it.each([[21.5, 0.5, "21,5"], [21, 0.5, "21,0"], [20.9999, 0.1, "21,0"], [9.96, 0.1, "10,0"], [-0.5, 0.5, "-0,5"], [21.05, 0.05, "21,05"]])("%s in steps of %s in the sheet is %s", (sp, step, want) =>
    expect(shown(tenths("sp", ",", step), { sp })).toBe(want));

  it.each([[21.5, 1, "21,5 °C"], [21, 1, "21,0 °C"], [20.9999, 1, "21,0 °C"], [70, 0, "70 °C"], [-3.5, 1, "-3,5 °C"], [-4, 0, "-4 °C"]])("%s on a card with %s decimals is %s", (n, digits, want) => {
    const v = { digits, unit: " °C", one: 1, aim: "–", sp: n, low: n, high: n };
    for (const part of ["fixed(sp", "fixed(low", "fixed(high"]) expect(shown(marked(named(part)), v)).toBe(want);
    expect(shown(marked(named("fixed(sp")), { ...v, one: 0, aim: "20,5–24 °C" })).toBe("20,5–24 °C");
  });

  it("stays under the length a panel reads", () => {
    for (const text of Object.keys(T.MARKED)) expect(marked(text).length, text).toBeLessThanOrEqual(253);
  });

  it("leaves a library's tile its own text", () => {
    const own = { root: { type: "label", text: "{sp}" } };
    const got = documentMarked({ components: { climate: own, "ha.tile": own } }, ",").components;
    expect([got["ha.tile"], got.climate.root.text]).toEqual([own, marked("{sp}")]);
  });

  it("is the panel's own number where the language writes a point, or the step is whole", () => {
    expect(tenths("sp", ".", 0.5)).toBe(read("sp", 0.5));
    expect(tenths("sp", ",", 1)).toBe(read("sp", 1));
  });
});
