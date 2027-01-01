/* Components (SPEC 6, Components): a document's `components` written out
 * once per instance, by the rules the panel reads each instance through its
 * scope by; the engine's template tests hold the two to the same drawing.
 * Each written node's source is kept, so a finding lands where it was
 * written. A component's own `classes` are written into the document's as
 * `<component>.<name>`, and a `class` inside its body names them first.
 * Shared by lumilangcheck.js and tools/lumilang-lsp. */

export const MAX_DEPTH = 8;
export const PREFIX_MAX = 96;
/** An instance's keys that place its root rather than name a parameter. */
export const PLACEMENT = new Set(["width", "height", "min-width", "min-height", "max-width",
  "max-height", "grow", "span", "at", "hidden", "when"]);

import { oldFormExceptions } from "#data";
import { classResults, compileValue } from "./fvalue.js";
import { ownClasses } from "./lumilangwalk.js";

/** Members whose `$` names a key the panel writes: a parameter passed there as a key stays a `$`. */
const WRITE_BACK = new Set(oldFormExceptions.write_back);

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
/** A value string compiled where it stands is not known (a point of a line reads `vw` and `vh` as units, every other place refuses them): the plain reading, else the line's. */
const compileAny = (s) => { const c = compileValue(s); return c.kind === "refused" && c.error.code === "value-unit" ? compileValue(s, true) : c; };
const has = (o, k) => isObj(o) && Object.hasOwn(o, k);
const alpha = (c) => (c >= "a" && c <= "z") || (c >= "A" && c <= "Z") || c === "_";
const digit = (c) => c >= "0" && c <= "9";

/** The names a point of a line or polygon reads itself, and a shape's `at` and its group's `binding` the group's size: read
 * before any key on the panel (lumilang_line_expr.inc, value_lookup()), so no scope takes them. */
const POINT_NAMES = new Set(["vw", "vh", "mm", "px", "pct", "w", "h", "progress"]);
const SIZE_NAMES = new Set(["w", "h"]);

/** A value string that is one braced expression, as "{room}" or "{a ? b : c}": inside an `expr` it reads as that expression. */
const isWholeExpression = (value) => value.includes("{") && ((compiled) => compiled.kind === "ok" && compiled.collapsed)(compileAny(value));

/** Values and params read writing a document out, the panel's LUMIS_WRITTEN_MAX: params can write one out without end. */
export const WRITTEN_MAX = 1 << 18;

/** The names the value string `s` reads, none when it does not compile. */
export function valueNames(s) {
  const c = s.includes("{") ? compileAny(s) : null, names = [];
  (function visit(n) {
    if (!n || typeof n !== "object") return;
    if (n.t === "var" || n.t === "has") names.push(n.name);
    else Object.values(n).forEach(visit);
  })(c?.kind === "ok" ? c.ast : null);
  return names;
}

/** Is `v` a `{"param": name}` reference? */
export const isParamRef = (v) => isObj(v) && Object.keys(v).length === 1 && "param" in v;

/** The definition `node` uses, or null for a core node (`core`: the core type names). */
export function componentOf(doc, node, core) {
  if (!isObj(node) || typeof node.type !== "string" || core.has(node.type)) return null;
  return has(doc?.components, node.type) ? doc.components[node.type] : null;
}

// A number's end, its unit included.
function numberEnd(s, i) {
  while (i < s.length && (alpha(s[i]) || digit(s[i]) || s[i] === "." || s[i] === "%")) i++;
  return i;
}

function identEnd(s, i) {
  while (i < s.length && (alpha(s[i]) || digit(s[i]) || (s[i] === "." && alpha(s[i + 1] || "")))) i++;
  return i;
}

/** A sum of names, what a checked value string became (valuesyntax.js), with each name once: a parameter read twice brings its names twice, and the schema measures the length. */
const namesOnce = (sum) => (sum.length > 200 && /^[\w./ +()]+$/.test(sum) ? [...new Set(sum.match(/[\w./]+/g))].join(" + ") : sum);

class Expander {
  constructor(doc, core) {
    this.doc = doc;
    this.core = core;
    this.origin = new Map();
    this.tooBig = false;
    this.counts = [];   // each unrolled repeat's written count and place: the schema never sees the repeat, so its caller holds the count
    this.sites = new WeakMap();   // a written object -> its keys a parameter filled -> where that value was written
    this.uses = new Map();   // an instance node as written -> its path
    this.misreads = [];   // a parameter an expression reads as a number that is none: where it was written, and what
    this.written = 0;   // values and params read, held to WRITTEN_MAX
  }

