/* Where each value and button of a screen is drawn (HA-145): the engine's own boxes of the preview (its tree()), never a
 * second layout. A node without an id gets one in the preview's copy alone, to be found again among the boxes. */
import type { Json, Obj } from "../compile/py";
import { keysIn } from "../compile/value";
import type { Box } from "../model/layout";

/** Which nodes show a key: `shown` as content, `used` only by what it changes (hidden, a colour, a place). */
interface Uses { shown: Map<string, string[]>; used: Map<string, string[]>; words: Map<string, string>; /** "Pause / Resume": what a text shows in turn. */ turns: Map<string, string>; drawn: Map<string, InShapes>; /** The first words within a node: what a button says while it is hidden. */ inner: Map<string, string>; /** The keys a node or one around it hides by, and the nodes whose tap sets a key: the way to a part not shown yet. */ hides: Map<string, string[]>; /** The same as written, for what would show it. */ veils: Map<string, string[]>; sets: Map<string, string[]>; /** Nodes a press acts on, and all within: their words name the button, never a value beside it. */ taps: Set<string>; /** The popup (layer) a node is in, by its number from 1; none on the screen itself. */ layer: Map<string, number>; /** The containers around a node, the inner first, and the first words each holds. */ kin: Map<string, string[]>; heads: Map<string, string[]>; /** Which of several rows alike it stands in, from 1. */ rows: Map<string, number>; /** Nodes in the order they are written. */ seq: Map<string, number>; /** The words written right before a value in its own text, and which value of that text it is. */ said: Map<string, { word: string; nth: number }>; /** What a tap on a node sets, `<id> <key>`. */ puts: Map<string, Json>; /** What a caption-less text stands beside. */ spot: Map<string, "picture" | "bar"> }
/** A part of a `shapes` drawing, which the engine draws on the drawing's own node: where in it, in the design's own numbers. */
interface InShapes { on: string; at: [number, number]; anchor: [number, number]; w: Json; h: Json; chars: number }
export interface Tagged { document: Json; uses: Uses }
/** Why a part is not on the glass now: `scroll` (further on, `dir`), `page` (another page, `page` counted from 0), `cond`
 * (its `hidden` says so; `after`: the words of the button whose tap shows it), `under` (an open popup covers it). */
export interface Off { why: "scroll" | "page" | "cond" | "under"; dir?: "up" | "down" | "left" | "right"; page?: number; after?: string; id: string }
/** One key's place: its boxes on the glass now, in the tree's px, and where else it is. Neither: nothing drawn shows it. */
export interface Place { boxes: Box[]; off: Off[]; name?: string }
/** The pages of a design: siblings hidden by one key's number. */
export interface Pages { key: string; at: number[] }

const ASIDE = new Set(["hidden", "class", "classes", "at", "opacity", "color", "disabled", "checked", "transform", "rotate"]);
const isObj = (v: Json | undefined): v is Obj => !!v && typeof v === "object" && !Array.isArray(v);
/** Read as words: letters, no number and no bare unit ("of 190", "h" name nothing). */
const wordy = (s: string) => s.length <= 40 && !/\d/.test(s) && (s.match(/\p{L}/gu)?.length ?? 0) > 2;

/** A unit as people write it, alone or with "Ist": no caption. */
const unitish = (s: string) => /^\s*(°\s?[CF]|%|Std\.?|Min\.?|Sek\.?|hrs|hours|min|k?Wh?|kg)(\s+(ist|soll|actual|target|now|set))?\s*$/i.test(s);

/** A condition with single spaces: a run of them is anybody's, and slow to look through. */
const plain = (text: string) => text.replace(/\s+/g, " ");

