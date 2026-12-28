/* LumiLang XML documents (tools/lumilang-xml) answered by the JSON server's own functions, ranges mapped back. @req WEB-13 */
import { CompletionItemKind, DiagnosticSeverity, MarkupKind } from "vscode-languageserver";
import { TextDocument } from "vscode-languageserver-textdocument";
import { lumilangSchema } from "@lumilang/check";
import { describe, propertiesAt } from "@lumilang/check/schemacheck";
import { fenced, parseXml, toJsonOffset, toXmlOffset, xmlSpelling, xmlToJson, XmlError } from "@lumilang/xml";
import { componentDoc } from "./components.js";
import { opsEdits } from "./locate.js";
import { exprComplete, exprIn } from "./expr.js";
import { isValue, pointerSegs } from "./value.js";
import { PLACEMENT } from "@lumilang/check/lumilangexpand";

/** A slider's or an arc's `bind` first and saying what it does, `value` saying where a finger's move goes: authors reach for
 * `value` when the finger should set the key on the panel. */
export function controlKeyHint(type, name) {
  if (type !== "slider" && type !== "arc") return {};
  if (name === "bind") return { sortText: "0", preselect: true, detail: "a finger sets the key on the panel: {$, min, max, step}" };
  if (name === "value") return { sortText: "1", detail: "shows a number or key; a finger's move goes to the server, not the key" };
  return {};
}

/** Completion items in their hinted order (controlKeyHint), the rest after them as they came. */
export const hintedFirst = (items) => items.sort((a, b) => (a.sortText ?? "2").localeCompare(b.sortText ?? "2"));

export const isXml = (doc) => doc.languageId === "xml" || doc.uri.endsWith(".lumi.xml");
const NODE_TYPES = lumilangSchema.$defs.node.properties.type.enum;
const NAME_CHAR = new RegExp("[A-Za-z0-9_.:-]");
const cache = new WeakMap();

// TextDocuments updates a document in place, so the cache is keyed on its version too.
export function convert(doc) {
  const hit = cache.get(doc);
  if (hit && hit.version === doc.version) return hit;
  let out;
  // A document an author pasted with its Markdown fence: the inside is read, fence lines blanked so offsets stay put.
  const fence = fenced(doc.getText());
  try {
    const conv = xmlToJson(fence ? fence.text : doc.getText());
    out = { conv, json: TextDocument.create(doc.uri, "json", doc.version, conv.text), fence };
  } catch (e) {
    if (!(e instanceof XmlError)) throw e;
    out = { error: e, fence };
  }
  cache.set(doc, { ...out, version: doc.version });
  return out;
}

function backRange(doc, { conv, json }, r) {
  const start = toXmlOffset(conv, json.offsetAt(r.start));
  const end = Math.max(start, toXmlOffset(conv, json.offsetAt(r.end), true));
  return { start: doc.positionAt(start), end: doc.positionAt(end) };
}

const unquote = (t) => (t.startsWith('"') ? JSON.parse(t) : t);
const TOKEN = new RegExp('^("[^"\\\\]*"|[\\w.-]+)$');
// Only a fix that swaps one token carries over: a JSON-structure edit (add or remove a member) would corrupt the XML.
const tokenFix = (json, f) => f.edits.every((e) => TOKEN.test(json.getText(e.range)) && TOKEN.test(e.newText));

/* The fence around a pasted document, as an error whose safe fix deletes the fence lines. */
function fenceFinding(doc, fence) {
  const range = { start: doc.positionAt(fence.lines[0][0]), end: doc.positionAt(fence.lines[0][1]) };
  const edits = fence.lines.map(([a, b]) => ({ range: { start: doc.positionAt(a), end: doc.positionAt(b) }, newText: "" }));
  return { range, severity: DiagnosticSeverity.Error, source: "xml", message: "the document is wrapped in a Markdown fence (```): the panel reads only <lumilang>…</lumilang>; delete the fence lines",
    data: { fixes: [{ title: "Delete the fence lines", safe: true, edits }] } };
}

