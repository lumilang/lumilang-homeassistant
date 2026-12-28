/* textDocument/semanticTokens: a class for every word of a LumiLang document,
 * past the lexical JSON/XML colouring - node types, keys by category, values,
 * the insides of expressions, bindings and class/id/verb references - the
 * same for a construct in JSON and in LumiLang XML. @req WEB-12 @req WEB-13 */
import { parse, parseTree } from "jsonc-parser";
import { STYLE_KEYS } from "@lumilang/check";
import { isExprFunc, isRuleName, lexExpr } from "@lumilang/check/lumiexpr";
import { classResults, compileValue } from "@lumilang/check/fvalue";
import { EVENT_KEYS, LAYOUT_KEYS } from "@lumilang/check/lumilangnames";
import { docExprs, nodeSegs } from "@lumilang/check/lumilangwalk";
import { parseXml, toXmlOffset } from "@lumilang/xml";
import { isColour } from "./colour.js";
import { isStyleDecl, isStyleRef, nodes, strOffset } from "./tree.js";
import { GROUP_SIZE, VALUE_FUNC_DOCS, braces, isValue, readsGroupSize, valueSites } from "./value.js";
import { convert, decode } from "./xml.js";

export const LEGEND = {
  tokenTypes: ["type", "property", "class", "parameter", "variable", "function", "number", "operator", "label", "event",
    "string", "colour", "binding", "punctuation"],
  tokenModifiers: ["declaration", "defaultLibrary", "layout", "paint", "events", "unknown", "structure"],
};
const TYPE = Object.fromEntries(LEGEND.tokenTypes.map((t, i) => [t, i]));
const MOD = Object.fromEntries(LEGEND.tokenModifiers.map((m, i) => [m, 1 << i]));

const LAYOUT = new Set(LAYOUT_KEYS), EVENTS = new Set(EVENT_KEYS);
/* Keys holding the document's shape, and the XML elements that spell them. */
const STRUCTURE = new Set(["classes", "components", "root", "layers", "children", "points"]);
const XML_STRUCTURE = new Set(["lumilang", "classes", "class", "components", "component", "layer", "point", "points"]);
const keyMods = (k) => (STRUCTURE.has(k) ? ["structure"] : LAYOUT.has(k) ? ["layout"] : EVENTS.has(k) ? ["events"]
  : STYLE_KEYS.has(k) ? ["paint"] : []);
const UNIT = /^-?\d+(\.\d+)?(mm|%)$/;
const tok = (at, end, [type, ...mods], extra) => ({ at, end, type, mods, ...extra });

/* A name inside an expression: a repeat variable, a rule name, a state key, or none of these. */
function exprName(name, site, c) {
  if (site?.scope.bindings.has(name) || (["i", "total"].includes(name) && site?.names.has(name))) return ["parameter"];
  if (GROUP_SIZE.has(name) && site?.node && readsGroupSize(site.node.type, site.property, site.scope)) return ["variable", "defaultLibrary"];
  if (isRuleName(name)) return ["variable", ...(site?.names.has(name) ? ["defaultLibrary"] : ["unknown"])];
  if (site && !site.state) return ["variable", "unknown"];
  return ["variable", ...(c.state && !Object.hasOwn(c.state, name) ? ["unknown"] : [])];
}

const EXPR_KIND = { number: ["number"], operator: ["operator"], paren: ["punctuation"], comma: ["punctuation"], bad: ["operator", "unknown"] };

function exprTokens(text, str, site, c, out) {
  const at = (k) => strOffset(text, str, k);
  for (const t of lexExpr(str.value)) {
    const word = str.value.slice(t.at, t.end);
    const kind = t.type === "call" ? ["function", isExprFunc(word) ? "defaultLibrary" : "unknown"]
      : t.type === "name" ? exprName(word, site, c) : EXPR_KIND[t.type];
    if (kind) out.push(tok(at(t.at), at(t.end), kind));
  }
  // The quotes around an expression are its binding's delimiters, as the braces are in XML.
  out.push(tok(str.offset, str.offset + 1, ["binding"], { quote: true }), tok(str.offset + str.length - 1, str.offset + str.length, ["binding"], { quote: true }));
}

/* A value string's words: its text, the braces round each expression, and the expression's own words (a class value's quoted texts are style names where it compiles).
 * The quotes of the JSON string go with the braces when the string starts or ends with one. */
