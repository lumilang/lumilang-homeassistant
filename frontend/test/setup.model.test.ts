// @vitest-environment node
/* The setup's model (display-fleet HA-48): the pages the devices fill, and when a page goes on to another screen as the
 * compile cuts it, the widget budget of a scrolling page included (layouts.md "Two limits of the panel"). */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { D } from "../src/compile/data";
import type { CompilerInfo } from "../src/compile/index";
import type { Board } from "../src/api/types";
import { compileDesign } from "../src/compile/index";
import { demoFeatured } from "../src/setup/demo";
import { demoKnown } from "../src/setup/demoValues";
import { compilerOf } from "../src/setup/draw";
import { gridFor, localCompile, sizeFits, sizesGrid } from "../src/model/layout";
import { dropInCell } from "../src/model/drop";
import { arrange, designOf, draft, fillOf, initialChoice, naturalLayout, pagesFrom, sampleOf, styleFor } from "../src/setup/model";
import { fakeHass } from "./fixtures";

const fx = JSON.parse(readFileSync(join(__dirname, "../../tests/fixtures/browser_compiler.json"), "utf8"));
const states = Object.fromEntries(fx.states.map((s: any) => [s.entity_id, s]));
const info: CompilerInfo = { texts: { ...D.tiles.TEXTS, ...fx.texts }, translations: fx.translations, temp_unit: fx.temp_unit, library: null, themes: { themes: {}, default: null, default_dark: null } };
const board = (id: string) => ({ id, name: id, color: "rgb565", product: true, ...D.boards[id] }) as Board;
const light = Object.keys(states).find((id) => id.startsWith("light."))!;

