/* What lumilang.schema.json says a document may contain, asked two ways: what
 * may be written at a position (propertiesAt/describe - hover, autocomplete)
 * and what is wrong with a document (schemaErrors). The schema is the only
 * source: a property this file says nothing about is one the schema says
 * nothing about.
 *
 * Used by lumilangcheck.js, tools/lumilang-lsp and docs/verify_validation.mjs.
 *
 * @req WEB-8
 */
// A namespace import, not `{ Draft07 }`: json-schema-library has no
// "exports" map, so a bundler (Vite/Rollup, resolving its real ESM
// "module" build - named exports, no default) and plain Node (resolving
// its CJS "main" build via a synthetic default export, since Node's own
// static export-detection cannot see a named export through it) disagree
// on which of `Draft07`/`default.Draft07` exists. A namespace import
// captures whichever shape is real either way; the fallback below picks it.
import * as jsonSchemaLibrary from "json-schema-library";
import { entryFor, explainError, nearest, parentBox } from "./lumilangwords.js";

const Draft07 = jsonSchemaLibrary.Draft07 || jsonSchemaLibrary.default.Draft07;

// No JSON import in this file: it runs both under plain node (via
// lumilangcheck.js) and bundled by Vite/Rollup for the docs editor, and no
// single import-assertion keyword spans both - node 18.19 (CI's pool) only
// ever had `assert`, node 24 removed `assert` in favor of `with` entirely,
// and neither is needed by Vite's own built-in JSON handling. Checked
// directly, not assumed (2026-09-24): `with` threw a SyntaxError on node
// 18.19 on the real CI runner; `assert` then threw a *different*
// SyntaxError on node 24, used to verify this fix. init() below takes the
// already-parsed schema instead, each caller loading it however suits its
// own environment (@req WEB-8).
let draft = null;
/* step()'s answers by `$ref` of a parent's `children` items, then by the child's `type`: the `$defs` typeOnly() holds for. */
let steps = new Map();
/* valueError()'s `$ref` targets, by the schema object naming them. */
let refs = new WeakMap();
/* explainError()'s view of the schema: which node types take a key, and the keys a style takes. */
let kindsByKey = new Map();
let styleKeys = new Set();
const PATTERNS = new Map();
const pattern = (src) => PATTERNS.get(src) ?? PATTERNS.set(src, new RegExp(src, "u")).get(src);

/** Must be called once, with lumilang.schema.json's parsed contents, before any
 * other export here is used. */
export function init(schema) {
  draft = new Draft07(schema);
  const defs = schema.$defs ?? {};
  steps = new Map(Object.keys(defs).filter((k) => typeOnly(defs[k], defs)).map((k) => [`#/$defs/${k}`, new Map()]));
  refs = new WeakMap();
  styleKeys = new Set(Object.keys(defs.style?.properties ?? {}));
  kindsByKey = new Map();
  for (const [name, def] of Object.entries(defs).filter(([name]) => name.startsWith("node_"))) {
    for (const key of Object.keys(def.properties ?? {})) kindsByKey.set(key, [...(kindsByKey.get(key) ?? []), name.slice("node_".length)]);
  }
}

const COMBINATORS = ["if", "allOf", "anyOf", "oneOf", "not", "dependencies", "dependentSchemas", "$ref"];

/* True when a child of this `$defs` entry (a node, a shape) resolves by its `type` alone: every `allOf`
 * entry an `if` on `type` and nothing else, each branch a kind with no condition of its own. step() then
 * answers each `type` once, whichever parent holds the child. */
function typeOnly(def, defs) {
  const keys = (o) => Object.keys(o || {}).sort().join();
  const onType = (t) => keys(t) === "const" || (keys(t) === "enum" && Array.isArray(t.enum));
  if (!Array.isArray(def?.allOf) || keys(def.properties) !== "type" || COMBINATORS.some((k) => k !== "allOf" && k in def)) return false;
  return def.allOf.every((e) => keys(e) === "if,then" && keys(e.if) === "properties,required" && keys(e.if.properties) === "type"
    && onType(e.if.properties.type) && JSON.stringify(e.if.required) === '["type"]' && keys(e.then) === "$ref"
    && e.then.$ref.startsWith("#/$defs/") && !COMBINATORS.some((k) => k in (defs[e.then.$ref.slice(8)] ?? { if: 1 })));
}