function valueTokens(text, str, site, c, out, isClass) {
  const s = str.value, at = (k) => strOffset(text, str, k);
  const compiled = isClass ? compileValue(s) : null;
  const lits = compiled?.kind === "ok" ? classResults(compiled.ast).literals : [];
  const plain = (a, b) => { if (b > a) out.push(tok(at(a), at(b), ["string"])); };
  let from = 0;
  const regions = braces(s);
  for (const b of regions) {
    plain(from, b.open);
    out.push(tok(at(b.open), at(b.open + 1), ["binding"]));
    for (const t of b.tokens) {
      const word = s.slice(t.at, t.end);
      const lit = t.type === "string" && lits.find((l) => t.at < l.at && l.end < t.end);
      if (lit) {
        out.push(tok(at(t.at), at(lit.at), ["string"]), tok(at(lit.at), at(lit.end), ["class"]), tok(at(lit.end), at(t.end), ["string"]));
        continue;
      }
      const kind = t.type === "call" ? ["function", Object.hasOwn(VALUE_FUNC_DOCS, word) ? "defaultLibrary" : "unknown"]
        : t.type === "name" ? exprName(word, site, c) : t.type === "string" ? ["string"] : word === "!" ? ["operator"] : EXPR_KIND[t.type];
      if (kind) out.push(tok(at(t.at), at(t.end), kind));
    }
    if (b.close !== null) out.push(tok(at(b.close), at(b.close + 1), ["binding"]));
    from = b.close === null ? s.length : b.close + 1;
  }
  plain(from, s.length);
  const edge = (a, b, braced) => out.push(tok(a, b, [braced ? "binding" : "string"], { quote: true }));
  edge(str.offset, str.offset + 1, s.startsWith("{"));
  edge(str.offset + str.length - 1, str.offset + str.length, regions.at(-1)?.close === s.length - 1);
}

/* A `$` binding: an item field, a repeat variable in scope, or a state key; `each` and a repeat's `binding` read the state only. */
function bindingKind(path, value, scope, c) {
  if (value.startsWith(".")) return ["property"];
  const stateOnly = path[path.length - 2] === "each" || path[path.length - 3] === "binding";
  if (scope?.bindings.has(value) && !stateOnly) return ["parameter"];
  return ["variable", ...(c.state && !Object.hasOwn(c.state, value) ? ["unknown"] : [])];
}

/* A string value's kind by the key and path it sits at. */
function stringKind(path, key, value, scope, c) {
  if (key === "type" && path.length > 1) return ["type"];
  if (key === "$") return bindingKind(path, value, scope, c);
  if (isStyleRef(path)) return ["class"];
  if (key === "id") return ["label", "declaration"];
  if (path[path.length - 2] === "route" && (key === "from" || key === "to")) return ["label"];
  if (key === "emit" || path[path.length - 2] === "on") return ["event"];
  if (isColour(value)) return ["colour"];
  return UNIT.test(value) ? ["number"] : ["string"];
}

function keyKind(path) {
  const k = path[path.length - 1];
  if (isStyleDecl(path)) return ["class", "declaration"];
  if (path.length === 2 && path[0] === "components") return ["type", "declaration"];
  if (path.length === 1 && k === "lumilang") return ["property", "structure"];
  if (path[path.length - 2] === "binding" || path[path.length - 2] === "params") return ["parameter", "declaration"];
  if (k === "$" || k === "expr") return ["binding"];
  if (k === "repeat" && path.includes("points")) return ["property", "structure"];
  return ["property", ...keyMods(k)];
}

/* Every token of a JSON text, string tokens without their quotes (`quoted` set); `quote` marks a JSON-only delimiter. */
function tokensOf(text, c) {
  const tree = parseTree(text, [], { allowTrailingComma: true });
  if (!tree) return [];
  const data = parse(text, [], { allowTrailingComma: true });
  const scopes = new Map([...nodes(tree, data)].map(([n, scope]) => [n.offset, scope]));
  const sites = new Map([...docExprs(data)].map((s) => [JSON.stringify([...nodeSegs(s.path), ...s.property]), s]));
  const placed = valueSites(data);
  const out = [];
  const scalar = (v, at, key, scope) => {
    if (v.type === "string" && isValue(v.value)) valueTokens(text, v, placed.get(JSON.stringify(at)) ?? { scope: scope ?? { bindings: new Map() }, names: new Set(), state: true }, c, out, isStyleRef(at));
    else if (v.type === "string") out.push(tok(v.offset + 1, v.offset + v.length - 1, stringKind(at, key, v.value, scope, c), { quoted: true }));
    else out.push(tok(v.offset, v.offset + v.length, ["number"]));
  };
  const visit = (n, path, scope) => {
    const own = scopes.get(n.offset) ?? scope;
    for (const [i, kid] of (n.children || []).entries()) {
      if (n.type === "array") {
        if (kid.type === "object" || kid.type === "array") visit(kid, [...path, i], own);
        else scalar(kid, [...path, i], path.findLast((p) => typeof p === "string"), own);
        continue;
      }
      const [k, v] = kid.children;
      const at = [...path, k.value];
      out.push(tok(k.offset + 1, k.offset + k.length - 1, keyKind(at), { quoted: true }));
      if (!v) continue;
      if (v.type === "string" && k.value === "expr") exprTokens(text, v, sites.get(JSON.stringify(path)), c, out);
      else if (v.type === "object" || v.type === "array") visit(v, at, own);
      else scalar(v, at, k.value, own);
    }
  };
  visit(tree, [], null);
  return out;
}

const byOffset = (a, b) => a.at - b.at;

/** Every token of a JSON document's text, as offsets: `{at, end, type, mods}`, in text order; a string's quotes go with it. */
export function jsonTokens(text, c = {}) {
  return tokensOf(text, c).map(({ at, end, type, mods, quoted }) => (quoted ? { at: at - 1, end: end + 1, type, mods } : { at, end, type, mods }))
    .sort(byOffset);
}

