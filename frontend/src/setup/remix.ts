/* The devices step's colours (docs/ux/journey.md §2 S8-S9, display-fleet HA-48): a few colours and light or dark remix the
 * style into a theme of the design's own. A remix is drawn as a custom theme is: the panel's look, worn in the theme's
 * colours (its dn/lumilang/theme), so a pick changes the colours of what is drawn and compiles nothing. Saved on Finish. @req HA-48 */
import type { ThemeMessage } from "../api/types";
import type { ThemeDraft } from "../editor/ThemeFields";
import { DEFAULT } from "../vendor/lumilang-theme/theme.js";
import { grade, modesOf, type Mode } from "../theme/custom";
import { directionOf } from "../compile/styles";

/** The swatches: the panel's own colour, then blue, teal, green, violet and pink; each derives light and dark. */
export const SWATCHES = [DEFAULT.seed, "#2196f3", "#009688", "#4caf50", "#673ab7", "#e91e63"] as const;

/** A remix: the theme's colours as edited, and the name it is saved under (else the design's). */
export type Remix = ThemeDraft & { name?: string };

/** A remix of `seed` in `mode`, derived in `direction` (a look's, else the panel's own). */
export const remixOf = (seed: string, mode: "light" | "dark", direction: string = DEFAULT.direction): Remix => ({ kind: mode, variants: { [mode]: { seed, direction, overrides: {} } } });

/** The direction a remix derives in under `look` (styles.py): Material's and Glass's own, else the panel's. */
export const directionFor = (look: string | undefined): string => directionOf(look) ?? DEFAULT.direction;

/** `c` worn in `look`: a remix follows it into the look's direction, so the theme made on Finish is the look's. */
export function withLook<C extends { look?: string; remix?: Remix | null }>(c: C, look: string): C {
  const r = c.remix;
  if (!r) return { ...c, look };
  const direction = directionFor(look);
  const variants = Object.fromEntries(Object.entries(r.variants).map(([m, v]) => [m, { ...v!, direction }]));
  return { ...c, look, remix: { ...r, variants } };
}

/** The colours a remix is drawn in: its dn/lumilang/theme and every token as the panel shows it. */
export interface Live { message: ThemeMessage; shown: Record<string, string> }

/** The variant a remix is drawn in (a pair's in Home Assistant's mode), or null where it can't be derived. */
export function liveOf(r: Remix, dark: boolean): Live | null {
  const m: Mode = r.kind === "pair" ? (dark ? "dark" : "light") : r.kind;
  const v = r.variants[m];
  if (!v) return null;
  const g = grade({ ...v, mode: m });
  return g.tokens && g.message ? { message: g.message, shown: g.tokens } : null;
}

/** The remix's one colour, as its swatch shows it. */
export const seedOf = (r: Remix): string | undefined => r.variants[modesOf(r.kind)[0]]?.seed.toLowerCase();

/** Whether a style is drawn dark: an HA look by its name (`ha` by Home Assistant's mode), the panel's own look dark. */
export function isDark(style: string, hassDark: boolean): boolean | null {
  if (style === "ha_dark" || style === "panel") return true;
  if (style === "ha_light") return false;
  if (style === "ha") return hassDark;
  return null;
}
