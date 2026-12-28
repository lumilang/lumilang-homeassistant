/* styles.py: a design's look (Standard, Material, Glass) over the compiled document, and what its colours derive from.
 * The patches, the compiler's own classes as patched and the backdrop are the Python module's tables (data.json); only
 * the pass is ported. frontend/test/parity.check.ts holds it to the integration's output. @req HA-1 */
import { D } from "./data";
import type { Json, Obj } from "./py";

const S = (D as unknown as { styles: Obj }).styles;
export const STANDARD: string = S.STANDARD;
export const GLASS: string = S.GLASS;
export const SOFT_CAP: string = S.SOFT_CAP;
export const STYLES: string[] = S.STYLES;
export const BACKDROP_NODES: number = S.BACKDROP_NODES;
const WEIGHT: Record<string, number> = S.WEIGHT;

/** The theme direction a look wears (Material: enamel, Glass: lumen); null for Standard, which wears the theme's own. */
export const directionOf = (style: string | null | undefined): string | null => S.DIRECTIONS[style || STANDARD] ?? null;

/** styles.py `styled_key`: what a look's colours derive from. Python's json.dumps with sorted overrides, compact. */
export function styledKey(direction: string, seed: string, mode: string, overrides: Record<string, string> = {}): string {
  const sorted: Record<string, string> = {};
  for (const k of Object.keys(overrides).sort()) sorted[k] = overrides[k];
  return JSON.stringify([direction, seed.toLowerCase(), mode, sorted]);
}

const variant = (style: string, mode: string) => (style === GLASS ? `glass_${mode === "light" ? "light" : "dark"}` : style);

/** tiles.py `_entries`: `states` as `while` entries, lightest first; only `pressed` eases. */
function entries(states: Obj): Obj[] {
  return Object.entries(states)
    .filter(([n, b]) => n in WEIGHT && b && typeof b === "object" && Object.keys(b).length)
    .map(([n, b]) => ({ state: n, ...(b as Obj), ...(n === "pressed" ? {} : { duration: 0 }) }))
    .sort((a, b) => WEIGHT[a.state] - WEIGHT[b.state]);
}

/** styles.py `patch_class`. */
function patchClass(body: Obj, patch: Obj, asWhile: boolean): Obj {
  const { states, ...plain } = patch;
  const out: Obj = { ...body, ...plain };
  if (!states) return out;
  if (asWhile) {
    const list: Obj[] = (out.while || []).map((e: Obj) => ({ ...e }));
    const by = new Map<string, Obj>();
    for (const e of list) if ("state" in e) by.set(e.state, e);
    for (const look of entries(states)) {
      const had = by.get(look.state);
      if (had) for (const [k, v] of Object.entries(look)) { if (k !== "duration") had[k] = v; }
      else list.push(look);
    }
    const stated = list.filter((e) => "state" in e).sort((a, b) => WEIGHT[a.state] - WEIGHT[b.state]);
    return { ...out, while: [...stated, ...list.filter((e) => !("state" in e))] };
  }
  const own: Obj = out.states || {};
  const merged: Obj = { ...own };
  for (const [s, v] of Object.entries(states as Obj)) merged[s] = { ...(own[s] || {}), ...v };
  return { ...out, states: merged };
}

const namesOf = (cls: Json): string[] => (typeof cls === "string" ? [cls] : Array.isArray(cls) ? cls.filter((c): c is string => typeof c === "string") : []);

function litText(node: Json, checked: Json, names: string[]): Json {
  if (Array.isArray(node)) return node.map((x) => litText(x, checked, names));
  if (!node || typeof node !== "object") return node;
  const out: Obj = {};
  for (const [k, v] of Object.entries(node)) out[k] = k === "children" ? litText(v, checked, names) : v;
  if (node.type === "label" && namesOf(node.class).some((c) => names.includes(c)) && !("checked" in node)) out.checked = checked;
  return out;
}

/** styles.py `_mirror_lit`: a lit tile passes `checked` to its text; a library tile is lit where its icon is. */
function mirrorLit(node: Json): Json {
  if (Array.isArray(node)) return node.map(mirrorLit);
  if (!node || typeof node !== "object") return node;
  const out: Obj = {};
  for (const [k, v] of Object.entries(node)) out[k] = mirrorLit(v);
  if (node.class === "tile" && "checked" in node) out.children = litText(out.children || [], node.checked, ["name", "state", "big"]);
  else if (node.class === "ha_tile" && !("checked" in node)) {
    const ico = (node.children || []).find((c: Json) => c && typeof c === "object" && !Array.isArray(c) && (c as Obj).class === "ha_ico") as Obj | undefined;
    if (ico && "checked" in ico) {
      out.checked = ico.checked;
      out.children = litText(out.children || [], ico.checked, ["ha_name", "ha_note"]);
    }
  }
  return out;
}

/** styles.py `restyle`: each inline style a rule matches, patched by it. */
export function restyle(node: Json, rules: [Obj, Obj][]): Json {
  if (Array.isArray(node)) return node.map((x) => restyle(x, rules));
  if (!node || typeof node !== "object") return node;
  const out: Obj = {};
  for (const [k, v] of Object.entries(node)) out[k] = restyle(v, rules);
  const style = node.style;
  if (style && typeof style === "object" && !Array.isArray(style)) {
    for (const [match, patch] of rules) {
      if (Object.entries(match).every(([k, v]) => style[k] === v)) { out.style = { ...style, ...patch }; break; }
    }
  }
  return out;
}

const clone = <V>(v: V): V => JSON.parse(JSON.stringify(v));

/** styles.py `apply`: `doc` in `style`, `mode` the theme's; `asWhile`, the panel takes `while`; `flat` (e-paper): no backdrop, no gradient; `soft`: Glass's glows as soft lights. Standard is `doc`. */
export function apply(doc: Obj, style: string | null | undefined, mode: string, asWhile: boolean, flat = false, soft = false): Obj {
  style = style || STANDARD;
  if (style === STANDARD) return doc;
  const look = S.LOOKS[variant(style, mode)];
  doc = clone(doc);
  const classes: Obj = doc.classes;
  const mine: Obj = look.own[asWhile ? "while" : "states"];
  for (const [name, patch] of Object.entries(look.patches as Obj)) {
    if (name in mine) classes[name] = clone(mine[name]);
    else if (name in classes) classes[name] = patchClass(classes[name], patch, asWhile || "while" in classes[name]);
  }
  const rules = look.inline as [Obj, Obj][];
  doc.root = restyle(mirrorLit(doc.root), rules);
  if ("layers" in doc) doc.layers = restyle(mirrorLit(doc.layers), rules);
  if ("components" in doc) {
    const comps: Obj = {};
    for (const [n, c] of Object.entries(doc.components as Obj)) comps[n] = restyle(mirrorLit(c), rules);
    doc.components = comps;
  }
  if (flat) {
    for (const body of Object.values(classes) as Obj[]) { delete body["gradient-to"]; delete body["gradient-direction"]; }
  } else if (style === GLASS) {
    const { style: _bg, ...rest } = doc.root as Obj;
    const root = { ...rest, width: "100%", height: "100%", at: [50, 50] };
    doc.root = { type: "box", width: "fill", height: "fill", padding: 0, children: [clone(soft ? look.soft_backdrop : look.backdrop), root] };
    Object.assign(classes, clone(soft ? S.SOFT_WALL_CLASSES : S.WALL_CLASSES));
    if (!soft) doc.components = { ...(doc.components || {}), [S.GLOW_COMPONENT]: clone(S.GLOW_DEF) };
  }
  return doc;
}