const XML_PUNCT = new Set("[],:;");

/* A one-character token, extending the string token just before it. */
function addChar(out, i, kind) {
  const last = out[out.length - 1];
  if (kind === "string" && last?.type === "string" && last.end === i) last.end = i + 1;
  else out.push(tok(i, i + 1, [kind]));
}

const valueChar = (ch, depth, quoted) => (quoted ? "string" : "{}".includes(ch) || (depth > 0 && "=;".includes(ch)) ? "binding"
  : XML_PUNCT.has(ch) ? "punctuation" : "string");

/* What the mapped tokens left bare in an attribute value: braces and a binding's `=`/`;`, punctuation, the rest string. */
function bareValue(text, from, to, covered) {
  const out = [];
  let depth = 0, quoted = false;
  for (let i = from; i < to; i++) {
    const ch = text[i];
    if (covered[i]) continue;
    if (ch === "'") quoted = !quoted;
    if (/\s/.test(ch)) continue;
    if (!quoted && "{}".includes(ch)) depth += ch === "{" ? 1 : -1;
    addChar(out, i, valueChar(ch, depth, quoted));
  }
  return out;
}

/* A text run spans the child elements between its pieces, so only its own characters are read. */
function bareText(run, covered) {
  const out = [];
  for (let k = 0; k < run.value.length; k++) {
    const ch = run.value[k], i = run.chars[k];
    if (!/\s/.test(ch) && !covered[i]) addChar(out, i, ch === "," ? "punctuation" : "string");
  }
  return out;
}

/* The JSON tokens of the conversion that land on the same text in the XML. */
function mappedTokens(conv, text, c) {
  const out = [];
  for (const t of tokensOf(conv.text, c)) {
    if (t.quote) continue;
    const at = toXmlOffset(conv, t.at), end = toXmlOffset(conv, t.end, true);
    if (end > at && decode(text.slice(at, end)) === conv.text.slice(t.at, t.end)) out.push({ ...t, at, end });
  }
  return out;
}

/** An XML document's tokens, each word classed as its JSON spelling is; null while it does not convert, so an editor keeps the last ones. */
export function xmlTokens(doc, c = {}) {
  const x = convert(doc);
  if (x.error) return null;
  const text = doc.getText();
  const out = mappedTokens(x.conv, text, c);
  const covered = new Uint8Array(text.length + 1);
  out.forEach((t) => covered.fill(1, t.at, t.end));
  const starts = new Map(out.map((t) => [t.at, t]));
  const extra = [];
  const add = (t) => { if (!covered[t.at]) { covered.fill(1, t.at, t.end); extra.push(t); } };
  // A dotted name's parts, or a style declaration's, where no mapped key reached them: classed as that JSON key would be.
  const names = (at, name) => {
    const segs = name.split(".");
    let off = at;
    segs.forEach((seg, j) => { add(tok(off, off + seg.length, keyKind(["", ...segs.slice(0, j + 1)]))); off += seg.length + 1; });
  };
  const attr = (a) => {
    names(a.nameSpan[0], text.slice(...a.nameSpan));
    if (a.name === "style") for (const m of text.slice(...a.span).matchAll(/(?:^|;)\s*([\w.-]+)\s*:/g)) names(a.span[0] + m.index + m[0].indexOf(m[1]), m[1]);
    bareValue(text, a.span[0], a.span[1], covered).forEach(add);
    const first = starts.get(a.span[0]);
    const kind = first?.end === a.span[1] ? [first.type, ...first.mods] : text[a.span[0]] === "{" ? ["binding"] : ["string"];
    add(tok(a.span[0] - 1, a.span[0], kind));
    add(tok(a.span[1], a.span[1] + 1, kind));
  };
  const element = (el, parent) => {
    const points = el.tag === "repeat" && (parent === "line" || parent === "polygon");
    const kind = XML_STRUCTURE.has(el.tag) || points ? ["property", "structure"] : ["type"];
    add(tok(el.nameSpan[0], el.nameSpan[1], kind));
    const close = el.end - el.tag.length - 1;
    if (text.startsWith(`</${el.tag}`, close - 2)) add(tok(close, close + el.tag.length, kind));
    el.attrs.forEach(attr);
    el.texts.forEach((run) => bareText(run, covered).forEach(add));
    el.kids.forEach((k) => element(k, el.tag));
  };
  const { root } = parseXml(text);
  if (root) element(root);
  return [...out, ...extra].sort(byOffset);
}

/** LSP's relative encoding: one token per line span, overlaps dropped. */
export function encode(doc, tokens) {
  const data = [];
  let line = 0, char = 0, last = -1;
  for (const t of tokens) {
    if (t.at < last) continue;
    const a = doc.positionAt(t.at), b = doc.positionAt(t.end);
    if (a.line !== b.line || b.character <= a.character) continue;
    data.push(a.line - line, a.line === line ? a.character - char : a.character, b.character - a.character,
      TYPE[t.type], t.mods.reduce((m, x) => m | MOD[x], 0));
    [line, char, last] = [a.line, a.character, t.end];
  }
  return { data };
}
