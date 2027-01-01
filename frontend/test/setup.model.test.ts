// @vitest-environment node
/* The setup's model (display-fleet HA-48): the look it starts with, the pages the devices fill and the cards. */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it, vi } from "vitest";
import type { Board } from "../src/api/types";
import { demoFeatured } from "../src/setup/demo";
import { demoKnown } from "../src/setup/demoValues";
import { compilerOf } from "../src/setup/draw";
import { designOf, draft, initialChoice, pagesFrom, sampleOf, styleFor } from "../src/setup/model";
import catalogue from "../../tests/fixtures/board_catalogue.json";
import { fakeHass } from "./fixtures";

const fx = JSON.parse(readFileSync(join(__dirname, "../../tests/fixtures/browser_compiler.json"), "utf8"));
const states = Object.fromEntries(fx.states.map((s: any) => [s.entity_id, s]));
const board = (id: string) => ({ id, name: id, color: "rgb565", product: true, ...catalogue.find((b) => b.id === id) }) as unknown as Board;

describe("the setup's model", () => {
  it("starts on the style in HA's mode, and on the one that follows it when HA says none", () => {
    expect(styleFor({ themes: { darkMode: true } })).toBe("ha_dark");
    expect(styleFor({ themes: { darkMode: false } })).toBe("ha_light");
    expect(styleFor({})).toBe("ha");
    expect(initialChoice({ name: "K", board: "dlc35010r", area_id: null }, "ha_dark").theme).toBe("ha_dark");
  });

  it("starts with Home Assistant's look and no device", () => {
    expect(initialChoice({ name: "K", board: "dlc35010r", area_id: null })).toMatchObject({ theme: "ha", picked: [] });
  });

  it("draws the cards with one device of each kind from the room first", () => {
    const hass = fakeHass();
    const ids = Object.keys(hass.states).filter((id) => !id.startsWith("sun.")).sort((a, b) => (hass.states[a].attributes.friendly_name < hass.states[b].attributes.friendly_name ? -1 : 1));
    expect(sampleOf(hass, "kitchen", ids, 4)).toEqual(["light.kitchen_ceiling", "switch.coffee", "climate.kitchen", "cover.kitchen_blind"]);
  });

  it("puts each room's devices on a page of its own; with no room for the design, the first room's page comes first", () => {
    const hass = fakeHass();
    const pages = pagesFrom({ name: "Home", area_id: null, picked: ["light.living_floor", "light.kitchen_ceiling", "script.good_morning"] }, hass);
    expect(pages.map((p) => [p.title, p.tiles.map((t) => t.entity)])).toEqual([["Home", ["script.good_morning"]], ["Living room", ["light.living_floor"]], ["Kitchen", ["light.kitchen_ceiling"]]]);
    expect(pagesFrom({ name: "Home", area_id: null, picked: ["light.living_floor"] }, hass).map((p) => p.title)).toEqual(["Living room"]);
  });
});

describe("the setup's colours (S8)", () => {
  it("every swatch derives light and dark in the panel's own style, and a pair is drawn in Home Assistant's mode", async () => {
    const { SWATCHES, liveOf, remixOf } = await import("../src/setup/remix");
    for (const seed of SWATCHES) for (const mode of ["light", "dark"] as const) expect(liveOf(remixOf(seed, mode), mode === "dark")?.message, `${seed} ${mode}`).toMatchObject({ seed, mode });
    const pair = { kind: "pair" as const, variants: { ...remixOf("#2196f3", "light").variants, ...remixOf("#e91e63", "dark").variants } };
    expect([liveOf(pair, true)?.message.seed, liveOf(pair, false)?.message.seed]).toEqual(["#e91e63", "#2196f3"]);
  });
});

describe("the promoted designs' order", () => {
  it("puts a moving picture after the rest on paper, and what Home Assistant cannot fill after what it can", async () => {
    const { featuredFor } = await import("../src/setup/featured");
    const hass = fakeHass();
    const ids = (paper: boolean) => featuredFor(hass, paper).map((f) => f.id);
    expect(ids(false)).toEqual(["thermostat", "alarm", "media", "energy", "bedside", "weather"]);
    expect(ids(true)).toEqual(["thermostat", "alarm", "energy", "bedside", "media", "weather"]);
  });
});

describe("the cards are never blank", () => {
  it("fills a week's forecast and an alarm's words with the demo", () => {
    const known = demoKnown(((k: string) => (k === "setup.demo.armed" ? "Armed home" : k)) as any);
    const days = known({ forecast: "weather.demo", part: "days", days: 3, names: ["Today", "Tue", "Wed"] });
    expect(days).toEqual(["Today", "Tue", "Wed"]);
    expect(known({ forecast: "weather.demo", part: "highs", days: 3 })).toEqual(["18°", "21°", "14°"]);
    expect((known({ forecast: "weather.demo", part: "size", days: 3 }) as number[]).every((v) => v > 0)).toBe(true);
    expect([known({ alarm: "alarm_control_panel.x", part: "state" }), known({ alarm: "alarm_control_panel.x", part: "by" })]).toEqual(["Armed home", "Anna"]);
    expect(known({ entity_id: "light.x" })).toBeUndefined();
  });

  it("draws the weather card as the design it makes: the large weather tile, its days filled from the demo", async () => {
    const b = board("dlc35010r"), hass = { states: { ...states, ...demoFeatured(((k: string) => k) as any) } } as any;
    const c = { ...initialChoice({ name: "W", board: b.id, area_id: null }), start: "weather" };
    const design = designOf(c, draft(c), hass, []);
    expect(design).toMatchObject({ pages: [{ tiles: [{ entity: "weather.home", size: "2x2" }] }] });
    const compile = vi.fn(async () => ({ screen: { document: {}, state: {}, values: { a: 1 }, bindings: { days: { forecast: "weather.demo", part: "highs", days: 3 } }, page: 0 } }));
    const sample = { states: {} }, drawn = compilerOf({ compile } as any, b, hass, demoKnown(((k: string) => k) as any), sample);
    expect((await drawn.screen(design, 0))!.values).toEqual({ a: 1, days: ["18°", "21°", "14°"] });
    await drawn.screen(design, 0);
    expect(compile.mock.calls).toEqual([[design, b.id, { page: 0, preview: true, sample }]]); // once, with the sample devices
  });
});
