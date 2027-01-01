/* tiles.py: one entity as a component instance, its bindings and sheet. Actions are HA's to run, so the port leaves
 * them out; a templated binding carries `evaluate`, its value from hass.states (values.ts). */
import { D } from "./data";
import { face, glyph } from "./icons";
import { dumps, format, get, has, repr, round, type Json, type Obj } from "./py";
import { calc, check, cmp, read, tenths } from "./value";

const T = D.tiles;
export const PREFIX = D.library.PREFIX;
export const KINDS: string[] = T.KINDS;
export const ALIASES: Obj = T.ALIASES;
export const SIZES: string[] = T.SIZES;
export const NO_ENTITY: string[] = T.NO_ENTITY;
export const CLASSES: Obj = T.CLASSES;
export const WHILE_CLASSES: Obj = T.WHILE_CLASSES;
const BUSY_LOOKS: Obj[] = T.BUSY_LOOKS;
export const COMPONENTS: Obj = T.COMPONENTS;
export const ROWS: Obj = T.ROWS;
/** tiles.py `ROUNDS`: each one-row tile's round key, for a bedside page (HA-47). */
export const ROUNDS: Obj = T.ROUNDS;
export const TEXTS: Record<string, string> = T.TEXTS;
export const NAME_TWO_LINES_PX: number = T.NAME_TWO_LINES_PX;
export const LABEL_PX: number = T.LABEL_PX;
/** tiles.py `_big_fits`: two rows high, or one row on a glass of dots enough for a name over a big value (HA-240). */
const bigFits = (b: Build): boolean => parseInt(b.size.slice(-1), 10) > 1 || ((T.ROW_INNER_MM as number) * (b.dpi ?? 160)) / 25.4 >= (T.READING_PX as number);
export const GLYPH_EM: number = T.GLYPH_EM;
export const NAME_EM: number = T.NAME_EM;
export const CHIP_MM: number = T.CHIP_MM;
export const WHILE_CAP: string = T.WHILE_CAP;
export const WAIT_KINDS: string[] = T.WAIT_KINDS;

const RUN_LOOKS: Obj[] = T.RUN_LOOKS;
const RUN_COMPONENTS: string[] = T.RUN_COMPONENTS;

function waitedIn(v: Json, looks: Obj[]): Json {
  if (Array.isArray(v)) return v.map((x) => waitedIn(x, looks));
  if (!v || typeof v !== "object") return v;
  const out: Obj = {};
  for (const [k, x] of Object.entries(v)) out[k] = waitedIn(x, looks);
  if (Array.isArray(v.class) && v.class[0] === "chip") out.while = looks;
  return out;
}

/** tiles.py `waited`: the components with the wait's look on every chip (a script's, RUN_COMPONENTS, its run's too). */
export function waited(components: Obj): Obj {
  const out: Obj = {};
  for (const [n, c] of Object.entries(components)) out[n] = waitedIn(c, RUN_COMPONENTS.includes(n) ? RUN_LOOKS : BUSY_LOOKS);
  return out;
}
const TOGGLE_DOMAINS: Record<string, [string, string, string]> = T.TOGGLE_DOMAINS;
const BUTTON_DOMAINS: Obj = T.BUTTON_DOMAINS;
const OWN_KIND: Obj = T.OWN_KIND;
const TONES: string[] = T.TONES;
const TONE: Record<string, Record<string, string>> = T.TONE;

/** What the compiler knows of an entity when it compiles. */
export interface Entity {
  entity_id: string;
  name: string;
  icon?: string | null;
  device_class?: string | null;
  attributes: Obj;
  /** The device it belongs to, and that device's name as a person sees it (name_by_user, else name). */
  device_id?: string | null;
  device?: string | null;
}

/** tiles.py `Entity.own`: the part of an entity's name that is its own, after the device's name (HA-211). */
export const ownOf = (e: Entity): string | null => {
  if (!e.device || !e.name.startsWith(`${e.device} `)) return null;
  return e.name.slice(e.device.length + 1).trim() || null;
};
export const domainOf = (e: Entity) => e.entity_id.split(".")[0];

/** A value from hass.states for a templated binding: what HA renders it to (values.ts). */
export type Evaluate = (states: Record<string, { state: string; attributes: Obj } | undefined>, now: Date) => string;

/** A compiled tile: its node, bindings, rows, sheets, local state. */
export interface Tile {
  node: Obj;
  bindings: Obj;
  evaluate: Record<string, Evaluate>;
  rows: number;
  layers: Obj[];
  state: Obj;
  goto: number | null;
  size: string | null;
  short: boolean;
  fitted: string | null;
  /** Its name is longer than the room it is given (spec.py `_cut`, HA-211). */
  cut: boolean;
}
export const tile = (node: Obj, bindings: Obj = {}, o: Partial<Tile> = {}): Tile =>
  ({ node, bindings, evaluate: {}, rows: 1, layers: [], state: {}, goto: null, size: null, short: false, fitted: null, cut: false, ...o });

/** One tile's inputs. */
export interface Build {
  tid: string;
  entity: Entity;
  size: string;
  name: string;
  icon: string;
  tap: Json;
  touch: boolean;
  labels: (domain: string, deviceClass: string | null | undefined) => Record<string, string>;
  temp_unit: string;
  texts: Record<string, string>;
  opts: Obj;
  rows_fit: number;
  /** tiles.py Build.plain: no room for a feature beside or below the name. */
  plain?: boolean;
  /** tiles.py Build.page: alone on a glass wider than a round face (a focus page), HA-46. */
  page?: boolean;
  /** A script's own {service, fields}, where HA has it (tiles.py Build.script). */
  script?: Obj | null;
  /** tiles.py Build.width_mm and .dpi: the tile's width and its glass's dots per inch. */
  width_mm?: number;
  dpi?: number;
  /** tiles.py Build.room_mm, .row_mm, .gap_mm: a focus page's height between its bands; the grid's row and gap (HA-170). */
  room_mm?: number;
  row_mm?: number;
  gap_mm?: number;
}
const key = (b: Build, n: string) => `${b.tid}.${n}`;
const stateLabels = (b: Build) => b.labels(domainOf(b.entity), b.entity.device_class);
const wide = (b: Build) => b.size !== "1x1";

export function defaultKind(domain: string): string {
  if (has(OWN_KIND, domain)) return OWN_KIND[domain];
  if (has(TOGGLE_DOMAINS, domain)) return "toggle";
  if (has(BUTTON_DOMAINS, domain)) return "button";
  return "sensor";
}

// Whether the entity's supported_features has `bit` (tiles.py _supports).
const supports = (entity: Entity | null, bit: number): boolean => {
  const features = entity ? entity.attributes.supported_features : null;
  return typeof features === "number" && (features & bit) !== 0;
};

// tiles.py `_leveled`: the entity has its domain's level bar (LEVELS), reports the level and supports setting it.
function leveledEntity(entity: Entity | null): boolean {
  const lv = entity ? (T.LEVELS as Record<string, Json[]>)[domainOf(entity)] : undefined;
  return !!lv && entity!.attributes[lv[0] as string] != null && (!lv[3] || supports(entity, lv[3] as number));
}

export type Part = { domains: string[] | null; size: string; needs: { color_modes?: string[]; unlisted?: boolean; numeric?: boolean }; unasked?: boolean };
export const PARTS: Record<string, Part> = T.OPTIONAL_PARTS;

/** tiles.py `part_offered`: whether a tile of `size` can draw `feature` (OPTIONAL_PARTS) for `entity`. */
export function partOffered(feature: string, entity: Entity, size: string): boolean {
  const part = PARTS[feature];
  if (part.domains && !part.domains.includes(domainOf(entity))) return false;
  if (SIZES.indexOf(size) < SIZES.indexOf(part.size)) return false;
  const modes: string[] | null = entity.attributes.supported_color_modes?.length ? entity.attributes.supported_color_modes : null;
  if (part.needs.color_modes && !(modes ? modes.some((m) => part.needs.color_modes!.includes(m)) : part.needs.unlisted ?? false)) return false;
  return !part.needs.numeric || numeric(entity);
}

/** tiles.py `_part`: offered, and asked for, or unasked when the spec names no features. */
function partOf(b: Build, feature: string): boolean {
  if (!partOffered(feature, b.entity, b.size)) return false;
  const asked = b.opts.features;
  return asked != null ? asked.includes(feature) : PARTS[feature].unasked ?? true;
}

export function defaultSize(kind: string, entity: Entity | null): string {
  const attrs = entity ? entity.attributes : {};
  if (kind === "cover") return SIZES[T.COVER_RAILS.filter((r: Json[]) => attrs[r[0] as string] != null && supports(entity, r[3] as number)).length];
  if ((kind === "fan" || kind === "toggle") && leveledEntity(entity)) return "2x1";
  if (kind === "camera" || (kind === "sensor" && entity && T.CARD_DOMAINS.includes(domainOf(entity)))) return "2x2";
  return ["climate", "media", "weather", "number", "vacuum", "timer"].includes(kind) ? "2x1" : "1x1";
}

// --- sheets and pieces ------------------------------------------------------------------