/* Draft07 against a 2020-12 schema, deliberately: json-schema-library 9
 * ships no 2019/2020 draft, and the differences that reach this file -
 * `$defs`/`$ref` resolution, and `$defs/node`'s per-node-kind `if/then`
 * chain (2026-09-19) - it handles, but `getSchema({pointer, data})` alone
 * does NOT evaluate that chain: it returns the base `node` schema
 * (`properties: {t}` only, no `additionalProperties`), `allOf` still
 * attached and unresolved. Checked directly, not assumed:
 * `getSchema({pointer:"#/root", data:{root:{t:"box"}}})` came back with
 * `properties` = `{t}` alone, so `propertiesAt()` was silently offering
 * only `t` for every node kind, in hover, autocomplete AND (once this file
 * grew a schema-error lint) an `additionalProperties` check that could
 * never fire - found while restoring that lint and verified against the
 * shipped `at()`, not a hypothetical. `resolveAllOf(nodeValue, schema)`
 * is the library's own call for exactly this - matching `nodeValue.t`
 * against each `if/then` branch and merging in the one that fires - and
 * `at()` below now takes that second step. @req WEB-8
 *
 * The one thing it does not do is carry a `description` down onto a
 * resolved value schema, so nothing here asks it to: a property's
 * documentation is read off its PARENT's `properties` map, which is where
 * the schema actually writes it. `#/styles/pill/radius` resolves to a
 * string with no description; `#/styles/pill` resolves to the style class,
 * whose `properties.radius.description` is the sentence a reader wants. */

function valueAt(data, pointer) {
  const segs = (pointer.startsWith("#") ? pointer.slice(1) : pointer).split("/").filter(Boolean);
  let v = data;
  for (const seg of segs) {
    if (v == null) return undefined;
    v = v[seg];
  }
  return v;
}

/* getSchema loses a `$ref` under an additionalProperties map (a class's `when`) or a `oneOf` (a `while` entry) and answers with the data's own keys. */
const fromData = (s, v) => !!s?.properties && !!v && typeof v === "object"
  && JSON.stringify(Object.keys(s.properties)) === JSON.stringify(Object.keys(v));

/* A `oneOf`/`anyOf` of alternatives: the object one the data picks - by the key it requires (a
 * `while` entry's `state`, `$` or `expr`) - or, where nothing is chosen yet (`{}`), every object
 * alternative's properties together, so completion offers the choice. */
function alternativeOf(own, v) {
  const alts = (own.oneOf || own.anyOf).map((o) => (o.$ref ? draft.resolveRef(o) : o)).filter((o) => o.properties);
  if (!alts.length) return own;
  const obj = v && typeof v === "object" && !Array.isArray(v);
  const picked = obj && alts.find((o) => (o.required || []).every((r) => r in v) && (o.required || []).length);
  if (picked) return picked;
  if (alts.length === 1) return alts[0];
  return { type: "object", properties: Object.assign({}, ...alts.map((o) => o.properties)) };
}

/* The schema a pointer's parent writes for it: a property, an additionalProperties map's value or
 * an array's item, $ref resolved. An array whose own schema came back from its data is read the
 * same way off its own parent in turn. */
function ownSchema(data, pointer) {
  const segs = (pointer.startsWith("#") ? pointer.slice(1) : pointer).split("/").filter(Boolean);
  if (!segs.length) return null;
  const up = `#/${segs.slice(0, -1).join("/")}`;
  let parent = at(data, up);
  if (parent?.type === "array" && Array.isArray(valueAt(data, up))) parent = ownSchema(data, up) || parent;
  let own = parent?.properties?.[segs[segs.length - 1]];
  if (!own && typeof parent?.additionalProperties === "object") own = parent.additionalProperties;
  if (!own && parent?.items && typeof parent.items === "object") own = parent.items;
  return own?.$ref ? draft.resolveRef(own) : own || null;
}

