// @vitest-environment node
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { deriveKey } from "../src/theme/styled";
import { remixOf, withLook } from "../src/setup/remix";
import { designOf, draft, initialChoice } from "../src/setup/model";

const THEMED = JSON.parse(readFileSync(join(__dirname, "..", "..", "tests", "fixtures", "look_themes.json"), "utf-8"));

describe("a look's colours (styles.py), derived for the key the integration asks for", () => {
  for (const dir of ["lumen", "enamel"]) for (const mode of ["dark", "light"]) it(`${dir}, ${mode}`, () => {
    expect(deriveKey(JSON.stringify([dir, "", mode, {}]))!.message).toEqual(THEMED[`${dir}-${mode}`]);
  });
  it("are none at night", () => expect(deriveKey('["lumen","","night",{}]')?.message.colors).toBeUndefined());
});

describe("the setup's widget style", () => {
  it("is saved on the design, and a remix follows it into the look's direction", () => {
    const c = withLook({ ...initialChoice({ name: "K", board: "dlc35010r", area_id: null }, { id: "dlc35010r", w: 480, h: 320, dpi: 165 } as any), remix: remixOf("#2196f3", "dark") }, "glass");
    expect(c.remix!.variants.dark!.direction).toBe("lumen");
    const d = designOf(c, draft(c), { states: {}, areas: {} } as any, { id: "dlc35010r", w: 480, h: 320, dpi: 165 } as any, []);
    expect(d.look).toBe("glass");
    expect(designOf({ ...c, look: "standard" }, draft(c), { states: {}, areas: {} } as any, { id: "dlc35010r", w: 480, h: 320, dpi: 165 } as any, []).look).toBeUndefined();
  });
});