  // Whether the writing out may go on: past WRITTEN_MAX every value and param reads as nothing.
  spend() { return ++this.written <= WRITTEN_MAX; }

  def(node) { return componentOf(this.doc, node, this.core); }

  holds(v) {
    if (this.def(v)) return true;
    if (!v || typeof v !== "object") return false;
    return Object.values(v).some((x) => this.holds(x));
  }

  name(sc, s, verb) {
    if (s.startsWith("/")) return s.slice(1);
    if (!verb && has(this.doc.globals, s)) return s;   // a declared global is the host's, never scoped (UI-89)
    const local = !verb && (s.startsWith(".") || has(sc.bind, s) || has(sc.group, s) || this.isIndex(sc, s));
    return local ? s : sc.prefix + s;
  }

  // A repeat's `as` and `<as>_total` in scope: the panel's outer_name(), which hides any other name (UI-59).
  isIndex(sc, s) {
    return typeof sc.as === "string" && (s === sc.as || s === `${sc.as}_total`);
  }

  // A class name in a component's body: its own `<component>.<name>` when it declares one, else the document's.
  className(sc, s) {
    return has(sc.comp?.classes, s) ? `${sc.comp.name}.${s}` : s;
  }

  // A `class`: a name, a list, a condition's branches or a param, each read in the scope it was written in.
  classValue(sc, v) {
    if (typeof v === "string") return v.includes("{") ? this.valueString(sc, v, "class", null) : this.className(sc, v);
    if (Array.isArray(v)) return v.map((e) => this.classValue(sc, e));
    if (!isObj(v)) return v;
    if (sc.inst && isParamRef(v)) {
      const at = typeof v.param === "string" ? this.paramAt(sc, v.param) : null;
      return at ? this.classValue(at[1], at[0]) : null;
    }
    const out = {};
    for (const [k, m] of Object.entries(v)) {
      out[k] = k === "then" || k === "else" ? this.classValue(sc, m) : this.value(sc, m, k, "class");
      if (this.unstated(sc, m, out[k])) delete out[k];
    }
    return out;
  }

  // A param that is "" leaves the key it fills unstated (a colour a class gives otherwise), as the panel's lumis_param_in.
  unstated(scope, written, value) {
    return value === "" && Boolean(scope.inst) && isParamRef(written);
  }

  // `[value, the scope it reads in, where it was written]`: the instance's key, read in its caller, or the definition's
  // default, which reads the instance's other params (one naming itself stops MAX_DEPTH deep, as the panel's LUMIS_EXPR_DEPTH).
  paramAt(sc, name) {
    if (!this.spend()) return null;
    if (has(sc.inst, name)) return [sc.inst[name], sc.own ? { ...sc.caller, own: sc.own } : sc.caller, { node: sc.inst, name }];
    const nested = sc.nested ?? 0;
    if (has(sc.params, name) && sc.params[name] !== null && nested < MAX_DEPTH) return [sc.params[name], { ...sc, nested: nested + 1 }, { component: sc.comp?.name, name }];
    return null;
  }

  // Where the value of the `{"param"}` at `reference` was finally written, the chain of passes followed.
  writtenAt(scope, reference) {
    let from = null, found;
    while (scope?.inst && isParamRef(reference) && typeof reference.param === "string" && (found = this.paramAt(scope, reference.param))) [reference, scope, from] = found;
    return from;
  }

  // The key `key` of `written` was a parameter's: its value was written at `writtenAt()`.
  mark(scope, written, key, reference) {
    const from = scope.inst && isParamRef(reference) ? this.writtenAt(scope, reference) : null;
    if (from) this.sites.set(written, (this.sites.get(written) ?? new Map()).set(key, from));
  }

  parameterExpression(scope, value, from, text = false) {
    if (typeof value === "number") return `(${value})`;
    if (text && typeof value === "string") return this.parameterString(scope, value);
    if (typeof value === "string" && isWholeExpression(value)) return this.parameterString(scope, value);   // "{room}" read in an `expr`
    if (isObj(value) && scope.inst && isParamRef(value)) {
      const found = typeof value.param === "string" ? this.paramAt(scope, value.param) : null;
      return found ? this.parameterExpression(found[1], found[0], found[2], text) : "0";
    }
    if (isObj(value) && typeof value.$ === "string") return this.name(scope, value.$, false);
    if (isObj(value) && typeof value.expr === "string") return `(${this.expr(scope, value.expr)})`;
    this.misreads.push({ from, value });
    return "0";
  }