function fromParent(data, pointer) {
  let own = ownSchema(data, pointer);
  if (own?.oneOf || own?.anyOf) own = alternativeOf(own, valueAt(data, pointer));
  return own?.properties ? own : null;
}

function at(data, pointer) {
  try {
    let s = draft.getSchema({ pointer, data }) || null;
    if (s && s.allOf) s = draft.resolveAllOf(valueAt(data, pointer), s) || s;
    if (s && !s.properties && (s.oneOf || s.anyOf)) return alternativeOf(s, valueAt(data, pointer));
    /* An empty object has picked no alternative yet: its parent's schema offers them all. */
    const v = valueAt(data, pointer);
    if (v && typeof v === "object" && !Array.isArray(v) && !Object.keys(v).length) return fromParent(data, pointer) || s;
    if (!s?.properties && !s?.items && pointer.split("/").length > 2) return fromParent(data, pointer) || s;
    return fromData(s, valueAt(data, pointer)) ? fromParent(data, pointer) || s : s;
  } catch {
    // A pointer into a half-typed document does not resolve, which is the
    // normal state of a document being edited rather than an error.
    return null;
  }
}

/** The schema of every property that may appear at `pointer`, as
 * {name, description, type, enum} - what completion offers and what hover
 * reads. Empty when the schema does not constrain this position. */
export function propertiesAt(data, pointer) {
  const s = at(data, pointer);
  const props = s && s.properties;
  if (!props) return [];
  return Object.entries(props).map(([name, own]) => {
    // A $ref property keeps its words in the $defs entry it names, not in the one that entry names in turn.
    const named = own.$ref?.startsWith("#/$defs/") ? draft.rootSchema.$defs?.[own.$ref.slice(8)] : null;
    const p = own.$ref ? { ...draft.resolveRef(own), ...(named?.description ? { description: named.description } : {}), ...own } : own;
    return {
      name,
      description: p.description || "",
      type: Array.isArray(p.type) ? p.type.join(" | ") : p.type || "",
      values: p.enum || [],
    };
  });
}

/** One property's documentation, or null. `pointer` is its parent. */
export function describe(data, pointer, key) {
  const found = propertiesAt(data, pointer).find((p) => p.name === key);
  if (!found) return null;
  if (!found.description && !found.type && !found.values.length) return null;
  return found;
}

/* WEB-8's own note: a single draft.validate(wholeDocument) call revalidates
 * every node through its $defs/node if/then chain, combinatorially, at every
 * depth - measured 0.5-2.8s on the smallest real examples and never
 * returning at all on five of the ten. getSchema({pointer, data}) (at(),
 * above) resolves one pointer in isolation, but it still walks EVERY
 * intervening ancestor's own if/then chain from the document root on each
 * call - cheap for the single one-off lookup a hover/autocomplete keystroke
 * makes, but summed over every node in a real tree it is still
 * combinatorial-with-depth, not linear: measured directly on `heatpump`
 * (108 nodes, 7 levels deep), per-node cost climbed from ~1ms near the root
 * to 13-14ms at its deepest nodes, 951ms total - a real regression this
 * file's own claim below did not yet hold for a document this deep.
 *
 * The fix is incremental resolution: walkNodes() below visits a node's
 * ancestors before the node itself, so by the time a child is reached its
 * PARENT's own schema is already resolved. Stepping from that parent schema
 * with a one-segment relative pointer (`#/children/0`, not the full
 * document-absolute path) asks getSchema to walk one level, not the whole
 * chain of ancestors again - the same `draft.step()` mechanism getSchema
 * itself uses internally, just started midway instead of from the top. This
 * turns the same oneOf cost from combinatorial-with-depth into genuinely
 * linear-in-node-count: heatpump dropped from 951ms to well under 100ms
 * (verified directly, not assumed - `docs/verify_validation.mjs`).
 * @req WEB-8 */

