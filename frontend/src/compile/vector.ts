/* vector_icons.py: a compiled document's `mdi:` images as outlines where the panel's 24 px bitmap is no match. Held to
 * it by the parity job. An outline this editor was not sent is the integration's to compile. @req HA-280 */
import { D } from "./data";
import { NoOutline } from "./icons";
import { get, has, type Json, type Obj } from "./py";

const V = D.vector, NATIVE: number = V.NATIVE;
const SUBSET = new Set<string>(D.icons.MDI_SUBSET), PLACE = new Set<string>(V.PLACE), PAINT = new Set<string>(V.PAINT), TAKEN = new Set<string>(V.TAKEN), BACK = new Set<string>(V.BACK);
const NAMED = /^mdi:([a-z0-9-]+)$/;

const cost = (d: string): number => 430 + Math.floor((7 * d.length) / 5);
const nearest = (name: string): string | undefined => (SUBSET.has(name) ? name : get(D.icons.MDI_NEAR, name));

function side(v: Json, dpi: number): number | null {
  if (typeof v === "number") return v;
  const m = typeof v === "string" ? /^(\d+(?:\.\d+)?)mm$/.exec(v) : null;
  return m ? Math.trunc((parseFloat(m[1]) * dpi) / 25.4 + 0.5) : null;
}
const quoted = (s: string): string => "'" + s.replace(/\\/g, "\\\\").replace(/'/g, "\\'").replace(/\{/g, "\\{") + "'";
const quotedNames = (s: string): string[] => [...s.matchAll(/'((?:\\.|[^'\\])*)'/g)].map((m) => m[1]);
const operand = (v: Json): string =>
  v && typeof v === "object" ? String(v.param) : typeof v === "string" && v[0] === "{" && v.at(-1) === "}" ? `(${v.slice(1, -1)})` : quoted(String(v));
function condition(state: Json): string {
  if (state && typeof state === "object") return String(state.param);
  const text = String(state), inner = text[0] === "{" && text.at(-1) === "}" ? text.slice(1, -1) : text;
  return /^[A-Za-z_./][A-Za-z0-9_.]*$/.test(inner) ? inner : `(${inner})`;
}
const entries = (v: Json): Obj[] => (Array.isArray(v) ? v.filter((e) => e && typeof e === "object" && !Array.isArray(e)) : []);
const isObj = (v: Json): v is Obj => !!v && typeof v === "object" && !Array.isArray(v);

function iconParam(root: Json): [string, Obj] | null {
  const images: Obj[] = [], reads: string[] = [];
  const look = (v: Json): void => {
    if (Array.isArray(v)) return v.forEach(look);
    if (!isObj(v)) return;
    if (v.type === "image" && isObj(v.src) && has(v.src, "param")) images.push(v);
    if (Object.keys(v).length === 1 && typeof v.param === "string") reads.push(v.param);
    Object.values(v).forEach(look);
  };
  look(root);
  if (images.length !== 1) return null;
  const p = images[0].src.param as string;
  return reads.filter((r) => r === p).length === 1 ? [p, images[0]] : null;
}
const swap = (v: Json, old: Obj, now: Obj): Json =>
  v === old ? now : Array.isArray(v) ? v.map((x) => swap(x, old, now)) : isObj(v) ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, swap(x, old, now)])) : v;
function count(v: Json, kinds: string[]): number {
  if (Array.isArray(v)) return v.reduce((s: number, x) => s + count(x, kinds), 0);
  if (!isObj(v)) return 0;
  const own = Object.values(v).reduce((s: number, x) => s + count(x, kinds), 0);
  return own * (v.type === "repeat" && Number.isInteger(v.count) ? v.count : 1) + (kinds.includes(v.type) ? 1 : 0);
}
function types(v: Json, out = new Set<string>()): Set<string> {
  if (Array.isArray(v)) v.forEach((x) => types(x, out));
  else if (isObj(v)) {
    if (typeof v.type === "string") out.add(v.type);
    Object.values(v).forEach((x) => types(x, out));
  }
  return out;
}

/** `doc` with its icons as the panel draws them best: `many`, a panel of over 100 widgets; `near`, the built-in for a
 * name that gets no outline. */
