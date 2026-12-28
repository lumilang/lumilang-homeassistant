/* What a panel is sent of a resolved document's std scale instances (resolve() runs it last, FMT-5). Every literal
 * param of an instance, and every default that reads only such params, is folded to a number with fvalue.js's float32
 * evaluator (held bit for bit to the engine by test_value_v5.mjs); a dial's `majors` and `steps` counts are written;
 * the instance is written out (lumilangexpand.js, SPEC section 6); then every subtree that reads no name, or only the
 * index of a repeat with a literal count and gives one number at every index of it, is folded, a pick with a constant
 * condition takes its branch, and a shapes group's binding that folded to a number is substituted into its group; what
 * draws nothing is left out (a class name whose class is empty, an empty `class` or `style`, `hidden: false`). A param
 * bound to state, or written as an expression that reads, never folds. Where lumilangcheck refuses the written-out
 * document (a param that reads w, h or a unit inlined as text past 255 bytes or 8 levels), or an instance binds a param
 * to state, the instances stay shared with their folded params and `majors` written. Nothing folds across w/h, state,
 * g.uptime, a unit (mm needs the panel's dpi), fixed()/pad() or rand(). @req FMT-5 */
import { lumilangSchema } from "#data";
import { PLACEMENT, expand, isParamRef } from "./lumilangexpand.js";
import { REPEAT_COUNT_MAX, check } from "./lumilangcheck.js";
import { compileValue, evalValue } from "./fvalue.js";
import { numberOfDigits } from "./fnumber.js";
import { liveParams } from "./prune.js";

const NODE_TYPES = new Set(lumilangSchema.$defs.node.properties.type.enum);
/** The std components written out here; any other definition stays shared. */
export const STD_COMPONENTS = new Set(["scale_dial", "scale_horizontal", "scale_vertical", "ticks", "hand", "shadowed_ticks",
  "shadowed_needle", "bezel", "dome", "soft_shadow"]);

const isObj = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const FLOAT = new Float32Array(1), FLOAT_BITS = new Uint32Array(FLOAT.buffer);
const bits = (number) => { FLOAT[0] = number; return FLOAT_BITS[0]; };
const holdsStd = (doc) => isObj(doc.components) && Object.keys(doc.components).some((name) => STD_COMPONENTS.has(name));

/** The shortest decimal the engine reads back as the float32 `number` (numberOfDigits: its decimal reader), negative in
 * brackets. */
function literal(number) {
  const negative = number < 0 || Object.is(number, -0), size = Math.abs(number);
  let text = null;
  for (let precision = 1; precision <= 12 && text === null; precision++) {
    let digits = size.toPrecision(precision);
    if (/e/.test(digits)) digits = Number(digits).toFixed(20).replace(/0+$/, "").replace(/\.$/, "");
    if (bits(numberOfDigits(digits.replace(/^0+(?=\d)/, ""))) === bits(size)) text = digits;
  }
  if (text === null) text = String(size);
  return negative && size !== 0 ? `(-${text})` : text;
}

/** The one number expression `text` gives, bit for bit, at every index of the repeat `index` ({name, count}) where it
 * reads that index alone, or with no name at all; else undefined. */
function constant(text, index = null) {
  const compiled = compileValue(`{${text}}`);
  if (compiled.kind !== "ok" || compiled.tick || (compiled.units && compiled.units.length)) return undefined;
  if (compiled.names.length && !(index && compiled.names.every((name) => name === index.name))) return undefined;
  let number;
  for (let position = 0; position < (compiled.names.length ? index.count : 1); position++) {
    const result = evalValue(compiled, { lookup: () => position });
    if (result.text || result.nil || result.missing || result.dec >= 0 || result.pad || !Number.isFinite(result.num)) return undefined;
    if (position && bits(result.num) !== bits(number)) return undefined;
    number = result.num;
  }
  return number;
}

/** `text` with each `[start, end, replacement]` of `edits` written in, last first. */
function edited(text, edits) {
  let out = text;
  for (const [start, end, replacement] of edits.sort((one, other) => other[0] - one[0])) out = out.slice(0, start) + replacement + out.slice(end);
  return out;
}

