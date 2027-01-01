/* theme.py: the names of the looks, and a document in a theme's colours. */
import { D } from "./data";
import { get, type Json, type Obj } from "./py";

/** A custom theme's look (theme.py `CUSTOM`): `custom:<id>`. */
export const CUSTOM = "custom:";
export const lookOf = (id: string) => CUSTOM + id;
export const idOf = (look: string | undefined): string | null => (look?.startsWith(CUSTOM) ? look.slice(CUSTOM.length) : null);

const tints: Obj = { ...Object.fromEntries((D.looks.TINTED as string[]).map((t) => [`${t}_tint`, "surface-3"])), accent_tint: "accent-container", shade: "accent", shade_tint: "accent-container" };

/** A panel-look document (tokens) with every token as `colors`: a custom theme on a renderer that takes no
 * dn/lumilang/theme, as the integration sends it one (theme.py `palette`). */
export function wear(doc: Obj, colors: Record<string, string>): Obj {
  const colours: Obj = { ...Object.fromEntries(Object.entries(tints).map(([k, v]) => [k, get(colors, v, v)])), ...colors };
  const walk = (v: Json): Json => {
    if (Array.isArray(v)) return v.map(walk);
    if (!v || typeof v !== "object") return v;
    return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, (k.endsWith("color") || k === "tint" || k === "tone") && typeof x === "string" ? named(x, colours) : walk(x)]));
  };
  return walk(doc);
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