describe("the setup's model", () => {
  it("starts on the style in HA's mode, and on the one that follows it when HA says none", () => {
    expect(styleFor({ themes: { darkMode: true } })).toBe("ha_dark");
    expect(styleFor({ themes: { darkMode: false } })).toBe("ha_light");
    expect(styleFor({})).toBe("ha");
    expect(initialChoice({ name: "K", board: "dlc35010r", area_id: null }, board("dlc35010r"), "ha_dark").theme).toBe("ha_dark");
  });

  it("starts from the layout the board shows anyway, and Home Assistant's look", () => {
    expect(initialChoice({ name: "K", board: "dlc35010r", area_id: null }, board("dlc35010r"))).toMatchObject({ layout: "flow", theme: "ha", picked: [] });
    expect(naturalLayout(board("nm-epd-420"))).toBe("grid"); // nothing scrolls without touch
    expect(naturalLayout(board("gc9a01"))).toBe("grid"); // a round glass shows the grid a tile at a time by itself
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
    const base = draft(initialChoice({ name: "Home", board: "dlc35010r", area_id: null }, board("dlc35010r")));
    const at = (id: string, pages: any[], layout: any = "grid") => arrange(pages, base, hass, board(id), layout).map((p) => [p.title, p.tiles.length, !!p.fill]);

    it("puts small rooms on one page while they fit it, and gives a room of more than half a screen its own", () => {
      expect(at("dlc35010r", [room("Pantry", 1), room("Study", 2), room("Guest", 3), room("Family", 5)])).toEqual([
        ["Pantry · Study · Guest", 6, true], ["Family", 5, true]]);
      expect(at("dlc35010r", [room("Family", 5), room("Pantry", 1)])).toEqual([["Family", 5, true], ["Pantry", 1, true]]);
    });

    it("leaves round glass, and layouts with a big first tile, a page a room", () => {
      const rooms = [room("Pantry", 1), room("Study", 2)];
      expect(at("amoled_143", rooms)).toEqual([["Pantry", 1, false], ["Study", 2, false]]);
      expect(at("dlc35010r", rooms, "hero")).toEqual([["Pantry", 1, false], ["Study", 2, false]]);
      expect(at("dlc35010r", rooms, "scroll")).toEqual([["Pantry · Study", 3, false]]);
    });

    it("keeps a design's sheets to what one document takes, so the panel turns its own pages", () => {
      const colour = "light.colour", hs = { ...hass, states: { ...states, [colour]: { entity_id: colour, state: "on", attributes: { brightness: 128, supported_color_modes: ["hs"], color_mode: "hs", hs_color: [20, 50] } } } } as any;
      const b = board("dlc35010r");
      const pages = arrange([room("Kitchen", 2, colour), room("Bedroom", 5), room("Living", 2, colour)], base, hs, b, "grid");
      expect(pages).toHaveLength(3);
      expect(localCompile({ ...base, pages }, b, hs).sheets).toBeLessThanOrEqual(3);
    });

    it("keeps a light at one column on a glass of one column", () => {
      const pages = arrange([room("Room", 1)], base, hass, board("esp32_2432s024"), "grid");
      if (gridFor(board("esp32_2432s024"), undefined, undefined, false).columns === 1) expect(pages[0].tiles[0].size).toBe("1x1");
      expect(localCompile({ ...base, pages }, board("esp32_2432s024"), hass).findings).toEqual([]);
    });

    it("leaves no hole on a wide glass, whatever its tiles' sizes", () => {
      const b = { ...board("esp32_8048s070c"), id: "wide", w: 1280, h: 800, dpi: 149 }, sizes = ["1x1", "2x1", "2x2", "2x2", "2x1"] as const;
      expect(gridFor(b, undefined, undefined, false).columns).toBeGreaterThan(4);
      let seed = 7;
      const roll = (n: number) => (seed = (seed * 16807) % 2147483647) % n;
      for (const tiles of [sizes, ...Array.from({ length: 60 }, () => Array.from({ length: 2 + roll(8) }, () => sizes[roll(3)]))]) {
        const pages = arrange([{ title: "Room", tiles: tiles.map((size) => ({ entity: light, size })) }], base, hass, b, "grid");
        for (const s of localCompile({ ...base, pages }, b, hass).layout) expect([tiles, s.tiles.reduce((sum, t) => sum + t.span * t.rows, 0)]).toEqual([tiles, s.rows! * gridFor(b, undefined, undefined, false).columns]);
      }
    });

    it("lets the only tile of a filled page have the glass's sizes, and a grown tile's extra cells take another", () => {
      const b = board("dlc35010r"), one = { ...base, pages: [{ title: "", fill: true, tiles: [{ entity: light, size: "2x1" as const }] }] };
      const alone = localCompile(one, b, hass), focus = gridFor(b, undefined, "focus", false);
      expect(sizeFits(alone, focus, 0, "2x1").ok).toBe(false);
      expect(sizeFits(alone, sizesGrid(one, b, focus), 0, "2x1").ok).toBe(true);
      expect(alone.findings).toEqual([]);
      const three = { ...base, pages: [{ title: "", fill: true, tiles: [{ entity: light, size: "2x1" as const }, { entity: light, size: "1x1" as const }] }] };
      const laid = localCompile(three, b, hass).layout[0];
      expect(laid.tiles[1]).toMatchObject({ span: 2, seat: [1, 1] });
      const drop = dropInCell(three, laid, { tile: { entity: light, size: "1x1" } }, 0, [1, 1], [1, 1]);
      expect(drop.design.pages[0].tiles.map((t) => t.at)).toEqual([undefined, undefined, [1, 1]]);
    });

    it("draws the glass full: every cell of a filled page's screen is a tile's", () => {
      const square = { ...board("dlc35010r"), id: "480x480", h: 480 };
      for (const b of [board("dlc35010r"), board("esp32_2432s024"), board("esp32_8048s070c"), square]) for (const n of [1, 2, 3, 5]) {
        const laid = localCompile({ ...base, pages: arrange([room("Room", n)], base, hass, b, "grid") }, b, hass).layout;
        for (const s of laid) {
          const cells = s.tiles.reduce((sum, t) => sum + t.span * t.rows, 0);
          expect([b.id, n, cells]).toEqual([b.id, n, s.rows ? s.rows * gridFor(b, undefined, undefined, false).columns : 1]); // no `rows`: a lone tile takes the glass
        }
      }
    });
  });

  it("a scrolling page is cut by the widget budget, and says when one more device starts another screen", () => {
    const b = board("esp32_2432s024"); // 100 widgets: about 14 lights on one screen
    const compiler = compilerOf({} as any, b, { states } as any, info);
    const c = { ...initialChoice({ name: "Lights", board: b.id, area_id: null }, b), layout: "scroll" as const };
    const at = (n: number) => fillOf(designOf(c, draft(c), { states } as any, b, Array(n).fill(light)), compiler.layout)[0];
    const counts = Array.from({ length: 40 }, (_, i) => at(i + 1).screens);
    const first = counts.findIndex((s) => s > 1) + 1; // the first device that starts screen 2
    expect(first).toBeGreaterThan(8);
    expect(first).toBeLessThan(30);
    expect(at(first - 1)).toMatchObject({ screens: 1, full: true });
    expect(at(first - 2)).toMatchObject({ screens: 1, full: false });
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
  const sensors = Object.fromEntries([["solar", "3400"], ["grid", "-400"], ["battery", "-200"]].map(([k, v]) => [`sensor.demo_${k}_power`, { entity_id: `sensor.demo_${k}_power`, state: v, attributes: { unit_of_measurement: "W" } }]));
  const setup = { solar: ["sensor.demo_solar_power"], grid: ["sensor.demo_grid_power"], battery: ["sensor.demo_battery_power"], devices: [] };
  const energy = { pages: [{ tiles: [{ tile: "energy" }], layout: "hero" as const }], name: "E", board: "dlc35010r", id: "x", rev: 0, panels: [], area_id: null } as any;

  it("draws the energy flow from a demo setup, with its power read from the demo sensors; without one the integration compiles it", () => {
    const b = board("dlc35010r");
    const own = compileDesign(energy, b, { ...info, energy: setup }, { states: sensors } as any, 0, undefined);
    const nodes = JSON.stringify(own.compiled.screen!.document);
    expect(nodes).toContain('"type":"line"');
    expect(Object.values(own.values)).toEqual(expect.arrayContaining(["2.8 kW", "3.4 kW", 3400, 400, 200]));
    expect(() => compileDesign(energy, b, info, { states: sensors } as any, 0, undefined)).toThrow(/integration/);
  });

  it("fills a week's forecast and an alarm's words with the demo", () => {
    const known = demoKnown(((k: string) => (k === "setup.demo.armed" ? "Armed home" : k)) as any);
    const days = known({ forecast: "weather.demo", part: "days", days: 3, names: ["Today", "Tue", "Wed"] });
    expect(days).toEqual(["Today", "Tue", "Wed"]);
    expect(known({ forecast: "weather.demo", part: "highs", days: 3 })).toEqual(["18°", "21°", "14°"]);
    expect((known({ forecast: "weather.demo", part: "size", days: 3 }) as number[]).every((v) => v > 0)).toBe(true);
    expect([known({ alarm: "alarm_control_panel.x", part: "state" }), known({ alarm: "alarm_control_panel.x", part: "by" })]).toEqual(["Armed home", "Anna"]);
    expect(known({ entity_id: "light.x" })).toBeUndefined();
  });

  it("draws the weather card as the design it makes: the large weather tile, its days and its wind filled", async () => {
    const b = board("dlc35010r"), hass = { states: { ...states, ...demoFeatured(((k: string) => k) as any) } } as any;
    const c = { ...initialChoice({ name: "W", board: b.id, area_id: null }, b), layout: "grid" as const, start: "weather" };
    const design = designOf(c, draft(c), hass, b, []);
    expect(design).toMatchObject({ pages: [{ layout: "focus", tiles: [{ entity: "weather.home", size: "2x2" }] }] });
    const own = compileDesign(design, b, info, hass, 0, undefined, demoKnown(((k: string) => k) as any));
    const doc = JSON.stringify(own.compiled.screen!.document);
    expect(doc).toContain('"font":"display"');
    expect(own.values["t0.highs"]).toEqual(["18°", "21°", "14°", "15°", "19°", "12°", "16°"].slice(0, own.values["t0.highs"].length));
    expect(own.values["t0.detail"]).toBe("64 %   12 km/h");
  });
});