function typeOf(v) {
  if (v === null) return "null";
  if (Array.isArray(v)) return "array";
  return typeof v === "number" ? "number" : typeof v;
}

function typeOk(v, want) {
  const types = Array.isArray(want) ? want : [want];
  return types.some((t) => t === typeOf(v) || (t === "integer" && typeOf(v) === "number" && Number.isInteger(v)));
}

/** This node's schema, stepped from its already-resolved PARENT schema by
 * one relative segment rather than re-walked from the document root - then
 * resolved the same second step `at()` takes, against `childValue` (this
 * node's own value, needed to pick its `if/then` branch). `seg` is
 * `children/0` or `each`. */
function step(parentSchema, parentNode, seg, childValue) {
  if (!parentSchema) return null;
  const kids = parentSchema.properties?.children;
  const memo = kids && seg.startsWith("children/") && typeOf(childValue) === "object" && !COMBINATORS.some((k) => k in parentSchema || k in kids)
    ? steps.get(kids.items?.$ref) : null;
  const key = memo && ("type" in childValue ? JSON.stringify(childValue.type) : "");
  if (memo?.has(key)) return memo.get(key);
  let s;
  try {
    s = draft.getSchema({ schema: parentSchema, data: parentNode, pointer: `#/${seg}` }) || null;
    if (s && s.allOf) s = draft.resolveAllOf(childValue, s) || s;
  } catch {
    s = null;
  }
  memo?.set(key, s);
  return s;
}

// Node-valued keys: walkNodes() validates what they hold, each against its own branch.
const WALKED = new Set(["root", "layers", "children", "each"]);

/* Every schema error is refused by the panel; MESSAGES.md's "why" is that, said once. */
const REFUSED = "the document is refused";

/** One error: `what` is wrong, `fix` mends it, `data` what an editor's quick fix needs; `message` is what and why. */
const schemaError = (pointer, [, what, fix, data, meta]) => ({ pointer, what, why: REFUSED, fix, message: `${what}: ${REFUSED}`, ...(data ? { data } : {}), ...(meta ?? data ? { meta: meta ?? data } : {}) });

/* A short list of a schema's allowed values for a fix: the first six, then an ellipsis. */
const options = (vals) => vals.slice(0, 6).map((v) => JSON.stringify(v)).join(", ") + (vals.length > 6 ? ", ..." : "");

/** One node's own schema errors against its already-resolved schema `s`:
 * required keys, and every property value to any depth except WALKED. */
function nodeErrors(pointer, node, s) {
  if (typeOf(node) !== "object") return [schemaError(pointer, ["", `this is ${a(typeOf(node))}, not a node`, "Write the node as a JSON object with a `type`"])];
  if (!s) return [];
  const out = [];
  for (const req of s.required || []) {
    if (!(req in node)) out.push(schemaError(pointer, ["", `\`${req}\` is missing`, `Add \`${req}\``, { code: "required", name: req }]));
  }
  const props = s.properties || {};
  for (const [key, val] of Object.entries(node)) {
    const found = props[key] ? valueError(val, props[key], !WALKED.has(key))
      : s.additionalProperties === false ? ["", `\`${key}\` is not a property of ${pointer === "#" ? "the document" : a(node.type ?? "node")}`, UNKNOWN_FIX, { code: "unknown-property", name: key }] : null;
    if (found) out.push(schemaError(`${pointer}/${key}${found[0]}`, found));
  }
  return out;
}

const UNKNOWN_FIX = "Remove it, or correct its spelling";

const a = (t) => (/^[aeiou]/.test(t) ? `an ${t}` : `a ${t}`);

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/** [relative pointer, what, fix, data?] for what is wrong with `val` against `p`,
 * or null: the draft 2020-12 subset lumilang.schema.json uses. `deep` false stops
 * at the value's own type; `data` ({code, ...}) is what a fix needs. */