const FREE = new Set(["var", "has", "i", "total", "tick"]);
const NOFOLD_CALLS = new Set(["fixed", "pad", "rand"]);
/** Whether subexpression `node` reads nothing but the index of `index` (null: nothing at all): no other name, no unit,
 * clock, text template or call whose result must stay. */
function readsOnly(node, index) {
  if (!node || typeof node !== "object") return true;
  if (node.t === "var") return index !== null && node.name === index.name;
  if (FREE.has(node.t) || node.t === "tpl" || (node.t === "num" && node.unit) || (node.t === "call" && NOFOLD_CALLS.has(node.name))) return false;
  return Object.values(node).every((part) => (Array.isArray(part) ? part.every((item) => readsOnly(item, index)) : readsOnly(part, index)));
}

/** `source` with every subexpression that reads nothing, or only the index of the repeat `index`, written as its number. */
function foldString(source, index = null) {
  const compiled = compileValue(source);
  if (compiled.kind !== "ok") return source;
  const edits = [];
  (function visit(node) {
    if (!node || typeof node !== "object") return;
    if (Array.isArray(node)) { node.forEach(visit); return; }
    if (node.t === "tpl") { node.parts.forEach(visit); return; }
    if (typeof node.at === "number" && node.t !== "num" && readsOnly(node, index)) {
      const number = constant(source.slice(node.at, node.end), index);
      if (number !== undefined) { edits.push([node.at, node.end, literal(number)]); return; }
    }
    if (node.t === "tern" && readsOnly(node.cond, index)) {
      const condition = constant(source.slice(node.cond.at, node.cond.end), index);
      if (condition !== undefined) {
        const pick = condition !== 0 ? node.yes : node.no;
        const inner = foldString(`{${source.slice(pick.at, pick.end)}}`, index).slice(1, -1);
        edits.push([node.at, node.end, `(${inner})`]);
        return;
      }
    }
    for (const part of Object.values(node)) if (typeof part === "object") visit(part);
  })(compiled.ast);
  return edited(source, edits);
}