  /* `text`: the name is read in a value string, where a parameter's text is a quoted text. */
  exprName(sc, n, text = false) {
    const builtin = n === "i" || n === "total";
    if (sc.own?.has(n)) return n;
    if (builtin && sc.counted) return String(n === "i" ? sc.sub : sc.total);
    if (builtin || n === "g.uptime" || n === "tick" || this.isIndex(sc, n)) return n;
    if (!sc.inst || !has(sc.params, n)) return this.name(sc, n, false);
    const at = this.paramAt(sc, n);
    return at ? this.parameterExpression(at[1], at[0], at[2], text) : "0";
  }

  /* A value string with its keys in `sc`'s scope: each key an instance's own, a parameter its value, a repeat's `i` and `total` their numbers; a class value's quoted names the component's own where it declares them. */
  rewrite(sc, s, c, key) {
    const edits = [];
    (function visit(n, self) {
      if (!n || typeof n !== "object") return;
      if (Array.isArray(n)) { n.forEach((x) => visit(x, self)); return; }
      if (n.t === "var") edits.push([n.at, n.end, self.exprName(sc, n.name, true)]);
      else if (n.t === "has") edits.push([n.nameAt, n.nameEnd, self.exprName(sc, n.name, true)]);
      else if ((n.t === "i" || n.t === "total") && sc.counted) edits.push([n.at, n.end, String(n.t === "i" ? sc.sub : sc.total)]);
      else for (const v of Object.values(n)) visit(v, self);
    })(c.ast, this);
    if (key === "class") for (const lit of classResults(c.ast).literals) edits.push([lit.at, lit.end, this.className(sc, lit.text)]);
    let out = s;
    for (const [at, end, text] of edits.sort((a, b) => b[0] - a[0])) out = out.slice(0, at) + text + out.slice(end);
    return out;
  }

  /* A value string of a body: a whole value that is a parameter is the parameter's value; any other has its keys rewritten. */
  valueString(sc, s, key, pk) {
    const c = compileAny(s);
    if (c.kind !== "ok") return s;
    if (c.collapsed && c.ast.t === "var" && sc.inst && has(sc.params, c.ast.name)) {
      const found = this.paramAt(sc, c.ast.name);
      return found ? (key === "class" ? this.classValue(found[1], found[0]) : this.value(found[1], found[0], key, pk)) : null;
    }
    return this.rewrite(sc, s, c, key);
  }

  /* A parameter's value string read inside an expression: a key its name, one expression in brackets, a template or a text a quoted template. */
  parameterString(scope, value) {
    const c = typeof value === "string" && value.includes("{") ? compileAny(value) : null;
    if (c?.kind === "ok" && c.collapsed) {
      if (c.ast.t === "var") return this.exprName(scope, c.ast.name, true);
      return `(${this.rewrite(scope, value, c, null).slice(1, -1)})`;
    }
    /* a template is already a value string, its own escapes kept; plain text has none, so its backslash is doubled */
    const quoted = (text) => text.replaceAll("'", "\\'");
    return `'${c?.kind === "ok" ? quoted(this.rewrite(scope, value, c, null)) : quoted(value.replaceAll("\\", "\\\\"))}'`;
  }

  // A word of an `expr` at `i`: `[text, end, operand]`. A name before `(` is a
  // function, `/name` where an operand starts a global key.
  word(sc, p, i) {
    const global = p[i] === "/";
    const j = identEnd(p, i + (global ? 1 : 0));
    let k = j;
    while (k < p.length && p[k] === " ") k++;
    const call = !global && p[k] === "(";
    const text = global || call ? p.slice(i + (global ? 1 : 0), j) : this.exprName(sc, p.slice(i, j));
    return [text, j, !call];
  }

  expr(sc, p) {
    let out = "", operand = false;
    for (let i = 0, j; i < p.length; i = j) {
      const c = p[i];
      if (digit(c) || (c === "." && digit(p[i + 1] || ""))) {
        j = numberEnd(p, i + 1);
        out += p.slice(i, j);
        operand = true;
      } else if (alpha(c) || (c === "/" && !operand && alpha(p[i + 1] || ""))) {
        let text;
        [text, j, operand] = this.word(sc, p, i);
        out += text;
      } else {
        j = i + 1;
        out += c;
        if (!" \t\n".includes(c)) operand = c === ")";
      }
    }
    return out;
  }

