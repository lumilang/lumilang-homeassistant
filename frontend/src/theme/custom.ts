/* A custom theme as the editor builds it: lumilang-theme (vendored, the one implementation of the panel's colour
 * derivation) answers what the panel will show, which colours it will move and why, and the message that puts the
 * theme on a panel. The integration stores that message and checks it against the panel's contract (themes.py). */
import type { CustomTheme, Panel, ThemeInput, ThemeMessage } from "../api/types";
import type { Key, T } from "../i18n";
import { DEFAULT, DIRECTIONS, MODES, TOKENS, checkOverrides, derive, randomSeed, randomTheme } from "../vendor/lumilang-theme/theme.js";
import pinned from "../../../custom_components/lumilang/lumilang_theme.json";

export { DIRECTIONS, MODES, TOKENS };
export { CUSTOM, idOf, lookOf } from "../compile/looks";
export type Mode = "dark" | "light" | "night";
/** A theme is worn in one mode, or as a dark and a light variant following Home Assistant's mode. */
export type Kind = Mode | "pair";
/** The lumilang-theme every message is derived with (scripts/lumilang_theme.py): a theme derived with another is stale. */
export const PIN: string = pinned.pin;

/** A variant as it is edited: a seed, a direction and colour overrides (a panel's own tokens among them). */
export interface VariantDraft { seed: string; direction: string; overrides: Record<string, string> }
export type Draft = VariantDraft & { mode: Mode };

/** A token's floor the override misses: the other token it is graded against (or none: a rule of its own). */
export interface Miss { other: string | null; kind: "contrast" | "apart" | "legible"; lc?: number; floor?: number }

export interface Graded {
  /** Every lumilang-theme token the panel shows; null when no colour can be placed (`error`). */
  tokens: Record<string, string> | null;
  error?: { token: string; other: string | null; ownColours: boolean };
  /** Each override the panel moves: what it shows instead, and the floor it missed. */
  moved: Record<string, { shown: string; miss: Miss | null }>;
  /** What is sent to a panel (lumilang-theme's toThemeMessage, from this derive, with a panel's own tokens as given);
   * null when the theme can't be derived. */
  message: ThemeMessage | null;
}

/** A token lumilang-theme knows: graded for contrast; any other is the panel's own, a plain colour. */
export const isToken = (k: string) => (TOKENS as readonly string[]).includes(k);
/** The overrides lumilang-theme grades, and a panel's own tokens, which it does not know. */
function split(overrides: Record<string, string>): [Record<string, string>, Record<string, string>] {
  const own: Record<string, string> = {}, extra: Record<string, string> = {};
  for (const [k, v] of Object.entries(overrides)) (isToken(k) ? own : extra)[k] = v;
  return [own, extra];
}

/** `a/b`, `a->b`, `a!=b`: the token in the label that isn't `token`. */
function otherOf(label: string, token: string): string | null {
  return label.split(/\/|->|!=/).find((p) => p !== token && isToken(p)) ?? null;
}

/** What the panel will show for a theme, what it moves and why, and the message: cheap enough for every input event. */
export function grade(d: Draft): Graded {
  const [own, extra] = split(d.overrides);
  const r = derive({ ...d, overrides: own });
  if (!r.tokens) {
    const e = r.error!;
    const ownColours = Object.keys(own).length > 0 && d.mode !== "night" && !!derive({ ...d, overrides: {} }).tokens;
    return { tokens: null, error: { token: e.token, other: otherOf(e.constraint, e.token), ownColours }, moved: {}, message: null };
  }
  const moved: Graded["moved"] = {};
  if (d.mode !== "night") {
    for (const [k, c] of Object.entries(checkOverrides(d, r.tokens, own))) {
      if (c.ok) continue;
      const f = c.floors.find((x) => !x.ok);
      const kind = !f ? "contrast" : f.lc != null ? "contrast" : f.pair.includes("/") ? "legible" : "apart";
      const miss: Miss | null = f ? { other: otherOf(f.pair, k), kind, lc: f.lc != null ? Math.round(Math.abs(f.lc)) : undefined, floor: f.floor[0] } : null;
      moved[k] = { shown: r.walked[k]?.[1] ?? r.tokens[k], miss };
    }
  }
  // toThemeMessage() would derive again: its message is these tokens (none at night, which ignores colours).
  const message = { seed: d.seed.toLowerCase(), mode: d.mode, ...(d.mode === "night" ? {} : { colors: { ...r.tokens, ...extra } }) };
  return { tokens: r.tokens, moved, message };
}

/** The modes a kind of theme has variants in. */
export const modesOf = (kind: Kind): Mode[] => (kind === "pair" ? ["dark", "light"] : [kind]);
export const kindOf = (variants: Partial<Record<Mode, unknown>>): Kind => (variants.dark && variants.light ? "pair" : (Object.keys(variants)[0] as Mode));

