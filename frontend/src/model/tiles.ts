import type { Size, Tile, WhileEntry } from "../api/types";
import type { HassEntityState } from "../hass";
import { SIZES } from "../api/types";
import { D } from "../compile/data";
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
    case "camera": return { key: "offer.camera" };
    case "weather": return { key: "offer.weather" };
    case "person": return { key: "offer.presence" };
    case "sun": return { key: "offer.arc" };
    case "todo": return { key: "offer.list" };
    case "fan": return { key: feats.includes("speed") ? "offer.fan_speed" : "offer.on_off" };
    default: return controllable(d) ? { key: "offer.on_off" } : { key: "offer.reading" };
  }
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

/** What changes as a tile takes `size`: a sensor made large draws no chart before it is asked for. */
export const sizedAs = (t: Tile, size: Size, st: HassEntityState | undefined): Partial<Tile> => {
  const parts = features(st).map((f) => f.key);
  return size === "2x2" && t.size !== size && !t.features && parts.includes("history") ? { size, features: parts.filter((k) => k !== "history") } : { size };
};

/** The sizes a tile is offered at: a lamp that only switches has nothing to show in a larger one. */
export const sizesOf = (t: Tile, st: HassEntityState | undefined): Size[] => {
  const only = st && defaultKind(domainOf(st.entity_id)) === "light" && (t.tile ?? "light") === "light" && !partOffered("brightness", { entity_id: st.entity_id, name: "", attributes: st.attributes }, "2x2");
  return SIZES.filter((s) => !only || s === "1x1" || s === t.size);
};

export const sizeSpan = (s: Size): [number, number] => (s === "1x1" ? [1, 1] : s === "2x1" ? [2, 1] : [2, 2]);

/** A tile's rows at its size, as tiles.py builds it (the compile is the authority), and whether it may be a row lower, its
 * controls beside its name, where a page is short of room. */
export function shape(t: Tile, st: HassEntityState | undefined): { rows: number; low?: boolean } {
  const kind = t.tile ?? defaultKind(t.entity ? domainOf(t.entity) : ""), size = tileSize(t, st);
  const a = st?.attributes ?? {}, tap = t.tap ?? "toggle", controls = size !== "1x1" && tap === "toggle", two = { rows: 2, low: true };
  const entity = { entity_id: t.entity ?? "", name: "", attributes: a }, sets = tap === "toggle" && (a.max ?? 100) > (a.min ?? 0);
  const shows = (part: string) => partOffered(part, entity, size) && (t.features ? t.features.includes(part) : PARTS[part].unasked ?? true);
  if (kind === "clock" || kind === "energy") return { rows: size === "2x2" ? 2 : 1 };
  // A card of its own (a history, a forecast, a list, a camera's picture) takes the page's height where that is three rows.
  if (size === "2x2" && (kind === "camera" || kind === "energy_today" || Object.keys(PARTS).some((part) => PARTS[part].size === "2x2" && (part !== "history" || kind === "sensor" || (kind === "number" && !sets)) && shows(part)))) return { rows: 3 };
  if (kind === "light") return size === "1x1" || tap === "none" || !shows("brightness") ? { rows: 1 } : two;
  if (kind === "fan") return controls && "percentage" in a ? two : { rows: 1 };
  if (kind === "cover") {
    const rails = ["current_position", "current_tilt_position"].filter((k) => a[k] != null).length;
    return !rails || !controls ? { rows: 1 } : rails === 1 ? two : { rows: size === "2x1" ? 2 : 3 };
  }
  if (kind === "number") return sets ? two : { rows: 1 };
  if (kind === "climate") return two;
  if (kind === "media") return size === "1x1" ? { rows: 1 } : size === "2x2" ? { rows: 3 } : two;
  return (kind === "vacuum" || kind === "timer") && controls ? two : { rows: 1 };
}
export const tileSize = (t: Tile, st?: HassEntityState): Size => t.size ?? (t.entity ? defaultSize(defaultKind(domainOf(t.entity)), st) : /^energy/.test(t.tile ?? "") ? "2x2" : "1x1");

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