const row = (children: Obj[], props: Obj = {}): Obj => ({ type: "row", gap: "2mm", align: "center", ...props, children });
// "{pp}" is a binding (the play/pause glyph by state), not a glyph name.
const keyNode = (nid: string, g: Json, tap: Json): Obj => ({ type: "button", id: nid, class: "feature", text: typeof g === "string" && !g.startsWith("{") ? glyph(g) : g, on: { tap } });
const press = (nid: string, text: string, tap: Json, cls: Json = "key"): Obj => ({ type: "button", id: nid, class: cls, width: "fill", text, on: { tap } });

function sheet(b: Build, title: Json, body: Obj[], anchor = "bottom"): Tile {
  const k = key(b, "sheet");
  const close = keyNode(`${b.tid}s_x`, "x", { set: { [k]: 0 } });
  if (typeof title === "string") title = { type: "label", class: "name", width: "fill", text: title };
  const layer = {
    id: `${b.tid}s`,
    anchor,
    dismiss: "button",
    hidden: check(k, "<", 1),
    root: {
      type: "col", width: "fill", padding: "1.5mm", gap: "1mm", children: [row([title, close], { width: "fill" }), ...body],
      ...(anchor === "fill" ? { height: "fill", style: T.SHEET_FILL } : { style: T.SHEET_EDGE }), // tiles.py `_sheet`
    },
  };
  return tile({}, {}, { layers: [layer], state: { [k]: 0 } });
}

function choices(b: Build, labels: string[], verb: string, selected: string | null, pick = false): Obj {
  const k = key(b, "sheet");
  const keys = labels.map((label, i) => {
    const done = { [k]: 0, ...(pick && selected ? { [selected]: i } : {}) };
    const n = press(`${b.tid}s_${i}`, label, { set: done, emit: key(b, `${verb}${i}`) });
    if (selected) n.checked = check(selected, "==", i);
    return n;
  });
  return { type: "row", width: "fill", columns: 3, gap: "1.5mm", scroll: "y", children: keys };
}

function add(t: Tile, ...parts: Tile[]): Tile {
  for (const p of parts) {
    Object.assign(t.bindings, p.bindings);
    Object.assign(t.evaluate, p.evaluate);
    t.layers.push(...p.layers);
    Object.assign(t.state, p.state);
  }
  return t;
}

function optionSheet(b: Build, options: string[], labels: Record<string, string>, head: Obj | null = null, pick = true): Tile {
  options = pick ? options.slice(0, T.MAX_OPTIONS) : [];
  const shown = options.map((o) => get(labels, o, o)!);
  const s = sheet(b, b.name, [...(head ? [head] : []), ...(pick ? [choices(b, shown, "o", key(b, "sel"))] : [])]);
  if (!pick) return s;
  const map: Obj = {};
  options.forEach((o, i) => (map[o] = i));
  s.bindings[key(b, "sel")] = { entity_id: b.entity.entity_id, map, as: "number", default: -1 };
  return s;
}

const jinjaMap = (mapping: Obj, expr: string) => `${dumps(mapping)}.get(${expr}, ${expr})`;

/** tiles.py `_state_text`: unavailable, unknown and an entity gone in HA's words. @req HA-11 */
function stateText(b: Build): Obj {
  const map = { ...stateLabels(b), unavailable: b.texts.unavailable, unknown: b.texts.unknown };
  return { entity_id: b.entity.entity_id, as: "string", map, default: b.texts.not_found };
}
const lit = (b: Build, state: string): Obj => ({ entity_id: b.entity.entity_id, map: { [state]: 1 }, as: "number", default: 0 });

/** `t` drawn by the `ha` library's `tile` instead (FMT-5), where it can have exactly our tile's look and text. */
export function libraryTile(kind: string, b: Build, t: Tile, params: Set<string>): void {
  const e = b.entity;
  const litState = (get(TOGGLE_DOMAINS, domainOf(e)) ?? ["on"])[0];
  const tones = get(TONE, domainOf(e)) || {};
  if (kind !== "toggle" || t.node.type !== "tile" || t.layers.length || t.rows !== 1 || b.tap !== "toggle") return;
  const toneKeys = Object.keys(tones);
  if (!(toneKeys.length === 1 && toneKeys[0] === litState) || !["note", "lines", "busy"].every((p) => params.has(p))) return;
  const keep: Obj = {};
  for (const [k, v] of Object.entries(t.node)) if (!["type", "name", "icon", "lines"].includes(k)) keep[k] = v;
  t.node = { type: PREFIX + "tile", ...keep, name: b.name, icon: b.icon, note: read(key(b, "txt")), lines: get(t.node, "lines", 1), busy: read(key(b, "busy")), tone: tones[litState] };
  t.bindings = { [key(b, "on")]: t.bindings[key(b, "on")], [key(b, "txt")]: t.bindings[key(b, "txt")] };
  t.state = {};
}

const instance = (b: Build, component: string, params: Obj = {}): Obj => ({ type: component, id: b.tid, name: b.name, icon: b.icon, ...params });

function toneOf(b: Build): Tile {
  const tones = get(TONE, domainOf(b.entity));
  if (!tones) return tile({}, {}, { state: { [key(b, "tone")]: 0 } });
  const shades: Obj = {};
  for (const [s, t] of Object.entries(tones as Record<string, string>)) shades[s] = TONES.indexOf(t) + 1;
  return tile({}, { [key(b, "tone")]: { entity_id: b.entity.entity_id, map: shades, as: "number", default: 0 } });
}

// A function replacer throughout: a `$` in a name or text is itself, as in Python's str.replace and format.
const pct = (b: Build, expr: string) => b.texts.percent.replace("{n}", () => `{{ ${expr} }}`);
const num = (b: Build, expr: string) => `('%g' | format((${expr}) | float(0) | round(1))) | replace('.', ${repr(b.texts.decimal)})`;

// --- what HA renders a template to, from hass.states (values.ts calls these) ---------------

type St = { state: string; attributes: Obj } | undefined;
const st = (states: Record<string, St>, e: string) => states[e];
const stateOf = (states: Record<string, St>, e: string) => st(states, e)?.state ?? "unknown";
const attrOf = (states: Record<string, St>, e: string, a: string) => st(states, e)?.attributes?.[a];
const floatOr = (v: Json, d: number) => { const n = typeof v === "number" ? v : parseFloat(v); return Number.isFinite(n) && (typeof v === "number" || /^\s*[-+]?(\d+\.?\d*|\.\d+)(e[-+]?\d+)?\s*$/i.test(String(v))) ? n : d; };
const intOr = (v: Json, d: number) => { const n = floatOr(v, NaN); return Number.isNaN(n) ? d : Math.trunc(n); };
/** Jinja's `%g`-ish number at one decimal, with the language's mark: `num()`. */
const numText = (b: Build, v: Json) => { const r = Math.round(floatOr(v, 0) * 10) / 10; return String(r).replace(".", b.texts.decimal); };
const pctText = (b: Build, n: Json) => b.texts.percent.replace("{n}", () => String(n));
const mapped = (m: Obj, s: string) => String(get(m, s, s));

/** tiles.py `_known`: `body`, or HA's words for why it has no value, an entity gone included (HA-11). */
const known = (b: Build, body: string) => {
  const e = b.entity.entity_id;
  return `{% if has_value('${e}') %}${body}{% elif is_state('${e}', 'unavailable') %}${b.texts.unavailable}{% elif is_state('${e}', 'unknown') %}${b.texts.unknown}{% else %}${b.texts.not_found}{% endif %}`;
};
/** HA's has_value(): a state that is there and is neither unavailable nor unknown. */
const NO_VALUE = new Set(["unknown", "unavailable"]);
const hasValue = (s: Record<string, St>, e: string) => !NO_VALUE.has(stateOf(s, e));
/** `known` for an evaluate. */
const noValue = (b: Build, s: Record<string, St>): string => {
  const state = st(s, b.entity.entity_id)?.state;
  return state === "unavailable" ? b.texts.unavailable : state === "unknown" ? b.texts.unknown : b.texts.not_found;
};
const knownEv = (b: Build, f: Evaluate): Evaluate => (s, now) => (hasValue(s, b.entity.entity_id) ? f(s, now) : noValue(b, s));

function level(b: Build, k: string, attribute: string): Tile {
  const e = b.entity.entity_id;
  const now = `(state_attr('${e}', '${attribute}') | float(0)) | round | int`;
  const t = tile({}, { [key(b, k)]: { template: `{{ ${now} }}` } });
  t.evaluate[key(b, k)] = (s) => String(round(floatOr(attrOf(s, e, attribute), 0)));
  return t;
}

// --- per kind ----------------------------------------------------------------------------

function toggle(b: Build): Tile {
  const e = b.entity;
  const [litState] = get(TOGGLE_DOMAINS, domainOf(e)) ?? ["on", "turn_on", "turn_off"];
  const bindings = { [key(b, "on")]: lit(b, litState), [key(b, "txt")]: stateText(b) };
  if (b.tap === "none") return add(tile(instance(b, "info"), bindings), toneOf(b));
  return add(tile(instance(b, "tile"), bindings), toneOf(b));
}

function as(t: Tile, component: string, parts: Tile[], params: Obj = {}): Tile {
  t.node = { ...t.node, type: component, ...params };
  return add(t, ...parts);
}

const controls = (b: Build) => wide(b) && b.tap === "toggle" && b.touch;