/* The elements with an end tag, by where their start tag's name begins; built once per document version. */
const endTagCache = new WeakMap();
function endTagged(doc) {
  const hit = endTagCache.get(doc);
  if (hit && hit.version === doc.version) return hit.byName;
  const byName = new Map();
  const walk = (el) => { if (el.endNameSpan) byName.set(el.nameSpan[0], el); el.kids.forEach(walk); };
  try { const { root } = parseXml(doc.getText()); if (root) walk(root); } catch { /* an unreadable document has no tags to pair */ }
  endTagCache.set(doc, { version: doc.version, byName });
  return byName;
}

/* Edits that rename an element's start tag rename its end tag too, so the fix leaves well-formed XML. */
function withEndTags(doc, edits) {
  const byName = endTagged(doc);
  return edits.flatMap((e) => {
    const el = byName.get(doc.offsetAt(e.range.start));
    if (!el || doc.offsetAt(e.range.end) !== el.nameSpan[1]) return [e];
    return [e, { range: { start: doc.positionAt(el.endNameSpan[0]), end: doc.positionAt(el.endNameSpan[1]) }, newText: e.newText }];
  });
}

export function xmlDiagnose(doc, c, diagnose) {
  const x = convert(doc);
  const fence = x.fence ? [fenceFinding(doc, x.fence)] : [];
  if (x.error) {
    const at = doc.positionAt(x.error.offset);
    return [...fence, { range: { start: at, end: doc.positionAt(x.error.offset + 1) }, severity: DiagnosticSeverity.Error, source: "xml", message: x.error.reason }];
  }
  const back = (r) => backRange(doc, x, r);
  return [...fence, ...diagnose(x.json, c).map((d) => ({
    ...d, message: xmlSpelling(d.message), range: d.range && back(d.range),
    relatedInformation: d.relatedInformation?.map((r) => ({ ...r, location: { ...r.location, range: back(r.location.range) } })),
    data: d.data?.fixes ? { ...d.data, fixes: d.data.fixes.filter((f) => !f.edits || tokenFix(x.json, f))
      .map((f) => ({ ...f, title: xmlSpelling(f.title) }))
      .map((f) => (f.edits ? { ...f, edits: withEndTags(doc, f.edits.map((e) => ({ range: back(e.range), newText: unquote(e.newText) }))) } : f)) } : d.data,
  }))];
}

/* Operations that only rename in place, as XML edits: a key moved within its object is its attribute's name, a word
 * replaced by a word is the value's text; null when any operation is something else. */
function renameEdits(doc, x, ops) {
  const parent = (p) => p.slice(0, p.lastIndexOf("/"));
  const moved = [];   // a later operation's path names a key by its new word: read it back to the written one
  const written = (p) => moved.reduce((at, [from, to]) => (at === to || at.startsWith(`${to}/`) ? from + at.slice(to.length) : at), p);
  const edits = ops.map((op) => {
    if (op.op === "move" && parent(op.from) === parent(op.path)) {
      const at = x.conv.map.get(written(op.from))?.key;
      moved.unshift([written(op.from), op.path]);
      return { at, text: pointerSegs(op.path).at(-1) };
    }
    if (op.op === "replace" && typeof op.value === "string" && TOKEN.test(op.value)) return { at: x.conv.map.get(written(op.path))?.value, text: op.value };
    return {};
  });
  if (!edits.every((e) => e.at)) return null;
  return edits.map(({ at, text }) => ({ range: { start: doc.positionAt(at[0]), end: doc.positionAt(at[1]) }, newText: text }));
}

/** A fix given as the checker's operations, as XML edits: renames of keys as the attribute names, else built on the converted
 * JSON and kept only when each edit is one token. */
export function xmlResolveFix(doc, fix) {
  if (fix.edits) return fix;
  const x = convert(doc);
  const renamed = !x.error && renameEdits(doc, x, fix.ops);
  if (renamed) return { ...fix, edits: withEndTags(doc, renamed) };
  const edits = x.error ? null : opsEdits(x.json, fix.ops);
  if (!edits || !tokenFix(x.json, { edits })) return null;
  return { ...fix, edits: withEndTags(doc, edits.map((e) => ({ range: backRange(doc, x, e.range), newText: unquote(e.newText) }))) };
}