function valueError(val, p, deep = true) {
  if (p && p.$ref) {
    if (!refs.has(p)) refs.set(p, draft.resolveRef(p));
    p = refs.get(p);
  }
  if (!p || typeof p !== "object") return null;
  const own = ownError(val, p);
  if (own || !deep) return own;
  const alt = p.anyOf ? altError(val, p.anyOf, true) : p.oneOf ? altError(val, p.oneOf, false) : null;
  return composedError(val, p) || alt || scalarError(val, p) || arrayError(val, p) || objectError(val, p);
}

/** const, enum, type and pattern: what a value is, without looking inside it. */
function ownError(val, p) {
  if ("const" in p && !same(val, p.const)) return ["", `${JSON.stringify(val)} is not the value this takes`, `Write ${JSON.stringify(p.const)}`, undefined, { code: "const", value: p.const }];
  if (p.enum && !p.enum.some((e) => same(e, val))) {
    return ["", `${JSON.stringify(val)} is not a value this takes`, `Use one of ${options(p.enum)}`, { code: "enum", value: val, options: p.enum }];
  }
  if (p.type && !typeOk(val, p.type)) {
    const want = [].concat(p.type).map(a).join(" or ");
    return ["", `this is ${a(typeOf(val))} where ${want} goes`, `Write ${want}`, undefined, { code: "type", want: [].concat(p.type) }];
  }
  if (p.pattern && typeof val === "string" && !pattern(p.pattern).test(val)) {
    return ["", `${JSON.stringify(val)} is not in the form this takes`, `Write it to match ${p.pattern}`, undefined, { code: "pattern", pattern: p.pattern }];
  }
  /* A `not` on a pattern only: a structural `not` (an action on `on.change`) is lumilangcheck.js's own rule, said better. */
  if (p.not?.pattern && typeof val === "string" && pattern(p.not.pattern).test(val)) return ["", `${JSON.stringify(val)} is not a value this takes`, "Write another value", undefined, { code: "not" }];
  return null;
}

function composedError(val, p) {
  for (const sub of p.allOf || []) {
    const e = valueError(val, sub);
    if (e) return e;
  }
  const branch = p.if ? (valueError(val, p.if) ? p.else : p.then) : null;
  return branch ? valueError(val, branch) : null;
}

/** anyOf (one or more matches) or oneOf (exactly one) over `alts`. */
function altError(val, alts, anyOf) {
  const errs = alts.map((b) => valueError(val, b));
  const ok = errs.filter((e) => !e).length;
  if (ok === 1 || (anyOf && ok > 1)) return null;
  if (ok > 1) return ["", `this reads as ${ok} different forms at once`, "Drop the keys that belong to the other forms"];
  const typed = errs.find((e, i) => e[0] || !valueError(val, alts[i], false));
  return typed || ["", "this matches none of the forms this property takes", `Write one of: ${formsText(alts)}`, undefined, { code: "form" }];
}

/* The shapes a property's alternatives take, as an author writes them: a list such as [0, 50], {x, y}, a number. An
 * old read form (an object with `$` or `expr`) is never offered. */
function formsText(alts) {
  const shape = (b) => {
    const r = b?.$ref ? draft.resolveRef(b) : b;
    if (!r) return null;
    if (r.type === "object" && r.properties) {
      const keys = Object.keys(r.properties);
      if (keys.includes("$") || keys.includes("expr")) return null;
      const groups = (r.oneOf || r.anyOf || []).map((g) => g.required).filter((g) => g?.length);
      return groups.length ? groups.map((g) => `{${g.join(", ")}}`).join(", ") : `{${keys.slice(0, 4).join(", ")}}`;
    }
    if (r.anyOf || r.oneOf) return (r.anyOf || r.oneOf).map(shape).filter(Boolean).join(", ");
    if ("const" in r) return JSON.stringify(r.const);
    if (r.enum) return r.enum.slice(0, 6).map((e) => JSON.stringify(e)).join(", ");
    if (r.type === "array") return `a list of ${r.minItems === r.maxItems && r.minItems ? r.minItems : "several"}, such as [${Array.from({ length: Math.min(r.minItems || 1, 3) }, (_, n) => n * 50).join(", ")}]`;
    return r.type ? a([].concat(r.type)[0]) : null;
  };
  return [...new Set(alts.map(shape).filter(Boolean))].join("; ") || "the form its description gives";
}

