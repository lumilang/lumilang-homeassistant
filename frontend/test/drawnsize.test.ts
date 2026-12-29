/* spec.py's bound on a drawing's repeats, in the browser's compiler. @req HA-171 */
import { describe, expect, it } from "vitest";
import { drawnSize } from "../src/compile/spec";

const repeats = (deep: number, count: number, inner: any): any => (deep ? { type: "repeat", count, children: [repeats(deep - 1, count, inner)] } : inner);

describe("drawnSize", () => {
  it("does not write out repeats in repeats", () => {
    const label = { type: "label" };
    const began = performance.now();
    for (const kids of [[repeats(6, 64, label)], [repeats(30, 1e12, label)], [repeats(6, 64, { type: "col", children: [repeats(6, 64, label)] })],
      Array(2000).fill(repeats(6, 64, { type: "label", hidden: true })), [repeats(2000, 2, label)]]) {
      const [w, h] = drawnSize({ type: "col", children: kids }, 165);
      expect(w <= 100_000 && h <= 100_000).toBe(true);
    }
    expect(performance.now() - began).toBeLessThan(2000);
  });

  it("still counts what a repeat shows", () => {
    expect(drawnSize({ type: "col", children: [repeats(1, 3, { type: "label" })] }, 165)).toEqual([0, 3 * 20 + 2 * 11]);
  });
});