function light(b: Build): Tile {
  const t = toggle(b);
  const e = b.entity.entity_id;
  const labels = stateLabels(b);
  t.bindings[key(b, "txt")] = {
    template: known(b,
      `{% set s = states('${e}') %}` +
      `{% if s == 'on' and state_attr('${e}', 'brightness') %}` +
      pct(b, `((state_attr('${e}', 'brightness') | int(0)) / 2.55) | round | int`) +
      `{% else %}{{ ${jinjaMap(labels, "s")} }}{% endif %}`),
  };
  t.evaluate[key(b, "txt")] = knownEv(b, (s) => {
    const state = stateOf(s, e), br = attrOf(s, e, "brightness");
    return state === "on" && br ? pctText(b, round(intOr(br, 0) / 2.55)) : mapped(labels, state);
  });
  if (!wide(b) || b.tap === "none" || !b.touch) return t;
  const lvl = tile({}, { [key(b, "lvl")]: { template: `{{ ((state_attr('${e}', 'brightness') | int(0)) / 2.55) | round | int if is_state('${e}', 'on') else 0 }}` } });
  lvl.evaluate[key(b, "lvl")] = (s) => String(stateOf(s, e) === "on" ? round(intOr(attrOf(s, e, "brightness"), 0) / 2.55) : 0);
  if (!partOf(b, "brightness")) return t;
  const modes = new Set<string>(b.entity.attributes.supported_color_modes || []);
  const colour = partOf(b, "color");
  const temps = colour && modes.has("color_temp"), hues = colour && ["hs", "rgb", "rgbw", "rgbww", "xy"].some((m) => modes.has(m));
  t.rows = 2;
  if (!(temps || hues)) return as(t, "dimmer", [lvl], { fill: "fill_light" });
  return as(t, "dimmer_more", [lvl, colourCard(b, temps, hues)], { fill: "fill_light" });
}

function colourCard(b: Build, temps: boolean, hues: boolean): Tile {
  const labels: string[] = [];
  const hs: (number | null)[] = [];
  if (temps) { labels.push(b.texts.warm, b.texts.neutral, b.texts.cool); hs.push(...T.KELVIN.map(() => null)); }
  if (hues) { labels.push(...T.HUES.map(() => "")); hs.push(...T.HUES); }
  const c = choices(b, labels, "c", null);
  c.children.forEach((k: Obj, i: number) => { if (hs[i] != null) k.style = { "background-color": hueHex(hs[i]!) }; });
  return sheet(b, b.name, [c]);
}

function hueHex(hue: number): string {
  const pyMod = (a: number, n: number) => ((a % n) + n) % n;
  return "#" + [0, 4, 2].map((k) => Math.max(0, Math.min(1, Math.abs(pyMod(hue / 60 + k, 6) - 3) - 1))).map((x) => round(x * 255).toString(16).padStart(2, "0")).join("");
}

/** tiles.py `leveled`: a fan, humidifier, valve or any toggle, with its level bar where the entity has one. */
function leveled(b: Build): Tile {
  const t = toggle(b);
  if (!controls(b) || !leveledEntity(b.entity)) return t;
  const attribute = (T.LEVELS as Record<string, string[]>)[domainOf(b.entity)][0];
  if (T.LEVEL_TEXT.includes(domainOf(b.entity))) {
    const e = b.entity.entity_id, labels = stateLabels(b), lv = `state_attr('${e}', '${attribute}')`;
    t.bindings[key(b, "txt")] = {
      template: known(b, `{% set s = states('${e}') %}{{ ${jinjaMap(labels, "s")} }}` + `{% if s not in ('off', 'closed') and ${lv} is not none %} · ` + pct(b, lv) + "{% endif %}"),
    };
    t.evaluate[key(b, "txt")] = knownEv(b, (s) => {
      const state = stateOf(s, e), v = attrOf(s, e, attribute);
      return mapped(labels, state) + (state !== "off" && state !== "closed" && v != null ? " · " + pctText(b, v) : "");
    });
  }
  t.rows = 2;
  return as(t, "dimmer", [level(b, "lvl", attribute)]);
}

function cover(b: Build): Tile {
  let t = toggle(b);
  const e = b.entity.entity_id;
  const labels = stateLabels(b);
  const pos = `state_attr('${e}', 'current_position')`;
  t.bindings[key(b, "txt")] = {
    template: known(b, `{% set s = states('${e}') %}{{ ${jinjaMap(labels, "s")} }}` + `{% if s != 'closed' and ${pos} is not none %} · ` + pct(b, pos) + "{% endif %}"),
  };
  t.evaluate[key(b, "txt")] = knownEv(b, (s) => {
    const state = stateOf(s, e), p = attrOf(s, e, "current_position");
    return mapped(labels, state) + (state !== "closed" && p != null ? " · " + pctText(b, p) : "");
  });
  const rails = (T.COVER_RAILS as Json[][]).filter((r) => b.entity.attributes[r[0] as string] != null && supports(b.entity, r[3] as number)) as string[][];
  if (!rails.length || !controls(b)) return t;
  if (rails.length === 1 || b.size === "1x1" || b.rows_fit < 2) {
    t.rows = 2;
    return as(t, "dimmer", [level(b, "lvl", rails[0][0])], { fill: "fill_shade" });
  }
  const pair = b.size === "2x1";
  t = as(t, pair ? "blind_pair" : "blind", [level(b, "lvl", rails[0][0]), level(b, "tilt", rails[1][0])], { fill: "fill_shade" });
  Object.assign(t.node, { pos_text: b.texts.position, tilt_text: b.texts.tilt });
  t.rows = pair ? 2 : 3;
  return t;
}

function lock(b: Build): Tile {
  let t = toggle(b);
  if (b.tap !== "toggle" || !supports(b.entity, T.LOCK_OPEN)) return t; // Home Assistant asks; the sheet is only a choice
  t = as(t, "guard", []);
  const ask = format(b.texts.unlock_ask, { name: b.name });
  const k = key(b, "sheet");
  const cancel = press(`${b.tid}s_n`, b.texts.cancel, { set: { [k]: 0 } });
  const unlock = press(`${b.tid}s_y`, b.texts.unlock, { set: { [k]: 0 }, emit: key(b, "unlock") });
  const latch = press(`${b.tid}s_o`, b.texts.open_lock, { set: { [k]: 0 }, emit: key(b, "open") });
  return add(t, sheet(b, ask, [row([cancel, unlock, latch], { width: "fill" })], "center"));
}

const button = (b: Build): Tile => (b.script ? script(b) : tile(instance(b, "action")));

const isNum = (x: Json) => typeof x === "number";

/** tiles.py `field_control`: the control a script field's selector asks for; null where none fits it. @req HA-25 */
export function fieldControl(field: Json): [string, Obj] | null {
  const sel = field && typeof field === "object" && !Array.isArray(field) ? field.selector : null;
  if (!sel || typeof sel !== "object" || Array.isArray(sel) || Object.keys(sel).length !== 1) return null;
  const [kind, raw] = Object.entries(sel as Obj)[0];
  const conf: Obj = raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
  if (kind === "number") {
    const lo = get(conf, "min", 0), hi = get(conf, "max", 100);
    const step = isNum(conf.step) && conf.step > 0 ? conf.step : 1; // HA's `step: any` too
    return isNum(lo) && isNum(hi) && hi > lo ? ["number", { lo, hi, step }] : null;
  }
  if (kind === "boolean") return ["boolean", {}];
  if (kind === "select") {
    const opts = ((conf.options || []) as Json[]).map((o) => (o && typeof o === "object" ? o : { value: o, label: o }) as Obj)
      .filter((o) => typeof o.value === "string").slice(0, T.MAX_OPTIONS);
    return opts.length ? ["select", { options: opts.map((o) => o.value), labels: opts.map((o) => String(o.label || o.value)) }] : null;
  }
  return null;
}

/** tiles.py `script`: a button, or the control its `field`'s selector asks for; `run` is 1 while it runs. */
function script(b: Build): Tile {
  const name = b.opts.field;
  const fields: Obj = b.script?.fields || {};
  const field = typeof name === "string" && has(fields, name) ? fields[name] : null;
  const control = b.tap === "toggle" && b.touch ? fieldControl(field) : null;
  const running = { [key(b, "run")]: lit(b, "on") };
  if (!control) return tile(instance(b, "run"), running);
  const [kind, c] = control;
  const dflt = field.default;
  const state: Obj = { [key(b, "txt")]: String(field.name || name) };
  if (kind === "number") {
    state[key(b, "lvl")] = Math.min(Math.max(isNum(dflt) ? dflt : c.lo, c.lo), c.hi);
    return tile(instance(b, "run_setting", { lo: c.lo, hi: c.hi, step: c.step }), running, { rows: 2, state });
  }
  if (kind === "boolean") {
    state[key(b, "on")] = dflt === true ? 1 : 0;
    return tile(instance(b, "run_switch"), running, { state });
  }
  state[key(b, "sel")] = c.options.indexOf(dflt);
  const s = sheet(b, b.name, [choices(b, c.labels, "o", key(b, "sel"), true)]);
  return add(tile(instance(b, "run_opener"), running, { state }), toneOf(b), s);
}

const numeric = (e: Entity) => ["sensor", "number", "input_number", "counter"].includes(domainOf(e)) || has(e.attributes, "unit_of_measurement");

function range(b: Build): [number, number] | null {
  let lo = b.opts.min, hi = b.opts.max;
  if (lo == null && hi == null && b.entity.attributes.unit_of_measurement === "%") [lo, hi] = [0, 100];
  return lo != null && hi != null && hi > lo ? [lo, hi] : null;
}

