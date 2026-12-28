/* theme.py: a look's colours, and the document in a look; websocket.py `_theme`. */
import { D } from "./data";
import { get, has, round, type Json, type Obj } from "./py";
import { contrast } from "../vendor/lumilang-theme/theme.js";

const L = D.looks;
export const HA_LOOKS: string[] = L.HA_LOOKS;
export const DEFAULT_THEME: string = L.DEFAULT_THEME;
const DEPTH = 8;
const VAR = /^var\(\s*--([\w-]+)\s*(?:,\s*([\s\S]+))?\)$/;
const RGB = /^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+%?)\s*)?\)$/;

function colour(value: Json, vars: Obj, depth = 0, seen: Set<string> = new Set()): string | null {
  if (typeof value !== "string" || depth > DEPTH) return null;
  const v = value.trim().toLowerCase();
  let m = VAR.exec(v);
  if (m) {
    const [, name, fallback] = m;
    const got = seen.has(name) ? null : colour(get(vars, name), vars, depth + 1, new Set([...seen, name]));
    return got || colour(fallback, vars, depth + 1, seen);
  }
  if (/^#[0-9a-f]{3}$/.test(v)) return "#" + [...v.slice(1)].map((c) => c + c).join("");
  if (/^#[0-9a-f]{6}$/.test(v)) return v;
  m = RGB.exec(v);
  if (m && [undefined, "1", "1.0", "100%"].includes(m[4]) && m.slice(1, 4).every((x) => parseInt(x, 10) <= 255)) {
    return "#" + m.slice(1, 4).map((x) => parseInt(x, 10).toString(16).padStart(2, "0")).join("");
  }
  return null;
}

const pickColour = (names: string[], vars: Obj): string | null => {
  for (const n of names) {
    const c = colour(get(vars, n), vars);
    if (c) return c;
  }
  return null;
};

const isLight = (hex: string): boolean => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 127;
};

/** The `dn/lumilang/theme` message for an HA theme (null: HA's built-in) in `mode`. */
export function message(theme: Obj | null | undefined, mode: string | null = null): Obj {
  const own0: Obj = {};
  for (const [k, v] of Object.entries(theme || {})) own0[k.replace(/^--/, "")] = v;
  const modes: Obj = own0.modes || {};
  delete own0.modes;
  if (mode === null) mode = has(modes, "dark") || !Object.keys(modes).length ? "dark" : "light";
  const own: Obj = { ...own0 };
  for (const [k, v] of Object.entries(get(modes, mode!) || {})) own[k.replace(/^--/, "")] = v;
  if (!Object.keys(modes).length && mode === "dark") {
    const bg = pickColour(L.MAPPING.bg, { ...L.BUILTIN, ...L.BUILTIN_MODE.dark, ...own });
    mode = bg && isLight(bg) ? "light" : "dark";
  }
  const builtin = { ...L.BUILTIN, ...L.BUILTIN_MODE[mode!] };
  const vars = { ...builtin, ...own };
  const colors: Obj = {};
  for (const [t, names] of Object.entries(L.MAPPING as Record<string, string[]>)) colors[t] = pickColour(names, vars) || pickColour(names, builtin);
  const seed = pickColour(["primary-color"], vars) || L.BUILTIN["primary-color"];
  return { seed, mode, colors };
}

export const frontend = (themes: Obj, dflt: string | null, dark: string | null): Obj => {
  const name = dark || dflt;
  return message(name ? get(themes, name) : null);
};

/** A custom theme's look (theme.py `CUSTOM`): `custom:<id>`. */
export const CUSTOM = "custom:";
export const lookOf = (id: string) => CUSTOM + id;
export const idOf = (look: string | undefined): string | null => (look?.startsWith(CUSTOM) ? look.slice(CUSTOM.length) : null);

export function lookMessage(look: string, seed: string | null, ha: Obj): Obj | null {
  if (look === "ha") return ha;
  if (look === "ha_dark" || look === "ha_light") return message(null, look.slice(3));
  if (look === "seed") return { seed: colour(seed, {}) || L.BUILTIN["primary-color"] };
  return null;
}

/** designs/compiler's `themes`: HA's, and each custom theme's variants by id, each `{message, shown}` (absent from an
 * older integration). */
export interface Themes { themes: Obj; default: string | null; default_dark: string | null; custom?: Record<string, Record<string, { message: Obj | null; shown: Obj | null; variant?: Obj }>> }

/** themes.py `ha_mode`: dark while the sun is down (or there is no sun), light while it is up. */
export const haMode = (states: Obj): "light" | "dark" => (get(states, "sun.sun")?.state === "above_horizon" ? "light" : "dark");

/** websocket.py `_theme`: what a panel showing a spec in `look` is sent; `glass` wears an HA look, or a custom theme's
 * variant, light or dark (else HA's mode, `sun`). A custom theme's colours as the panel shows them (the editor's
 * renderer takes no message). */
export function themeFor(themes: Themes, look: string | undefined, glass?: "light" | "dark" | null, sun: "light" | "dark" = "dark"): Obj | null {
  look = look || DEFAULT_THEME;
  const own = idOf(look);
  if (own !== null) {
    const variants = themes.custom?.[own];
    if (!variants) return null;
    const modes = Object.keys(variants);
    const v = variants[modes.length === 1 ? modes[0] : glass ?? sun];
    return v ? v.shown ?? v.message : null;
  }
  if (glass && HA_LOOKS.includes(look)) {
    const name = (glass === "dark" ? themes.default_dark : null) || themes.default;
    return message(look === "ha" && name ? get(themes.themes, name) : null, glass);
  }
  return lookMessage(look, null, frontend(themes.themes, themes.default, themes.default_dark));
}

const hex2 = (x: number) => x.toString(16).padStart(2, "0");
function mix(fg: string, bg: string, share: number): string {
  const [a, b] = [fg, bg].map((c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16)));
  return "#" + a.map((x, i) => hex2(round(x * share + b[i] * (1 - share)))).join("");
}