/** Every variant derived for saving (`themes/create|update`), or null when one can't be made. */
export function derived(variants: Partial<Record<Mode, VariantDraft>>): ThemeInput["variants"] | null {
  const out: ThemeInput["variants"] = {};
  for (const [m, v] of Object.entries(variants) as [Mode, VariantDraft][]) {
    const g = grade({ ...v, mode: m });
    if (!g.message || !g.tokens) return null;
    out[m] = { seed: v.seed.toLowerCase(), direction: v.direction, overrides: v.overrides, message: g.message, shown: g.tokens };
  }
  return out;
}

/** A theme derived with another lumilang-theme than this editor's (or a YAML one not derived yet), derived again: what
 * `themes/update` (rederived) or `themes/derive` takes; null when it is current, or no longer derives. */
export function rederive(x: CustomTheme): ThemeInput["variants"] | null {
  if (x.pin === PIN) return null;
  const drafts = Object.fromEntries(Object.entries(x.variants).map(([m, v]) => [m, { seed: v!.seed, direction: v!.direction ?? DEFAULT.direction, overrides: v!.overrides }]));
  return derived(drafts);
}

/** The colour tokens a panel defines (its own contract, or lumilang-theme's when it names none). */
export const tokensOf = (panel?: Pick<Panel, "theme_tokens"> | null): string[] => panel?.theme_tokens?.length ? panel.theme_tokens : [...TOKENS];

/** A token's name, in words; a panel's own token by its name. */
export const tokenName = (t: T, token: string) => {
  const key = `theme.token.${token}` as Key;
  const name = t(key);
  return name || token;
};

/** Why a theme can't be made, in plain words, with what to do. */
export function errorText(t: T, e: NonNullable<Graded["error"]>): string {
  const vars = { token: tokenName(t, e.token), other: e.other ? tokenName(t, e.other) : "" };
  if (e.ownColours) return t(e.other ? "theme.error.own" : "theme.error.own_alone", vars);
  return t(e.other ? "theme.error.seed" : "theme.error.seed_alone", vars);
}

/** Why the panel moves an override, and to what, in plain words. */
export function movedText(t: T, token: string, given: string, m: Graded["moved"][string]): string {
  const vars = { token: tokenName(t, token), given, shown: m.shown, other: m.miss?.other ? tokenName(t, m.miss.other) : "",
    lc: String(m.miss?.lc ?? ""), floor: String(m.miss?.floor ?? "") };
  if (m.miss?.kind === "contrast" && m.miss.other) return t("theme.moved.contrast", vars);
  if (m.miss?.kind === "apart" && m.miss.other) return t("theme.moved.apart", vars);
  if (m.miss?.kind === "legible") return t("theme.moved.legible", vars);
  return t("theme.moved.other", vars);
}

/** A theme anybody gets a good one from: a random colour in a random direction, for each of `kind`'s modes (a pair:
 * one colour and direction, which derive in both). */
export function randomVariants(kind: Kind): Partial<Record<Mode, VariantDraft>> {
  for (;;) {
    const { seed, direction } = randomTheme({ mode: modesOf(kind)[0] });
    if (modesOf(kind).every((mode) => derive({ seed, direction, mode }).tokens)) {
      return Object.fromEntries(modesOf(kind).map((m) => [m, { seed, direction, overrides: {} }]));
    }
  }
}

/** Only the colour changes; the direction and the overrides stay. Drawn again until it derives. */
export function randomSeedFor(d: Draft): string {
  for (;;) {
    const seed = randomSeed();
    if (derive({ ...d, seed, overrides: split(d.overrides)[0] }).tokens) return seed;
  }
}

/** A new theme's starting point: the panel's own default. */
export const fresh = (): VariantDraft => ({ seed: DEFAULT.seed, direction: DEFAULT.direction, overrides: {} });
export const DEFAULT_MODE = DEFAULT.mode as Mode;

/** themes.py `message`: a variant's message, or for a YAML theme not derived yet its seed, mode and overrides. */
function messageOf(m: Mode, v: NonNullable<CustomTheme["variants"][Mode]>): ThemeMessage {
  if (v.message) return v.message;
  return { seed: v.seed, mode: m, ...(Object.keys(v.overrides).length && m !== "night" ? { colors: v.overrides } : {}) };
}

/** themes.py `by_mode`: every theme's message and shown colours by mode, by id (designs/compiler's `themes.custom`). */
export function byMode(themes: CustomTheme[]): Record<string, Record<string, { message: ThemeMessage; shown: ThemeMessage; variant: VariantDraft }>> {
  return Object.fromEntries(themes.map((x) => [x.id, Object.fromEntries(Object.entries(x.variants).map(([m, v]) => {
    const message = messageOf(m as Mode, v!);
    const variant = { seed: v!.seed, direction: v!.direction ?? "", overrides: v!.overrides };
    return [m, { message, shown: v!.shown ? { ...message, colors: v!.shown } : message, variant }];
  }))]));
}

/** A theme the editor's glass can wear light or dark. */
export const paired = (x?: CustomTheme) => !!x?.variants.dark && !!x.variants.light;
