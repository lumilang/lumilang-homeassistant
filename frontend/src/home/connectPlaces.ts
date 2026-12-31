/* Where each value and button of a screen is drawn (HA-145): the engine's own boxes of the preview (its tree()), never a
 * second layout. A node without an id gets one in the preview's copy alone, to be found again among the boxes. */
import type { Json, Obj } from "../compile/py";
import { keysIn } from "../compile/value";
import type { Box } from "../model/layout";

/** Which nodes show a key: `shown` as content, `used` only by what it changes (hidden, a colour, a place). */
interface Uses { shown: Map<string, string[]>; used: Map<string, string[]>; words: Map<string, string>; /** "Pause / Resume": what a text shows in turn. */ turns: Map<string, string>; drawn: Map<string, InShapes>; /** The first words within a node: what a button says while it is hidden. */ inner: Map<string, string>; /** The keys a node or one around it hides by, and the nodes whose tap sets a key: the way to a part not shown yet. */ hides: Map<string, string[]>; sets: Map<string, string[]> }
/** A part of a `shapes` drawing, which the engine draws on the drawing's own node: where in it, in the design's own numbers. */
interface InShapes { on: string; at: [number, number]; anchor: [number, number]; w: Json; h: Json; chars: number }
export interface Tagged { document: Json; uses: Uses }
/** One key's place: its boxes in the renderer's px (none: `hidden`, or read by nothing drawn) and the words nearest to it. */
export interface Place { boxes: Box[]; hidden: boolean; name?: string; /** A part shown only after a tap: what is tapped, whose box stands for it. */ after?: string }

const ASIDE = new Set(["hidden", "class", "classes", "at", "opacity", "color", "disabled", "checked", "transform", "rotate"]);
const isObj = (v: Json | undefined): v is Obj => !!v && typeof v === "object" && !Array.isArray(v);
/** Read as words: letters, no number and no bare unit ("of 190", "h" name nothing). */
const wordy = (s: string) => s.length <= 40 && !/\d/.test(s) && (s.match(/\p{L}/gu)?.length ?? 0) > 2;

/** The document with an id on every node, and which of them show or send what. */
export function tagged(document: Json): Tagged {
  const uses: Uses = { shown: new Map(), used: new Map(), words: new Map(), turns: new Map(), drawn: new Map(), inner: new Map(), hides: new Map(), sets: new Map() };
  let n = 0;
  const add = (to: Map<string, string[]>, key: string, id: string) => { const l = to.get(key) ?? []; if (!l.includes(id)) l.push(id); to.set(key, l); };
  const read = (v: Json, id: string, aside: boolean): Json => {
    if (typeof v === "string") keysIn(v).forEach((k) => add(aside ? uses.used : uses.shown, k, id));
    else if (Array.isArray(v)) return v.map((x) => walk(x, id, aside));
    else if (isObj(v)) {
      if (typeof v.$ === "string") add(aside ? uses.used : uses.shown, v.$, id);
      if (typeof v.emit === "string") add(uses.shown, v.emit, id);
      return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, k === "set" ? x : walk(x, id, aside || ASIDE.has(k))]));
    }
    return v;
  };
  const veils: string[] = [];
  const walk = (v: Json, above: string, aside: boolean): Json => {
    if (!isObj(v) || typeof v.type !== "string" || aside) return read(v, above, aside);
    const id = typeof v.id === "string" ? v.id : `w${n++}_`;
    const by = typeof v.hidden === "string" ? keysIn(v.hidden) : [];
    veils.push(...by);
    if (veils.length) uses.hides.set(id, [...new Set(veils)]);
    if (isObj(v.on)) Object.values(v.on).forEach((a) => isObj(a) && isObj(a.set) && Object.keys(a.set).forEach((k) => add(uses.sets, k, id)));
    if (typeof v.text === "string" && !v.text.includes("{") && wordy(v.text)) uses.words.set(id, v.text.trim());
    const turns = typeof v.text === "string" && v.text.includes("{") ? [...v.text.matchAll(/'([^'{}]+)'/g)].map((m) => m[1].trim()).filter(wordy) : [];
    if (turns.length) uses.turns.set(id, [...new Set(turns)].join(" / "));
    if (v.type === "shapes" && Array.isArray(v.children)) v = { ...v, children: v.children.map((c) => {
      if (!isObj(c)) return c;
      const own = typeof c.id === "string" ? c.id : `w${n++}_`;
      const two = (x: Json | undefined, or: number): [number, number] => (Array.isArray(x) && typeof x[0] === "number" && typeof x[1] === "number" ? [x[0], x[1]] : [or, or]);
      uses.drawn.set(own, { on: id, at: two(c.at, 50), anchor: two(c.anchor, 50), w: c.width ?? null, h: c.height ?? null, chars: typeof c.text === "string" ? Math.max(2, c.text.replace(/\{[^{}]*\}/g, "0000").length) : 0 });
      return { ...c, id: own };
    }) };
    if (v.on && Array.isArray(v.children)) {
      const said = v.children.map((c: Json) => (isObj(c) && typeof c.text === "string" && !c.text.includes("{") && wordy(c.text) ? c.text : "")).find(Boolean);
      if (said) uses.inner.set(id, said);
    }
    const out = { ...Object.fromEntries(Object.entries(v).map(([k, x]) => [k, k === "type" || k === "id" ? x : walk(x, id, ASIDE.has(k))])), id };
    veils.length -= by.length;
    return out;
  };
  if (!isObj(document)) return { document, uses };
  return { document: { ...document, root: walk(document.root ?? null, "", false) }, uses };
}

type Drawn = { name?: string; x: number; y: number; w: number; h: number; hidden?: boolean };

