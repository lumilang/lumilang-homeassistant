import type { Size, Tile, WhileEntry } from "../api/types";
import type { HassEntityState } from "../hass";
import { D } from "../compile/data";
import { besideFits, gridWidth } from "../compile/spec";
import { PARTS, partOffered } from "../compile/tiles";
import { check } from "../compile/value";


/* tiles.py's rules, mirrored so the palette and inspector show what the compile will make. */

const TOGGLE = ["light", "switch", "input_boolean", "fan", "automation", "siren", "humidifier", "cover", "valve", "lock", "media_player", "vacuum", "timer"];
const BUTTON = ["scene", "script", "button", "input_button"];
const OWN: Record<string, string> = {
  light: "light", climate: "climate", weather: "weather", media_player: "media", select: "select", input_select: "select",
  number: "number", input_number: "number", cover: "cover", fan: "fan", vacuum: "vacuum", timer: "timer",
  alarm_control_panel: "alarm", lock: "lock", camera: "camera",
};
const SENSORS = ["sensor", "binary_sensor", "person", "device_tracker", "camera", "weather"];

export const domainOf = (entityId: string) => entityId.split(".", 1)[0];

export function defaultKind(domain: string): string {
  return OWN[domain] ?? (TOGGLE.includes(domain) ? "toggle" : BUTTON.includes(domain) ? "button" : "sensor");
}

export function defaultSize(kind: string, st?: HassEntityState): Size {
  const a = st?.attributes ?? {};
  if (kind === "cover") return (["1x1", "2x1", "2x2"] as Size[])[["current_position", "current_tilt_position"].filter((k) => a[k] != null).length];
  if (kind === "fan" && "percentage" in a) return "2x1";
  if (kind === "sensor" && st && D.tiles.CARD_DOMAINS.includes(domainOf(st.entity_id))) return "2x2";
  if (kind === "camera") return "2x2";
  return ["climate", "media", "weather", "number", "vacuum", "timer"].includes(kind) ? "2x1" : "1x1";
}

/** Controllable: something a tap changes (editor.md's palette filter). */
export const controllable = (domain: string) => TOGGLE.includes(domain) || BUTTON.includes(domain) || domain in OWN && !SENSORS.includes(domain);
export const isSensor = (domain: string) => SENSORS.includes(domain) || !controllable(domain);

export interface Feature {
  key: string;
  /** i18n key of its label */
  label: string;
  needs: Size;
  /** A feature the tile draws only beside this one (tiles.py light(): colour sits on the brightness row). */
  requires?: string;
}

// Light's supported colour modes that mean colour, and temperature.
const COLOUR_MODES = ["hs", "rgb", "rgbw", "rgbww", "xy"];

/** The "Shows" options an entity's tile can offer: the parts tiles.py OPTIONAL_PARTS lets a spec name that the
 * entity can have on its largest tile (part_offered), each a key the server's spec takes. A tile whose parts follow
 * its size alone offers none. */
export function features(st?: HassEntityState): Feature[] {
  if (!st) return [];
  const d = domainOf(st.entity_id);
  // Not the domain's own tile (kind_for chose a sensor for a thermostat with no single setpoint): its options aren't there.
  if (kindFor(st) !== defaultKind(d)) return [];
  const entity = { entity_id: st.entity_id, name: st.entity_id, attributes: st.attributes ?? {} };
  const out: Feature[] = [];
  for (const [key, part] of Object.entries(PARTS)) {
    if (!partOffered(key, entity, "2x2")) continue;
    // One colour sheet sits on the brightness row (tiles.py light()).
    const requires = key === "color" && out.some((x) => x.key === "brightness") ? "brightness" : undefined;
    out.push({ key, label: `feature.${key}`, needs: part.size as Size, requires });
  }
  return out;
}

/** The palette's secondary line: what the tile will offer, as an i18n key and its arguments. */
export function offer(st?: HassEntityState): { key: string; args?: Record<string, string> } {
  if (!st) return { key: "offer.unknown" };
  const d = domainOf(st.entity_id), a = st.attributes ?? {};
  const feats = features(st).map((x) => x.key);
  switch (d) {
    case "light": return feats.length ? { key: feats.includes("color") ? "offer.light_color" : "offer.light_dim" } : { key: "offer.on_off" };
    case "cover": case "valve": return { key: feats.includes("tilt") ? "offer.cover_tilt" : feats.includes("position") ? "offer.cover_position" : "offer.open_close" };
    case "climate": return { key: "offer.climate", args: { min: String(a.min_temp ?? 7), max: String(a.max_temp ?? 35), unit: a.temperature_unit ?? "°C" } };
    case "media_player": return { key: "offer.media" };
    case "lock": return { key: "offer.lock" };
    case "script": return { key: "offer.script" };
    case "scene": return { key: "offer.scene" };
    case "button": case "input_button": return { key: "offer.button" };
    case "alarm_control_panel": return { key: "offer.alarm" };
    case "calendar": return { key: "offer.agenda" };
    case "person": return { key: "offer.presence" };
    case "sun": return { key: "offer.arc" };
    case "todo": return { key: "offer.list" };
    case "fan": return { key: feats.includes("speed") ? "offer.fan_speed" : "offer.on_off" };
    default: return controllable(d) ? { key: "offer.on_off" } : { key: "offer.reading" };
  }
}