export function draw(doc: Obj, outlines: Record<string, string>, dpi: number, many: boolean, near: Record<string, string>): Obj {
  if (!JSON.stringify(doc).includes("mdi:")) return doc;
  if (Object.values(doc.components || {}).some((c) => !isObj(c) || !has(c, "root"))) return doc; // the panel refuses it
  let left: number = many ? V.HEAP_MANY : V.HEAP_FEW, times = 1;
  let classes: Obj = doc.classes || {};
  const comps: Obj = doc.components || {}, made: Obj = {};
  const twins: Record<string, string> = Object.fromEntries(Object.keys(comps).map((n, k) => [n, `own_icon_${k}`]));
  const params = new Map<string, [string, Obj]>();
  for (const [n, c] of Object.entries(comps)) { const p = iconParam((c as Obj).root); if (p) params.set(n, p); }

  const take = (name: string): string | null => {
    if (!has(outlines, name)) throw new NoOutline(name);
    const price = times * cost(outlines[name]);
    if (price > left) return null;
    left -= price;
    return outlines[name];
  };
  const builtin = (name: string): string | undefined => get(near, name) || nearest(name);
  const wanted = (name: string, image: Obj): boolean => {
    if (!SUBSET.has(name)) return true;
    if (image.fit === "none") return false;
    const [w, h] = ["width", "height"].map((k) => side(get(image, k, NATIVE), dpi));
    if (w === null || h === null) return true;
    return image.fit === "fill" ? w !== NATIVE || h !== NATIVE : Math.min(w, h) !== NATIVE;
  };
  const group = (node: Obj, d: Json): Obj | null => {
    const style: Obj = isObj(node.style) ? node.style : {};
    const width = get(node, "width", NATIVE), height = get(node, "height", NATIVE);
    if ((node.fit === "cover" && width !== height) || Object.keys(node).some((k) => !TAKEN.has(k)) || Object.keys(style).some((k) => !["tint", "opacity", "while"].includes(k) && !PLACE.has(k) && !BACK.has(k))) return null;
    const refs: Json[] = Array.isArray(node.class) ? node.class : node.class ? [node.class] : [];
    if (refs.some((r) => typeof r !== "string")) return null;
    const worn = refs.flatMap((r: string) => (r.includes("{") ? quotedNames(r) : [r])).filter(Boolean);
    const picked = refs.some((r: string) => r.includes("{"));
    const cls = (c: string): Obj => get(classes, c) || {};
    if (worn.some((c) => Object.keys(cls(c)).some((k) => !PAINT.has(k) && !BACK.has(k) && k !== "opacity" && (picked || !["width", "height"].includes(k))))) return null;
    if (refs.length && !worn.some((c) => has(classes, c))) return null;
    if (Object.values(node.when || {}).some((w) => isObj(w) && (has(w, "width") || has(w, "height")))) return null;
    let fill: Json = has(node, "tint") ? node.tint : get(style, "tint", null);
    if (fill === null && !worn.some((c) => has(cls(c), "tint"))) fill = "fg";
    if ([style.while ?? [], node.while ?? []].some((w) => !Array.isArray(w))) return null;
    const moves: Obj[] = [];
    for (const e of [...entries(style.while), ...entries(node.while)]) {
      let state = e.state;
      if (has(e, "opacity")) return null;
      if (has(e, "scale")) moves.push(Object.fromEntries(Object.entries(e).filter(([k]) => !["tint", "rotate"].includes(k))));
      if (state === "checked") state = node.checked;
      if (has(e, "tint")) {
        if (state === undefined || state === null || Array.isArray(state) || ["pressed", "focused", "disabled", "dragging"].includes(state) || fill === null) return null;
        fill = `{${condition(state)} ? ${operand(e.tint)} : ${operand(fill)}}`;
      }
    }
    // A pick between written colours is painted by classes: only a drawing has one, and those are the integration's.
    if (typeof fill === "string" && fill[0] === "{" && fill.includes("? '")) throw new NoOutline(fill);
    const out: Obj = { type: "shapes" };
    for (const [k, x] of Object.entries(node)) if (PLACE.has(k) || BACK.has(k)) out[k] = x;
    const backed = worn.some((c) => Object.keys(cls(c)).some((k) => BACK.has(k)));
    if (backed) out.class = node.class;
    out.width = width;
    out.height = height;
    if (moves.length) out.style = { while: moves };
    const placed = Object.fromEntries(Object.entries(style).filter(([k]) => PLACE.has(k) || BACK.has(k)));
    if (Object.keys(placed).length) out.style = { ...placed, ...(out.style || {}) };
    let box: Obj = {};
    const shared = typeof width === "string" && (width === "fill" || width.endsWith("%"));
    if ((width !== height || shared) && node.fit !== "fill") {
      const w = side(width, dpi), h = side(height, dpi);
      if (w !== null && h !== null) box = { width: Math.trunc(Math.min(w, h)), height: Math.trunc(Math.min(w, h)) };
      else {
        out.binding = { side: "{min(w, h)}" };
        box = { width: "{side}", height: "{side}" };
      }
    }
    const paint: Obj = fill === null ? {} : { "fill-color": fill };
    for (const own of [node, style]) if (has(own, "opacity")) paint.opacity = own.opacity;
    if (has(paint, "opacity") && (backed || [...Object.keys(node), ...Object.keys(style)].some((k) => BACK.has(k)))) out.style = { ...(out.style || {}), opacity: paint.opacity };
    const dims = worn.some((c) => has(cls(c), "opacity"));
    const look: Obj = worn.length && (fill === null || dims) ? { class: node.class } : {};
    if (has(look, "class") && !Object.keys(box).length && worn.some((c) => has(cls(c), "width") || has(cls(c), "height"))) box = { width, height };
    if (fill === null) for (const c of worn) if (has(cls(c), "tint")) classes[c] = { ...classes[c], "fill-color": classes[c].tint };
    out.children = [{ type: "path", ...box, view: V.VIEW, ...look, ...(Object.keys(paint).length ? { style: paint } : {}), d }];
    return out;
  };
  const sized = (node: Obj): Obj => {
    const refs: Json[] = Array.isArray(node.class) ? node.class : node.class ? [node.class] : [];
    if (refs.some((r) => typeof r !== "string" || r.includes("{"))) return node;
    const stated: Obj = {};
    for (const r of refs) for (const k of ["width", "height"]) if (has(get(classes, r) || {}, k)) stated[k] = classes[r][k];
    const missing = Object.entries(stated).filter(([k]) => !has(node, k));
    return missing.length ? { ...node, ...Object.fromEntries(missing) } : node;
  };
  const image = (node: Obj, listed: boolean): Obj => {
    const src = isObj(node.src) && typeof node.src.$ === "string" ? `{${node.src.$}}` : node.src;
    if (typeof src !== "string") return node;
    const m = NAMED.exec(src);
    if (!m) {
      if (/'mdi:/.test(src)) throw new NoOutline(src); // only a drawing picks between names, and those are the integration's
      return node;
    }
    if (!wanted(m[1], node)) return node;
    const g = listed ? null : group(node, "");
    const d = g && take(m[1]);
    if (g && d) {
      g.children[0].d = d;
      return g;
    }
    const other = builtin(m[1]);
    if (!other) throw new NoOutline(m[1]);
    return { ...node, src: `mdi:${other}` };
  };
  const walk = (v: Json, listed = false): Json => {
    if (Array.isArray(v)) return v.map((x) => walk(x, listed));
    if (!isObj(v)) return v;
    if (v.type === "image") {
      let own = sized(v), kept = v;
      if (typeof v.src === "string" && v.src !== v.src.toLowerCase() && NAMED.test(v.src.toLowerCase())) own = kept = { ...own, src: v.src.toLowerCase() };
      const out = image(own, listed);
      return out === own ? kept : out;
    }
    const within = listed || has(v, "each") || v.type === "shapes", most = times;
    if (v.type === "repeat" && Number.isInteger(v.count)) times *= Math.max(1, v.count);
    const out: Obj = {};
    for (const [k, x] of Object.entries(v)) out[k] = walk(x, within);
    times = most;
    const icon = typeof v.type === "string" ? params.get(v.type) : undefined;
    if (!icon) return out;
    const [param, picture] = icon;
    const m = typeof out[param] === "string" ? NAMED.exec(out[param]) : null;
    if (!m || !wanted(m[1], picture)) return out;
    const g = group(picture, { param });
    const d = g && take(m[1]);
    if (!g || !d) return { ...out, [param]: `mdi:${builtin(m[1]) || "information-outline"}` };
    if (!has(made, v.type)) made[v.type] = { ...comps[v.type], root: swap(comps[v.type].root, picture, g) };
    return { ...out, type: twins[v.type], [param]: d };
  };
  const out: Obj = {};
  for (const [k, v] of Object.entries(doc)) out[k] = k === "root" || k === "layers" ? walk(v) : v;
  if (Object.keys(comps).length) {
    const own: Obj = {};
    for (const [n, c] of Object.entries(comps)) {
      times = count([out.root, out.layers], [n, twins[n]]);
      const outer = classes, inner: Obj = (c as Obj).classes || {};
      classes = { ...outer, ...inner };
      own[n] = { ...(c as Obj), root: walk((c as Obj).root) };
      for (const [k, x] of Object.entries(classes)) (has(inner, k) ? inner : outer)[k] = x;
      classes = outer;
    }
    const used = types([out.root, out.layers, Object.values(own).map((c: any) => c.root)]);
    out.components = { ...Object.fromEntries(Object.entries(own).filter(([n]) => !has(made, n) || used.has(n))), ...Object.fromEntries(Object.entries(made).map(([n, c]) => [twins[n], c])) };
  }
  return out;
}
