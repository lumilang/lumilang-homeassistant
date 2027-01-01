/* Value strings in a document (FMT-29, V5.1). A string holding a brace is a value: text outside the braces, lumiexpr inside
 * (fvalue.js compiles it as the engine does). `lowerValues` reads every such string, refuses the ones the panel would show
 * as written, and writes the rest in the wire form the other checks read (`$` for a key, `expr` over the names it reads, a
 * pick with its literal branches, a text list of its keys), so each check that follows keeps its place and its kind
 * rules. `oldValueForms` finds what the panel no longer reads as a value: `$`, `expr`, a compare, a `then`/`else` pick, an
 * options object, a text list; a `$` stays where it is a key the panel writes to (a slider's value, a drag, an `each`, a
 * `binding` array, an image `src`). */
import { lumilangSchema, oldFormExceptions } from "#data";
import { FLAG_KEYS } from "./lumilangwords.js";
import { compileValue, evalValue, textBytesOf, uptimePeriods } from "./fvalue.js";

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const pointerSeg = (k) => (/[~/]/.test(k) ? String(k).replaceAll("~", "~0").replaceAll("/", "~1") : k);

/** Top-level members that hold nodes and looks; the rest of a document (its id, its title, its icons) is not a value. */
const VALUE_ROOTS = new Set(["root", "classes", "layers", "components", "on"]);
/** A name, never a value: a brace in one is refused. */
const NAME_KEYS = new Set(["id", "type", "nav", "use", "as", "param", "emit"]);
/** The types a node may have, and those only a `shapes` group draws; any other `type` names a component, and what it holds is a parameter. */
const NODE_TYPES = new Set(lumilangSchema.$defs.node.properties.type.enum);
const SHAPE_TYPES = new Set(lumilangSchema.$defs.shape.properties.type.enum);
const SOLIDS = new Set(["cuboid", "prism", "extrusion"]);
const PICK_KEYS = new Set(["class", "tint", "src"]);
const FREE_TEXT_KEYS = new Set(["alt", "placeholder", "title", "label", "description", "object-position"]);
const INTERACTION = new Set(["pressed", "checked", "disabled", "focused", "dragging", "edited"]);

/** The names an expression reads and how: `num` as a number, `any` as text or a number; the rules it reads (`i`, `total`, `g.uptime`); its units. */
export function readsOf(ast) {
  const num = new Set(), any = new Set(), rules = new Set(), units = new Set(), at = new Map();
  const note = (name, node) => { if (!at.has(name)) at.set(name, { at: node.nameAt ?? node.at, end: node.nameEnd ?? node.end }); };
  let calls = 0;   // the function calls a unit literal sits inside: the checks that follow keep a `%` in a function apart from one beside it
  (function walk(n, ctx) {
    if (!n || typeof n !== "object") return;
    switch (n.t) {
      case "var": (ctx === "num" ? num : any).add(n.name); note(n.name, n); return;
      case "has": any.add(n.name); note(n.name, n); return;
      case "i": case "total": rules.add(n.t); note(n.t, n); return;
      case "tick": rules.add("g.uptime"); note("g.uptime", n); return;
      case "num": if (n.unit === "mm" || n.unit === "%" || n.unit === "vw" || n.unit === "vh") units.add(calls && n.unit === "%" ? `abs(${n.value}%)` : `${n.value}${n.unit}`); return;
      case "group": walk(n.x, ctx); return;
      case "un": walk(n.x, n.op === "-" ? "num" : "any"); return;
      case "call": calls++; n.args.forEach((a, k) => walk(a, (n.name === "fixed" || n.name === "pad") && k === 0 ? "any" : "num")); calls--; return;
      case "bin": { if (n.op === "%") units.add("1 % 1"); const c = ["+", "-", "*", "/", "%", "<", ">", "<=", ">="].includes(n.op) ? "num" : "any"; walk(n.a, c); walk(n.b, c); return; }
      case "tern": walk(n.cond, "any"); walk(n.yes, "any"); walk(n.no, "any"); return;
      case "tpl": for (const p of n.parts) if (p.expr) walk(p.expr, "any"); return;
      default:
    }
  })(ast, "any");
  return { num, any, rules, units, at, numbers: numbersWanted(ast) };
}

const ARITHMETIC = new Set(["+", "-", "*", "/", "%"]), ORDER = new Set(["<", ">", "<=", ">="]);
/** Whether an expression gives a number whatever the state holds. */
const givesNumber = (n) => ["num", "i", "total", "tick"].includes(n?.t) || (n?.t === "group" && givesNumber(n.x)) || (n?.t === "un" && n.op === "-") || (n?.t === "bin" && ARITHMETIC.has(n.op));