export type TapKind = "toggle" | "more_info" | "script" | "scene" | "service" | "page" | "none";

/** What a tap does by default on this domain (editor.md's table). */
export function defaultTap(domain: string): TapKind {
  if (BUTTON.includes(domain)) return "toggle"; // "Run": the button tile's own tap
  if (["climate", "media_player", "alarm_control_panel", "select", "input_select", "number", "input_number", "weather"].includes(domain)) return "more_info";
  if (TOGGLE.includes(domain)) return "toggle";
  return "more_info";
}

/** The default `while` looks a tile gets (editor.md "Looks"), in plain words; the compile owns the real entries. */
export interface LookDefault {
  key: string;
  label: string;
  tone?: string;
  entry: WhileEntry;
}

export function defaultLooks(domain: string, tappable: boolean): LookDefault[] {
  const out: LookDefault[] = [];
  if (tappable) out.push({ key: "pressed", label: "look.pressed", entry: { state: "pressed", scale: { to: 96, duration: 0 }, "background-color": "surface-2" } });
  const on = (key: string, label: string, state: string, tone: string, extra: Record<string, unknown> = {}) =>
    out.push({ key, label, tone, entry: { state: check("state", "==", state), tint: tone, ...extra } });
  switch (domain) {
    case "light": case "switch": case "input_boolean": on("on", "look.on", "on", "light", { duration: 180 }); break;
    case "lock":
      on("unlocked", "look.unlocked", "unlocked", "danger");
      on("moving", "look.lock_moving", "locking", "warn", { repeat: -1, alternate: true, duration: 600 });
      break;
    case "alarm_control_panel": on("triggered", "look.alarm", "triggered", "danger", { repeat: -1, alternate: true, duration: 600 }); break;
    case "fan": on("spin", "look.fan", "on", "water", { rotate: { from: 0, to: 360 }, repeat: -1, alternate: false, duration: 1000 }); break;
    case "media_player": on("playing", "look.playing", "playing", "cool"); break;
    case "cover": case "valve": on("moving", "look.cover_moving", "opening", "shade", { repeat: -1, alternate: true, duration: 600 }); break;
  }
  return out;
}

/** One input of a tile kind (wiring.py KIND_INPUTS as `inputs_table` gives it). */
export interface KindInput { name: string; type: string; part: string | null; size: Size | null; domains: string[] }
/** One typed part an entity offers (wiring.py `offers`, its type and part). */
export interface Offer { type: string; part: string }

const AREA: Record<string, number> = { "1x1": 1, "2x1": 2, "2x2": 4 };

/** wiring.py `offers`, from its own table (data.json "wiring"): the typed parts `st` offers by its domain, its
 * supported_features and its attributes. */
export function offersOf(st: HassEntityState): Offer[] {
  const a = st.attributes ?? {}, bits = Number(a.supported_features) || 0;
  const rows = D.wiring.ROWS[domainOf(st.entity_id)] ?? D.wiring.DEFAULT;
  const has = ([, , need, needs]: [string, string, number, string | null]) =>
    (!need || (bits & need) !== 0) &&
    (needs === D.wiring.DIMMABLE ? ((a.supported_color_modes ?? []) as string[]).some((m) => m !== "onoff") : needs == null || a[needs] != null);
  return rows.filter(has).map(([type, part]) => ({ type, part }));
}

/** wiring.py `unmet`: the inputs a `kind` tile of `size` showing `features` (all when unset) draws that `offers`
 * leaves unfilled, or that are not for `domain`'s entity. One rule for the setup, the palette and the inspector. */
export function unmetInputs(inputs: KindInput[], size: Size, domain: string, offers: Offer[], features?: string[]): KindInput[] {
  const drawn = inputs.filter((i) => (!i.size || AREA[size] >= AREA[i.size]) && (!features || !i.size || features.includes(i.name)));
  if (drawn.some((i) => i.domains.length && !i.domains.includes(domain))) return drawn;
  return drawn.filter((i) => !offers.some((o) => o.type === i.type && (i.part == null || i.part === o.part)));
}