  string(sc, s, key, pk) {
    if (key === "expr") return namesOnce(this.expr(sc, s));
    const verb = key === "emit" || (pk === "on" && key !== "nav");
    if (key === "$" || key === "set" || verb) return this.name(sc, s, verb);
    if (key === "id") return sc.prefix + s + (sc.sub >= 0 ? `_${sc.sub}` : "");
    if (pk === "route" && (key === "from" || key === "to")) return sc.prefix + s;
    return s.includes("{") ? this.valueString(sc, s, key, pk) : s;
  }

  setAction(sc, v) {
    const out = {};
    for (const [k, m] of Object.entries(v)) out[this.name(sc, k, false)] = typeof m === "string" && !m.includes("{") ? m : this.value(sc, m, null, "set");
    return out;
  }

  members(sc, v, key, at) {
    // A repeat's `i`, `total`, binding and `as` names are its own (an inner repeat keeps the outer's `as`); a shapes group's binding names too.
    const inner = v.type === "repeat" ? { ...sc, counted: false, bind: v.binding, as: typeof v.as === "string" ? v.as : sc.as }
      : v.type === "shapes" ? { ...sc, group: v.binding, shape: true } : sc.shape ? { ...sc, shape: false } : sc;
    const out = {};
    for (const [k, m] of Object.entries(v)) {
      if (k === "set" && isObj(m) && !isParamRef(m)) out[k] = this.setAction(sc, m);
      else if (k === "age" && v.type === "image" && typeof m === "string") out[k] = this.name(sc, m, false);
      else if (k === "class") out[k] = this.classValue(sc, m);
      else out[k] = this.value(this.memberScope(sc, v, k, inner), m, k, key, k === "children" ? at : null);
      if (this.unstated(sc, m, out[k])) delete out[k];
      else this.mark(sc, out, k, m);
    }
    return out;
  }

  // The scope member `k` of `v` is written in: `kids` for its children; a shapes group's `binding` reads the group's size as `w` and `h`.
  memberScope(sc, v, k, kids) {
    return k === "children" ? kids : k === "binding" && v.type === "shapes" ? { ...sc, own: SIZE_NAMES } : sc;
  }

  instance(sc, node, def, at) {
    const root = isObj(def) ? def.root : null;
    const id = node.id;
    if (!isObj(root) || typeof id !== "string" || sc.depth >= MAX_DEPTH) return this.node(sc, node, null, at);
    if (sc.prefix.length + id.length + 5 >= PREFIX_MAX) { this.tooBig = true; return null; }
    const prefix = `${sc.prefix}${id}${sc.sub >= 0 ? `_${sc.sub}` : ""}.`;
    const inner = { caller: sc, inst: node, params: isObj(def.params) ? def.params : null, bind: null, prefix, depth: sc.depth + 1, sub: -1, total: 0,
      comp: { name: node.type, classes: ownClasses(def) } };
    const kids = root.type === "shapes" ? { ...inner, group: root.binding, shape: true } : inner;   // a group root names its own bindings
    const src = `components/${node.type}/root`;
    if (at) {
      this.origin.set(at.ep, { path: src, instance: prefix.slice(0, -1), use: at.sp });
      this.uses.set(node, at.sp);
    }
    const out = {};
    for (const [k, m] of Object.entries(root)) {
      if (k === "id" || (PLACEMENT.has(k) && Object.hasOwn(node, k))) continue;
      if (k === "set" && isObj(m) && !isParamRef(m)) out[k] = this.setAction(inner, m);
      else if (k === "age" && root.type === "image" && typeof m === "string") out[k] = this.name(inner, m, false);
      else if (k === "class") out[k] = this.classValue(inner, m);
      else out[k] = this.value(this.memberScope(inner, root, k, kids), m, k, "root", k === "children" && at ? { ep: at.ep, sp: src } : null);
      if (this.unstated(inner, m, out[k])) delete out[k];
      else this.mark(inner, out, k, m);
    }
    out.id = prefix.slice(0, -1);
    for (const [key, member] of Object.entries(node)) {
      if (!PLACEMENT.has(key)) continue;
      out[key] = this.value(sc, member, key, null);
      this.mark(sc, out, key, member);
    }
    return out;
  }

  node(sc, v, key, at) {
    if (at) this.origin.set(at.ep, { path: at.sp, instance: sc.prefix ? sc.prefix.slice(0, -1) : null });
    return this.members(sc, v, key, at);
  }