/* Hover and ranges ask the JSON server at the mapped offset; `fn(json, position)` is its answer. */
export function viaJson(doc, position, fn) {
  const x = convert(doc);
  if (x.error) return null;
  return fn(x.json, x.json.positionAt(toJsonOffset(x.conv, doc.offsetAt(position))), (r) => backRange(doc, x, r));
}

export function elementHover(doc, position) {
  const off = doc.offsetAt(position);
  const text = doc.getText();
  let a = off;
  while (a > 0 && NAME_CHAR.test(text[a - 1])) a--;
  if (text[a - 1] !== "<" && text.slice(a - 2, a) !== "</") return null;
  let b = off;
  while (b < text.length && NAME_CHAR.test(text[b])) b++;
  const tag = text.slice(a, b);
  const range = { start: doc.positionAt(a), end: doc.positionAt(b) };
  if (componentEls(parseXml(text).root).has(tag)) {
    return { contents: { kind: MarkupKind.Markdown, value: componentDoc(tag, convert(doc).conv?.json.components?.[tag]) }, range };
  }
  if (!NODE_TYPES.includes(tag)) return null;
  const { data, base } = schemaSpot(tag, []);
  const names = propertiesAt(data, base).map((p) => p.name).filter((n) => n !== "type" && n !== "children");
  const words = lumilangSchema.$defs[`node_${tag}`]?.description;
  const value = [`**<${tag}>**`, words, `attributes: ${names.map((n) => `\`${n}\``).join(", ")}`].filter(Boolean).join("\n\n");
  return { contents: { kind: MarkupKind.Markdown, value }, range };
}

/* A document's `<component name>` elements, by name. @req UI-58 */
function componentEls(root) {
  const els = (root?.kids.find((k) => k.tag === "components")?.kids || []).filter((c) => c.tag === "component");
  return new Map(els.map((c) => [c.attrs.find((a) => a.name === "name")?.value, c]).filter(([n]) => n));
}

/* A component's parameters and defaults: from the converted document, else (half typed) its `params.*` attributes. */
function componentParams(doc, name, el) {
  const json = convert(doc).conv?.json.components?.[name]?.params;
  if (json && typeof json === "object") return Object.entries(json);
  return el.attrs.filter((a) => a.name.startsWith("params.")).map((a) => [a.name.slice("params.".length), a.value === "null" ? null : a.value]);
}

const paramDetail = (d) => ({ detail: d === null ? "required" : `default ${typeof d === "string" ? d : JSON.stringify(d)}` });

/* An instance's attributes: its component's parameters, `id` and the placement keys. */
function instanceAttrs(doc, name, el, edit) {
  const params = componentParams(doc, name, el).map(([p, d]) => edit(p, CompletionItemKind.Property, paramDetail(d)));
  return [...params, ...["id", ...PLACEMENT].map((k) => edit(k, CompletionItemKind.Field))];
}

/* Inside `{param=…}` in a <component>'s body: that component's parameters. */
function paramRefComplete(doc, text, off, t, root, edit) {
  const m = /\{param=([A-Za-z0-9_]*)$/.exec(text.slice(t.from, off));
  const comp = m && [...componentEls(root)].find(([, el]) => el.inner && el.inner[0] <= t.lt && t.lt <= el.inner[1]);
  if (!comp) return null;
  t.from = off - m[1].length;
  return componentParams(doc, comp[0], comp[1]).map(([p, d]) => edit(p, CompletionItemKind.Variable, paramDetail(d)));
}

/* The start tag the cursor is in, from the text: `<` cannot occur inside an attribute value. */
function tagAt(text, off) {
  const lt = text.lastIndexOf("<", off - 1);
  if (lt < 0 || "/!?".includes(text[lt + 1])) return null;
  let i = lt + 1;
  while (i < off && NAME_CHAR.test(text[i])) i++;
  if (i === off) return { lt, tag: text.slice(lt + 1, off), kind: "tag", from: lt + 1 };
  const tag = text.slice(lt + 1, i);
  let quote = null, from = 0;
  for (; i < off; i++) {
    const ch = text[i];
    if (quote) { if (ch === quote) quote = null; } else if (ch === ">") return null;
    else if (ch === '"' || ch === "'") { quote = ch; from = i + 1; }
  }
  if (quote) return { lt, tag, kind: "value", from, name: attrBefore(text, from - 1) };
  let a = off;
  while (a > lt && NAME_CHAR.test(text[a - 1])) a--;
  return { lt, tag, kind: "attr", from: a };
}

function attrBefore(text, quoteAt) {
  let e = quoteAt - 1;
  while (e > 0 && text[e] !== "=") e--;
  let s = e;
  while (s > 0 && NAME_CHAR.test(text[s - 1])) s--;
  return text.slice(s, e).trim();
}

// The tags of the elements enclosing offset `lt`, innermost first.
function parentTags(root, lt) {
  const chain = [];
  const walk = (el) => {
    if (el.inner && el.inner[0] <= lt && lt <= el.inner[1]) { chain.unshift(el.tag); el.kids.forEach(walk); }
  };
  if (root) walk(root);
  return chain;
}

const SHAPES = ["line", "polygon"];
// A shape's <point>, <points> and <repeat> are `points` entries, not nodes (@lumilang/xml's SPEC.md).
const pointSpot = (tag, parents) => (SHAPES.includes(parents[0]) && ["point", "points", "repeat"].includes(tag))
  || (tag === "point" && parents[0] === "repeat" && SHAPES.includes(parents[1]));
const POINT_ATTRS = {
  point: ["x", "y", "radius", "angle"],
  points: ["kind"],
  repeat: ["count", "period"],
};

// Where the schema answers for an element: the node itself, a class, a layer or the document.
function schemaSpot(tag, dotted) {
  const nest = (obj, segs) => { let o = obj; for (const s of segs) o = o[s] = {}; return obj; };
  if (tag === "lumilang") return { data: nest({ lumilang: 1 }, dotted), base: "#" };
  if (tag === "class") return { data: { classes: { c: nest({}, dotted) } }, base: "#/classes/c" };
  if (tag === "layer") return { data: { layers: [nest({}, dotted)] }, base: "#/layers/0" };
  return { data: { lumilang: 1, root: nest({ type: tag }, dotted) }, base: "#/root" };
}

const ptr = (base, segs) => [base, ...segs].join("/");

/* Inside `style="background-color: surface-3; bo|"`: a declaration's dotted name, or the value after its `:`. @req UI-52 */
function styleComplete(text, off, t, edit) {
  const start = Math.max(t.from, text.lastIndexOf(";", off - 1) + 1);
  const part = text.slice(start, off), colon = part.indexOf(":");
  const lead = part.length - part.trimStart().length;
  const names = (colon < 0 ? part : part.slice(0, colon)).trim().split(".");
  const { data, base } = schemaSpot(t.tag, ["style", ...names.slice(0, -1)]);
  const at = ptr(base, ["style", ...names.slice(0, -1)]);
  if (colon < 0) {
    t.from = start + lead;
    const prefix = names.slice(0, -1).map((s) => `${s}.`).join("");
    return propertiesAt(data, at).map((p) => edit(`${prefix}${p.name}`, CompletionItemKind.Property, {
      detail: p.type || undefined, documentation: p.description || undefined,
    }));
  }
  t.from = start + colon + 1 + (part.slice(colon + 1).length - part.slice(colon + 1).trimStart().length);
  return (describe(data, at, names[names.length - 1])?.values || []).map((v) => edit(String(v), CompletionItemKind.EnumMember));
}

const ENTITY = { lt: "<", gt: ">", amp: "&", quot: '"', apos: "'" };
export const decode = (s) => s.replace(/&(lt|gt|amp|quot|apos);/g, (_, e) => ENTITY[e]);

/** The cursor inside the braces of an attribute's or an element's value string: `exprIn`'s answer for the string of the document it converts to (as typed, else with the brace closed at the cursor), ranges in the XML; else null. */
export function xmlExprAt(doc, position) {
  const text = doc.getText();
  const off = doc.offsetAt(position);
  const t = tagAt(text, off);
  const from = t ? (t.kind === "value" ? t.from : off) : text.lastIndexOf(">", off - 1) + 1;   // an attribute's value, or the text of an element
  if (!text.slice(from, off).includes("{")) return null;
  for (const patch of ["", "}", "'}"]) {
    let conv;
    try {
      conv = xmlToJson(text.slice(0, off) + patch + text.slice(off));
    } catch (e) {
      if (!(e instanceof XmlError)) throw e;
      continue;
    }
    for (const [pointer, { chars }] of conv.map) {
      const value = chars && pointerSegs(pointer).reduce((v, seg) => v?.[seg], conv.json);
      if (!isValue(value) || off < chars[0] || off > chars[chars.length - 1]) continue;
      const k = chars.findIndex((c) => c >= off);   // the characters before the cursor, entities counting one
      const at = exprIn({ value, k: k < 0 ? value.length : k, path: pointerSegs(pointer), data: () => conv.json,
        at: (i) => ({ start: doc.positionAt(chars[Math.min(i, chars.length - 1)]), end: position }) });
      if (at) return at;
    }
  }
  return null;
}

export function xmlComplete(doc, position, c = {}) {
  const inExpr = xmlExprAt(doc, position);
  if (inExpr) return exprComplete(inExpr, c);
  const text = doc.getText();
  const off = doc.offsetAt(position);
  const t = tagAt(text, off);
  if (!t) return [];
  const edit = (label, kind, extra = {}) => ({ label, kind, textEdit: { range: { start: doc.positionAt(t.from), end: position }, newText: label }, ...extra });
  const root = parseXml(text).root;
  const parents = parentTags(root, t.lt);
  const comps = componentEls(root);
  if (t.kind === "tag") {
    const parent = parents[0];
    const names = parent === "classes" ? ["class"] : parent === "components" ? ["component"] : SHAPES.includes(parent) ? Object.keys(POINT_ATTRS)
      : pointSpot("point", parents) ? ["point"] : [...NODE_TYPES, ...comps.keys(), ...(parent === "lumilang" ? ["classes", "components", "layer"] : [])];
    return names.map((n) => edit(n, CompletionItemKind.Class));
  }
  if (t.kind === "attr" && comps.has(t.tag)) return instanceAttrs(doc, t.tag, comps.get(t.tag), edit);
  const inParam = t.kind === "value" && paramRefComplete(doc, text, off, t, root, edit);
  if (inParam) return inParam;
  if (pointSpot(t.tag, parents)) {
    if (t.kind === "value") return t.tag === "points" && t.name === "kind" ? [edit("polar", CompletionItemKind.EnumMember)] : [];
    return POINT_ATTRS[t.tag].map((n) => edit(n, CompletionItemKind.Property));
  }
  if (t.kind === "value" && t.name === "style" && NODE_TYPES.includes(t.tag) && !"{['".includes(text[t.from])) return styleComplete(text, off, t, edit);
  if (t.kind === "value") {
    const segs = t.name.split(".");
    if (t.name === "src") return Object.keys(c.manifest?.images || {}).map((n) => edit(n, CompletionItemKind.Reference));   // @req UI-60
    if (t.name === "class") {
      t.from = Math.max(t.from, text.lastIndexOf(" ", off - 1) + 1);
      return (parseXml(text).root?.kids.find((k) => k.tag === "classes")?.kids || [])
        .map((s) => s.attrs.find((a) => a.name === "name")?.value).filter(Boolean)
        .map((n) => edit(n, CompletionItemKind.Reference));
    }
    const { data, base } = schemaSpot(t.tag, segs.slice(0, -1));
    const found = describe(data, ptr(base, segs.slice(0, -1)), segs[segs.length - 1]);
    return (found?.values || []).map((v) => edit(String(v), CompletionItemKind.EnumMember));
  }
  const typed = text.slice(t.from, off).split(".");
  const { data, base } = schemaSpot(t.tag, typed.slice(0, -1));
  const prefix = typed.slice(0, -1).map((s) => `${s}.`).join("");
  return hintedFirst(propertiesAt(data, ptr(base, typed.slice(0, -1)))
    .filter((p) => p.name !== "type" && p.name !== "children")
    .map((p) => edit(`${prefix}${p.name}`, CompletionItemKind.Property, {
      detail: p.type || undefined, documentation: p.description || undefined, ...(prefix ? {} : controlKeyHint(t.tag, p.name)),
    })));
}