/** theme.py `_FLOORS`: the floors a panel walks a given colour to; a renderer drawing the hex as given gets it walked. */
const FLOORS: [string, string, number, number][] = [["muted", "surface-1", 60, 4.5], ...L.TINTED.filter((t: string) => t !== "accent").map((t: string): [string, string, number, number] => [t, "bg", 45, 3])];

/** theme.py `_legible`: each colour of FLOORS moved toward `fg`, in twentieths, until it holds its floor. */
function legible(c: Obj): Obj {
  const out = { ...c };
  for (const [token, ground, lc, ratio] of FLOORS) {
    const base = out[token];
    for (let k = 0; k <= 20; k++) {
      out[token] = mix(c.fg, base, k / 20);
      const got = contrast(out[token], c[ground]);
      if (Math.abs(got.lc) >= lc && got.wcag >= ratio) break;
    }
  }
  return out;
}

function palette(look: string, msg: Obj | null): Obj {
  if (!HA_LOOKS.includes(look)) {
    const tints: Obj = {};
    for (const t of L.TINTED) tints[`${t}_tint`] = "surface-3";
    const out: Obj = { ...tints, accent_tint: "accent-container", shade: "accent", shade_tint: "accent-container" };
    const colors: Obj | undefined = msg?.colors;
    if (!colors || !Object.keys(colors).length) return out;
    // A message naming every token (a custom theme's): as hex, for a renderer or panel that takes no message.
    const hexed: Obj = {};
    for (const [k, v] of Object.entries(out)) hexed[k] = get(colors, v as string, v);
    return { ...hexed, ...colors };
  }
  if (!msg) {
    const out: Obj = {};
    for (const t of L.TINTED) out[`${t}_tint`] = { "background-color": t, "background-opacity": L.TINT_OPACITY };
    return out;
  }
  const c = msg.colors;
  const out: Obj = legible({ ...c, accent: msg.seed, "on-accent": "#ffffff", "surface-3": mix(c.fg, c["surface-2"], 0.06) });
  for (const t of L.TINTED) out[`${t}_tint`] = mix(out[t], c["surface-1"], L.TINT_OPACITY / 100);
  return out;
}

const palettes = new Map<string, Obj>();
/** Each palette's walked objects, by the object walked: a table's component or a built tile is the same object from one
 * compile to the next, and nothing writes to a walked document. */
const walked = new WeakMap<Obj, WeakMap<object, Json>>();

/** A panel-look document (tokens) with every token as `colors`: a custom theme on a renderer that takes no
 * dn/lumilang/theme, as the integration sends it one (theme.py `palette`). Kept out of the shared cache: a colour picker
 * dragged would evict the editor's palettes. */
export const wear = (doc: Obj, colors: Record<string, string>): Obj => walkIn(doc, "panel", palette("panel", { colors }));

/** The document in `look`; `msg` puts its colours in as hex. */
export function apply(doc: Obj, look: string, msg: Obj | null = null): Obj {
  const pk = JSON.stringify([look, msg]);
  let colours = palettes.get(pk);
  if (!colours) {
    if (palettes.size > 16) palettes.clear();
    palettes.set(pk, (colours = palette(look, msg)));
  }
  return walkIn(doc, look, colours);
}

/** theme.py `_CHOICE`: a word that a string chooses ("{on == 1 ? 'accent' : 'fg'}"), not one it compares with. */
const CHOICE = /'([a-z][a-z0-9-]*)'(?!\s*[=!]=)/g, COMPARED = /[=!]= ?$/;   // no lookbehind: Safari before 16.4 has none

/** theme.py `named`: a token's colour; in a choice, each token it names, a tint left alone. */
function named(x: string, colours: Obj): Json {
  if (!x.startsWith("{")) return get(colours, x, x);
  return x.replace(CHOICE, (whole, token: string, at: number) => {
    const colour = COMPARED.test(x.slice(Math.max(0, at - 3), at)) ? null : get(colours, token, null);
    return typeof colour === "string" ? `'${colour}'` : whole;
  });
}

function walkIn(doc: Obj, look: string, colours: Obj): Obj {
  let seen = walked.get(colours);
  if (!seen) walked.set(colours, (seen = new WeakMap()));
  const memo = seen;
  const classes = doc.classes || {};
  if (HA_LOOKS.includes(look)) {
    for (const [name, extra] of Object.entries(L.HAIRLINE as Obj)) if (has(classes, name)) classes[name] = { ...classes[name], ...extra };
  }
  const walk = (v: Json): Json => {
    if (!v || typeof v !== "object") return v;
    const had = memo.get(v);
    if (had !== undefined) return had;
    let out: Json;
    if (Array.isArray(v)) out = v.map(walk);
    else {
      out = {};
      for (const [k, x] of Object.entries(v)) {
        const got = (k.endsWith("color") || k === "tint" || k === "tone") && typeof x === "string" ? named(x, colours) : walk(x);
        if (got && typeof got === "object" && !Array.isArray(got) && typeof x === "string") Object.assign(out, k === "background-color" ? got : { [k]: x });
        else out[k] = got;
      }
    }
    memo.set(v, out);
    return out;
  };
  return walk(doc);
}