function scalarError(val, p) {
  if (typeof val === "number") {
    if (p.minimum !== undefined && val < p.minimum) return ["", `${val} is below the least value, ${p.minimum}`, `Use ${p.minimum} or more`, undefined, { code: "range", limit: p.minimum, side: "min" }];
    if (p.maximum !== undefined && val > p.maximum) return ["", `${val} is above the greatest value, ${p.maximum}`, `Use ${p.maximum} or less`, undefined, { code: "range", limit: p.maximum, side: "max" }];
  }
  if (typeof val === "string") {
    const n = [...val].length;
    if (p.minLength !== undefined && n < p.minLength) return ["", `${JSON.stringify(val)} is shorter than ${p.minLength} characters`, `Write at least ${p.minLength} characters`];
    if (p.maxLength !== undefined && n > p.maxLength) return ["", `${JSON.stringify(val)} is longer than ${p.maxLength} characters`, `Shorten it to ${p.maxLength} characters`, undefined, { code: "maxLength", limit: p.maxLength }];
  }
  return null;
}

function arrayError(val, p) {
  if (!Array.isArray(val)) return null;
  if (p.minItems !== undefined && val.length < p.minItems) return ["", `this list has ${val.length} items, fewer than ${p.minItems}`, `Give it at least ${p.minItems} items`];
  if (p.maxItems !== undefined && val.length > p.maxItems) return ["", `this list has ${val.length} items, more than ${p.maxItems}`, `Cut it to ${p.maxItems} items`];
  for (let i = 0; p.items && i < val.length; i++) {
    const e = valueError(val[i], p.items);
    if (e) return [`/${i}${e[0]}`, ...e.slice(1)];
  }
  return null;
}

function objectError(val, p) {
  if (!val || typeof val !== "object" || Array.isArray(val)) return null;
  const keys = Object.keys(val);
  const req = (p.required || []).find((k) => !(k in val));
  if (req) return ["", `\`${req}\` is missing`, `Add \`${req}\``, { code: "required", name: req }];
  if (p.minProperties !== undefined && keys.length < p.minProperties) {
    return keys.length ? ["", `this has fewer than ${p.minProperties} keys`, `Give it at least ${p.minProperties} keys`] : ["", "this is empty", "Remove it, or write what it holds", { code: "empty" }];
  }
  if (p.maxProperties !== undefined && keys.length > p.maxProperties) return ["", `this has more than ${p.maxProperties} keys`, `Cut it to ${p.maxProperties} keys`];
  for (const key of keys) {
    const e = propertyError(key, val[key], p);
    if (e) return [`/${key}${e[0]}`, ...e.slice(1)];
  }
  return null;
}

function propertyError(key, v, p) {
  const name = p.propertyNames && valueError(key, p.propertyNames);
  if (name) return ["", `the key \`${key}\`: ${name[1]}`, name[2], undefined, { code: "key-name", name: key }];
  const sub = p.properties && p.properties[key];
  if (sub) return valueError(v, sub);
  if (p.additionalProperties === false) return ["", `\`${key}\` is not a property here`, UNKNOWN_FIX, { code: "unknown-property", name: key }];
  return p.additionalProperties ? valueError(v, p.additionalProperties) : null;
}

/* Every {pointer, node, schema} in the document's own node tree - root, each
 * layer, and every descendant reached through `children`/`each`'s
 * single template child - each carrying its OWN already-resolved schema
 * (see the comment above `step()`). Walked rather than recursed through the
 * schema, so a half-typed document (a node with no `t` yet) still gets
 * everything above it checked instead of aborting the whole pass. */
/* The kind a node of unknown `type` is checked as, so its keys and its children are still checked in the same run: the
 * one written-words.json or a near word names, else a box. Its own `type` is refused as before. */