/** The names whose value has to be a number for the expression to say anything: in arithmetic (a branch under it too), as a function's argument, put in order, or compared with a number. */
function numbersWanted(ast) {
  const names = new Set();
  (function walk(n, wanted) {
    if (!n || typeof n !== "object") return;
    if (n.t === "var") { if (wanted) names.add(n.name); }
    else if (n.t === "group") walk(n.x, wanted);
    else if (n.t === "un") walk(n.x, n.op === "-");
    else if (n.t === "call") n.args.forEach((a, k) => walk(a, k > 0 || (n.name !== "fixed" && n.name !== "pad") || wanted));   // those two write a text as it is
    else if (n.t === "tpl") n.parts.forEach((p) => walk(p.expr, false));
    else if (n.t === "tern") { walk(n.cond, false); walk(n.yes, wanted); walk(n.no, wanted); }
    else if (n.t === "bin") {
      const number = ARITHMETIC.has(n.op) || ORDER.has(n.op), equal = n.op === "==" || n.op === "!=";
      walk(n.a, number || (equal ? givesNumber(n.b) : wanted));
      walk(n.b, number || (equal ? givesNumber(n.a) : wanted));
    }
  })(ast, false);
  return names;
}

/** Whether the state holds `name` as text; `/name` is the document's own key, read from inside a component. */
const stateText = (state, name) => Boolean(state) && typeof state[name.replace(/^\//, "")] === "string";

/** The names a `repeat` binds, `outer` its parent's, whose list in the state holds texts, or texts and numbers. The panel shows and compares such an item as it is; only arithmetic reads it as a number. */
function listTexts(node, state, outer) {
  if (node.type !== "repeat" || !isObj(node.binding)) return outer;
  const texts = new Set(outer);
  for (const [name, entry] of Object.entries(node.binding)) {
    const list = isObj(entry) && typeof entry.$ === "string" ? state?.[entry.$] : null;
    const text = Array.isArray(list) && list.some((v) => typeof v === "string") && list.every((v) => typeof v === "string" || typeof v === "number");
    if (text) texts.add(name); else texts.delete(name);
  }
  return texts;
}

/** The name the other checks see for a text-or-number read: a list's text is said as the index it follows, so the read still counts and is no number read. */
const readAs = (name, scope, reads) => (scope.texts?.has(name) && !reads.numbers.has(name) ? "i" : name);

/** `expr` over the names `reads` hands the other checks: numbers, rules and units, and the text-or-number keys unless the state says they are text. */
function synthetic(reads, state, scope = { params: new Set() }) {
  const names = [...reads.num];
  /* a key read as text or a number, unless the state says it is text; a parameter read so is the component's to say, not a number read */
  for (const k of reads.any) if (!reads.num.has(k) && !scope.params.has(k) && (scope.texts?.has(k) || !stateText(state, k))) names.push(readAs(k, scope, reads));
  return [...new Set([...names, ...reads.rules]), ...reads.units].join(" + ") || "0";
}

/** Keys that hold a number or a yes or no, and what to write where a value gives one a colour or a word: the panel draws its default there. */
const NUMBER_FIX = "Write a number for each case, such as {x == 1 ? 4 : 2}";
const SIZE_FIX = "Write a size for each case, such as {x == 1 ? '40%' : '60%'}";
const NO_TEXT_KEYS = new Map([["cast", "Write a condition, such as {x == 1}"], ["opacity", NUMBER_FIX], ["width", SIZE_FIX], ["height", SIZE_FIX], ["stroke-width", `${NUMBER_FIX}; its colour is \`stroke-color\``], ["arc-width", `${NUMBER_FIX}; its colour is \`arc-color\``], ["route-gap", "Write a length, such as \"2mm\""]]);

/** The texts those keys take all the same: a length such as '2mm', and for a size a share, 'fill' or 'hug'. */
const LENGTH = /^[\d.]*(mm|px)?$/, SIZE = /^([\d.]*(mm|px|%)?|fill|hug)$/;

/** The first result of an expression that is a colour or a word, as its node, or null. */
function wordResult(n, takes) {
  if (n.t === "group") return wordResult(n.x, takes);
  if (n.t === "tern") return wordResult(n.yes, takes) ?? wordResult(n.no, takes);
  if (n.t === "color" || (n.t === "call" && (n.name === "mix" || n.name === "ramp"))) return n;
  const text = quoted(n);
  return text !== null && !takes.test(text) ? n : null;
}

const quoted = (n) => (n.t === "tpl" && n.quoted && n.parts.every((p) => p.lit !== undefined) ? n.parts.map((p) => p.lit).join("") : null);

/** Whether a value stands in a position: an `at` or a `points` coordinate, or the x, y or radius of one. Percent of a box, never pixels. */
const inPosition = (key, holder) => key === "at" || key === "points" || ((key === "x" || key === "y" || key === "radius") && (holder === "at" || holder === "points"));

/** The first number written with `px` in an expression, as its node, or null. */
function firstPx(node) {
  if (!node || typeof node !== "object") return null;
  if (node.t === "num" && node.unit === "px") return node;
  for (const child of Object.values(node)) {
    const found = Array.isArray(child) ? child.map(firstPx).find(Boolean) : firstPx(child);
    if (found) return found;
  }
  return null;
}

/** A value that reads nothing (no key, no clock, no `i`, no unit) as the number it comes to, in the words a plain number is written in: `{30 + 15}` is 45. Null for a text or anything that varies. */
function constantOf(c) {
  if (c.names.length || c.tick || c.units.length || readsOf(c.ast).rules.size) return null;
  const r = evalValue(c);
  return r.text || r.nil ? null : r.show();
}

/** A pick the wire form knows: a condition, a branch for true and one for false; a branch is a name or another pick. */
function pickWire(ast, state, depth = 0, scope = { params: new Set() }) {
  if (ast.t === "group") return pickWire(ast.x, state, depth, scope);
  const literal = quoted(ast);
  if (literal !== null) return literal || undefined;
  if (ast.t === "tern" && depth < 8) {
    const out = { expr: synthetic(readsOf(ast.cond), state, scope) };
    const yes = pickWire(ast.yes, state, depth + 1, scope), no = pickWire(ast.no, state, depth + 1, scope);
    if (yes !== undefined) out.then = yes;
    if (no !== undefined) out.else = no;
    return "then" in out || "else" in out ? out : undefined;
  }
  return undefined;
}

/** Whether a pick is two texts, the one pick the checks that follow take; a chain is computed text to them, as it is to the panel. */
const twoWay = (pick) => isObj(pick) && typeof pick.then === "string" && typeof pick.else === "string";

/** A value passed to a component or given as a parameter's default: it lands in a slot of the body that is not known here, so it is a key read, a constant, a text, or an expression. */
function paramWire(c, state, scope) {
  const lone = c.collapsed && c.ast.t === "var" ? c.ast : null;
  if (lone) return { $: lone.name };
  if (c.collapsed && c.ast.t === "num" && !c.ast.unit) return Number(c.ast.value);
  if (!c.collapsed) return wireOf(c, "text", "label", state, undefined, scope);   /* text among braces is a text */
  if (c.ast.t === "tern") { const p = pickWire(c.ast, state, 0, scope); if (isObj(p) && "then" in p && "else" in p) return p; }
  return { expr: synthetic(readsOf(c.ast), state, scope) };
}

/** What one value string becomes where the member `key` of a node of type `owner` reads it, or `undefined` where it becomes nothing. */
function wireOf(c, key, owner, state, holder, scope) {
  const reads = readsOf(c.ast), lone = c.collapsed && c.ast.t === "var" ? c.ast : null;
  const param = lone && scope.params.has(lone.name);   // a component reads its own parameter by name, as an expression does
  if (key === "text") {
    if (param) return { param: lone.name };
    if (lone) return { $: lone.name };
    if (c.collapsed && c.ast.t === "tern") { const p = pickWire(c.ast, state, 0, scope); if (twoWay(p)) return p; }   /* a whole text that is a pick of two stays one */
    /* A template is its size as the panel holds it (valueTextBytes): one expression part over every name it reads, which costs 20, and a literal to make up the rest. */
    const names = [...new Set([...reads.num, ...[...reads.any].filter((k) => !scope.params.has(k) && !reads.num.has(k) && (scope.texts?.has(k) || !stateText(state, k))).map((k) => readAs(k, scope, reads)), ...reads.rules])];
    const bytes = textBytesOf(c.source);
    if (!names.length) return "x".repeat(bytes - 1);
    const part = { expr: names.join(" + ") }, filler = bytes - 21;
    return filler > 0 ? ["x".repeat(filler), part] : [part];
  }
  if (PICK_KEYS.has(key)) {
    if (key === "src" && lone) return { $: lone.name };
    const p = pickWire(c.ast, state, 0, scope);
    if (p !== undefined) return p;
    if (key === "class") {   // a template that names no class a check can name still reads its keys: a condition with no branch keeps them where the rules that read a class find them
      const expr = synthetic(reads, state, scope);
      return expr === "0" ? undefined : { expr };
    }
    return lone ? { $: lone.name } : reads.any.size + reads.num.size ? { $: [...reads.any, ...reads.num][0] } : undefined;
  }
  if (lone && holder !== "set" && !scope.points && !param) return { $: lone.name };   /* one key, as the engine reads it (binding_key()), a control's value included */
  if (param && FLAG_KEYS.has(key)) return { param: lone.name };   // the parameter's value goes into the flag as it is, and the engine reads a number there as not true: the checks see that value
  if (lone && (param || scope.points)) return { expr: lone.name };
  /* a key against a whole number is said as the compare it is: a `hidden` of it is how a page is told */
  const cmp = c.collapsed && c.ast.t === "bin" && ["!=", "==", "<", ">", "<=", ">="].includes(c.ast.op) ? c.ast : null;
  const number = cmp && (cmp.b.t === "num" && !cmp.b.unit ? cmp.b.value : cmp.b.t === "un" && cmp.b.op === "-" && cmp.b.x.t === "num" && !cmp.b.x.unit ? `-${cmp.b.x.value}` : null);
  if (cmp && cmp.a.t === "var" && number !== null) return { expr: `${cmp.a.name} ${cmp.op} ${number}` };
  if (c.collapsed && c.ast.t === "num" && !c.ast.unit) return { expr: c.ast.value };   /* a constant is said as it is: a number costs less */
  const constant = inPosition(key, holder) && c.collapsed ? constantOf(c) : null;   /* a computed constant in a position is the number it comes to, so the note says that one */
  if (constant !== null) return { expr: constant };
  return { expr: synthetic(reads, state, scope) };
}

/** A while entry's `state` as a condition: an interaction state kept as the entry's own `state`, else the value string read as a condition. */
function whenWire(c, state, scope) {
  const names = [...c.names];
  const named = names.filter((n) => INTERACTION.has(n));
  const reads = readsOf(c.ast);
  const keyReads = { num: new Set([...reads.num].filter((n) => !INTERACTION.has(n))), any: new Set([...reads.any].filter((n) => !INTERACTION.has(n))), rules: reads.rules, units: reads.units, numbers: reads.numbers };
  if (!keyReads.num.size && !keyReads.any.size && !keyReads.rules.size) return { state: named[0] ?? "pressed" };
  const lone = c.collapsed && c.ast.t === "var" && !INTERACTION.has(c.ast.name) ? c.ast : null;
  return lone && !scope.params.has(lone.name) ? { $: lone.name } : { expr: lone ? lone.name : synthetic(keyReads, state, scope) };
}

/** Where a finding on a lowered place is placed on its string: the names it read, and the string as a whole. */
function spansOf(c, wire, source) {
  const reads = readsOf(c.ast);
  const names = {};
  for (const [name, p] of reads.at) names[name] = p;
  return { names, source, whole: { at: 0, end: source.length }, synthetic: isObj(wire) && typeof wire.expr === "string" ? wire.expr : null, parts: Array.isArray(wire) ? wire.map((p) => p.$ ?? p.expr) : null };
}

/** `{doc, problems, warnings, changed, spans, textReads}`: the document with every value string in the wire form, what the panel would show as written, `warnings` the values of g.uptime whose period does not divide the clock's 30000 ms, the places lowered (JSON pointers, each with the offsets of the names it reads), and the text keys the document's own strings read.
 * `state`, when given, tells a text key from a number so the key is read as the kind the string reads it. `doc` is the same object when nothing changed. */
export function lowerValues(doc, state = null) {
  const problems = [], warnings = [], changed = [], spans = new Map(), alias = new Map(), textReads = new Set();
  const scope = { params: new Set(), points: false, texts: new Set() };   // the parameters of the component walked, whether a `points` is, and the names around it that a list of texts binds
  /* A text key may leave the wire form (it would read as a number there), so its read is kept here. A component's names are its instance's own. */
  function noteTextReads(names, pointer) {
    if (!pointer.startsWith("/components/")) for (const name of names) if (typeof state?.[name] === "string") textReads.add(name);
  }
  function value(s, key, owner, pointer, holder) {
    if (!s.includes("{")) return s;
    if (NAME_KEYS.has(key)) {
      problems.push({ rule: "value-name", pointer, what: `\`${key}\` holds a brace`, why: "a name is plain text and the panel would not find it",
        fix: key === "emit" ? "Write plain text, or `{\"$\": \".verb\"}` to take it from an item" : `Write the ${key} as plain text, with no braces`, at: s.indexOf("{"), end: s.indexOf("{") + 1 });
      return s;
    }
    const c = compileValue(s, scope.points && (owner === "line" || owner === "polygon"));   // a line's point reads `vw` and `vh` as units
    if (c.kind === "refused") {
      problems.push({ rule: c.error.code, pointer, what: c.error.what, why: "the panel would show this value as written", fix: c.error.fix, at: c.error.at, end: c.error.end, number: c.error.number });
      return s;
    }
    if (c.kind === "plain") return s;
    noteTextReads(c.names, pointer);
    const px = inPosition(key, holder) ? firstPx(c.ast) : null;
    if (px) {
      const text = s.slice(px.at, px.end), slot = key === "points" || holder === "points" ? "points" : "at";
      problems.push({ rule: "unit", pointer, what: `\`${text}\` is pixels in the \`${slot}\` value`, why: `\`${slot}\` is percent of the box, and the panel reads ${text} as ${px.value} percent`,
        fix: "Write percent of the box, 0 to 100: pixels need the box's size to convert", at: px.at, end: px.end });
      return s;
    }
    if (c.tick) for (const w of uptimePeriods(c.ast, key)) warnings.push({ rule: "uptime-period", pointer, ...w });
    if (FREE_TEXT_KEYS.has(key)) { changed.push(pointer); spans.set(pointer, spansOf(c, null, s)); return "…"; }
    if (key === "state" && owner === "while") return s;
    const drawn = NODE_TYPES.has(owner) || (SHAPE_TYPES.has(owner) && !Object.hasOwn(doc.components ?? {}, owner));   // a component may have a shape's name
    const instance = typeof owner === "string" && !drawn && !["class", "id", "type"].includes(key);
    const word = !instance && holder !== "params" && NO_TEXT_KEYS.has(key) && (key !== "cast" || (SOLIDS.has(owner) && holder !== "style")) ? wordResult(c.ast, key === "width" || key === "height" ? SIZE : LENGTH) : null;
    if (word) {
      problems.push({ rule: "value-color", pointer, what: `\`${key}\` is given ${s.slice(word.at, word.end)}, a colour or a word`, why: `\`${key}\` takes ${key === "cast" ? "a yes or no" : "a number"}, and the panel draws its default`, fix: NO_TEXT_KEYS.get(key), at: word.at, end: word.end });
      return s;
    }
    const wire = holder === "params" || instance ? paramWire(c, state, scope) : wireOf(c, key, owner, state, holder, scope);
    changed.push(pointer);
    spans.set(pointer, { ...spansOf(c, wire, s), key });
    return wire;
  }
  function entry(x, pointer, owner) {   /* a `while` entry: its `state` string is the condition */
    if (!isObj(x)) return x;
    const out = {};
    let touched = false;
    for (const [k, v] of Object.entries(x)) {
      const at = `${pointer}/${pointerSeg(k)}`;
      if (k === "state" && typeof v === "string" && v.includes("{")) {
        const c = compileValue(v);
        if (c.kind === "refused") { problems.push({ rule: c.error.code, pointer: at, what: c.error.what, why: "the panel would show this value as written", fix: c.error.fix, at: c.error.at, end: c.error.end, number: c.error.number }); out[k] = v; continue; }
        if (c.kind === "ok") { noteTextReads(c.names, at); Object.assign(out, whenWire(c, state, scope)); changed.push(at); alias.set(`${pointer}/$`, at); alias.set(`${pointer}/expr`, at); spans.set(at, { ...spansOf(c, null, v), key: "state" }); touched = true; continue; }
      }
      const seen = typeof v === "string" ? value(v, k, owner, at, "while") : walk(v, k, owner, at, "while");
      if (seen !== v) touched = true;
      out[k] = seen;
    }
    return touched ? out : x;
  }
  function walk(x, key, owner, pointer, holder) {
    if (Array.isArray(x)) {
      const saved = { ...scope };
      if (key === "points") scope.points = true;
      let out = x;
      x.forEach((v, i) => {
        const at = `${pointer}/${i}`;
        const seen = key === "while" ? entry(v, at, owner) : typeof v === "string" ? value(v, key, owner, at, holder) : walk(v, key, owner, at, holder);
        if (seen !== v) { if (out === x) out = [...x]; out[i] = seen; }
      });
      Object.assign(scope, saved);
      return key === "class" && out !== x ? out.filter((v) => v !== undefined) : out;
    }
    if (!isObj(x)) return x;
    const own = typeof x.type === "string" ? x.type : owner, out = {};
    const saved = { ...scope };
    if (/^\/components\/[^/]+$/.test(pointer)) scope.params = new Set(Object.keys(isObj(x.params) ? x.params : {}));
    if (key === "points") scope.points = true;
    scope.texts = listTexts(x, state, scope.texts);
    let touched = false;
    try {
      for (const [k, v] of Object.entries(x)) {
        const at = `${pointer}/${pointerSeg(k)}`;
        const seen = typeof v === "string" ? value(v, k, own, at, key) : walk(v, k, own, at, key);
        if (seen === undefined) { touched = true; continue; }
        if (seen !== v) touched = true;
        out[k] = seen;
      }
    } finally { Object.assign(scope, saved); }
    return touched ? out : x;
  }
  if (!isObj(doc)) return { doc, problems, warnings, changed, spans, alias, textReads };
  const out = {};
  let touched = false;
  for (const [k, v] of Object.entries(doc)) {
    const seen = VALUE_ROOTS.has(k) ? walk(v, k, null, `/${k}`) : v;
    if (seen !== v) touched = true;
    out[k] = seen;
  }
  return { doc: touched ? out : doc, problems, warnings, changed, spans, alias, textReads };
}

/** Where an old form stays valid, the one table (old-form-exceptions.json): a `$` the panel writes through, by the member it sits under, and the options an old form may carry. */
export const OLD_FORM_EXCEPTIONS = oldFormExceptions;
const WRITE_BACK = new Set(OLD_FORM_EXCEPTIONS.write_back);
const KEPT_OPTIONS = OLD_FORM_EXCEPTIONS.kept_options;
/** An old read form: an object with `$` or `expr` (not both) that is no node. */
/** Members whose own `value` is no value in braces beside options: a needle, a motion, a record of parameters. */
const RECORDS = new Set(["instance", "needle", "motion", "trend", ...Object.keys(oldFormExceptions.renamed), "options", "params", "binding", "classes", "children", "root"]);
const NEVER_KEPT = ["eq", "ne", "gt", "lt", "ge", "le", "then", "else"];
const isOld = (v) => isObj(v) && ("$" in v) !== ("expr" in v) && !("type" in v);

/** The old forms in a document the panel does not read as values: `{pointer, kind}` for each (`$`, `expr`, `compare`, `pick`, `list`). A `$` stays where a control
 * writes back, a form that carries `min`, `max` or `ease` stays, and what a watched `change` names is no read. */
export function oldValueForms(doc) {
  const found = [];
  function walk(x, key, pointer, parent) {
    if (Array.isArray(x)) {
      if (key === "text") { found.push({ pointer, kind: "list" }); return; }
      if (key === "change") return;
      x.forEach((v, i) => walk(v, key, `${pointer}/${i}`, parent));
      return;
    }
    if (!isObj(x)) return;
    /* a `$` stays under the write-back members, and as an entry of a repeat's `binding` (each names the state array it walks) */
    /* a compare or a pick is never kept, whatever holds it: the panel's parser keeps only a plain `$` under a write-back member, and a form with options */
    if (isOld(x) && key !== "change" && (NEVER_KEPT.some((k) => k in x) || (!("$" in x && (WRITE_BACK.has(key) || parent === "binding")) && !KEPT_OPTIONS.some((k) => k in x)))) {
      found.push({ pointer, kind: "expr" in x ? "expr" : ["then", "else"].some((k) => k in x) ? "pick" : ["eq", "ne", "gt", "lt", "ge", "le"].some((k) => k in x) ? "compare" : "$" });
    }
    else if (!("type" in x) && typeof x.value === "string" && x.value.includes("{") && !RECORDS.has(key) && ["step", "digits", "min", "max", "ease"].some((k) => k in x)) found.push({ pointer, kind: "options" });
    for (const [k, v] of Object.entries(x)) walk(v, k, `${pointer}/${pointerSeg(k)}`, key);
  }
  if (!isObj(doc)) return found;
  for (const [k, v] of Object.entries(doc)) if (VALUE_ROOTS.has(k)) walk(v, k, `/${k}`);
  return found;
}
