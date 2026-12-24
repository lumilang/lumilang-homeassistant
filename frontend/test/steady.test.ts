import { describe, expect, it } from "vitest";
import { holdMargin, Steady } from "../src/model/steady";

// A row of 60 px cells, 4 px apart: the raw hit test answers the cell under the point (the gap goes to the left one).
const CELL = 60, GAP = 4;
const raw = (x: number) => Math.max(0, Math.min(3, Math.floor(x / (CELL + GAP))));
const run = (xs: number[], margin: number) => {
  const s = new Steady<number>((t) => String(t));
  return xs.map((x) => s.feed(raw(x), x, 0, margin));
};
// The pointer crosses the 63/64 boundary and shakes ±3 px on it.
const JITTER = [60, 62, 65, 61, 66, 63, 64, 62, 65, 61, 64, 66, 62];

describe("steady drop target", () => {
  it("the margin is a quarter of the cell, 8 px at least", () => {
    expect(holdMargin({ w: 60, h: 80 })).toBe(15);
    expect(holdMargin({ w: 20, h: 20 })).toBe(8);
    expect(holdMargin(undefined)).toBe(8);
  });
  it("without it the target flips with the jitter", () => {
    const flips = (a: number[]) => a.filter((v, i) => i && v !== a[i - 1]).length;
    expect(flips(JITTER.map(raw))).toBeGreaterThan(5);
  });
  it("with it a pointer shaking ±3 px on a boundary keeps one target", () => {
    expect(new Set(run(JITTER, holdMargin({ w: CELL, h: CELL })))).toEqual(new Set([0]));
  });
  it("it changes once the pointer is a margin past where it last was in the old place", () => {
    const m = holdMargin({ w: CELL, h: CELL });
    const out = run([50, 63, 63 + m - 1, 63 + m], m);
    expect(out).toEqual([0, 0, 0, 1]);
  });
  it("a deliberate move across several cells follows the pointer", () => {
    expect(run([10, 40, 80, 130, 200], 15)).toEqual([0, 0, 1, 2, 3]);
  });
  it("a reset takes the next answer as it is", () => {
    const s = new Steady<number>(String);
    s.feed(0, 10, 0, 15);
    s.reset();
    expect(s.feed(1, 11, 0, 15)).toBe(1);
  });
});
