/* A look's colours (styles.py, themes.py `styled`): the theme a design wears, derived again in its look's direction
 * (Material: enamel, Glass: lumen) with lumilang-theme, the one implementation of the panel's derivation. The editor draws
 * them at once and hands each new derivation to the integration, which sends it to the panels wearing that look. */
import type { ThemeMessage } from "../api/types";
import * as looks from "../compile/looks";
import { directionOf, styledKey } from "../compile/styles";
import type { Obj } from "../compile/py";
import { DIRECTIONS } from "../vendor/lumilang-theme/theme.js";
import { grade, type Mode } from "./custom";

export interface Styled { key: string; message: ThemeMessage; shown: Record<string, string> }

const derivedAt = new Map<string, Styled | null>();
let sink: ((s: Styled) => void) | null = null;
const handed = new Set<string>();

/** Where each new derivation goes (the integration's `themes/styled`); once per key a page load. */
export function setStyledSink(f: ((s: Styled) => void) | null): void { sink = f; }

/** The look's colours derived from `key` (styles.py `styled_key`): the direction's own seed where the key has none. */
export function deriveKey(key: string): Styled | null {
  if (derivedAt.has(key)) return derivedAt.get(key)!;
  let out: Styled | null = null;
  try {
    const [direction, seed, mode, overrides] = JSON.parse(key) as [string, string, Mode, Record<string, string>];
    const own = seed || DIRECTIONS.find((d) => d.id === direction)?.seed;
    const g = own ? grade({ seed: own, direction, mode, overrides }) : null;
    if (g?.message && g.tokens) out = { key, message: g.message, shown: g.tokens };
  } catch { out = null; }
  derivedAt.set(key, out);
  if (out && sink && !handed.has(key)) { handed.add(key); sink(out); }
  return out;
}

/** themes.py `styled`: `look` (a design's theme) in `style`'s direction, worn on `glass` (else HA's mode, `sun`); null
 * for Standard, at night, or where it can't be derived. A custom theme already in the direction is worn as it is. */
export function styledFor(themes: looks.Themes, look: string | undefined, style: string | undefined, glass?: "light" | "dark" | null, sun: "light" | "dark" = "dark"): Styled | null {
  const direction = directionOf(style);
  if (!direction) return null;
  look = look || looks.DEFAULT_THEME;
  let seed = "", mode = "dark", overrides: Record<string, string> = {};
  const id = looks.idOf(look);
  if (id !== null) {
    const variants = themes.custom?.[id] as Record<string, { message: Obj | null; shown: Obj | null; variant?: Obj }> | undefined;
    if (!variants) return null;
    const modes = Object.keys(variants);
    mode = modes.length === 1 ? modes[0] : glass ?? sun;
    const v = variants[mode];
    if (!v?.message) return null;
    if (v.variant?.direction === direction) return { key: "", message: v.message as ThemeMessage, shown: (v.shown?.colors ?? v.message.colors ?? {}) as Record<string, string> };
    seed = v.variant?.seed ?? v.message.seed ?? "";
    overrides = (v.variant?.overrides as Record<string, string>) ?? {};
  } else if (look === "panel") {
    mode = glass ?? "dark";
  } else {
    const own = looks.themeFor(themes, look, glass, sun);
    seed = own?.seed ?? "";
    mode = own?.mode ?? "dark";
  }
  if (mode === "night") return null;
  return deriveKey(styledKey(direction, seed, mode, overrides));
}