/** A whole value string that folded to one literal: a number (or a quoted text) in place of the string. */
function settle(source, index = null) {
  const folded = foldString(source, index);
  const number = /^\{\(?(-?[0-9.]+)\)?\}$/.exec(folded);
  if (number) return Number(number[1]);
  const quoted = /^\{\('([^'{}]*)'\)\}$/.exec(folded) || /^\{'([^'{}]*)'\}$/.exec(folded);
  if (quoted) return quoted[1];
  return folded;
}

const FLAGS = new Set(["hidden", "disabled", "checked"]);
/** `value` with its value strings folded; `index` is the innermost repeat with an `as` and a literal count around them. */
function foldTree(value, key = null, index = null) {
  if (Array.isArray(value)) return value.map((item) => foldTree(item, key, index));
  if (isObj(value)) {
    const inner = value.type === "repeat" && typeof value.as === "string" && Number.isInteger(value.count) ? { name: value.as, count: Math.min(value.count, REPEAT_COUNT_MAX) } : index;   // the copies a panel builds
    const out = {};
    for (const [member, part] of Object.entries(value)) {
      out[member] = member === "expr" && typeof part === "string" ? foldString(`{${part}}`, index).slice(1, -1)
        : foldTree(part, member, member === "children" ? inner : index);
    }
    return out;
  }
  if (typeof value === "string" && value.includes("{") && key !== "id") {
    const folded = settle(value, index);
    return FLAGS.has(key) && typeof folded === "number" ? folded !== 0 : folded;
  }
  return value;
}

/** `source` with every name in `numbers` (name -> number) written as its literal. */
function withNumbers(source, numbers) {
  const compiled = compileValue(source);
  if (compiled.kind !== "ok") return source;
  const edits = [];
  (function visit(node) {
    if (!node || typeof node !== "object") return;
    if (Array.isArray(node)) { node.forEach(visit); return; }
    if (node.t === "var" && Object.hasOwn(numbers, node.name)) edits.push([node.at, node.end, literal(Math.fround(numbers[node.name]))]);
    for (const part of Object.values(node)) if (typeof part === "object") visit(part);
  })(compiled.ast);
  return edited(source, edits);
}

/** A shapes group's bindings that are plain numbers now: substituted into its subtree's expressions and dropped. */
function substituteBindings(value) {
  if (Array.isArray(value)) return value.map(substituteBindings);
  if (!isObj(value)) return value;
  if (value.type === "shapes" && isObj(value.binding)) {
    const numbers = {};
    for (const [name, binding] of Object.entries(value.binding)) {
      const settled = typeof binding === "number" ? binding : typeof binding === "string" ? settle(binding) : undefined;
      if (typeof settled === "number") numbers[name] = settled;
    }
    if (Object.keys(numbers).length) {
      const rewrite = (part) => {
        if (Array.isArray(part)) return part.map(rewrite);
        if (isObj(part)) {
          return Object.fromEntries(Object.entries(part).map(([member, item]) => [member, member === "expr" && typeof item === "string"
            ? withNumbers(`{${item}}`, numbers).slice(1, -1) : rewrite(item)]));
        }
        return typeof part === "string" && part.includes("{") ? settle(withNumbers(part, numbers)) : part;
      };
      const out = { ...value, binding: Object.fromEntries(Object.entries(value.binding).filter(([name]) => !Object.hasOwn(numbers, name))) };
      if (!Object.keys(out.binding).length) delete out.binding;
      out.children = rewrite(value.children);
      value = out;
    }
  }
  return Object.fromEntries(Object.entries(value).map(([member, part]) => [member, substituteBindings(part)]));
}

/** Each instance's literal params folded in `doc`: in its root and layers (`roots`) and in every kept definition; with
 * `live`, a folded default is written only where a part that can show reads it. */
function foldInstances(doc, roots = true, live = false) {
  const components = isObj(doc.components) ? doc.components : {};
  const walk = (node) => {
    if (Array.isArray(node)) { node.forEach(walk); return; }
    if (!isObj(node)) return;
    const definition = typeof node.type === "string" && Object.hasOwn(components, node.type) ? components[node.type] : null;
    if (definition && isObj(definition.params)) foldParams(node, definition, live);
    for (const part of Object.values(node)) walk(part);
  };
  if (roots) {
    walk(doc.root);
    (doc.layers || []).forEach((layer) => walk(layer));
  }
  // an instance inside a kept definition (a dial in a document's own gauge component) folds alike: what it writes as a
  // literal is the same in every use of that definition
  for (const [name, component] of Object.entries(components)) if (!STD_COMPONENTS.has(name) && isObj(component)) walk(component.root);
}

/** The params of `instance` of `definition` that are known numbers written on it, with `majors`, `steps` and the
 * computed defaults they give. */
function foldParams(instance, definition, live) {
  const params = definition.params, known = {};
  for (const [name, value] of Object.entries(params)) if (typeof value === "number") known[name] = value;
  for (const [name, value] of Object.entries(instance)) {
    if (!Object.hasOwn(params, name)) continue;
    if (typeof value === "number") known[name] = value;
    else if (typeof value === "boolean") known[name] = value ? 1 : 0;
    else if (typeof value === "string" && typeof settle(value) === "number") known[name] = settle(value);   // a literal written as `{number}`
    else delete known[name];   // a state binding or an expression that reads is never known, whatever its default
  }
  // a dial's `majors`, its number run's count (a repeat count is a literal): floor((ticks - 1) / major_every) + 1, 0
  // with its numbers off (every one would be hidden)
  if (Object.hasOwn(params, "majors") && !Object.hasOwn(instance, "majors")
      && (known.labels === 0 || (Number.isInteger(known.ticks) && Number.isInteger(known.major_every))))
    instance.majors = known.majors = known.labels === 0 ? 0 : Math.floor((known.ticks - 1) / Math.max(1, known.major_every)) + 1;
  // a dial's `steps`, its tick run's count: ticks - 1 (its last tick is never the run's)
  if (Object.hasOwn(params, "steps") && !Object.hasOwn(instance, "steps") && Number.isInteger(known.ticks) && known.ticks >= 1)
    instance.steps = known.steps = known.ticks - 1;
  let moved = true;
  for (let round = 0; moved && round < 12; round++) {
    moved = false;
    for (const [name, value] of Object.entries(params)) {
      if (Object.hasOwn(known, name) || Object.hasOwn(instance, name) || typeof value !== "string" || !value.startsWith("{")) continue;
      const compiled = compileValue(value);
      if (compiled.kind !== "ok" || compiled.tick || !compiled.names.every((read) => Object.hasOwn(known, read))) continue;
      const result = evalValue(compiled, { lookup: (read) => known[read] });
      if (result.text || result.nil || result.missing) continue;
      known[name] = result.num;
      moved = true;
    }
  }
  // a shared instance takes only the params its parts that can show read: a folded param nothing reads costs its parse
  const read = live ? liveParams(definition, instance) : null;
  const wanted = (name) => !read || read.has("\0refused") || read.has(name);
  for (const [name, value] of Object.entries(known)) if (!Object.hasOwn(instance, name) || typeof instance[name] !== "number") {
    if ((typeof params[name] === "string" && wanted(name)) || Object.hasOwn(instance, name)) instance[name] = value;
  }
}

/** Each std definition's instances in `doc`, by name: in its root, layers and every definition's root. */
function stdUses(doc) {
  const components = doc.components, uses = new Map();
  const walk = (node) => {
    if (Array.isArray(node)) { node.forEach(walk); return; }
    if (!isObj(node)) return;
    if (typeof node.type === "string" && STD_COMPONENTS.has(node.type) && isObj(components[node.type])) uses.set(node.type, [...(uses.get(node.type) ?? []), node]);
    Object.values(node).forEach(walk);
  };
  walk([doc.root, doc.layers, Object.values(components).map((component) => (isObj(component) ? component.root : null))]);
  return uses;
}

/** Each std definition's computed defaults that every instance of it in `doc` states as a number, written as 0: the
 * panel never reads them, and their text costs its parse. */
function shortDefaults(doc) {
  for (const [name, instances] of stdUses(doc)) {
    const params = doc.components[name].params;
    if (!isObj(params)) continue;
    for (const [param, value] of Object.entries(params))
      if (typeof value === "string" && value.startsWith("{") && instances.every((instance) => typeof instance[param] === "number")) params[param] = 0;
  }
}

/** Whether a std instance passes a param as a state binding (`{"$": key}`): written out, it would land inside an
 * expression, where a binding cannot stand; such a document keeps its instances shared. */
function bindsState(doc) {
  let found = false;
  const walk = (node) => {
    if (found || !node || typeof node !== "object") return;
    if (Array.isArray(node)) { node.forEach(walk); return; }
    if (typeof node.type === "string" && STD_COMPONENTS.has(node.type) && Object.hasOwn(doc.components, node.type))
      found = Object.entries(node).some(([member, value]) => member !== "children" && JSON.stringify(value ?? null).includes('"$"'));
    Object.values(node).forEach(walk);
  };
  walk(doc.root);
  walk(doc.layers);
  return found;
}

const refused = (doc) => check(doc).filter((finding) => finding.severity === "error").length;

/** `out` with its top-level keys and its definitions in `doc`'s order, new ones after: the panel reads a document in
 * order, and a definition read after the root costs it RAM (pages_sonos +270 B, nothing else changed). */
function inOrder(out, doc) {
  const order = (object, like) => {
    const ordered = {};
    for (const key of Object.keys(like)) if (Object.hasOwn(object, key)) ordered[key] = object[key];
    for (const key of Object.keys(object)) if (!Object.hasOwn(ordered, key)) ordered[key] = object[key];
    return ordered;
  };
  const ordered = order(out, doc);
  if (isObj(ordered.components) && isObj(doc.components)) ordered.components = order(ordered.components, doc.components);
  return ordered;
}

/** `doc` without what draws nothing, which the written-out instances carry: a class name whose class is empty, an
 * empty `class` or `style`, `hidden: false` (no class or style states `hidden`), and an empty class nothing names now. */
function withoutNoops(doc) {
  const classes = isObj(doc.classes) ? doc.classes : {};
  const empty = new Set(Object.keys(classes).filter((name) => isObj(classes[name]) && !Object.keys(classes[name]).length));
  const hides = JSON.stringify(classes).includes('"hidden"');
  const walk = (node) => {
    if (Array.isArray(node)) { node.forEach(walk); return; }
    if (!isObj(node)) return;
    if (typeof node.type === "string") {
      if (Array.isArray(node.class)) node.class = node.class.filter((name) => !(typeof name === "string" && empty.has(name)));
      if (typeof node.class === "string" && empty.has(node.class)) delete node.class;
      if (Array.isArray(node.class) && !node.class.length) delete node.class;
      if (isObj(node.style) && !Object.keys(node.style).length) delete node.style;
      if (node.hidden === false && !hides && !(isObj(node.style) && Object.hasOwn(node.style, "hidden"))) delete node.hidden;
    }
    Object.values(node).forEach(walk);
  };
  walk([doc.root, doc.layers, Object.values(doc.components ?? {})]);
  const named = JSON.stringify({ ...doc, classes: undefined });
  for (const name of empty) if (!named.includes(JSON.stringify(name).slice(1, -1))) delete classes[name];
  if (isObj(doc.classes) && !Object.keys(doc.classes).length) delete doc.classes;
  return doc;
}

/** `doc` with its std scale instances written out and folded. */
function written(doc) {
  let out = structuredClone(doc);
  const kept = {};
  for (const name of Object.keys(out.components)) if (!STD_COMPONENTS.has(name)) { kept[name] = out.components[name]; delete out.components[name]; }
  foldInstances(out);
  const expanded = expand(out, NODE_TYPES);
  if (!expanded.tooBig) out = expanded.doc;
  if (Object.keys(kept).length) {
    // a std definition still used inside a kept definition stays, as resolved: those instances are not written out
    const keep = { ...kept };
    const used = new Set();
    const scan = (value) => {
      if (Array.isArray(value)) value.forEach(scan);
      else if (isObj(value)) { if (typeof value.type === "string") used.add(value.type); Object.values(value).forEach(scan); }
    };
    for (let grow = true; grow;) {
      grow = false;
      used.clear();
      scan(Object.values(keep));
      for (const type of used) if (!Object.hasOwn(keep, type) && Object.hasOwn(doc.components, type)) { keep[type] = doc.components[type]; grow = true; }
    }
    out.components = { ...(out.components || {}), ...keep };
    foldInstances(out, false);
  }
  return withoutNoops(substituteBindings(foldTree(substituteBindings(foldTree(out)))));
}

/** Names an expression reads for itself, before any param: a point's units and size, a repeat's index and count, the clock. */
const OWN_NAMES = ["vw", "vh", "mm", "px", "pct", "w", "h", "progress", "i", "total", "tick"];

/** The names `value` (a definition's body or params) reads in its expressions or takes by `{"param"}` (`read`), asks
 * `has()` of (`asked`) and binds or reads as its own (`bound`: a repeat's `as`, a binding's names, OWN_NAMES). */
function namesIn(value, key = null, names = { read: new Set(), asked: new Set(), bound: new Set(OWN_NAMES) }) {
  if (Array.isArray(value)) value.forEach((item) => namesIn(item, key, names));
  else if (isParamRef(value)) names.read.add(value.param);
  else if (isObj(value)) {
    if (typeof value.as === "string") names.bound.add(value.as).add(`${value.as}_total`);
    if (isObj(value.binding)) for (const name of Object.keys(value.binding)) names.bound.add(name);
    for (const [member, part] of Object.entries(value)) namesIn(member === "expr" && typeof part === "string" ? `{${part}}` : part, member, names);
  } else if (typeof value === "string" && value.includes("{") && key !== "id") {
    const compiled = compileValue(value);
    (function visit(node) {
      if (!node || typeof node !== "object") return;
      if (Array.isArray(node)) { node.forEach(visit); return; }
      if (node.t === "var") names.read.add(node.name);
      if (node.t === "has") names.asked.add(node.name);
      for (const part of Object.values(node)) if (typeof part === "object") visit(part);
    })(compiled.kind === "ok" ? compiled.ast : null);
  }
  return names;
}

/** Whether `value` is a literal with nothing to read: a text with no `{`, or a list or object of such, no `$`, `param` or
 * `expr` in it. */
const plain = (value) => (typeof value === "string" ? !value.includes("{") && value !== ""
  : Array.isArray(value) ? value.every(plain)
    : isObj(value) ? !["$", "param", "expr"].some((member) => Object.hasOwn(value, member)) && Object.values(value).every((part) => typeof part === "number" || plain(part))
      : false);

/** `value` with each param of `numbers` written as its number, and each of `texts` where a `{"param"}` stands. */
function withParams(value, numbers, texts, key = null) {
  if (Array.isArray(value)) return value.map((item) => withParams(item, numbers, texts, key));
  if (isParamRef(value) && Object.hasOwn(numbers, value.param)) return numbers[value.param];
  if (isParamRef(value) && Object.hasOwn(texts, value.param)) return structuredClone(texts[value.param]);
  if (isObj(value)) {
    return Object.fromEntries(Object.entries(value).map(([member, part]) => [member, member === "expr" && typeof part === "string"
      ? withNumbers(`{${part}}`, numbers).slice(1, -1) : withParams(part, numbers, texts, member)]));
  }
  return typeof value === "string" && value.includes("{") && key !== "id" ? withNumbers(value, numbers) : value;
}

/** Each std definition one instance alone uses, with that instance's literal params (and the defaults it leaves) written
 * into it and what they make constant folded: the instance keeps only the params it binds or writes as an expression.
 * A text, style or list goes in only where a `{"param"}` takes it, never into a `class` (read in the instance's scope)
 * or an expression; a param asked by `has()`, named like one of the body's own names or like a placing key stays.
 * Returns how many definitions it folded. */
function foldSingleUse(doc) {
  let changed = 0;
  for (const [name, instances] of holdsStd(doc) ? stdUses(doc) : []) {
    const definition = doc.components[name], instance = instances[0];
    if (instances.length !== 1 || !isObj(definition.params)) continue;
    const names = namesIn([definition.root, definition.params]);
    const classed = namesIn(classPositions(definition.root)).read;
    const numbers = {}, texts = {};
    for (const [param, fallback] of Object.entries(definition.params)) {
      const value = Object.hasOwn(instance, param) ? instance[param] : fallback;
      if (PLACEMENT.has(param) || names.bound.has(param) || names.asked.has(param)) continue;
      if (typeof value === "number") numbers[param] = value;
      else if (plain(value) && !classed.has(param) && !expressionReads(definition, param)) texts[param] = value;
    }
    const folded = [...Object.keys(numbers), ...Object.keys(texts)];
    if (!folded.length) continue;
    const params = withParams(definition.params, numbers, texts), root = withParams(definition.root, numbers, texts);
    for (const param of folded) delete params[param];
    const left = namesIn([root, params]);
    if (folded.some((param) => left.read.has(param))) continue;   // a reference the rewrite did not reach: keep the param
    for (const param of folded) delete instance[param];
    doc.components[name] = { ...definition, params: foldTree(params), root: substituteBindings(foldTree(substituteBindings(foldTree(root)))) };
    changed++;
  }
  return changed;
}

/** Every `class` value in `value`. */
function classPositions(value, found = []) {
  if (Array.isArray(value)) value.forEach((item) => classPositions(item, found));
  else if (isObj(value)) for (const [member, part] of Object.entries(value)) (member === "class" ? found.push(part) : classPositions(part, found));
  return found;
}

/** Whether an expression of `definition` (not a `{"param"}`) reads `param`. */
const expressionReads = (definition, param) => namesIn(JSON.parse(JSON.stringify([definition.root, definition.params],
  (member, value) => (isParamRef(value) ? null : value)))).read.has(param);

/** `doc` with what folds of its single-use std definitions folded, unless lumilangcheck refuses more of it than
 * `refusals()`, the count of `doc`'s own. */
function withSingleUse(doc, refusals) {
  const folded = structuredClone(doc);
  return foldSingleUse(folded) && refused(folded) <= refusals() ? folded : doc;
}

/** `doc` (a resolved document) with its std scale instances written out and folded, or where lumilangcheck refuses that,
 * with their folded params and `majors` written; `doc` itself when it holds none. */
export function specialise(doc) {
  if (!isObj(doc) || !holdsStd(doc)) return doc;
  const out = bindsState(doc) ? null : written(doc);
  const refusals = out && refused(out);
  if (out && refusals <= refused(doc)) return withSingleUse(inOrder(out, doc), () => refusals);
  const shared = structuredClone(doc);
  foldInstances(shared, true, true);
  shortDefaults(shared);
  return withSingleUse(shared, () => refused(shared));
}