  unroll(sc, rep, out, at, j) {
    this.counts.push({ count: rep.count, path: at ? `${at.sp}/${j}/count` : "root" });
    const count = Number.isInteger(rep.count) ? Math.max(0, Math.min(255, rep.count)) : 0;
    const kids = Array.isArray(rep.children) ? rep.children : [];
    for (let i = 0; i < count; i++) {
      const copy = { ...sc, sub: i, total: count, counted: true };
      kids.forEach((child, c) => out.push(this.value(copy, child, null, "children",
        at && { ep: `${at.ep}/${out.length}`, sp: `${at.sp}/${j}/${c}` })));
    }
  }

  value(sc, v, key, pk, at = null) {
    if (!this.spend()) return null;
    if (key === "points" || (key === "at" && sc.shape)) sc = { ...sc, own: key === "points" ? POINT_NAMES : SIZE_NAMES };
    if (Array.isArray(v)) {
      if (key !== "children") return v.map((e) => this.value(sc, e, null, key === null ? pk : key));
      const out = [];
      v.forEach((e, j) => {
        // A repeat does not nest: one inside a copy stays a repeat, and is refused.
        if (isObj(e) && e.type === "repeat" && sc.sub < 0 && this.holds(e.children)) this.unroll(sc, e, out, at, j);
        else out.push(this.value(sc, e, null, "children", at && { ep: `${at.ep}/${out.length}`, sp: `${at.sp}/${j}` }));
      });
      return out;
    }
    if (isObj(v)) {
      if (sc.inst && isParamRef(v)) {
        const found = typeof v.param === "string" ? this.paramAt(sc, v.param) : null;
        const given = found ? this.value(found[1], found[0], key, pk) : null;
        const lone = typeof given === "string" && WRITE_BACK.has(key) ? compileValue(given) : null;
        return lone?.kind === "ok" && lone.collapsed && lone.ast.t === "var" ? { $: lone.ast.name } : given;
      }
      const def = (pk === "children" || key === "root") && this.def(v);
      return def ? this.instance(sc, v, def, at) : this.node(sc, v, key, at);
    }
    return typeof v === "string" ? this.string(sc, v, key, pk) : v;
  }
}

/** `doc` with every instance written out: `{doc, origin, tooBig, counts, sites, uses, misreads}`, `origin` taking
 * each written node's path to `{path, instance, use}` - where it was written,
 * the instance it belongs to, and for an instance's root the instance node.
 * `sites` takes a written object and a key a parameter filled to `{node, name}` (the instance that passed it) or
 * `{component, name}` (the default), `uses` an instance node to its path, `misreads` lists `{from, value}`: a
 * parameter an expression reads that is no number, no state key and no expression.
 * Null when the document has no `components`. `core`: the core type names. */
export function expand(doc, core) {
  if (!isObj(doc) || !isObj(doc.components)) return null;
  const x = new Expander(doc, core);
  const top = { caller: null, inst: null, params: null, bind: null, prefix: "", depth: 0, sub: -1, total: 0, comp: null };
  const out = {};
  // The document's classes, then each component's as `<component>.<name>`: where `classes` stands, else last.
  const classes = (v) => {
    const all = isObj(v) ? x.value(top, v, "classes", null) : {};
    for (const [cn, def] of Object.entries(doc.components)) {
      for (const [name, body] of Object.entries(ownClasses(def))) all[`${cn}.${name}`] = x.value(top, body, name, "classes");
    }
    return all;
  };
  for (const [k, v] of Object.entries(doc)) {
    if (k === "components") continue;
    if (k === "classes" && isObj(v)) out.classes = classes(v);
    else if (k === "root") out.root = x.value(top, v, "root", null, { ep: "root", sp: "root" });
    else if (k === "layers" && Array.isArray(v)) {
      out.layers = v.map((layer, i) => (isObj(layer)
        ? Object.fromEntries(Object.entries(layer).map(([lk, lv]) => [lk, lk === "root"
          ? x.value(top, lv, "root", null, { ep: `layers/${i}/root`, sp: `layers/${i}/root` })
          : x.value(top, lv, lk, null)]))
        : x.value(top, layer, null, "layers")));
    } else out[k] = x.value(top, v, k, null);
  }
  if (!("classes" in doc)) {
    const own = classes(undefined);
    if (Object.keys(own).length) out.classes = own;
  }
  return { doc: out, origin: x.origin, tooBig: x.tooBig, endless: x.written > WRITTEN_MAX, counts: x.counts, sites: x.sites, uses: x.uses, misreads: x.misreads };
}
