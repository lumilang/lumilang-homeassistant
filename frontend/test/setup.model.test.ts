// @vitest-environment node
/* The setup's model (display-fleet HA-48): the look it starts with, the pages the devices fill and the cards. */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it, vi } from "vitest";
import type { Board } from "../src/api/types";
import { demoFeatured } from "../src/setup/demo";
import { demoKnown } from "../src/setup/demoValues";
import { compilerOf } from "../src/setup/draw";
import { dropInCell } from "../src/model/drop";
import { localCompile, roomOf } from "../src/model/layout";
import { arrange, designOf, draft, initialChoice, pagesFrom, sampleOf, styleFor } from "../src/setup/model";
import catalogue from "../../tests/fixtures/board_catalogue.json";
import { fakeHass } from "./fixtures";

const fx = JSON.parse(readFileSync(join(__dirname, "../../tests/fixtures/browser_compiler.json"), "utf8"));
const states = Object.fromEntries(fx.states.map((s: any) => [s.entity_id, s]));
const light = Object.keys(states).find((id) => id.startsWith("light."))!;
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

  describe("arrange", () => {
    const hass = { states } as any;
    const room = (title: string, n: number, id = light) => ({ title, tiles: Array.from({ length: n }, () => ({ entity: id, size: "1x1" as const })) });
    const base = draft(initialChoice({ name: "Home", board: "dlc35010r", area_id: null }));
    const at = (id: string, pages: any[]) => arrange(pages, base, hass, board(id)).map((p) => [p.title, p.tiles.length, !!p.fill]);

    it("puts small rooms on one page while they fit it, and gives a room of more than half a screen its own", () => {
      expect(at("dlc35010r", [room("Pantry", 1), room("Study", 2), room("Guest", 3), room("Family", 5)])).toEqual([
        ["Pantry · Study · Guest", 6, true], ["Family", 5, true]]);
      expect(at("dlc35010r", [room("Family", 5), room("Pantry", 1)])).toEqual([["Family", 5, true], ["Pantry", 1, true]]);
    });

    it("leaves round glass a page a room", () => {
      const rooms = [room("Pantry", 1), room("Study", 2)];
      expect(at("amoled_143", rooms)).toEqual([["Pantry", 1, false], ["Study", 2, false]]);
    });

    it("keeps a light at one column on a glass of one column", () => {
      const pages = arrange([room("Room", 1)], base, hass, board("esp32_2432s024"));
      expect(roomOf(board("esp32_2432s024")).columns).toBe(1);
      expect(pages[0].tiles[0].size).toBe("1x1");
      expect(localCompile({ ...base, pages }, board("esp32_2432s024"), hass).findings).toEqual([]);
    });

    it("leaves no hole on a wide glass, whatever its tiles' sizes", () => {
      const b = { ...board("esp32_8048s070c"), id: "wide", w: 1280, h: 800, dpi: 149, mm: undefined }, sizes = ["1x1", "2x1", "2x2", "2x2", "2x1"] as const;
      expect(roomOf(b).columns).toBeGreaterThan(4);
      let seed = 7;
      const roll = (n: number) => (seed = (seed * 16807) % 2147483647) % n;
      for (const tiles of [sizes, ...Array.from({ length: 60 }, () => Array.from({ length: 2 + roll(8) }, () => sizes[roll(3)]))]) {
        const pages = arrange([{ title: "Room", tiles: tiles.map((size) => ({ entity: light, size })) }], base, hass, b);
        for (const s of localCompile({ ...base, pages }, b, hass).layout) expect([tiles, s.tiles.reduce((sum, t) => sum + t.span * t.rows, 0)]).toEqual([tiles, s.rows! * roomOf(b).columns]);
      }
    });

    it("lets a grown tile's extra cells take another", () => {
      const b = board("dlc35010r");
      const three = { ...base, pages: [{ title: "", fill: true, tiles: [{ entity: light, size: "2x1" as const }, { entity: light, size: "1x1" as const }] }] };
      const laid = localCompile(three, b, hass).layout[0];
      expect(laid.tiles[1]).toMatchObject({ span: 2, seat: [1, 1] });
      const drop = dropInCell(three, laid, { tile: { entity: light, size: "1x1" } }, 0, [1, 1], [1, 1]);
      expect(drop.design.pages[0].tiles.map((t) => t.at)).toEqual([undefined, undefined, [1, 1]]);
    });

    it("draws the glass full: every cell of a filled page's screen is a tile's", () => {
      const square = { ...board("dlc35010r"), id: "480x480", h: 480 };
      for (const b of [board("dlc35010r"), board("esp32_2432s024"), board("esp32_8048s070c"), square]) for (const n of [1, 2, 3, 5]) {
        const laid = localCompile({ ...base, pages: arrange([room("Room", n)], base, hass, b) }, b, hass).layout;
        for (const s of laid) {
          const cells = s.tiles.reduce((sum, t) => sum + t.span * t.rows, 0);
          expect([b.id, n, cells]).toEqual([b.id, n, s.rows! * roomOf(b).columns]);
        }
      }
    });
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
    const design = designOf(c, draft(c), hass, b, []);
    expect(design).toMatchObject({ pages: [{ fill: true, tiles: [{ entity: "weather.home", size: "2x2" }] }] });
    const compile = vi.fn(async () => ({ screen: { document: {}, state: {}, values: { a: 1 }, bindings: { days: { forecast: "weather.demo", part: "highs", days: 3 } }, page: 0 } }));
    const sample = { states: {} }, drawn = compilerOf({ compile } as any, b, hass, demoKnown(((k: string) => k) as any), sample);
    expect((await drawn.screen(design, 0))!.values).toEqual({ a: 1, days: ["18°", "21°", "14°"] });
    await drawn.screen(design, 0);
    expect(compile.mock.calls).toEqual([[design, b.id, { page: 0, preview: true, sample }]]); // once, with the sample devices
  });
});
