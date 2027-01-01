import { mockApi } from "../src/api/mock";
import type { Api } from "../src/api/types";
import { FALLBACK_BOARDS, boardById } from "../src/model/boards";
import { gridFor, tileBox, trailingCell, type Box } from "../src/model/layout";
import type { Hass, HassEntityState } from "../src/hass";

const st = (entity_id: string, state: string, attributes: Record<string, any> = {}): HassEntityState => ({ entity_id, state, attributes });

/** A small house: the prototype's kitchen, living room and hallway. */
export function fakeHass(over: Partial<Hass> = {}): Hass & { calls: [string, string, any][] } {
  const states: Record<string, HassEntityState> = Object.fromEntries(
    [
      st("light.kitchen_ceiling", "on", { friendly_name: "Ceiling", brightness: 204, supported_color_modes: ["color_temp"] }),
      st("light.kitchen_counter", "off", { friendly_name: "Counter strip", supported_color_modes: ["hs"] }),
      st("climate.kitchen", "heat", { friendly_name: "Kitchen heating", temperature: 21, current_temperature: 20.4, min_temp: 7, max_temp: 35, hvac_modes: ["off", "heat"], supported_features: 385 }),
      st("cover.kitchen_blind", "open", { friendly_name: "Blind", current_position: 70, supported_features: 15 }),
      st("switch.coffee", "off", { friendly_name: "Coffee machine" }),
      st("script.good_morning", "off", { friendly_name: "Good morning" }),
      st("fan.kitchen_hood", "off", { friendly_name: "Cooker hood", percentage: 0, supported_features: 49 }),
      st("light.living_floor", "on", { friendly_name: "Floor lamp", brightness: 115, supported_color_modes: ["hs"] }),
      // HA demo's Ecobee: a range thermostat (heat_cool), no single setpoint (supported_features has no TARGET_TEMPERATURE).
      st("climate.ecobee", "heat_cool", { friendly_name: "Ecobee", target_temp_low: 21, target_temp_high: 24, current_temperature: 23, min_temp: 7, max_temp: 35,
        hvac_modes: ["off", "heat_cool", "cool", "auto", "dry", "fan_only"], preset_mode: "home", preset_modes: ["home", "eco", "away"], fan_mode: "auto_low",
        fan_modes: ["on_low", "on_high", "auto_low", "auto_high", "off"], supported_features: 442 }),
      st("media_player.living_tv", "playing", { friendly_name: "Living room TV", media_title: "Night Drive", supported_features: 16437 }),
      st("scene.movie_night", "scening", { friendly_name: "Movie night" }),
      st("lock.front_door", "locked", { friendly_name: "Front door" }),
      st("alarm_control_panel.home", "disarmed", { friendly_name: "Alarm" }),
      st("sensor.hallway_temp", "19.8", { friendly_name: "Temperature", unit_of_measurement: "°C" }),
      st("sun.sun", "above_horizon", { friendly_name: "Sun" }),
    ].map((s) => [s.entity_id, s]),
  );
  const area: Record<string, string> = {
    "light.kitchen_ceiling": "kitchen", "light.kitchen_counter": "kitchen", "climate.kitchen": "kitchen", "cover.kitchen_blind": "kitchen",
    "switch.coffee": "kitchen", "fan.kitchen_hood": "kitchen", "light.living_floor": "living_room", "media_player.living_tv": "living_room", "climate.ecobee": "living_room",
    "lock.front_door": "hallway", "alarm_control_panel.home": "hallway", "sensor.hallway_temp": "hallway",
  };
  const calls: [string, string, any][] = [];
  const hass = {
    states,
    entities: Object.fromEntries(Object.keys(states).map((id) => [id, { entity_id: id, area_id: area[id] ?? null }])),
    devices: {},
    areas: {
      kitchen: { area_id: "kitchen", name: "Kitchen" },
      living_room: { area_id: "living_room", name: "Living room" },
      hallway: { area_id: "hallway", name: "Hallway" },
    },
    language: "en",
    connection: { subscribeMessage: async () => async () => {} },
    callWS: async () => { throw { code: "unknown_command", message: "Unknown command." }; },
    callService: async (d: string, s: string, data: any) => { calls.push([d, s, data]); },
    calls,
    ...over,
  };
  return hass as any;
}