/** The document with an id on every node, and which of them show or send what. */
export function tagged(document: Json): Tagged {
  const uses: Uses = { shown: new Map(), used: new Map(), words: new Map(), turns: new Map(), drawn: new Map(), inner: new Map(), hides: new Map(), veils: new Map(), sets: new Map(), taps: new Set(), layer: new Map(), kin: new Map(), heads: new Map(), rows: new Map(), seq: new Map(), said: new Map(), puts: new Map(), spot: new Map() };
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
  const veils: string[] = [], written: string[] = [];
  let pressed = 0, popup = 0;
  /** What a part says as a caption: a fixed label's words, or the first of a container that holds only such labels. */
  const titleOf = (c: Json): string => {
    if (!isObj(c) || c.on) return "";
    if (c.type === "label") return typeof c.text === "string" && !c.text.includes("{") && wordy(c.text) && !unitish(c.text) ? c.text.trim() : "";
    const all = Array.isArray(c.children) && c.children.length <= 4 ? c.children.map((x) => (isObj(x) && x.type === "label" ? titleOf(x) : "")) : [];
    return all.length && all.every(Boolean) ? all[0] : "";
  };
  /** The nearest caption before `child` among a container's parts: how a person reads a card. */
  const before = (v: Obj, child: Obj): string => rowOf(v.children).get(child)?.head ?? "";
  /** What each part of a container has before and beside it, read once: a drawing may hold thousands. */
  const rows = new WeakMap<Json[] & object, Map<Json, { at: number; head: string; nth?: number }>>();
  const rowOf = (all: Json | undefined): Map<Json, { at: number; head: string; nth?: number }> => {
    if (!Array.isArray(all)) return new Map();
    const known = rows.get(all);
    if (known) return known;
    const out = new Map<Json, { at: number; head: string; nth?: number }>(), like = new Map<string, Json[]>();
    let last = "";
    all.forEach((c, at) => {
      if (!out.has(c)) out.set(c, { at, head: last });
      last = titleOf(c) || last;
      if (isObj(c) && Array.isArray(c.children)) { const k = `${String(c.type)} ${c.children.length}`; like.set(k, [...(like.get(k) ?? []), c]); }
    });
    for (const l of like.values()) if (l.length > 2) l.forEach((c, i) => { out.get(c)!.nth = i + 1; });
    rows.set(all, out);
    return out;
  };
  const around: { id: string; v: Obj; row?: number }[] = [];
  const say = (text: string) => {
    let word = "", nth = 0, last = 0;
    for (const m of text.matchAll(/\{[^{}]*\}/g)) {
      const lead = text.slice(last, m.index).replace(/[^\p{L}\p{N} ]/gu, " ").trim();
      last = m.index! + m[0].length;
      const whole = word ? { of: "total", von: "gesamt", aus: "gesamt" }[lead.toLowerCase()] : undefined;
      if (whole) { word = `${word} ${whole}`; nth = 1; } else if (wordy(lead)) { word = lead; nth = 1; } else nth++;
      const names = keysIn(m[0]);
      if (word && names.length === 1 && !uses.said.has(names[0])) uses.said.set(names[0], { word, nth });
    }
  };
  const walk = (v: Json, above: string, aside: boolean): Json => {
    if (!isObj(v) || typeof v.type !== "string" || aside) return read(v, above, aside);
    const id = typeof v.id === "string" ? v.id : `w${n++}_`;
    const by = typeof v.hidden === "string" ? keysIn(v.hidden) : [];
    const taps = isObj(v.on) ? 1 : 0;
    pressed += taps;
    if (pressed) uses.taps.add(id);
    if (popup) uses.layer.set(id, popup);
    uses.seq.set(id, uses.seq.size);
    uses.kin.set(id, around.map((a) => a.id));
    uses.heads.set(id, [...new Set(around.slice(0, 5).map((a, i) => before(a.v, i ? around[i - 1].v : (v as Obj))).filter(Boolean))]);
    const row = around.find((a) => a.row)?.row;
    if (row) uses.rows.set(id, row);
    if (typeof v.text === "string" && v.text.includes("{")) say(v.text);
    const beside = around[0]?.v.children, i = rowOf(beside).get(v)?.at ?? -1, next = (d: number) => JSON.stringify((beside as Json[])?.[i + d] ?? null);
    if (i >= 0 && v.type === "label") { if (/"type":"image"/.test(next(-1)) && !/"src":"mdi:/.test(next(-1))) uses.spot.set(id, "picture"); else if (/^\{[^]*"type":"bar"/.test(next(1))) uses.spot.set(id, "bar"); }
    around.unshift({ id, v, row: rowOf(around[0]?.v.children).get(v)?.nth });
    veils.push(...by);
    if (by.length) written.push(plain(v.hidden as string));
    if (veils.length) { uses.hides.set(id, [...new Set(veils)]); uses.veils.set(id, [...written]); }
    // A tap may name what it sends in short: "tap": "axis.home".
    if (isObj(v.on)) Object.values(v.on).forEach((a) => typeof a === "string" && !a.includes("{") && add(uses.shown, a, id));
    if (isObj(v.on)) Object.values(v.on).forEach((a) => isObj(a) && isObj(a.set) && Object.entries(a.set).forEach(([k, to]) => { add(uses.sets, k, id); uses.puts.set(`${id} ${k}`, to); }));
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
    pressed -= taps;
    around.shift();
    veils.length -= by.length;
    if (by.length) written.pop();
    return out;
  };
  if (!isObj(document)) return { document, uses };
  const root = walk(document.root ?? null, "", false);
  // A popup is a layer beside the root, hidden by its own condition.
  const layers = Array.isArray(document.layers) ? document.layers.map((l, i) => {
    popup = i + 1;
    if (!isObj(l) || !isObj(l.root)) return l;
    const by = typeof l.hidden === "string" ? keysIn(l.hidden) : [];
    veils.push(...by);
    if (by.length) written.push(plain(l.hidden as string));
    const out = { ...l, root: walk(l.root, "", false) };
    veils.length -= by.length;
    if (by.length) written.pop();
    return out;
  }) : null;
  return { document: { ...document, root, ...(layers ? { layers } : {}) }, uses };
}

type Drawn = { name?: string; x: number; y: number; w: number; h: number; hidden?: boolean; depth?: number; scroll?: string; scroll_x_max?: number; scroll_y_max?: number };

const PAGE = /^\{\s*([\w./]+)\s*!=\s*(\d+)\s*\}$/;
/** The key that turns this design's pages, and their numbers; null for a design of one page. */
export function pagesOf(uses: Uses): Pages | null {
  const found = new Map<string, Set<number>>();
  for (const chain of uses.veils.values()) {
    const m = PAGE.exec(chain[0]); // the outermost: a page holds the rest
    if (m) found.set(m[1], (found.get(m[1]) ?? new Set()).add(Number(m[2])));
  }
  const [key, at] = [...found].filter(([k]) => uses.sets.has(k)).sort((a, b) => b[1].size - a[1].size)[0] ?? [];
  return key && at!.size > 1 ? { key, at: [...at!].sort((a, b) => a - b) } : null;
}
const pageOf = (uses: Uses, id: string, pages: Pages | null): number | undefined => {
  for (const v of uses.veils.get(id) ?? []) { const m = PAGE.exec(v); if (m && m[1] === pages?.key) return Number(m[2]); }
};

/** A state in which node `id` would show, over `state`: its conditions, each made false one comparison at a time. null
 * where one is more than plain comparisons: then only words say it is hidden. The page is left to the pager. */
export function stateShowing(uses: Uses, id: string, state: Record<string, unknown>, pages: Pages | null): Record<string, unknown> | null {
  const want: Record<string, unknown> = {};
  for (const v of uses.veils.get(id) ?? []) {
    if (PAGE.exec(v)?.[1] === pages?.key && pages) continue;
    if (/&&|\?/.test(v)) return null;
    for (const part of v.replace(/^\{|\}$/g, "").split("||")) {
      const m = /^\s*(!?)\s*([A-Za-z_][\w./]*)\s*(?:(==|!=|<=|>=|<|>)\s*(-?[\d.]+|'[^']*'))?\s*$/.exec(part);
      if (!m) return null;
      const [, not, key, op, raw] = m;
      const at = raw?.startsWith("'") ? raw.slice(1, -1) : Number(raw), now = want[key] ?? state[key];
      if (!op) { want[key] = not ? 1 : 0; continue; }
      if (op === "!=") want[key] = at;
      else if (op === "==") { if (now === at || now === undefined) want[key] = typeof at === "number" ? (at === 0 ? 1 : 0) : ""; }
      else if (typeof at === "number") want[key] = op === "<" ? at : op === ">" ? at : op === "<=" ? at + 1 : at - 1;
      else return null;
    }
  }
  return Object.keys(want).length ? want : null;
}

/** Any text as itself in a pattern: a design's keys and values are anybody's. */
const literal = (text: string): string => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** The parts whose tap can show a hidden one by setting `key`: not those of its own window ("Back" closes it), nor one that
 * sets just what hides it. */
function openers(uses: Uses, id: string, key: string): string[] {
  const own = uses.layer.get(id);
  return (uses.sets.get(key) ?? []).filter((x) => x !== id && !(own && uses.layer.get(x) === own)
    && !(uses.veils.get(id) ?? []).some((v) => new RegExp(`(^|[^\\w.])${literal(key)}\\s*==\\s*'?${literal(String(uses.puts.get(`${x} ${key}`)))}'?\\s*(\\}|\\|)`).test(v)));
}

/** How far a word stands from a value; one right of or below it counts double: a caption mostly stands above or before. */
function gap(word: Box, of: Box): number {
  const dx = Math.max(of.x - (word.x + word.w), word.x - (of.x + of.w), 0), dy = Math.max(of.y - (word.y + word.h), word.y - (of.y + of.h), 0);
  return Math.hypot(dx, dy) * (word.x >= of.x + of.w || word.y >= of.y + of.h ? 2 : 1);
}

/** Each key's place among a frame's laid-out nodes. `w` × `h`: the glass in the same px. */
export function placesOf(uses: Uses, tree: Drawn[], keys: string[], w: number, h: number, density = 1, pages: Pages | null = pagesOf(uses)): Map<string, Place> {
  const under = new Set<string>();
  const byId = new Map<string, Box[]>(), clips = new Map<string, Box>();
  // Unclipped boxes in tree order: each scroller above a node cuts what of it is on the glass.
  const above: { depth: number; clip: Box }[] = [];
  const cut = (a: Box, b: Box): Box => { const x = Math.max(a.x, b.x), y = Math.max(a.y, b.y); return { x, y, w: Math.min(a.x + a.w, b.x + b.w) - x, h: Math.min(a.y + a.h, b.y + b.h) - y }; };
  const glass = { x: 0, y: 0, w, h }, away = new Map<string, { box: Box; clip: Box }>();
  const see = (id: string, box: Box, clip: Box) => {
    const on = cut(box, clip);
    // Half of it seen is seen; less stands further on.
    if (on.w >= Math.min(box.w, clip.w) / 2 && on.h >= Math.min(box.h, clip.h) / 2) byId.set(id, [...(byId.get(id) ?? []), on]);
    else if (!away.has(id)) away.set(id, { box, clip });
  };
  for (const n of tree) {
    const depth = n.depth ?? 0;
    while (above.length && above[above.length - 1].depth >= depth) above.pop();
    const clip = above.length ? above[above.length - 1].clip : glass;
    if (n.scroll) above.push({ depth, clip: cut(n, clip) });
    if (!n.name || n.hidden || n.w < 1 || n.h < 1) continue;
    clips.set(n.name, n.scroll ? cut(n, clip) : clip);
    see(n.name, { x: n.x, y: n.y, w: n.w, h: n.h }, clip);
  }
  // A drawing's parts stand where the design says in percent of the box the engine gave the drawing.
  const px = (v: Json, of: number) => (typeof v === "number" ? v * density : typeof v === "string" && /^[\d.]+%$/.test(v) ? (parseFloat(v) / 100) * of : 0);
  const whole = new Map(tree.filter((n) => n.name && !n.hidden).map((n) => [n.name!, n]));
  for (const [id, d] of uses.drawn) {
    const on = whole.get(d.on);
    if (!on || whole.has(id)) continue;
    const line = 20 * density, W = d.chars ? d.chars * (uses.words.has(id) ? 0.4 : 0.55) * line : px(d.w, on.w), H = d.chars ? line : px(d.h, on.h);
    if (W && H) see(id, { x: on.x + (d.at[0] / 100) * on.w - (d.anchor[0] / 100) * W, y: on.y + (d.at[1] / 100) * on.h - (d.anchor[1] / 100) * H, w: W, h: H }, clips.get(d.on) ?? glass);
  }
  // An open popup covers the screen: what is under it carries no frame while it is there.
  const over = Math.max(0, ...[...whole.keys()].map((id) => uses.layer.get(id) ?? 0));
  if (over) for (const id of [...byId.keys()]) if ((uses.layer.get(id) ?? 0) < over) { byId.delete(id); under.add(id); }
  const captions = [...uses.words].filter(([id]) => !uses.taps.has(id)).flatMap(([id, text]) => (byId.get(id) ?? []).map((box) => ({ id, text, box })));
  /** The caption nearest to a part, of those in its own container or the one around that: not another part's. */
  const near = (box: Box, id: string) => {
    if (box.w * box.h > (w * h) / 7) return; // a picture is no part with a caption beside it
    const mine = uses.drawn.get(id)?.on ?? "", kin = uses.kin.get(id)?.slice(0, 1) ?? [];
    const best = captions.filter((c) => (mine ? uses.drawn.get(c.id)?.on === mine : uses.kin.get(c.id)?.slice(0, 1).some((k) => kin.includes(k)))).map((c) => ({ ...c, d: gap(c.box, box) })).sort((a, b) => a.d - b.d)[0];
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
  const offOf = (id: string): Off | null => {
    const a = away.get(id);
    if (a) {
      const dy = a.box.y + a.box.h / 2 - (a.clip.y + a.clip.h / 2), dx = a.box.x + a.box.w / 2 - (a.clip.x + a.clip.w / 2);
      const across = Math.abs(dx) / Math.max(1, a.clip.w) > Math.abs(dy) / Math.max(1, a.clip.h);
      return { why: "scroll", id, dir: across ? (dx > 0 ? "right" : "left") : dy > 0 ? "down" : "up" };
    }
    const veil = uses.hides.get(id);
    if (!veil?.length) return null;
    const page = pageOf(uses, id, pages);
    // On another page: that is where it is, whatever else hides it there. The page shown is the one whose nodes are drawn.
    if (page !== undefined && ![...uses.veils.keys()].some((other) => whole.has(other) && pageOf(uses, other, pages) === page)) return { why: "page", id, page };
    const way = veil.filter((k) => k !== pages?.key).flatMap((k) => openers(uses, id, k)).find((x) => byId.has(x));
    const box = way ? byId.get(way)![0] : undefined;
    return { why: "cond", id, after: way && box && (uses.inner.get(way) ?? inside(box)) };
  };
  return new Map(keys.map((key) => {
    // A key inside a component is `<instance>.<name>`: the instance's node stands for it.
    const ids = uses.shown.get(key) ?? uses.used.get(key)?.filter((id) => !ASIDE_ONLY.has(id)) ?? (key.includes(".") ? [key.split(".")[0]] : []);
    const boxes = ids.flatMap((id) => byId.get(id) ?? []);
    const off = ids.filter((id) => !byId.has(id)).map((id) => (under.has(id) ? { why: "under" as const, id } : offOf(id))).filter((o): o is Off => !!o);
    if (!boxes.length) return [key, { boxes, off, name: ids.map((id) => uses.inner.get(id)).find(Boolean) }];
    const small = [...boxes].sort((a, b) => a.w * a.h - b.w * b.h)[0]; // the number itself, not the ring around it
    const within = small.w > small.h * 1.5 ? inside(small) : undefined, by = !within ? near(small, ids.find((id) => byId.get(id)?.includes(small)) ?? "") : undefined;
    return [key, { boxes: joined(by ? [...boxes, by.box] : boxes), off, name: within ?? by?.text }];
  }));
}
/** Where a key belongs in the list: its page, a popup, everywhere, or nowhere on the screen. */
export function groupOf(uses: Uses, key: string, pages: Pages): number | "popup" | "all" | "none" {
  const ids = uses.shown.get(key) ?? uses.used.get(key)?.filter((id) => !ASIDE_ONLY.has(id)) ?? (key.includes(".") ? [key.split(".")[0]] : []);
  const known = ids.filter((id) => uses.seq.has(id) || uses.drawn.has(id));
  if (!known.length) return "none";
  const at = known.map((id) => pageOf(uses, id, pages) ?? (uses.drawn.has(id) ? pageOf(uses, uses.drawn.get(id)!.on, pages) : undefined));
  const first = at.find((p) => p !== undefined);
  return first ?? (known.every((id) => uses.layer.has(id)) ? "popup" : "all");
}
/** What a page is called: the words of the button that turns to it. */
export function pageNames(uses: Uses, document: Json, pages: Pages): Map<number, string> {
  const out = new Map<number, string>();
  const look = (v: Json): void => {
    if (Array.isArray(v)) return v.forEach(look);
    if (!isObj(v)) return;
    const taps = isObj(v.on) ? Object.values(v.on) : [];
    for (const a of taps) if (isObj(a) && isObj(a.set) && typeof a.set[pages.key] === "number" && !out.has(a.set[pages.key] as number)) {
      const said = typeof v.text === "string" && wordy(v.text) && !v.text.includes("{") ? v.text.trim() : uses.inner.get(String(v.id ?? "")) ?? "";
      if (said && Object.keys(a.set).length === 1) out.set(a.set[pages.key] as number, said);
    }
    Object.values(v).forEach(look);
  };
  look(document);
  return out;
}
/** The part a key is named by: the first that has a caption, else the first. */
export function namedBy(uses: Uses, key: string): string {
  const ids = uses.shown.get(key) ?? uses.used.get(key) ?? [], pages = pagesOf(uses);
  // Where the list has it, by its first place: a file's name on page 1 is not "Latest files" because page 4 shows it too.
  const here = pages ? ids.filter((id) => pageOf(uses, id, pages) === pageOf(uses, ids[0], pages)) : ids;
  return here.find((id) => uses.heads.get(id)?.length) ?? ids[0] ?? "";
}
/** Titles that are alike told apart by what stands around each part, then by its row, then by its number among them. */
export function toldApart(uses: Uses, plain: Map<string, string>, words: { head: (title: string, head: string, key: string) => string; row: (title: string, n: number) => string; nth: (title: string, n: number, of: number) => string }): Map<string, string> {
  const out = new Map(plain);
  const idOf = (key: string) => namedBy(uses, key);
  const twins = () => {
    const by = new Map<string, string[]>();
    for (const [k, title] of out) by.set(title, [...(by.get(title) ?? []), k]);
    return [...by.values()].filter((l) => l.length > 1);
  };
  for (let level = 0; level < 3; level++) for (const keys of twins()) {
    const heads = keys.map((k) => uses.heads.get(idOf(k))?.filter((h) => !out.get(k)!.includes(h))[0] ?? "");
    if (new Set(heads).size > 1) keys.forEach((k, i) => heads[i] && out.set(k, words.head(out.get(k)!, heads[i], k)));
  }
  for (const keys of twins()) {
    const rows = keys.map((k) => uses.rows.get(idOf(k)));
    if (new Set(rows).size > 1) keys.forEach((k, i) => rows[i] && out.set(k, words.row(out.get(k)!, rows[i]!)));
  }
  for (const keys of twins()) [...keys].sort((a, b) => (uses.seq.get(idOf(a)) ?? 0) - (uses.seq.get(idOf(b)) ?? 0)).forEach((k, i) => out.set(k, words.nth(out.get(k)!, i + 1, keys.length)));
  return out;
}
/** The root carries no part of its own. */
const ASIDE_ONLY = new Set(["w0_"]);

/** The box of the button leading to a part that a tap shows ("Stop" for "Yes, stop"), so that every open part has a frame. */
export function wayTo(uses: Uses, tree: Drawn[], off: Off | undefined, pages: Pages | null = pagesOf(uses)): Box | undefined {
  if (off?.why !== "cond") return;
  const over = Math.max(0, ...tree.map((n) => (n.name && !n.hidden ? uses.layer.get(n.name) ?? 0 : 0))); // under an open popup nothing leads on
  for (const k of uses.hides.get(off.id) ?? []) if (k !== pages?.key) for (const id of openers(uses, off.id, k)) { const n = tree.find((x) => x.name === id && !x.hidden && id !== off.id && (uses.layer.get(id) ?? 0) >= over); if (n) return { x: n.x, y: n.y, w: n.w, h: n.h }; }
}

/** The page the glass shows now, by which page's nodes are drawn: its own tabs turn it too. */
export function pageShown(uses: Uses, tree: Drawn[], pages: Pages | null): number | undefined {
  if (!pages) return;
  for (const n of tree) if (n.name && !n.hidden) { const p = pageOf(uses, n.name, pages); if (p !== undefined) return p; }
}

/** The keys as a person reads the design: page by page, from the top, left to right within a line; what no part shows last. */
export function inOrder(keys: string[], places: Map<string, Place>, h: number): string[] {
  const at = (key: string) => {
    const p = places.get(key), b = p?.boxes[0], o = p?.off[0];
    if (o?.why === "under") return 1e8;
    if (b) return Math.round((b.y + b.h / 2) / (h * 0.08)) * 1e4 + b.x;
    if (!o) return Infinity;
    return o.why === "page" ? 1e9 * (1 + (o.page ?? 0)) : o.why === "scroll" ? 1e8 : 2e8;
  };
  return keys.map((k, i) => [k, at(k), i] as const).sort((a, b) => (a[1] === b[1] ? a[2] - b[2] : a[1] - b[1])).map(([k]) => k);
}