/** wiring.py `kind_for`: the domain's own tile when the entity offers what it draws at its default size, else a
 * toggle, a button, or a sensor (which fits anything). An entity HA has no value for keeps its domain's: what it
 * offers is unknown until it is back (wiring.py `check_tile` doesn't check it then either). */
export function kindFor(st: HassEntityState): string {
  const d = domainOf(st.entity_id), own = defaultKind(d);
  if (st.state === "unavailable") return own;
  const found = offersOf(st), inputs = D.wiring.INPUTS as Record<string, KindInput[]>;
  for (const kind of [own, "toggle", "button"]) if (!unmetInputs(inputs[kind] ?? [], defaultSize(kind, st), d, found).length) return kind;
  return "sensor";
}

/** A tile for an entity, as dropping it from the palette or adding it in the setup makes it: the tile kind_for gives it
 * (named only where it is not the domain's own, as wiring.py `as_tile`), at that kind's size, so nothing it draws is
 * something the entity doesn't offer. */
export function newTile(entityId: string, st?: HassEntityState): Tile {
  const own = defaultKind(domainOf(entityId)), kind = st ? kindFor(st) : own;
  return { entity: entityId, ...(kind !== own ? { tile: kind } : {}), size: defaultSize(kind, st) };
}

export const sizeSpan = (s: Size): [number, number] => (s === "1x1" ? [1, 1] : s === "2x1" ? [2, 1] : [2, 2]);

/** tiles.py's components that have a one-row twin (ROWS): their feature beside the name. */
const ROW_VARIANTS = new Set(["climate", "dimmer", "dimmer_more", "media", "media_tall", "setting", "timer", "vacuum"]);

interface Built { rows: number; comp: string; sheets: number }

/** What tiles.py's builder makes of `t` at `size`: its rows, component and sheets (the compile is the authority). */
function build(t: Tile, st: HassEntityState | undefined, size: Size, touch: boolean, rowsFit: number, plain = false): Built {
  const kind = t.tile ?? defaultKind(t.entity ? domainOf(t.entity) : "");
  const a = st?.attributes ?? {};
  const tap = t.tap ?? "toggle";
  const wide = size !== "1x1";
  const controls = wide && tap === "toggle" && touch;
  const one: Built = { rows: 1, comp: "tile", sheets: 0 };
  switch (kind) {
    case "light": {
      if (!wide || tap === "none" || !touch) return one;
      if (t.features && !t.features.includes("brightness")) return one;
      const modes: string[] = a.supported_color_modes ?? [];
      const colour = (!t.features || t.features.includes("color")) && (modes.includes("color_temp") || modes.some((m) => COLOUR_MODES.includes(m)));
      return colour ? { rows: 2, comp: "dimmer_more", sheets: 1 } : { rows: 2, comp: "dimmer", sheets: 0 };
    }
    case "fan": return controls && "percentage" in a ? { rows: 2, comp: "dimmer", sheets: 0 } : one;
    case "cover": {
      const rails = ["current_position", "current_tilt_position"].filter((k) => a[k] != null).length;
      if (!rails || !controls) return one;
      if (rails === 1 || rowsFit < 2) return { rows: 2, comp: "dimmer", sheets: 0 };
      return size === "2x1" ? { rows: 2, comp: "blind_pair", sheets: 0 } : { rows: 3, comp: "blind", sheets: 0 };
    }
    case "number": return tap === "toggle" && touch && !plain && (a.max ?? 100) > (a.min ?? 0) ? { rows: 2, comp: "setting", sheets: 0 } : one;
    case "climate":
      if (plain && touch) return { rows: 1, comp: "thermostat_more", sheets: 1 }; // its setpoint keys in its sheet
      return { rows: touch ? 2 : 1, comp: "climate", sheets: (a.hvac_modes ?? []).length >= 2 ? 1 : 0 };
    case "media": return !touch || !wide ? one : size === "2x2" ? { rows: 3, comp: "media_tall", sheets: 0 } : { rows: 2, comp: "media", sheets: 0 };
    case "vacuum": case "timer": return controls ? { rows: 2, comp: kind, sheets: 0 } : one;
    case "select": return tap === "toggle" && (a.options ?? []).length ? { ...one, sheets: 1 } : one;
    case "alarm": case "lock": return tap === "toggle" ? { ...one, sheets: 1 } : one;
    default: return one;
  }
}

export interface Shape {
  rows: number;
  sheets: number;
  /** The size it's shown at; smaller than asked when `short`. */
  fitted: Size;
  /** Shown smaller than asked (a size down, or its feature beside its name), as the glass doesn't hold it. */
  short: boolean;
}