const LADDERS: string[][] = T.UNIT_LADDERS;

/** tiles.py `fitted`: the reading as HA rounds it, a huge or tiny one short enough to keep its unit. */
function fitted(e: string, dec: string, plain: string | null = null): string {
  const d = repr(dec);
  const big =
    `{% set n = namespace(v=v, u=u, s='') %}{% for l in ${JSON.stringify(LADDERS).replace(/,/g, ", ")} if u in l %}` +
    "{% for _ in range(4) if (n.v | abs) >= 1000 and l.index(n.u) < (l | length) - 1 %}" +
    "{% set n.v = n.v / 1000 %}{% set n.u = l[l.index(n.u) + 1] %}{% endfor %}{% endfor %}" +
    "{% for p in ['k', 'M', 'G', 'T'] if (n.v | abs) >= 1000 %}{% set n.v = n.v / 1000 %}{% set n.s = p %}" +
    `{% endfor %}{{ ('%.4g' | format(n.v)) | replace('.', ${d}) }}{{ n.s }}` +
    "{{ ' ' ~ n.u if n.u else '' }}";
  const small = `{{ ('%.2e' | format(v)) | replace('.', ${d}) }}{{ ' ' ~ u if u else '' }}`;
  const usual = plain ? `((${plain}) | string | replace('.', ${d})) ~ (' ' ~ u if u else '')` : `states('${e}', rounded=True, with_unit=True) | replace('.', ${d})`;
  return (
    `{% set v = states('${e}') | float(none) %}{% set u = state_attr('${e}', 'unit_of_measurement') or '' %}` +
    `{% if v is not none and (v | abs) >= ${T.FIT_BIG} %}${big}` +
    `{% elif v is not none and v != 0 and (v | abs) < ${T.FIT_SMALL.toFixed(5)} %}${small}` +
    `{% else %}{{ ${usual} }}{% endif %}`
  );
}

/** What `fitted` renders, for the editor's first picture (no display precision: HA's own comes with its values). */
function fittedText(b: Build, raw: string, unit: Json): string {
  let v = floatOr(raw, NaN), u = typeof unit === "string" ? unit : "", suffix = "";
  const tail = (x: string) => x.replace(/\./g, b.texts.decimal) + suffix + (u ? ` ${u}` : "");
  if (Number.isNaN(v)) return (raw + (u ? ` ${u}` : "")).replace(/\./g, b.texts.decimal);
  if (Math.abs(v) >= T.FIT_BIG) {
    const ladder = LADDERS.find((l) => l.includes(u));
    for (let step = 0; ladder && step < 4 && Math.abs(v) >= 1000 && ladder.indexOf(u) < ladder.length - 1; step++) { v /= 1000; u = ladder[ladder.indexOf(u) + 1]; }
    for (const p of ["k", "M", "G", "T"]) if (Math.abs(v) >= 1000) { v /= 1000; suffix = p; }
    return tail(String(Number(v.toPrecision(4))));
  }
  if (v !== 0 && Math.abs(v) < T.FIT_SMALL) return tail(v.toExponential(2).replace(/e([+-])(\d)$/, "e$10$2"));
  return (raw + (u ? ` ${u}` : "")).replace(/\./g, b.texts.decimal);
}

/** tiles.py `step_decimals`: the decimals a number entity's step shows; null without a step. */
function stepDecimals(step: Json): number | null {
  if (typeof step !== "number" || step <= 0) return null;
  const text = step.toFixed(6).replace(/0+$/, "");
  return text.includes(".") ? text.split(".")[1].length : 0;
}

/** tiles.py `_stepped`: a number or input_number at its step's decimals; null for any other. */
function stepped(b: Build): { jinja: string; text: (raw: string) => string } | null {
  if (!["number", "input_number"].includes(domainOf(b.entity))) return null;
  const decimals = stepDecimals(get(b.entity.attributes, "step", 1));
  if (decimals === null) return null;
  const value = `states('${b.entity.entity_id}') | float(0)`;
  const text = (raw: string) => floatOr(raw, 0).toFixed(decimals);
  return { jinja: decimals === 0 ? `(${value}) | round | int` : `'%.${decimals}f' | format(${value})`, text };
}

function reading(b: Build): { binding: Obj; evaluate?: Evaluate } {
  const e = b.entity.entity_id, dec = b.texts.decimal, plain = stepped(b);
  const mark = (x: string) => x.replace(/\./g, dec);
  if (b.entity.attributes.unit_of_measurement === "%") {
    const value = plain ? plain.jinja : `states('${e}', rounded=True)`;
    return {
      binding: { template: known(b, pct(b, `(${value}) | string | replace('.', ${repr(dec)})`)) },
      evaluate: knownEv(b, (s) => pctText(b, mark(plain ? plain.text(stateOf(s, e)) : stateOf(s, e)))),
    };
  }
  if (numeric(b.entity)) {
    return {
      binding: { template: known(b, fitted(e, dec, plain ? plain.jinja : null)) },
      evaluate: knownEv(b, (s) => {
        const unit = attrOf(s, e, "unit_of_measurement");
        return plain && Math.abs(floatOr(stateOf(s, e), 0)) < T.FIT_BIG
          ? mark(plain.text(stateOf(s, e))) + (typeof unit === "string" && unit ? ` ${unit}` : "")
          : fittedText(b, stateOf(s, e), unit);
      }),
    };
  }
  return { binding: stateText(b) };
}

function withReading(t: Tile, b: Build): Tile {
  const r = reading(b);
  t.bindings[key(b, "txt")] = r.binding;
  if (r.evaluate) t.evaluate[key(b, "txt")] = r.evaluate;
  return t;
}

function sensor(b: Build, span: number): Tile {
  const e = b.entity;
  if (Array.isArray(b.tap)) {
    const t = withReading(tile(instance(b, "tile")), b);
    t.bindings[key(b, "on")] = lit(b, "on");
    return add(t, toneOf(b));
  }
  if (partOf(b, "agenda")) {
    // tiles.py `_agenda`: a calendar's coming events, as many rows as the glass shows.  @req HA-69
    const rows = b.rows_fit >= 3 ? 3 : 2, shown = rows === 3 ? 5 : 2;
    const source = { calendar: e.entity_id, count: shown, within_hours: T.AGENDA_HOURS };
    const t = tile(instance(b, "agenda", { shown }));
    for (const part of ["titles", "starts"]) t.bindings[key(b, part)] = { ...source, part, default: Array(shown).fill("") };
    t.rows = rows;
    return t;
  }
  if (span > 1 && partOf(b, "presence")) {
    // tiles.py `_presence`: the zone, the distance from home and since when, never a coordinate.  @req HA-72
    const t = withReading(tile(instance(b, "presence")), b);
    for (const [part, k] of [["distance", "dist"], ["since", "since"]]) t.bindings[key(b, k)] = { person: e.entity_id, part, default: "" };
    return add(t, toneOf(b));
  }
  if (partOf(b, "arc")) {
    // tiles.py `_sun`: today's arc, rise and set, computed from the house's place.  @req HA-71
    const t = withReading(tile(instance(b, "sun_arc")), b);
    for (const part of ["rise", "set", "length", "arc", "now"]) {
      t.bindings[key(b, part)] = { sun: e.entity_id, part, default: part === "arc" ? Array(T.SUN_SLOTS).fill(0) : part === "now" ? 0 : "" };
    }
    t.rows = b.rows_fit >= 3 ? 3 : 2;
    return t;
  }
  if (partOf(b, "list")) {
    // tiles.py `_todo`: a to-do list's items; a tap on one is HA's, the editor draws only the rows.  @req HA-70
    const rows = b.rows_fit >= 3 ? 3 : 2, shown = T.TODO_ROWS[rows === 3 ? 1 : 0];
    const tap = b.touch && b.tap === "toggle" && ((Math.trunc(e.attributes?.supported_features) || 0) & T.TODO_UPDATE_ITEM) !== 0;
    const t = tile(instance(b, `todo_${shown}${tap ? "t" : ""}`));
    for (const part of T.TODO_PARTS as string[]) {
      t.bindings[key(b, part)] = { todo: e.entity_id, count: shown, part, default: Array(shown).fill(part === "done" ? 0 : "") };
    }
    t.rows = rows;
    return t;
  }
  if (robotCard(b)) return robot(b);
  if (partOf(b, "history")) {
    // tiles.py `_history`: the last 24 hours, scrubbed by a finger on the panel alone.  @req HA-49
    const chart: string = b.opts.chart || T.CHARTS[0], arrays = ["first", "second", ...T.HISTORY_NEXT];
    const shape = chart === T.CHARTS[0] ? "history" : `history_${chart}`;
    const t = withReading(tile(instance(b, shape, { now: b.texts.now }), {}, { state: { [key(b, "hr")]: -1, [key(b, "scrub")]: 0 } }), b);
    const source = { history: e.entity_id, unit: e.attributes?.unit_of_measurement || "", decimal: b.texts.decimal };
    for (const part of [...T.HISTORY_PARTS, ...(T.CHART_PARTS[chart] ?? [])] as string[]) {
      t.bindings[key(b, part)] = { ...source, part, default: arrays.includes(part) ? Array(T.HISTORY_HALF).fill(0) : "" };
    }
    t.rows = b.rows_fit >= 3 ? 3 : 2;
    return t;
  }
  const scale = numeric(e) && wide(b) && span > 1 ? range(b) : null;
  if (scale) {
    const t = withReading(tile(instance(b, "trend", { lo: scale[0], hi: scale[1] })), b);
    t.bindings[key(b, "val")] = { entity_id: e.entity_id, as: "number", default: scale[0] };
    return t;
  }
  if (numeric(e)) {
    if (has(TONE, domainOf(e))) return add(withReading(tile(instance(b, "reading_toned")), b), toneOf(b));
    return withReading(tile(instance(b, bigFits(b) ? "reading" : "readout")), b);
  }
  if (has(TONE, domainOf(e))) return add(withReading(tile(instance(b, "info")), b), toneOf(b));
  return withReading(tile(instance(b, "readout")), b);
}

