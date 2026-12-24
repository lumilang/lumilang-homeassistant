// @vitest-environment node
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { styledKey } from "../src/compile/styles";
import { deriveKey, styledFor } from "../src/theme/styled";
import { remixOf, withLook } from "../src/setup/remix";
import { designOf, draft, initialChoice } from "../src/setup/model";

const THEMED = JSON.parse(readFileSync(join(__dirname, "..", "..", "tests", "fixtures", "look_themes.json"), "utf-8"));
const NO_THEMES = { themes: {}, default: null, default_dark: null };

describe("a look's colours (styles.py)", () => {
  it("are keyed as the integration keys them", () => {
    expect(styledKey("lumen", "#5B8DEF", "dark", { bg: "#000000", accent: "#ffffff" })).toBe('["lumen","#5b8def","dark",{"accent":"#ffffff","bg":"#000000"}]');
  });
  it("derive the direction's own colours where the theme is the panel's", () => {
    for (const [dir, look] of [["lumen", "glass"], ["enamel", "material"]]) {
      for (const mode of ["dark", "light"] as const) {
        const got = styledFor(NO_THEMES, "panel", look, mode)!;
        expect(got.key).toBe(styledKey(dir, "", mode));
        expect(got.message).toEqual({ ...THEMED[`${dir}-${mode}`], seed: THEMED[`${dir}-${mode}`].seed });
      }
    }
  });
  it("are none for Standard, and none at night", () => {
    expect(styledFor(NO_THEMES, "panel", "standard", "dark")).toBeNull();
    expect(deriveKey(styledKey("lumen", "", "night"))?.message.colors).toBeUndefined();
  });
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
