/* The `scale` node and a `line`'s `ticks` and `needle`, lowered to the std library's components before a document is
 * resolved (lumilanglib resolve): a document written for the native kinds stays valid, and the panel builds the same
 * instances a document written as `std.scale_dial`, `std.ticks` or `std.hand` builds. The panel itself knows none of
 * the three: this is the one place they are read. A scale's `majors` and a dial's `steps` (std 2.3) are written here
 * too, for a scale the document writes as a std instance as well. @req UI-31 @req UI-30 @req UI-32 */

import { compileValue, evalValue } from "./fvalue.js";

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

/** The std library version the lowered instances need (the components `scale_dial`, `scale_horizontal`,
 * `scale_vertical`, `ticks` and `hand`). */
export const STD_VERSION = "std@2";

/* An instance's keys that place its root rather than name a param. */
const PLACEMENT = new Set(["width", "height", "at", "hidden", "when", "grow", "span", "min-width", "min-height", "max-width", "max-height", "id", "_doc"]);
const SCALE_KEYS = { "scale-labels": "labels", "scale-ticks": "ticks", "scale-major-every": "major_every", min: "min", max: "max", from: "from", to: "to" };
const SCALE_LOOK = { "scale-color": "tint", "scale-width": "stroke", "scale-tick-length": "tick_length" };
const SIZES = ["width", "height", "min-width", "min-height", "max-width", "max-height"];

/* A length as the std components read it in a point: a number is pixels, a unit a value string. */
const lengthParam = (v) => (typeof v === "string" && /^-?\d+(\.\d+)?(mm|px|dp)$/.test(v) ? `{${v}}` : v);

/** A class name as the list the std components' `class` param is; a list or a param reference as written. */
const listed = (v) => (typeof v === "string" ? [v] : v);

/** The std scales whose numbers are a run of `majors` instances (std 2.3). */
const NUMBERED = new Set(["scale_dial", "scale_horizontal", "scale_vertical"]);

/** The ticks a std dial's bounded run holds for a count no sender can know: its tick run (`as`, an entry an instance)
 * and its two number runs (one entry each) within a group's 255 repeat entries. */
const MOST_TICKS = 254;

/** The numbers value `v` takes in each of `copies` copies of a repeat of instances (one when it reads neither `i` nor
 * `total`, or outside such a repeat), or null where it reads anything else (a state key, a param, the clock). */
function valuesOf(v, copies) {
  if (typeof v === "number") return [v];
  if (typeof v === "boolean") return [Number(v)];
  if (typeof v !== "string" || !v.includes("{")) return null;
  const c = compileValue(v);
  if (c.kind !== "ok" || c.tick || c.names.length || c.units.length || c.unitKeys.length) return null;
  const at = (k, total) => {
    const r = evalValue(c, { lookup: () => undefined, i: k, total });
    return r.text || r.nil || r.missing || !Number.isFinite(r.num) ? null : r.num;
  };
  const once = at(0, 0), indexed = copies ? Array.from({ length: copies }, (_, k) => at(k, copies)) : null;
  const values = indexed && indexed.some((x) => x !== once) ? indexed : [once];
  return values.every((x) => x !== null) ? values : null;
}

/** The object params of std's shadowed components the lowering writes as flat ones: a library that drops them still takes
 * the documents written with them (libcheck.js compat()). */
export const LOWERED_PARAMS = { shadowed_ticks: "ticks", shadowed_needle: "needle" };

class Lowering {
  constructor(doc, libs) {
    this.doc = doc;
    this.libs = Array.isArray(libs) ? libs : [];
    this.changed = 0;
    this.counted = 0;
    this.ids = new Set();
    this.collectIds(doc);
    this.alias = null;
    this.copies = 0;   // the literal count of the repeat of instances being walked, 0 outside one
    for (const [alias, ref] of Object.entries(isObj(doc.use) ? doc.use : {})) {
      if (typeof ref === "string" && ref.split("@")[0] === "std") this.alias = alias;
    }
  }

