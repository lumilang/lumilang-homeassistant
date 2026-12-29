/* The browser's port of the outlined icons on the cases every surface shares (tests/test_vector_icons.py writes what
 * the integration gives): the same document, or left to the integration, which draws every page a person or an AI drew. */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { NoOutline } from "../src/compile/icons";
import { draw } from "../src/compile/vector";

const read = (name: string) => JSON.parse(readFileSync(join(__dirname, "../../tests/fixtures", name), "utf8"));
const golden = read("vector_golden.json"), outlines = read("vector_outlines.json");

describe("the shared icon cases in the browser", () => {
  let left = 0;
  for (const c of read("vector_cases.json").cases) it(c.title, () => {
    let got;
    try { got = draw(c.doc, outlines, c.dpi ?? 170, true, {}); } catch (e) {
      expect(e).toBeInstanceOf(NoOutline);
      expect(JSON.stringify(c.doc)).toMatch(/\? '|mdi:(rockt|lokc)|"each"|"while"|"shapes"|"\{c\}"/); // a pick, or an icon no outline is drawn for and with no stand-in
      left++;
      return;
    }
    expect(JSON.stringify(got)).toBe(JSON.stringify(golden[c.title]));
  });
  it("draws most of them itself", () => expect(left).toBeLessThan(20));
});