/**
 * spec.py `_tile`: a tile's rows on a grid of `columns` showing `rowsFit` rows. On two columns a 2x1 featured
 * tile is one row, its feature beside its name; a two-row tile goes one row before it's made smaller where the
 * glass shows fewer rows than it needs; a glass without touch shows every tile one row, with no sheets.
 */
export function shape(t: Tile, st: HassEntityState | undefined, g: { columns: number; focus: boolean; columnMm?: number }, touch: boolean, rowsFit: number): Shape {
  const kind = t.tile ?? defaultKind(t.entity ? domainOf(t.entity) : "");
  let size = tileSize(t, st);
  if (g.focus && (kind === "climate" || kind === "media")) size = "2x2";
  if (g.focus && (D.spec.KEYS as string[]).includes(D.tiles.ALIASES[kind] ?? kind)) size = "1x1"; // a focus page's key (HA-46)
  const span = Math.min(sizeSpan(size)[0], g.columns);
  const width = gridWidth({ column_mm: g.columnMm ?? Infinity }, span);
  let b = build(t, st, size, touch, rowsFit);
  let short = false, plain = false;
  if (g.focus && (g.columnMm ?? Infinity) < D.spec.FOCUS_W && b.rows > 1) { // spec.py `_tile`: a round face, nothing fits below the name
    [size, plain, short] = ["1x1", true, true];
    b = build(t, st, size, touch, rowsFit, plain);
  }
  while (!g.focus) {
    const oneRow = touch && g.columns === 2 && size === "2x1";
    if ((oneRow || b.rows > rowsFit) && b.rows === 2 && ROW_VARIANTS.has(b.comp)) {
      if (!besideFits(b.comp, width) && !plain) { // its keys would leave no name
        [size, plain, short] = ["1x1", true, true];
        b = build(t, st, size, touch, rowsFit, plain);
        continue;
      }
      b = { ...b, rows: 1, comp: `${b.comp}_row` };
      short = short || !oneRow;
    }
    if (b.rows <= rowsFit || size === "1x1") break;
    size = size === "2x2" ? "2x1" : "1x1";
    b = build(t, st, size, touch, rowsFit, plain);
    short = true;
  }
  if (!touch) return { rows: 1, sheets: 0, fitted: size, short };
  return { rows: b.rows, sheets: b.sheets, fitted: size, short };
}

/**
 * spec.py `size_fits` (the compile's `tall`): the sizes of `t` taller than a glass showing `rowsFit` rows, and
 * the rows each needs, as asked (a two-column glass's 2x1 one-row rule applies; nothing is made smaller).
 */
export function tallSizes(t: Tile, st: HassEntityState | undefined, g: { columns: number; focus: boolean }, touch: boolean, rowsFit: number): Partial<Record<Size, number>> {
  if (!touch || g.focus || t.tile === "page" || t.tile === "clock" || t.tile === "lumilang") return {};
  const out: Partial<Record<Size, number>> = {};
  for (const size of ["1x1", "2x1", "2x2"] as Size[]) {
    const b = build({ ...t, size }, st, size, touch, 99);
    const oneRow = g.columns === 2 && size === "2x1" && b.rows === 2 && ROW_VARIANTS.has(b.comp);
    const rows = oneRow ? 1 : b.rows;
    if (rows > rowsFit) out[size] = rows;
  }
  return out;
}
export const tileSize = (t: Tile, st?: HassEntityState): Size => t.size ?? (t.entity ? defaultSize(defaultKind(domainOf(t.entity)), st) : "1x1");

/** HA's state colours as tones (tiles.py TONE): the icon circle's colour for a state. */
export function tone(st?: HassEntityState): string | null {
  if (!st) return null;
  const d = domainOf(st.entity_id), s = st.state;
  const T: Record<string, Record<string, string>> = {
    light: { on: "light" }, switch: { on: "light" }, input_boolean: { on: "light" }, binary_sensor: { on: "light" },
    climate: { heat: "heat", cool: "cool", heat_cool: "light", auto: "ok", dry: "warn", fan_only: "water" },
    lock: { locked: "ok", unlocked: "danger", jammed: "danger", open: "warn", opening: "warn", locking: "warn", unlocking: "warn" },
    person: { home: "ok" }, device_tracker: { home: "ok" },
    alarm_control_panel: { armed_home: "ok", armed_away: "ok", armed_night: "ok", armed_vacation: "ok", armed_custom_bypass: "ok", triggered: "danger", arming: "warn", pending: "warn" },
    cover: { open: "shade", opening: "shade", closing: "shade" }, valve: { open: "shade", opening: "shade", closing: "shade" },
    fan: { on: "water" }, vacuum: { cleaning: "water" }, media_player: { playing: "cool" },
  };
  return T[d]?.[s] ?? null;
}
