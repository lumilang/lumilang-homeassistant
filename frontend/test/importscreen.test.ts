// "Import from file" sends a screen to Connect a screen and keeps a display's YAML for itself (HA-145).
import { describe, expect, it } from "vitest";
import { isScreen } from "../src/home/DesignFiles";

describe("what an imported file is", () => {
  it("knows a screen by its name or what it holds, and a display file otherwise", () => {
    expect(isScreen("lounge.lumi.json", "not even JSON")).toBe(true);
    expect(isScreen("lounge.json", '{"lumilang":1,"root":{}}')).toBe(true);
    expect(isScreen("lounge.xml", "<screen/>")).toBe(true);
    expect(isScreen("hall.yaml", "pages: []")).toBe(false);
    expect(isScreen("hall.json", '{"pages":[]}')).toBe(false);
  });
});