function number(b: Build, span: number): Tile {
  const attrs = b.entity.attributes;
  const lo = get(attrs, "min", 0), hi = get(attrs, "max", 100);
  if (b.tap !== "toggle" || !b.touch || !(hi > lo) || b.plain) return sensor(b, span);
  const t = withReading(tile(instance(b, "setting", { lo, hi, step: get(attrs, "step", 1) })), b);
  t.bindings[key(b, "lvl")] = { entity_id: b.entity.entity_id, as: "number", default: lo };
  t.rows = 2;
  return t;
}

function select(b: Build, span: number): Tile {
  const options = (b.entity.attributes.options || []).map(String);
  if (b.tap !== "toggle" || !options.length) return sensor(b, span);
  return add(tile(instance(b, "opener"), { [key(b, "txt")]: stateText(b) }), toneOf(b), optionSheet(b, options, {}));
}

function climate(b: Build): Tile {
  const e = b.entity.entity_id;
  const attrs = b.entity.attributes;
  const step = attrs.target_temp_step || (b.temp_unit === "°F" ? 1 : 0.5);
  const current = `state_attr('${e}', 'current_temperature')`;
  const domain = has(T.THERMOSTATS, domainOf(b.entity)) ? domainOf(b.entity) : "climate";
  const labels = b.labels(domain, null);
  const mode = jinjaMap(labels, `states('${e}')`);
  const lo = get(attrs, "min_temp", 7), hi = get(attrs, "max_temp", 35);
  const plain = !!(b.plain || b.page) && b.touch;
  const shape = plain ? "thermostat_more" : b.touch ? "climate" : "thermostat";
  const node = { ...instance(b, shape, { step }), lo, hi };
  let t = tile(node, {
    [key(b, "sp")]: { entity_id: e, attribute: "temperature", as: "number", default: attrs.temperature || 20 },
    [key(b, "txt")]: { template: known(b, `{{ ${mode} }}{% if ${current} is not none %} · {{ ${num(b, current)} }} ${b.temp_unit}{% endif %}`) },
  }, { rows: b.touch && !plain ? 2 : 1 });
  t.evaluate[key(b, "txt")] = knownEv(b, (s) => {
    const c = attrOf(s, e, "current_temperature");
    return mapped(labels, stateOf(s, e)) + (c != null ? ` · ${numText(b, c)} ${b.temp_unit}` : "");
  });
  t = add(t, toneOf(b));
  const modes = (attrs[T.THERMOSTATS[domain][0]] || []).map(String);
  if (plain) {
    t = add(t, optionSheet(b, modes, labels, spKeys(b, lo, hi, step), modes.length > 1));
    return b.page ? climatePage(b, t, modes, labels, step) : t;
  }
  if (modes.length < 2) return t;
  return add(t, optionSheet(b, modes, labels));
}

/** tiles.py `_climate_page`: a thermostat filling the glass, the room's temperature large over a key per mode. @req HA-46 */
function climatePage(b: Build, t: Tile, modes: string[], labels: Record<string, string>, step: number): Tile {
  const e = b.entity.entity_id, now = `state_attr('${e}', 'current_temperature')`;
  t.bindings[key(b, "now")] = { template: known(b, `{% if ${now} is not none %}{{ ${num(b, now)} }}{% endif %}`) };
  t.evaluate[key(b, "now")] = knownEv(b, (s) => { const c = attrOf(s, e, "current_temperature"); return c != null ? numText(b, c) : ""; });
  const label = { type: "label", class: "state" };
  const reading = row([{ type: "label", style: { font: "display", color: "fg" }, text: read(key(b, "now")) }, { type: "label", class: "big", text: b.temp_unit }],
    { id: `${b.tid}_now`, align: "start", width: "hug", on: { tap: { set: { [key(b, "sheet")]: 1 } } } });
  const target = row([{ ...label, text: b.texts.target }, { ...label, text: tenths(key(b, "sp"), b.texts.decimal, step) }, { ...label, text: b.temp_unit }], { width: "hug", gap: "1mm" });
  const kids: Obj[] = [{ type: "label", class: "name", text: b.name }, reading, target];
  const shown = modes.slice(0, T.MAX_OPTIONS);
  if (shown.length > 1) {
    // tiles.py `_climate_page`: a key per mode where all fit in one row, else one key saying the mode that opens the sheet.
    if (((b.width_mm ?? 0) - 3 - 1.5 * (shown.length - 1)) / shown.length >= T.MODE_KEY_MM) {
      const keys = shown.map((m, i) => ({ ...press(`${b.tid}_m${i}`, get(labels, m, m)!, key(b, `o${i}`)), checked: check(key(b, "sel"), "==", i) }));
      kids.push({ type: "row", width: "fill", gap: "1.5mm", children: keys });
    } else {
      t.bindings[key(b, "mode")] = stateText(b);   // a thermostat's state is its mode
      kids.push(press(`${b.tid}_mode`, read(key(b, "mode")), { set: { [key(b, "sheet")]: 1 } }));
    }
  }
  t.node = { type: "col", class: "tile", gap: "1.5mm", id: b.tid, align: "center", justify: "center", children: kids };
  return t;
}

/** tiles.py `_sp_keys`: the setpoint between its keys in the tile's sheet, its keys named whole. */
function spKeys(b: Build, lo: number, hi: number, step: number): Obj {
  const sp = key(b, "sp");
  const k = (op: string) => keyNode(`${b.tid}s_${op === "-" ? "dn" : "up"}`, op === "-" ? "minus" : "plus", { set: { [sp]: calc(`clamp(${sp} ${op} ${step}, ${lo}, ${hi})`) }, emit: sp });
  const value = { type: "label", class: "big", width: "fill", "text-align": "center", text: tenths(sp, b.texts.decimal, step) };
  return row([k("-"), value, k("+")], { width: "fill" });
}

function nowPlaying(b: Build): { bindings: Obj; evaluate: Record<string, Evaluate> } {
  const e = b.entity.entity_id;
  const labels = stateLabels(b);
  const state = jinjaMap(labels, "s");
  const faceF = `regex_replace('[^${D.icons.FACE}]', '') | regex_replace('${D.icons.GAP_LEFT}', '') | trim`;
  const on = `{% set s = states('${e}') %}{% set on = s in ('playing', 'paused') %}`;
  const title = `state_attr('${e}', 'media_title')`, artist = `state_attr('${e}', 'media_artist')`;
  const clean = (v: Json) => face(String(v ?? ""));
  const playing = (s: Record<string, St>) => ["playing", "paused"].includes(stateOf(s, e));
  return {
    bindings: {
      [key(b, "title")]: { template: `${on}{{ ((on and ${title}) or ${repr(b.name)}) | ${faceF} }}` },
      [key(b, "txt")]: { template: known(b, `${on}{{ ((on and ${artist}) or ${state}) | ${faceF} }}`) },
    },
    evaluate: {
      [key(b, "title")]: (s) => clean((playing(s) && attrOf(s, e, "media_title")) || b.name),
      [key(b, "txt")]: knownEv(b, (s) => clean((playing(s) && attrOf(s, e, "media_artist")) || mapped(labels, stateOf(s, e)))),
    },
  };
}

/** tiles.py `_picture_style`: the spec's `fit` and `object-position` for this tile's picture. */
const pictureStyle = (b: Build): [string, string] => [b.opts.fit || "cover", b.opts["object-position"] || "center"];
const chosen = (b: Build): boolean => pictureStyle(b).join() !== "cover,center";

/** tiles.py `_picture_binding`: none where the spec chose, as the image element says it then. */
const pictureBinding = (b: Build): Obj => (chosen(b) ? {} : { fit: "cover" });

/** tiles.py `_fitted`. */
function artFitted(b: Build, t: Tile): Tile {
  if (chosen(b)) [t.node.art_fit, t.node.art_position] = pictureStyle(b);
  return t;
}

/** tiles.py `marked`: the components' setpoints with the language's decimal mark.  @req HA-310 */
export function marked(document: Obj, mark: string): Obj {
  if (mark === "." || !document.components) return document;
  const said = (v: any): any => {
    if (Array.isArray(v)) return v.map(said);
    if (!v || typeof v !== "object") return v;
    const out: Obj = Object.fromEntries(Object.entries(v).map(([k, x]) => [k, said(x)]));
    if (typeof out.text === "string" && has(T.MARKED, out.text)) out.text = T.MARKED[out.text].replace(T.MARK, () => mark);
    return out;
  };
  return { ...document, components: Object.fromEntries(Object.entries(document.components as Obj).map(([k, c]) => [k, has(COMPONENTS, k) ? said(c) : c])) }; // a library's stay
}

