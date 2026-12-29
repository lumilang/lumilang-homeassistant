// @vitest-environment node
/* The text face (compile/icons.ts `face`, icons.py `face`, HA-202): what the face lacks goes, a subscript digit is the plain digit. */
import { describe, expect, it } from "vitest";
import { face } from "../src/compile/icons";

describe("the text face", () => {
  it("writes a subscript or superscript digit as the plain one, so a gas reading does not read CO", () => {
    expect(face("CO\u2082 level")).toBe("CO2 level");
    expect(face("H\u2082O x\u2074 \u2070")).toBe("H2O x4 0");
  });
});