function standIn(node, components) {
  if (typeOf(node) !== "object" || typeof node.type !== "string" || Object.hasOwn(components, node.type)) return null;
  const defs = draft.rootSchema.$defs;
  if (defs[`node_${node.type}`]) return null;
  const named = entryFor("type", node.type)?.replace ?? nearest(node.type, Object.keys(defs).filter((k) => k.startsWith("node_")).map((k) => k.slice(5)));
  return typeof named === "string" && defs[`node_${named}`] ? named : "box";
}

function walkNodes(data) {
  const out = [];
  const components = data?.components && typeof data.components === "object" ? data.components : {};
  const visit = (node, pointer, s) => {
    out.push({ pointer, node, schema: s });
    /* the schema an unknown type resolves to names only `type`; a shape's kind (`path`, `circle`) resolves to its own */
    const named = Object.keys(s?.properties ?? {}).some((key) => key !== "type") ? null : standIn(node, components);
    if (named) {
      s = draft.rootSchema.$defs[`node_${named}`];
      out.push({ pointer, node: { ...node, type: named }, schema: { ...s, required: [] }, standIn: true });   /* its keys checked, and named, as that kind's */
    }
    if (typeOf(node) !== "object") return;
    if (Array.isArray(node.children)) {
      node.children.forEach((c, i) => visit(c, `${pointer}/children/${i}`, step(s, node, `children/${i}`, c)));
    }
    if (node.each && typeof node.each === "object") visit(node.each, `${pointer}/each`, step(s, node, "each", node.each));
  };
  if (data && typeof data === "object") {
    out.push({ pointer: "#", node: data, schema: draft.rootSchema });
    if (data.root) visit(data.root, "#/root", at(data, "#/root"));
    if (Array.isArray(data.layers)) {
      data.layers.forEach((l, i) => {
        out.push({ pointer: `#/layers/${i}`, node: l, schema: at(data, `#/layers/${i}`) });
        if (typeOf(l) === "object" && "root" in l) visit(l.root, `#/layers/${i}/root`, at(data, `#/layers/${i}/root`));
      });
    }
  }
  return out;
}

const standingIn = (error) => ({ ...error, data: { ...error.data, standIn: true } });

let libDraft = null;

/** A built library's schema errors, [{pointer, message}], against library.schema.json's `library`
 * over lumilang.schema.json's $defs (FMT-5); `libSchema` is library.schema.json, parsed. */
export function libraryErrors(lib, libSchema) {
  libDraft ??= new Draft07({ $defs: { ...draft.rootSchema.$defs, ...libSchema.$defs } });
  return libDraft.validate(lib, libDraft.rootSchema.$defs.library).map((e) => ({ pointer: e.data?.pointer ?? "#", message: e.message }));
}

/** Schema errors as [{pointer, what, why, fix, message, data?}] - required keys missing, a present
 * property's type/enum/pattern violated, an unknown property where the
 * schema closes it - for the document's own keys and every node. lumilangcheck.js
 * refuses on any; an editor marks them while the document is being typed. */
export function schemaErrors(data, manifest = null) {
  const out = [];
  try {
    const validAt = new Map();   // a node refused for several keys is asked once
    const context = { doc: data, valueAt: (pointer) => valueAt(data, pointer), valid: (pointer) => validAt.get(pointer) ?? validAt.set(pointer, propertiesAt(data, pointer).map((property) => property.name)).get(pointer), styleKeys, kinds: kindsByKey, box: (pointer) => parentBox(pointer, (at) => valueAt(data, at), manifest) };
    for (const { pointer, node, schema: s, standIn: stood } of walkNodes(data)) {
      if (stood) validAt.set(pointer, Object.keys(s.properties));   /* an unknown type's keys are the stand-in kind's */
      /* A stand-in's keys wait for its own `type` fix: moved now, a key the real kind takes (a label's `font`) would land in `style`. */
      out.push(...nodeErrors(pointer, node, s).map((error) => (stood ? standingIn(error) : explainError(error, context))));
    }
  } catch (e) {
    out.push(schemaError("#", ["", `the schema check stopped: ${String((e && e.message) || e)}`, "Report this document to the lumilang-tools maintainers"]));
  }
  return out;
}