/** tiles.py `pictured`: the components an instance chose a picture's sitting for, taking it as parameters. */
export function pictured(components: Obj, nodes: Obj[]): Obj {
  const picked = new Set(nodes.filter((n) => "art_fit" in n).map((n) => n.type));
  const fit = (v: any): any => {
    if (Array.isArray(v)) return v.map(fit);
    if (!v || typeof v !== "object") return v;
    const out: Obj = Object.fromEntries(Object.entries(v).map(([k, x]) => [k, fit(x)]));
    if (out.type === "image" && out.fit === "cover") Object.assign(out, { fit: { param: "art_fit" }, "object-position": { param: "art_position" } });
    return out;
  };
  return Object.fromEntries(Object.entries(components).map(([k, c]: [string, any]) => [k, picked.has(k)
    ? { ...c, params: { ...(c.params ?? {}), art_fit: "cover", art_position: "center" }, root: fit(c.root) } : c]));
}

/** tiles.py `_cover`: the player's artwork at `mm` on this glass, and whether it has one now. */
function artOf(b: Build, mm: number): { bindings: Obj; evaluate: Record<string, Evaluate> } {
  const e = b.entity.entity_id;
  const px = round((mm * (b.dpi ?? 160)) / 25.4);
  const has = `state_attr('${e}', 'entity_picture') and states('${e}') in ('playing', 'paused')`;
  return {
    bindings: {
      [key(b, "art")]: { camera: e, width: px, height: px, ...pictureBinding(b) },
      [key(b, "art_on")]: { template: `{{ 1 if ${has} else 0 }}`, as: "number" },
    },
    evaluate: { [key(b, "art_on")]: (s) => (attrOf(s, e, "entity_picture") && ["playing", "paused"].includes(stateOf(s, e)) ? "1" : "0") },
  };
}

/** tiles.py `picture_box`: the camera's picture in pixels, as a tile of this size draws it (the feed answers at this box). */
function pictureBox(size: string, width: number, height: number, dpi: number): [number, number] {
  const C = T.CAMERA;
  const px = dpi / 25.4, pad: number = C.TILE_PAD_MM;
  if (size === "1x1") return [round(T.CHIP_MM * px), round(T.CHIP_MM * px)];
  if (size === "2x1") return [round(C.WIDE_MM * px), round((height - 2 * pad) * px)];
  const texts = 2 * C.LINE_PX + round(0.5 * px);
  return [round((width - 2 * pad) * px), Math.max(1, round((height - 2 * pad) * px) - texts - round(1.0 * px))];
}

/** tiles.py `full_box`: the room of the full-screen picture in pixels. */
function fullBox(glass: [number, number], dpi: number): [number, number] {
  const C = T.CAMERA, px = dpi / 25.4;
  return [(glass[0] - 2 * C.SHEET_PAD_MM) * px, (glass[1] - 2 * C.SHEET_PAD_MM - C.SHEET_KEY_MM - C.SHEET_GAP_MM) * px];
}

/** tiles.py `camera_opens`: whether full screen shows more than the tile, a camera's picture taken as 16:9. @req HA-170 */
function cameraOpens(box: [number, number], full: [number, number], fit: string): boolean {
  const C = T.CAMERA, [wide, high] = C.SHAPE as [number, number];
  const whole = Math.min(full[0] / wide, full[1] / high);
  if (fit === "fill") return Math.max((whole * wide) / box[0], (whole * high) / box[1]) >= C.LARGER;
  const across = box[0] / wide, down = box[1] / high;
  const drawn = fit === "contain" ? Math.min(across, down) : Math.max(across, down);
  const cut = fit === "contain" ? 0 : 1 - Math.min(across, down) / drawn;
  return whole / drawn >= C.LARGER || cut > C.CUT;
}

const CAMERA_SIZES: Record<string, string> = Object.fromEntries(Object.entries(T.CAMERA.COMPONENTS as Record<string, string>).map(([size, type]) => [type, size]));
/** Whether `settleCamera` may change this tile. */
export const isCamera = (t: Tile): boolean => has(CAMERA_SIZES, t.node.type) && t.layers.length > 0;

/** tiles.py `settle_camera`: a placed camera tile without its full-screen picture where that shows no more. Changes `t`. */
export function settleCamera(t: Tile, width: number, height: number, glass: [number, number], dpi: number): void {
  if (!isCamera(t)) return;
  if (cameraOpens(pictureBox(CAMERA_SIZES[t.node.type], width, height, dpi), fullBox(glass, dpi), t.node.art_fit ?? "cover")) return;
  const id = t.node.id, without = (o: Obj, ...keys: string[]): Obj => Object.fromEntries(Object.entries(o).filter(([k]) => !keys.includes(k)));
  t.node = { ...t.node, type: t.node.type + T.CAMERA.STILL };
  t.layers = [];
  t.bindings = without(t.bindings, `${id}.big`);
  t.state = without(t.state, `${id}.sheet`, `${id}.big_since`, `${id}.big_age`);
}

/** tiles.py `reasons`: what stands in a picture's place, one of three texts. */
const reasons = (line: Obj, since: string, none: string, age: string, old: string, why: string): Obj[] => [
  { ...line, text: `{${since}}`, hidden: `{${since} == ''}` },
  { ...line, text: why, hidden: `{${since} != '' || !(${none})}` },
  { ...line, text: `${old} {${age} < 120 ? ${age} : floor(${age} / 60)}{${age} < 120 ? ' s' : ' min'}`, hidden: `{${since} != '' || ${none}}` },
];

/** tiles.py `camera`: its picture in the tile, kept to what a panel can carry, and the same full screen on a tap, which
 * closes it too; `settleCamera` takes it away where it shows no more (HA-170). */
function camera(b: Build): Tile {
  const e = b.entity.entity_id, C = T.CAMERA;
  const rows = b.size !== "2x2" ? 1 : b.rows_fit >= 3 ? 3 : 2;
  const [width, height] = pictureBox(b.size, b.width_mm ?? 0, b.room_mm || rows * (b.row_mm ?? 12) + (rows - 1) * (b.gap_mm ?? 2), b.dpi ?? 160);
  const gone = `states('${e}') in ('unavailable', 'unknown')`;
  const whyIf = (rest: string) => `{% if is_state('${e}', 'unavailable') %}${b.texts.no_picture_offline}{% elif states('${e}') == 'unknown' %}${b.texts.no_picture_missing}${rest}{% endif %}`;
  const why = whyIf("");
  const labels = stateLabels(b);
  const whyOf = (s: Record<string, St>, sends = false) => (stateOf(s, e) === "unavailable" ? b.texts.no_picture_offline : stateOf(s, e) === "unknown" ? b.texts.no_picture_missing : sends ? b.texts.no_picture_sent : "");
  const bindings: Obj = {
    [key(b, "pic")]: { camera: e, width, height, ...pictureBinding(b), pace: C.PACE },
    [key(b, "pic_on")]: { template: `{{ 0 if ${gone} else 1 }}`, as: "number" },
    [key(b, "why")]: { template: whyIf(`{% else %}${b.texts.no_picture_sent}`), as: "string", default: "" },
    [key(b, "txt")]: { template: `{% set s = states('${e}') %}{% if ${gone} %}${why}{% else %}{{ ${jinjaMap(labels, "s")} }}{% endif %}`, as: "string" },
  };
  const gonef = (s: Record<string, St>) => ["unavailable", "unknown"].includes(stateOf(s, e));
  const evaluate: Record<string, Evaluate> = {
    [key(b, "pic_on")]: (s) => (gonef(s) ? "0" : "1"),
    [key(b, "why")]: (s) => whyOf(s, true),
    [key(b, "txt")]: (s) => (gonef(s) ? whyOf(s) : mapped(labels, stateOf(s, e))),
  };
  const t = artFitted(b, tile(instance(b, C.COMPONENTS[b.size] + (b.touch ? "" : C.STILL)), bindings, { rows, evaluate, state: { [key(b, "pic_since")]: "", [key(b, "pic_age")]: -1, [key(b, "old")]: b.texts.picture_old } }));
  if (!b.touch) return t;
  const full = tile({}, { [key(b, "big")]: { camera: e, fit: "contain", pace: C.FULL_PACE } });
  const link = key(b, "big"), since = key(b, "big_since"), age = key(b, "big_age");
  const picture = { type: "image", src: read(link), alt: b.name, fit: "contain", width: "fill", height: "fill",
    age, hidden: `{${cmp(link, "==", "").text} || ${cmp(age, ">", C.STAND).text}}` };
  const line = { type: "label", class: "name", width: "fill", "text-align": "center" };
  const said = reasons(line, since, `${link} == ''`, age, read(key(b, "old")), read(key(b, "why"))); // full screen shows no old picture either
  const missing = { type: "col", width: "fill", height: "fill", align: "center", justify: "center", gap: "2mm",
    children: [{ type: "label", class: "glyph", text: glyph("camera") }, ...said], hidden: `{${cmp(link, "!=", "").text} && ${cmp(age, "<=", C.STAND).text}}` };
  // A tap on it, or on why there is none, closes it as the X does (tiles.py).
  const shown = { type: "col", id: `${b.tid}s_pic`, width: "fill", height: "fill", class: "head", on: { tap: { set: { [key(b, "sheet")]: 0 } } }, children: [picture, missing] };
  const big = sheet(b, b.name, [shown], "fill");
  Object.assign(big.state, { [since]: "", [age]: -1 });
  return add(t, big, full);
}