/** How far a word stands from a value; one right of or below it counts double: a caption mostly stands above or before. */
function gap(word: Box, of: Box): number {
  const dx = Math.max(of.x - (word.x + word.w), word.x - (of.x + of.w), 0), dy = Math.max(of.y - (word.y + word.h), word.y - (of.y + of.h), 0);
  return Math.hypot(dx, dy) * (word.x >= of.x + of.w || word.y >= of.y + of.h ? 2 : 1);
}

/** Each key's place among a frame's laid-out nodes. `w` × `h`: the glass in the same px. */
export function placesOf(uses: Uses, tree: Drawn[], keys: string[], w: number, h: number, density = 1): Map<string, Place> {
  const byId = new Map<string, Box[]>();
  for (const n of tree) {
    if (!n.name || n.hidden || n.w < 1 || n.h < 1) continue;
    const x = Math.max(0, n.x), y = Math.max(0, n.y), box = { x, y, w: Math.min(w, n.x + n.w) - x, h: Math.min(h, n.y + n.h) - y };
    if (box.w >= 1 && box.h >= 1) byId.set(n.name, [...(byId.get(n.name) ?? []), box]);
  }
  // A drawing's parts stand where the design says in percent of the box the engine gave the drawing.
  const px = (v: Json, of: number) => (typeof v === "number" ? v * density : typeof v === "string" && /^[\d.]+%$/.test(v) ? (parseFloat(v) / 100) * of : 0);
  const whole = new Map(tree.filter((n) => n.name && !n.hidden).map((n) => [n.name!, n]));
  for (const [id, d] of uses.drawn) {
    const on = whole.get(d.on);
    if (!on || whole.has(id)) continue;
    const line = 20 * density, W = d.chars ? d.chars * (uses.words.has(id) ? 0.4 : 0.55) * line : px(d.w, on.w), H = d.chars ? line : px(d.h, on.h);
    if (W && H) byId.set(id, [{ x: on.x + (d.at[0] / 100) * on.w - (d.anchor[0] / 100) * W, y: on.y + (d.at[1] / 100) * on.h - (d.anchor[1] / 100) * H, w: W, h: H }]);
  }
  const captions = [...uses.words].flatMap(([id, text]) => (byId.get(id) ?? []).map((box) => ({ text, box })));
  const near = (box: Box) => {
    const best = captions.map((c) => ({ ...c, d: gap(c.box, box) })).sort((a, b) => a.d - b.d)[0];
    return best && best.d <= Math.min(w, h) * 0.12 ? best : undefined;
  };
  /** Boxes that touch or nearly do, as one: a ring, its number and its caption are one part of the screen. */
  const joined = (boxes: Box[]): Box[] => {
    const out: Box[] = [];
    for (let b of boxes) {
      for (let i = 0; i < out.length; i++) {
        const o = out[i], reach = Math.min(w, h) * 0.035;
        if (b.x > o.x + o.w + reach || o.x > b.x + b.w + reach || b.y > o.y + o.h + reach || o.y > b.y + b.h + reach) continue;
        const x = Math.min(b.x, o.x), y = Math.min(b.y, o.y);
        b = { x, y, w: Math.max(b.x + b.w, o.x + o.w) - x, h: Math.max(b.y + b.h, o.y + o.h) - y };
        out.splice(i, 1); i = -1;
      }
      out.push(b);
    }
    return out;
  };
  const inside = (box: Box) => [...uses.words, ...uses.turns].find(([id]) => (byId.get(id) ?? []).some((b) => b.x >= box.x && b.y >= box.y && b.x + b.w <= box.x + box.w && b.y + b.h <= box.y + box.h))?.[1];
  return new Map(keys.map((key) => {
    // A key inside a component is `<instance>.<name>`: the instance's node stands for it.
    const ids = uses.shown.get(key) ?? uses.used.get(key) ?? (key.includes(".") ? [key.split(".")[0]] : []);
    const boxes = ids.flatMap((id) => byId.get(id) ?? []);
    if (ids.length && !boxes.length) {
      // Not shown now: the button whose tap shows it stands for it ("Stop" for "Yes, stop").
      const veil = new Set(ids.flatMap((id) => uses.hides.get(id) ?? []));
      const way = [...veil].flatMap((k) => uses.sets.get(k) ?? []).find((id) => !ids.includes(id) && byId.has(id));
      const box = way ? byId.get(way)![0] : undefined;
      return [key, { boxes: box ? [box] : [], hidden: true, name: ids.map((id) => uses.inner.get(id)).find(Boolean), after: way && box && (uses.inner.get(way) ?? inside(box)) }];
    }
    const small = [...boxes].sort((a, b) => a.w * a.h - b.w * b.h)[0]; // the number itself, not the ring around it
    const within = small && small.w > small.h * 1.5 ? inside(small) : undefined, by = small && !within ? near(small) : undefined;
    return [key, { boxes: joined(by ? [...boxes, by.box] : boxes), hidden: !!ids.length && !boxes.length, name: within ?? by?.text }];
  }));
}

/** The keys as a person reads the screen: from the top, left to right within a line; what is not drawn comes last. */
export function inOrder(keys: string[], places: Map<string, Place>, h: number): string[] {
  const at = (key: string) => {
    const b = places.get(key)?.boxes[0];
    return b ? Math.round((b.y + b.h / 2) / (h * 0.08)) * 1e5 + b.x : Infinity;
  };
  return keys.map((k, i) => [k, at(k), i] as const).sort((a, b) => (a[1] === b[1] ? a[2] - b[2] : a[1] - b[1])).map(([k]) => k);
}