/**
 * mockApi with the panel's renderer in it, as an integration serves one: the editor draws nothing itself, so a test
 * that clicks tiles needs a renderer to have drawn them. `compile` adds a screen whose document carries the boxes the
 * layout puts each tile in (px of the board's glass, as the renderer's tree dump would say), and test/fake-bundle
 * answers `tree()` with them.
 */
export function nativeApi(opts: Parameters<typeof mockApi>[0] = {}): Api {
  const base = mockApi(opts);
  const boards = opts.boards ?? FALLBACK_BOARDS;
  return {
    ...base,
    kind: "ws",
    previewBundle: async () => ({ url: `file://${__dirname}/fake-bundle/`, fw: "test", display: { w: 480, h: 320, dpi: 165, shape: "rect" }, x2: true }),
    tryIt: async () => ({ stop() {}, emit: async () => {} }),
    compile: async (design, board, o) => {
      const c = await base.compile(design, board, o);
      const page = o?.page;
      const laid = o?.preview && page != null ? c.layout.find((l) => l.page === page) : undefined;
      if (!laid) return c;
      const b = boardById(boards, board ?? design.board);
      const g = gridFor(b, laid.columns);
      const px = (m: Box) => ({ x: m.x * (b.w / g.wMm), y: m.y * (b.h / g.hMm), w: m.w * (b.w / g.wMm), h: m.h * (b.h / g.hMm) });
      const whole = px({ x: g.padMm, y: g.topMm, w: g.wMm - 2 * g.padMm, h: g.roomMm });
      // What the renderer lays out of marks.ts's overlay: the "+" cell after the last tile of the page's last screen.
      const plus = trailingCell(laid, g.columns), end = c.layout.filter((l) => l.tiles[0]?.page === laid.tiles[0]?.page).at(-1) === laid;
      const cells = end && (!laid.tiles.length || plus.col > 0) ? [{ name: `c${plus.col}_${plus.row}`, ...px(tileBox(g, { ...plus, span: 1, rows: 1 })) }] : [];
      // The texts it draws (HA-213): a name in each tile, a title in the header band.
      const name = (m: Box) => { const t = px(m); return { type: "label", x: t.x + t.w * 0.3, y: t.y + t.h * 0.25, w: t.w * 0.6, h: 14 }; };
      const head = design.header === "title" ? [{ name: "head", x: whole.x, y: 0, w: whole.w, h: whole.y }, { type: "label", x: whole.x, y: whole.y * 0.2, w: whole.w * 0.6, h: whole.y * 0.6 }] : [];
      const nodes = laid.tiles.map((lt) => ({ type: "tile", id: `t${lt.index}`, text: ((id) => opts.hass?.()?.states[id]?.attributes.friendly_name ?? id)(design.pages.flatMap((p) => p.tiles)[lt.index]?.entity ?? ""), span: lt.span, rows: lt.rows }));
      const boxes = [{ name: "grid", ...whole }, { name: "cg", ...whole }, ...laid.tiles.map((lt) => ({ name: `t${lt.index}`, ...px(tileBox(g, lt)) })), ...laid.tiles.map((lt) => name(tileBox(g, lt))), ...head, ...cells];
      return { ...c, screen: { document: { lumilang: 1, id: "test", boxes, root: { type: "col", children: [{ type: "col", id: "grid", children: nodes.length ? nodes : [{ type: "label", class: "state", text: "Nothing here" }] }] } }, state: {}, values: {}, page: laid.page } };
    },
  };
}