function media(b: Build): Tile {
  const CHIP: number = T.CHIP_MM;
  if (!b.touch) {
    const np = nowPlaying(b), art = artOf(b, CHIP);
    const playing = artFitted(b, tile(instance(b, "playing"), { ...np.bindings, ...art.bindings }, { evaluate: { ...np.evaluate, ...art.evaluate } }));
    return add(playing, toneOf(b));
  }
  const e = b.entity.entity_id;
  const pp = { entity_id: e, map: T.MEDIA_KEYS, as: "string", default: glyph("play") };
  if (!wide(b)) {
    const t = toggle(b);
    if (b.plain || t.node.type !== "tile") return t;
    const np = nowPlaying(b), art = artOf(b, CHIP);
    Object.assign(t.bindings, np.bindings, art.bindings, { [key(b, "pp")]: pp });
    Object.assign(t.evaluate, np.evaluate, art.evaluate);
    return artFitted(b, as(t, "media_compact", []));
  }
  const tall = b.size === "2x2";
  const np = nowPlaying(b), art = artOf(b, CHIP);
  const bindings: Obj = { ...np.bindings, ...art.bindings, [key(b, "pp")]: pp };
  const t = tile(instance(b, tall ? "media_tall" : "media"), bindings, { rows: tall ? 3 : 2, evaluate: { ...np.evaluate, ...art.evaluate } });
  if (tall) {
    const volume = `state_attr('${e}', 'volume_level') | float(0)`;
    bindings[key(b, "vol")] = { template: `{{ ((${volume}) * 100) | round | int }}` };
    t.evaluate[key(b, "vol")] = (s) => String(round(floatOr(attrOf(s, e, "volume_level"), 0) * 100));
  }
  return add(artFitted(b, t), toneOf(b));
}

function vacuum(b: Build): Tile {
  if (robotCard(b)) return robot(b);
  const t = toggle(b);
  if (!controls(b)) return t;
  t.rows = 2;
  return as(t, "vacuum", []);
}

const robotCard = (b: Build) => has(T.ROBOT_KEYS, domainOf(b.entity)) && partOf(b, "robot");

/** tiles.py `_robot`: a vacuum's or lawn mower's state and battery, and keys for what it can do. */
function robot(b: Build): Tile {
  const e = b.entity.entity_id, supported = Math.trunc(b.entity.attributes?.supported_features) || 0;
  const rows = b.rows_fit >= 3 ? 3 : 2;
  const all = T.ROBOT_KEYS[domainOf(b.entity)] as [string, string, number][];
  const offered = all.filter(([, , bit]) => supported & bit);
  const keys = offered.length > 0 && b.touch && b.tap === "toggle";
  const params: Obj = { l_battery: b.texts.battery, lean: keys && rows === 2 ? 1 : 0 };
  if (keys) for (const [n] of T.ROBOT_KEYS.vacuum as string[][]) params[`no_${n}`] = offered.some((o) => o[0] === n) ? 0 : 1;
  const t = tile(instance(b, keys ? "robot_card_keys" : "robot_card", params));
  for (const part of T.ROBOT_PARTS as string[]) t.bindings[key(b, part)] = { vacuum: e, part, default: T.DASH };
  t.rows = rows;
  return add(t, toneOf(b));
}

function timer(b: Build): Tile {
  const e = b.entity.entity_id;
  let t = toggle(b);
  const labels = stateLabels(b);
  const ends = `as_timestamp(state_attr('${e}', 'finishes_at'), 0)`;
  const minutes = `{{ [0, ((${ends} - as_timestamp(now())) / 60) | round(0, 'ceil') | int] | max }}`;
  const left = b.texts.min_left.replace("{n}", () => minutes);
  const paused = jinjaMap(labels, "s");
  t.bindings[key(b, "txt")] = {
    template: known(b,
      `{% set s = states('${e}') %}{% if s == 'active' %}${left}` +
      `{% elif s == 'paused' %}{{ ${paused} }} · {{ state_attr('${e}', 'remaining') }}` +
      `{% else %}{{ ${paused} }}{% endif %}`),
  };
  t.evaluate[key(b, "txt")] = knownEv(b, (s, now) => {
    const state = stateOf(s, e);
    if (state === "active") {
      const at = Date.parse(attrOf(s, e, "finishes_at") ?? "");
      return b.texts.min_left.replace("{n}", () => String(Math.max(0, Math.ceil(((Number.isNaN(at) ? 0 : at) - now.getTime()) / 60000))));
    }
    if (state === "paused") return `${mapped(labels, state)} · ${attrOf(s, e, "remaining")}`;
    return mapped(labels, state);
  });
  if (!controls(b)) return t;
  t.rows = 2;
  t = as(t, "timer", []);
  t.bindings[key(b, "pp")] = { entity_id: e, map: T.TIMER_KEYS, as: "string", default: glyph("play") };
  return t;
}

function alarm(b: Build, span: number): Tile {
  const attrs = b.entity.attributes;
  if (partOf(b, "status")) return alarmCard(b);
  let t = sensor(b, span);
  if (b.tap !== "toggle") return t;
  t = as(t, "opener", []);
  const k = key(b, "sheet");
  const features = attrs.supported_features;
  const arms = (T.ARM as [number, string, string][]).filter(([bit]) => features == null || (Math.trunc(features) & bit)).map(([, name]) => name);
  const verbs = ["disarm", ...arms];
  const coded = attrs.code_format != null;
  const submit = coded ? { [k]: calc(`0 - ${k}`) } : { [k]: 0 };
  const modes = verbs.map((name) => press(`${b.tid}s_${name}`, b.texts[name], { set: submit, emit: key(b, name) }));
  if (!coded) return add(t, sheet(b, b.name, [row(modes, { width: "fill" })]));
  const [dots, keys] = keypad(b);
  return add(t, sheet(b, dots, [keys, row(modes, { width: "fill" })], "fill"));
}

/** tiles.py `_alarm_card`: an alarm panel's state and who changed it; `write: true` adds keys, or says it needs a code. */
function alarmCard(b: Build): Tile {
  const e = b.entity.entity_id, attrs = b.entity.attributes;
  const rows = b.rows_fit >= 3 ? 3 : 2;
  const params: Obj = { l_by: b.texts.changed_by, lean: rows === 2 ? 1 : 0 };
  let component = "alarm_card";
  if (b.opts.write === true && b.touch && b.tap === "toggle") {
    if (attrs.code_format != null) {
      component = "alarm_card_code";
      params.note = b.texts.alarm_code;
    } else {
      component = "alarm_card_keys";
      const verbs = T.ALARM_VERBS as string[][], supported = attrs.supported_features;
      const arms = verbs.slice(0, 2).filter((_, i) => supported == null || (Math.trunc(supported) & (1 << i)));
      for (const [n] of verbs) params[`l_${n}`] = b.texts[n];
      for (const [n] of verbs.slice(0, 2)) params[`no_${n}`] = arms.some((a) => a[0] === n) ? 0 : 1;
    }
  }
  const t = tile(instance(b, component, params));
  for (const part of T.ALARM_PARTS as string[]) t.bindings[key(b, part)] = { alarm: e, part, default: T.DASH };
  t.rows = rows;
  return add(t, toneOf(b));
}

function keypad(b: Build): [Obj, Obj] {
  const k = key(b, "sheet");
  const n = T.CODE_DIGITS as number;
  const dots = Array.from({ length: n }, (_, i) => ({ type: "box", class: "dot", hidden: calc(`${k} < ${10 ** (i + 1)}`) }));
  const full = 10 ** n;
  const keys = [1, 2, 3, 4, 5, 6, 7, 8, 9, 0].map((d) => press(`${b.tid}s_${d}`, String(d), { set: { [k]: calc(`${k} < ${full} ? ${k} * 10 + ${d} : ${k}`) } }));
  keys.push(press(`${b.tid}s_bs`, glyph("arrow-left"), { set: { [k]: calc(`${k} >= 10 ? floor(${k} / 10) : 1`) } }, ["key", "glyph_key"]));
  return [row(dots, { justify: "center", width: "fill", height: "7mm" }), { type: "row", width: "fill", columns: 6, gap: "1mm", children: keys }];
}

const pad2 = (n: number) => String(n).padStart(2, "0");
/** strftime for the codes a date format uses, in English (HA's Python locale). */
function strftime(fmt: string, d: Date): string {
  const days = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
  const months = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  return fmt.replace(/%(-?)([aAbBdHMmYye%])/g, (_, bare, c) => {
    const v = ({
      a: days[d.getDay()].slice(0, 3), A: days[d.getDay()], b: months[d.getMonth()].slice(0, 3), B: months[d.getMonth()],
      d: pad2(d.getDate()), e: String(d.getDate()).padStart(2, " "), H: pad2(d.getHours()), M: pad2(d.getMinutes()), m: pad2(d.getMonth() + 1),
      Y: String(d.getFullYear()), y: pad2(d.getFullYear() % 100), "%": "%",
    } as Record<string, string>)[c];
    return bare ? v.replace(/^[0 ](?=.)/, "") : v; // `%-d`: glibc's unpadded form, as HA's Python prints it
  });
}

