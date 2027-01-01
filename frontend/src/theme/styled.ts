/* A look's colours (styles.py, themes.py `styled`): the theme a design wears, derived again in its look's direction
 * (Material: enamel, Glass: lumen) with lumilang-theme, the one implementation of the panel's derivation. The editor draws
 * them at once and hands each new derivation to the integration, which sends it to the panels wearing that look. */
import type { ThemeMessage } from "../api/types";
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
