import { describe, expect, it } from "vitest";
import { fits, kindOf, mayReplace, type Wiring } from "../src/model/wiring";

const on = { type: "onoff", part: "on" }, dim = { type: "number", part: "brightness" };
const w: Wiring = {
  inputs: {
    light: [{ name: "on", type: "onoff", part: null, size: null, domains: ["light"] }, { name: "brightness", type: "number", part: "brightness", size: "2x1", domains: ["light"] }],
    toggle: [{ name: "on", type: "onoff", part: null, size: null, domains: [] }],
  },
  items: { "light.dim": { kind: "light", offers: [on, dim] }, "light.plain": { kind: "light", offers: [on] }, "switch.s": { kind: "toggle", offers: [on] }, "sensor.t": { kind: "sensor", offers: [] } },
};

describe("typed wiring in the editor (wiring.py unmet, ported; HA-5)", () => {
  it("draws an input only at the size it needs, and a domain's own kind takes that domain only", () => {
    expect(fits(w, "light", "1x1", "light.plain")).toBe(true);
    expect(fits(w, "light", "2x1", "light.plain")).toBe(false); // its brightness slider has nothing to set
    expect(fits(w, "light", "2x1", "light.dim")).toBe(true);
    expect(fits(w, "light", "2x1", "light.dim", ["on"])).toBe(true); // the slider not shown
    expect(fits(w, "light", "1x1", "switch.s")).toBe(false);
    expect(fits(w, "toggle", "1x1", "switch.s")).toBe(true);
    expect(fits(w, "toggle", "1x1", "sensor.t")).toBe(false);
    expect(fits(w, "toggle", "1x1", "light.unknown")).toBe(false);
  });
  it("lets a tile wired by hand take anything, and nothing is narrowed before the integration has said what fits", () => {
    expect(kindOf({ entity: "switch.s" })).toBe("toggle");
    expect(mayReplace(w, { entity: "light.dim", size: "2x1" }, "sensor.t")).toBe(false);
    expect(mayReplace(w, { entity: "light.dim", size: "2x1", override: true }, "sensor.t")).toBe(true);
    expect(mayReplace(null, { entity: "light.dim" }, "sensor.t")).toBe(true);
  });
});