/** tiles.py `clock`: the time is the panel's own (g.time), the date a template. */
function clock(b: Build): Tile {
  if (!bigFits(b)) return tile(instance(b, "clock_time"));
  const date = b.texts.date_format, days = (b.texts.weekdays ?? "").split(/\s+/).filter(Boolean), months = (b.texts.months ?? "").split(/\s+/).filter(Boolean);
  const t = tile(instance(b, "clock"), { [key(b, "txt")]: { template: dateTemplate(date, days, months) } });
  // As HA renders it: the names from the texts (Monday first, as Python's weekday()), the numbers strftime's.
  t.evaluate[key(b, "txt")] = (_s, now) => date.split(/(%a|%b)/).map((p) => (p === "%a" ? days[(now.getDay() + 6) % 7] ?? strftime(p, now) : p === "%b" ? months[now.getMonth()] ?? strftime(p, now) : strftime(p, now))).join("");
  return t;
}

/** tiles.py `date_template`: the day and month names from the glass texts (HA's language), never strftime's English. */
export function dateTemplate(fmt: string, days: string[], months: string[]): string {
  const list = (xs: string[]) => `[${xs.map(repr).join(", ")}]`;
  const parts = fmt.split(/(%a|%b)/).filter(Boolean).map((p) => (p === "%a" ? `${list(days)}[now().weekday()]` : p === "%b" ? `${list(months)}[now().month - 1]` : `now().strftime(${repr(p)})`));
  return `{{ ${parts.join(" ~ ")} }}`;
}

const page = (b: Build): Tile => tile(instance(b, "action"), {}, { goto: Math.trunc(b.opts.page) });

function weather(b: Build): Tile {
  const e = b.entity.entity_id;
  const glyphs: Obj = {};
  const mdi = b.icon.startsWith("mdi:");
  for (const [k, v] of Object.entries((mdi ? D.icons.WEATHER_MDI : D.icons.WEATHER_ICON) as Obj)) glyphs[k] = mdi ? `mdi:${v}` : glyph(v);
  const labels = stateLabels(b);
  const unit = `state_attr('${e}', 'temperature_unit') or ${repr(b.temp_unit)}`;
  const temp = `state_attr('${e}', 'temperature')`;
  const nc = b.texts.not_connected;
  const t = tile(instance(b, "weather"), {
    [key(b, "sky")]: { entity_id: e, map: glyphs, as: "string", default: glyphs.partlycloudy },   // tiles.py: not `icon`, the parameter
    [key(b, "title")]: { template: `{{ ${repr(b.name)} }}{% if has_value(${repr(e)}) %} · {{ ${jinjaMap(labels, `states(${repr(e)})`)} }}{% endif %}` },
    [key(b, "txt")]: { template: known(b, `{% if ${temp} is not none %}{{ ${num(b, temp)} }} {{ ${unit} }}{% else %}${nc}{% endif %}`) },
  });
  t.evaluate[key(b, "title")] = (s) => b.name + (hasValue(s, e) ? ` · ${mapped(labels, stateOf(s, e))}` : "");
  t.evaluate[key(b, "txt")] = knownEv(b, (s) => {
    const v = attrOf(s, e, "temperature");
    return v != null ? `${numText(b, v)} ${attrOf(s, e, "temperature_unit") || b.temp_unit}` : nc;
  });
  if (!partOf(b, "forecast")) return t;
  // tiles.py `weather`: as many days as the width holds, below the weather now or beside it.  @req HA-44
  const W = T.WEEK, dpi = b.dpi ?? 160, gap = (W.gap_mm * dpi) / 25.4;
  const days = (beside: boolean) => {
    const inner = (b.width_mm ?? 0) - 2 * W.pad_mm - (beside ? W.now_mm + 2 : 0);
    return Math.max(0, Math.min(T.MAX_DAYS, Math.floor(((inner * dpi) / 25.4 + gap) / (W.day_px + gap))));
  };
  let below = b.rows_fit >= 3 || days(true) < 3;
  let n = Math.max(1, days(!below));
  if (b.page) [n, below] = [Math.max(1, days(false)), true]; // a focus page: the whole glass, its days across the full width
  for (const part of T.FORECAST_PARTS as string[]) {
    const empty = part === "pos" ? 50 : part === "size" || part === "has" ? 0 : ""; // forecast.py `empty`
    t.bindings[key(b, part)] = { forecast: e, days: n, part, default: Array(n).fill(empty) };
  }
  t.bindings[key(b, "days")].names = [b.texts.today, ...b.texts.weekdays.split(/\s+/).filter(Boolean)];
  t.bindings[key(b, "glyphs")].map = glyphs;
  if (b.page) return weatherPage(b, t, n);
  t.node = { ...instance(b, below ? "week" : "week_side"), shown: n };
  t.rows = below ? 3 : 2;
  return t;
}

/** tiles.py `_bar`: a day's bar track, a box holding the bar, which is as tall as the day's `tall`. */
const bar = (n: Json): boolean => !!n && typeof n === "object" && !Array.isArray(n) && ((n as Obj).children ?? []).some((c: Json) => !!c && typeof c === "object" && (c as Obj).height === "{tall * 1%}");
/** tiles.py `barless`: a week whose bars a round face hides, its column having no height left for a scale. */
export function barless(n: Json): Json {
  if (Array.isArray(n)) return n.map(barless);
  if (n && typeof n === "object") {
    const out = Object.fromEntries(Object.entries(n).map(([k, v]) => [k, barless(v)]));
    return bar(n) ? { ...out, when: { round: { hidden: true } } } : out;
  }
  return n;
}

const SHOWN_ALL = calc("i >= shown");
/** tiles.py `_bound`: a component's week written into a tile: the repeat reads the tile's part keys, its `shown` a number. */
function bound(node: Json, b: Build, shown: number): Json {
  if (Array.isArray(node)) return node.map((v) => bound(v, b, shown));
  if (node === null || typeof node !== "object") return node;
  return Object.fromEntries(Object.entries(node).map(([k, v]) => [k,
    k === "binding" ? Object.fromEntries(Object.entries(v as Obj).map(([n, x]) => [n, { ...x, $: key(b, x.$) }])) : v === SHOWN_ALL ? calc(`i >= ${shown}`) : bound(v, b, shown)]));
}

/** tiles.py `_weather_page`: the weather filling the glass, its sky and name, the temperature in the display face, the humidity and wind, the days across.  @req HA-44 */
function weatherPage(b: Build, t: Tile, n: number): Tile {
  const e = b.entity.entity_id, k = (p: string) => key(b, p);
  const humidity = `state_attr('${e}', 'humidity')`, wind = `state_attr('${e}', 'wind_speed')`;
  t.bindings[k("detail")] = {
    template: `{% if ${humidity} is not none %}{{ ${humidity} | round(0) | int }} %   {% endif %}`
      + `{% if ${wind} is not none %}{{ ${wind} | round(0) | int }} {{ state_attr('${e}', 'wind_speed_unit') or '' }}{% endif %}`,
    default: "",
  };
  t.evaluate[k("detail")] = (s) => {
    const h = attrOf(s, e, "humidity"), w = attrOf(s, e, "wind_speed");
    return (h != null ? `${round(floatOr(h, 0))} %   ` : "") + (w != null ? `${round(floatOr(w, 0))} ${attrOf(s, e, "wind_speed_unit") || ""}` : "");
  };
  const chip = { type: "col", class: ["chip"], justify: "center", align: "center", children: [{ type: "label", class: ["glyph"], text: read(k("sky")) }], when: { round: { hidden: true } } }; // its height is the days'
  const head = row([chip, { type: "label", class: "name", width: "fill", "max-lines": 1, "text-overflow": "ellipsis", text: read(k("title")) }], { width: "fill" });
  // The number in the display face, its unit beside it in `big` as on the thermostat's page: the face is digits.
  const temp = `state_attr('${e}', 'temperature')`;
  delete t.bindings[k("txt")]; // the tile's "14 °C" line; the page reads `now` and `unit`
  delete t.evaluate[k("txt")];
  t.bindings[k("now")] = { template: known(b, `{% if ${temp} is not none %}{{ ${num(b, temp)} }}{% endif %}`) };
  t.evaluate[k("now")] = knownEv(b, (s) => { const v = attrOf(s, e, "temperature"); return v != null ? numText(b, v) : ""; });
  t.bindings[k("unit")] = { template: `{% if has_value('${e}') and ${temp} is not none %}{{ state_attr('${e}', 'temperature_unit') or ${repr(b.temp_unit)} }}{% endif %}` };
  t.evaluate[k("unit")] = (s) => (hasValue(s, e) && attrOf(s, e, "temperature") != null ? attrOf(s, e, "temperature_unit") || b.temp_unit : "");
  const reading = row([{ type: "label", style: { font: "display", color: "fg" }, text: read(k("now")) }, { type: "label", class: "big", text: read(k("unit")) }],
    { align: "start", width: "hug", gap: "0.5mm" });
  const detail = { type: "label", class: "state", text: read(k("detail")) };
  t.node = { type: "col", class: "tile", gap: "1.5mm", id: b.tid, align: "center", children: [head, reading, detail, barless(bound(T.COMPONENTS.week.root.children[1], b, n))] };
  return t;
}

export const BUILDERS: Record<string, (b: Build, span: number) => Tile> = {
  light, toggle: leveled, button, sensor, climate, media, weather, select, number, cover, fan: leveled, vacuum, timer, alarm, lock, clock, page, camera,
};

