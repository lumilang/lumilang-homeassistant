/** What three people met who used the editor for the first time.  @req HA-312 */
import { describe, expect, it } from "vitest";
import type { Panel } from "../src/api/types";
import { matches, paletteItems } from "../src/editor/Palette";
import { translator } from "../src/i18n";
import { FALLBACK_BOARDS, boardById, otherSizes, shownOn, viewedOn } from "../src/model/boards";

const st = (entity_id: string, friendly_name: string) => ({ entity_id, state: "on", attributes: { friendly_name } });

describe("the device search", () => {
  const states = Object.fromEntries([st("weather.home", "Forecast Zuhause"), st("camera.hof", "Hof"), st("light.a", "Stehlampe"), st("climate.a", "Wohnzimmer"), st("switch.a", "Kaffee")].map((s) => [s.entity_id, s]));
  const items = paletteItems({ states, entities: {} } as any, translator("de"));
  const found = (q: string, room: string | null = null) => items.filter((i) => matches(i, q, room)).map((i) => i.entityId);
  it("finds a device by its kind in the person's language", () => {
    expect([found("Wetter"), found("kamera"), found("Licht"), found("Heizung")]).toEqual([["weather.home"], ["camera.hof"], ["light.a"], ["climate.a"]]);
  });
  it("finds it by kind and room together, and nothing by another word", () => {
    expect(found("licht küche", "Küche")).toEqual(["light.a"]);
    expect(found("licht küche", "Bad")).toEqual([]);
  });
});

describe("the size shown", () => {
  const crow = boardById(FALLBACK_BOARDS, "dlc35010r");
  const on = (panel_id: string, w: number, h: number): Panel => ({ panel_id, design_id: "d", display: { w, h, dpi: 160 } }) as Panel;
  it("never stands beside another model's name", () => {
    expect(shownOn(crow, [on("a", 1280, 800)], "d", "a").name).toBe("1280 × 800 · 160 dpi");
    expect(shownOn(crow, [on("a", 480, 320)], "d").name).toBe(crow.name);
  });
  it("is the one the design was made for, and a panel's where the person looks at it there", () => {
    const both = [on("a", 1280, 800), on("b", 800, 480), on("c", 480, 320)];
    expect([shownOn(crow, both, "d").w, shownOn(crow, both, "d", "b").w]).toEqual([480, 800]);
    expect(otherSizes(crow, both, "d").map((p) => p.panel_id)).toEqual(["a", "b"]);
    // Looked at on the panel that shows it, until somebody picks another or one has the size it was made for.
    expect([viewedOn(crow, both, "d"), viewedOn(crow, both.slice(0, 2), "d"), viewedOn(crow, both, "d", "b"), viewedOn(crow, both.slice(0, 2), "d", ""), viewedOn(crow, [], "d", "b")]).toEqual(["", "a", "b", "", ""]);
    expect(shownOn(crow, [{ ...on("a", 0, 0), display: null }], "d")).toBe(crow);
  });
});