  collectIds(n) {
    if (Array.isArray(n)) n.forEach((v) => this.collectIds(v));
    else if (isObj(n)) {
      if (typeof n.id === "string") this.ids.add(n.id);
      Object.values(n).forEach((v) => this.collectIds(v));
    }
  }

  freshId(kind) {
    let k = 1;
    while (this.ids.has(`${kind}${k}`)) k++;
    this.ids.add(`${kind}${k}`);
    return `${kind}${k}`;
  }

  typeName(name) {
    this.alias = this.alias || "std";
    return `${this.alias}.${name}`;
  }

  classes() { return isObj(this.doc.classes) ? this.doc.classes : {}; }

  /** The std library this document's `use` picks among the held ones (the pinned version, else the newest of its
   * major), or null: none held, or a `use` that names no std version. */
  stdLibrary() {
    if (this.std !== undefined) return this.std;
    const use = isObj(this.doc.use) ? this.doc.use[this.alias || "std"] : undefined;
    const m = /^std@(\d+)(?:\.(\d+)\.(\d+))?(?:#|$)/.exec(typeof use === "string" ? use : STD_VERSION);
    const parts = (v) => String(v).split(".").map(Number);
    const newer = (a, b) => { const i = a.findIndex((n, k) => n !== b[k]); return i >= 0 && a[i] > b[i]; };
    this.std = null;
    for (const l of this.libs) {
      if (!m || !isObj(l) || l.lib !== "std" || typeof l.version !== "string") continue;
      if (m[2] !== undefined ? l.version !== `${m[1]}.${m[2]}.${m[3]}` : parts(l.version)[0] !== Number(m[1])) continue;
      if (!this.std || newer(parts(l.version), parts(this.std.version))) this.std = l;
    }
    return this.std;
  }

  /** A scale instance's run counts as the std library picked takes them (std 2.3; a repeat count is a literal): `majors`,
   * its number run, floor((ticks - 1) / major_every) + 1 with the library's defaults for what is left unstated, 0 with
   * the numbers off; a dial's `steps`, its tick run, ticks - 1 (a whole ring's last tick is its first, a part ring's is
   * drawn on its own). A count that is not one literal goes to the bounded twin run (`steps_bound`, `majors_bound`), the
   * exact run's count 0: the most it takes over the copies of a repeat of instances it reads the index of, else the most
   * a dial holds; a bound the instance states is kept, its exact run's count 0. Nothing for a run whose count is stated
   * or that the library does not have. */
  counts(instance, component) {
    const params = this.stdLibrary()?.components?.[component]?.params;
    if (!isObj(params)) return {};
    const read = (key) => valuesOf(key in instance ? instance[key] : params[key], this.copies);
    const whole = (values) => (values && values.every((x) => Number.isInteger(x) && x >= 1) ? values : null);
    const t = whole(read("ticks")), e = whole(read("major_every")), labels = read("labels");
    const one = (values) => values?.length === 1;
    const at = (values, k) => (values.length === 1 ? values[0] : values[k]);
    const out = {};
    if ("steps" in params && !("steps" in instance)) {
      if ("steps_bound" in instance) out.steps = 0;
      else if (one(t)) out.steps = t[0] - 1;
      else if ("steps_bound" in params) Object.assign(out, { steps: 0, steps_bound: (t ? Math.max(...t) : MOST_TICKS) - 1 });
    }
    if ("majors" in params && !("majors" in instance)) {
      if ("majors_bound" in instance || labels?.every((x) => !x)) out.majors = 0;   // a stated bound, or numbers off
      else if (one(t) && one(e)) out.majors = Math.floor((t[0] - 1) / e[0]) + 1;
      else if ("majors_bound" in params) {
        let most = 0;
        for (let k = 0; k < Math.max(t?.length ?? 1, e?.length ?? 1, labels?.length ?? 1); k++) {
          if (labels && !at(labels, k)) continue;
          most = Math.max(most, Math.floor(((t ? at(t, k) : MOST_TICKS) - 1) / (e ? at(e, k) : 1)) + 1);
        }
        Object.assign(out, { majors: 0, majors_bound: most });
      }
    }
    return out;
  }

  /** A std scale instance (`component`) the document writes itself, with its `majors` and a dial's `steps` written; null
   * when it needs neither. */
  numbered(n, component) {
    const c = this.counts(n, component);
    if (!Object.keys(c).length) return null;
    const steps = { steps: c.steps, steps_bound: c.steps_bound }, majors = { majors: c.majors, majors_bound: c.majors_bound };
    const put = (out, counts) => { for (const [k, v] of Object.entries(counts)) if (v !== undefined) out[k] = v; };
    const out = {};
    for (const [k, v] of Object.entries(n)) {
      out[k] = k === "children" ? this.node(v) : v;
      if (k === "ticks") put(out, steps);
      if (k === "major_every" || (k === "ticks" && !("major_every" in n))) put(out, majors);
    }
    put(out, majors);
    put(out, steps);
    return out;
  }

  /** The document's own classes `node` names plainly, merged in order (a later one wins); null when none. */
  classOf(node) {
    const names = Array.isArray(node.class) ? node.class : [node.class];
    const merged = {};
    for (const n of names) if (typeof n === "string" && !n.startsWith("{") && isObj(this.classes()[n])) Object.assign(merged, this.classes()[n]);
    return Object.keys(merged).length ? merged : null;
  }

  /** A class of the document painting a scale's ring or line and ticks `colour`, made once per colour. */
  lookClass(colour, bar) {
    const name = (bar ? "scalebar_" : "scale_") + String(colour).replace(/[^0-9A-Za-z]/g, "").toLowerCase();
    if (!isObj(this.doc.classes)) this.doc.classes = {};
    this.doc.classes[name] = bar ? { "background-color": colour } : { "stroke-color": colour, "arc-color": colour, "track-color": colour };
    return name;
  }

  /** A class a condition picks ("{c ? 'a' : 'b'}") that gives the scale a colour: the same pick of look classes. */
  lookIf(node, bar) {
    const names = Array.isArray(node.class) ? node.class : [node.class];
    for (const n of names) {
      const m = typeof n === "string" ? /^\{(.+) \? '([\w-]*)' : '([\w-]*)'\}$/.exec(n) : null;
      if (!m) continue;
      const [a, b] = [m[2], m[3]].map((x) => (x ? this.classes()[x]?.["scale-color"] : undefined));
      if (a === undefined && b === undefined) continue;
      const [la, lb] = [a, b].map((c) => (c !== undefined ? this.lookClass(c, bar) : "none"));
      return `{${m[1]} ? '${la}' : '${lb}'}`;
    }
    return null;
  }

  /** The instance `node` becomes: its id, placement and the sizes a class of the document gives it. */
  placed(node, kind, type) {
    const out = { type, id: "id" in node ? node.id : this.freshId(kind) };
    for (const k of Object.keys(node)) if (PLACEMENT.has(k) && k !== "id") out[k] = node[k];
    const cls = this.classOf(node) || {};
    for (const k of SIZES) if (k in cls && !(k in out)) out[k] = cls[k];
    if (isObj(cls.when) && !("when" in out)) {
      const sizes = {};
      for (const [c, p] of Object.entries(cls.when)) {
        if (!isObj(p)) continue;
        const kept = Object.fromEntries(Object.entries(p).filter(([k]) => PLACEMENT.has(k)));
        if (Object.keys(kept).length) sizes[c] = kept;
      }
      if (Object.keys(sizes).length) out.when = sizes;
    }
    return out;
  }

  /** A `scale`: `std.scale_dial`, `std.scale_horizontal` or `std.scale_vertical` with the closed set as params; its
   * `scale-color` the tint, `scale-width` and `scale-tick-length` lengths; `color` and `font` the numbers' style. */
  scale(node) {
    const mode = node["scale-mode"] ?? "round-inner";
    const round = mode === "round-inner" || mode === "round-outer";
    const bar = !round;
    const component = round ? "scale_dial" : mode.startsWith("vertical") ? "scale_vertical" : "scale_horizontal";
    const out = this.placed(node, "scale", this.typeName(component));
    for (const [k, p] of Object.entries(SCALE_KEYS)) {
      if (k in node && (round || (k !== "from" && k !== "to"))) out[p] = typeof node[k] === "boolean" ? Number(node[k]) : node[k];
    }
    const { steps, steps_bound: stepsBound, majors, majors_bound: majorsBound } = this.counts(out, component);
    for (const [k, v] of Object.entries({ majors, majors_bound: majorsBound, steps, steps_bound: stepsBound })) if (v !== undefined) out[k] = v;
    if (round) { if (mode === "round-outer") out.outer = 1; } else out.flip = Number(mode === "horizontal-top" || mode === "vertical-right");
    const style = { ...(isObj(node.style) ? node.style : {}) };
    const cls = this.classOf(node) || {};
    for (const k of Object.keys(node)) {
      if (!PLACEMENT.has(k) && !(k in SCALE_KEYS) && k !== "scale-mode" && !["type", "class", "style", "children"].includes(k) && !(k in style)) style[k] = node[k];
    }
    for (const [k, p] of Object.entries(SCALE_LOOK)) {
      const v = k in style ? style[k] : cls[k];
      delete style[k];
      if (v !== undefined) out[p] = p === "tint" ? v : lengthParam(v);
    }
    const pick = this.lookIf(node, bar);
    if (pick) out.look_if = pick;
    if ("class" in node) out.class = listed(node.class);
    const label = {};
    for (const k of ["color", "font"]) if (k in style) { label[k] = style[k]; delete style[k]; }
    if (Object.keys(label).length) out.label_style = label;
    if (Object.keys(style).length) out.style = style;
    return out;
  }

  /** A `line` with `ticks`: `std.ticks` with the closed set as params; with `needle`: `std.hand`, a `$` value kept as the
   * state key it names (a write-back), its range the `min` and `max` params. */
  lineKind(node, key) {
    const spec = node[key];
    const out = key === "ticks" ? this.placed(node, "ticks", this.typeName("ticks")) : this.placed(node, "hand", this.typeName("hand"));
    if (isObj(spec)) {
      for (const k of key === "ticks" ? ["count", "from", "to", "inner", "outer"] : ["length", "from", "to"]) if (k in spec) out[k] = spec[k];
      if (key === "needle" && "value" in spec) {
        const v = spec.value;
        if (isObj(v) && "$" in v) { out.value = { $: v.$ }; out.min = v.min ?? 0; out.max = v.max ?? 100; } else out.value = v;
      }
    }
    if ("class" in node) out.class = listed(node.class);
    const style = { ...(isObj(node.style) ? node.style : {}) };
    for (const k of Object.keys(node)) {
      if (!PLACEMENT.has(k) && !["type", "class", "style", "children", key].includes(k) && !(k in style)) style[k] = node[k];
    }
    if (Object.keys(style).length) out.style = style;
    return out;
  }

  /** A std `shadowed_ticks` or `shadowed_needle` instance written with the old `ticks` / `needle` object: its members
   * become the flat params the components take now; null when it is already flat. */
  shadowed(n) {
    const key = LOWERED_PARAMS[n.type.endsWith("shadowed_ticks") ? "shadowed_ticks" : "shadowed_needle"];
    const spec = n[key];
    if (!isObj(spec)) return null;
    const out = {};
    for (const [k, v] of Object.entries(n)) if (k !== key) out[k] = v;
    for (const k of key === "ticks" ? ["count", "from", "to", "inner", "outer"] : ["length", "from", "to"]) if (k in spec) out[k] = spec[k];
    if (key === "needle" && "value" in spec) {
      const v = spec.value;
      if (isObj(v) && "$" in v) { out.value = { $: v.$ }; out.min = v.min ?? 0; out.max = v.max ?? 100; } else out.value = v;
    }
    return out;
  }

  node(n) {
    if (Array.isArray(n)) return n.map((x) => this.node(x));
    if (!isObj(n)) return n;
    const t = n.type;
    let rewritten = null;
    if (t === "scale") rewritten = this.scale(n);
    else if (t === "line" && !("points" in n) && isObj(n.needle)) rewritten = this.lineKind(n, "needle");
    else if (t === "line" && !("points" in n) && isObj(n.ticks)) rewritten = this.lineKind(n, "ticks");
    else if (typeof t === "string" && (t.endsWith("shadowed_ticks") || t.endsWith("shadowed_needle"))) rewritten = this.shadowed(n);
    else if (typeof t === "string" && t.startsWith(`${this.alias || "std"}.`) && NUMBERED.has(t.slice(t.indexOf(".") + 1))) {
      const numbered = this.numbered(n, t.slice(t.indexOf(".") + 1));
      if (numbered) { this.counted++; return numbered; }
    }
    if (rewritten) {
      this.changed++;
      if ("children" in n && t !== "scale") rewritten.children = this.node(n.children);
      return rewritten;
    }
    const out = {};
    const copies = this.copies;
    for (const [k, v] of Object.entries(n)) {
      // a repeat's children are its copies (a repeat of instances unrolls); a definition's body sees only its own repeats
      this.copies = k === "children" && t === "repeat" && Number.isInteger(n.count) ? n.count : k === "components" ? 0 : copies;
      if (k === "children" || k === "root" || k === "layers") out[k] = this.node(v);
      else if (k === "components" && isObj(v)) out[k] = Object.fromEntries(Object.entries(v).map(([name, c]) => [name, isObj(c) ? { ...c, root: this.node(c.root) } : c]));
      else out[k] = v;
    }
    this.copies = copies;
    return out;
  }

  /** The document's classes without a scale's look keys: each scale carries them as params, and no other kind reads one. */
  classesRead() {
    return Object.fromEntries(Object.entries(this.classes()).map(([name, c]) => [name, isObj(c) ? Object.fromEntries(Object.entries(c).filter(([k]) => !(k in SCALE_LOOK))) : c]));
  }

  run() {
    const out = this.node(this.doc);
    if (!this.changed || !isObj(out)) return out;
    if (isObj(this.doc.classes)) out.classes = this.classesRead();
    const use = { ...(isObj(out.use) ? out.use : {}) };
    if (!(this.alias in use)) use[this.alias] = STD_VERSION;
    const ordered = {};
    for (const [k, v] of Object.entries(out)) {
      if (k === "root" && !("use" in ordered)) ordered.use = use;
      if (k !== "use") ordered[k] = v;
    }
    if (!("use" in ordered)) ordered.use = use;
    return ordered;
  }
}

/** `doc` with every `scale`, `line.ticks` and `line.needle` written as a std instance, `use` naming std when one was;
 * `changed` how many. `libs`: the libraries held (as resolve() takes them); where the std library the document picks
 * takes a scale's `majors` and a dial's `steps`, each scale instance, lowered or written so, has them written. A
 * document that needs neither comes back as it is. */
export function lowerKinds(doc, libs = []) {
  if (!isObj(doc)) return { doc, changed: 0 };
  const lowering = new Lowering(doc, libs);
  const lowered = lowering.run();
  return { doc: lowering.changed || lowering.counted ? lowered : doc, changed: lowering.changed };
}
