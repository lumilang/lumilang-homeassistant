/* LumiLang's formatter, XML and JSON: one implementation behind lumilang-lsp's formatting, the docs
 * editor's Format and the lumilang-format command (cli.js). It changes layout and expression spacing only, and
 * refuses (throws) rather than return text that parses to a different document. @req WEB-14 */
import { lexExpr, scanExpr } from "@lumilang/check/lumiexpr";
import { collapseWhile } from "@lumilang/check/looks";
import { cssForm, declarations, escAttr, escText, isObject, pairTokens, parseXml, SHAPES, TEXT_CONTENT, valueText, xmlToJson } from "@lumilang/xml";

// data, not lumilangcheck itself, which the docs page's main bundle does not carry.
import { lumilangSchema } from "@lumilang/check/data";

export const WIDTH = 100;
const PAIRS_PER_LINE = 8;
const STYLE_LINES_FROM = 3;
const EXPR_MAX = lumilangSchema.$defs.expr_binding.properties.expr.maxLength;
const SPACE = " \t\r\n";
const WS_BREAK = new RegExp("[ \\t]*[\\r\\n][ \\t\\r\\n]*", "g");

/* ------------------------------------------------------- expressions --- */

const tokens = (src) => lexExpr(src).filter((t) => t.type !== "space").map((t) => ({ type: t.type, text: src.slice(t.at, t.end) }));

// A budget or depth overrun is still a well-formed expression; a points one parses only with its unit suffixes.
const parses = (src) => [false, true].some((points) => {
  const e = scanExpr(src, points).error;
  return !e || e.code === "budget" || e.code === "depth";
});

// Each token as it prints.
function pieces(src) {
  const out = [];
  let prev = null;
  for (const t of tokens(src)) {
    const unary = t.type === "operator" && (t.text === "-" || t.text === "+")
      && (!prev || prev.type === "operator" || prev.type === "comma" || prev.text === "(");
    const binary = t.type === "operator" && !unary;
    out.push({ text: binary ? ` ${t.text} ` : t.type === "comma" ? ", " : t.text });
    prev = t;
  }
  return out;
}

/** Whether `a` and `b` are one expression to lumiexpr: the same tokens, the same count and verdict. */
export function sameExpr(a, b) {
  const ta = tokens(a), tb = tokens(b);
  if (ta.length !== tb.length || ta.some((t, k) => t.type !== tb[k].type || t.text !== tb[k].text)) return false;
  return [false, true].every((points) => {
    const x = scanExpr(a, points), y = scanExpr(b, points);
    return x.count === y.count && (x.error?.code ?? null) === (y.error?.code ?? null);
  });
}

/** `src` with a space either side of each binary operator and after each comma; `src` itself
 * when it does not parse, when the result would pass the schema's length, or would differ to lumiexpr. */
export function formatExpr(src) {
  if (!parses(src)) return src;
  const out = pieces(src).map((p) => p.text).join("").trim();
  return out.length <= Math.max(EXPR_MAX, src.length) && sameExpr(src, out) ? out : src;
}

/* ------------------------------------------------------------- JSON --- */

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

function withExprs(v) {
  if (Array.isArray(v)) return v.map(withExprs);
  if (!isObj(v)) return v;
  return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, k === "expr" && typeof x === "string" ? formatExpr(x)
    : k === "while" && Array.isArray(x) ? collapseWhile(x.map(withExprs)) : withExprs(x)]));
}

function inline(v) {
  if (Array.isArray(v)) return `[${v.map(inline).join(", ")}]`;
  if (!isObj(v)) return JSON.stringify(v);
  const e = Object.entries(v);
  return e.length ? `{ ${e.map(([k, x]) => `${JSON.stringify(k)}: ${inline(x)}`).join(", ")} }` : "{}";
}

// `lead`: the columns already on this line; one more is kept for a following comma.
function block(v, pad, lead, width, top = false) {
  const one = inline(v);
  if (!isObj(v) && !Array.isArray(v)) return one;
  if (!top && (lead + one.length < width || one.length <= 2)) return one;
  const inner = `${pad}  `;
  const rows = Array.isArray(v)
    ? v.map((x) => inner + block(x, inner, inner.length, width))
    : Object.entries(v).map(([k, x]) => `${inner}${JSON.stringify(k)}: ${block(x, inner, inner.length + JSON.stringify(k).length + 2, width)}`);
  return Array.isArray(v) ? `[\n${rows.join(",\n")}\n${pad}]` : `{\n${rows.join(",\n")}\n${pad}}`;
}

/** A LumiLang JSON document laid out: two-space indent, an array or object on one line when it fits
 * in `width`, key order kept, each expression spaced by formatExpr. Throws SyntaxError on bad JSON. */
export function formatJson(text, width = WIDTH) {
  const v = JSON.parse(text);
  return `${isObj(v) || Array.isArray(v) ? block(withExprs(v), "", 0, width, true) : JSON.stringify(v)}\n`;
}

/* -------------------------------------------------------------- XML --- */


// The keys a widget of any kind takes: three unrelated kinds share exactly those (a repeat or a spacer takes fewer).
const COMMON = ["node_box", "node_label", "node_line"].map((k) => Object.keys(lumilangSchema.$defs[k].properties))
  .reduce((a, b) => a.filter((p) => b.includes(p)));
const LATE = ["style", "at", "on"];
const EARLY = ["type", "id", "class", ...LATE];
const RANKS = new Map();

/* Where a node's attribute sorts: id and class, the kind's own keys, the keys every node takes,
 * any other name, then style and at, events last. A component instance's own keys are its
 * parameters, the names no schema kind has, so they come before the keys that place it. */
function nodeRank(tag) {
  if (RANKS.has(tag)) return RANKS.get(tag);
  const kind = lumilangSchema.$defs[`node_${tag}`];
  const own = Object.keys(kind?.properties || {}).filter((p) => !COMMON.includes(p) && !EARLY.includes(p));
  const common = COMMON.filter((p) => !EARLY.includes(p));
  const order = kind ? ["id", "class", ...own, ...common, "", ...LATE] : ["id", "class", "", ...common, ...LATE];
  const rank = (name) => { const k = order.indexOf(name); return k < 0 ? order.indexOf("") : k; };
  RANKS.set(tag, rank);
  return rank;
}

const firstRank = (first) => (name) => { const k = first.indexOf(name); return k < 0 ? first.length : k; };
const OTHER_RANKS = {
  lumilang: firstRank(["version", "id"]), class: firstRank(["name"]), component: firstRank(["name"]), point: firstRank(["x", "y", "radius", "angle"]),
  repeat: firstRank(["count", "period"]),
};

function sortAttrs(el, kind) {
  const rank = kind === "node" ? nodeRank(el.tag) : OTHER_RANKS[kind === "points" ? el.tag : kind] || (() => 0);
  return el.attrs.map((a, k) => ({ a, k, r: rank(a.name.split(".")[0]) })).sort((x, y) => x.r - y.r || x.k - y.k).map((x) => x.a);
}

// In value syntax (a list, an object, `class`) whitespace outside quotes only separates, so a line break is one space; a value string (FMT-29) is text and is kept as written.
function plainValue(v, col, syntax = "['".includes(v.trimStart()[0] || " ") || (v.trimStart()[0] === "{" && isObject(v.trimStart()))) {
  let out = "";
  for (let i = 0, quoted = false; i < v.length;) {
    if (v[i] === "'") quoted = !quoted;
    if (syntax && !quoted && SPACE.includes(v[i])) {
      let j = i;
      while (j < v.length && SPACE.includes(v[j])) j++;
      out += v.slice(i, j).replace(WS_BREAK, " ");
      i = j;
      continue;
    }
    out += escAttr(v[i]);
    i++;
  }
  return out;
}

function styleValue(v, col) {
  const parts = declarations(v).out.map(({ n0, n1, v0, v1 }) => {
    const name = v.slice(n0, n1);
    return `${name}: ${plainValue(v.slice(v0, v1), col + name.length + 2)}`;
  });
  return parts.join(parts.length >= STYLE_LINES_FROM ? `;\n${" ".repeat(col)}` : "; ");
}

/* A `while` attribute's list with each condition written once, as the JSON formatter writes it; the
 * text as written where nothing folds. @req UI-66 */
function whileValue(v) {
  let list;
  try {
    list = xmlToJson(`<lumilang version="1" id="w"><box while="${escAttr(v)}"/></lumilang>`).json.root.while;
  } catch {
    return v;
  }
  if (!Array.isArray(list)) return v;
  const folded = collapseWhile(list);
  return folded.length === list.length ? v : valueText(folded);
}

function attrText(a, kind, col) {
  const at = col + a.name.length + 2;
  if (a.name === "while" && kind !== "points") return `${a.name}="${plainValue(whileValue(a.value), at)}"`;
  if (a.name === "style" && kind === "node" && cssForm(a.value)) return `${a.name}="${styleValue(a.value, at)}"`;
  return `${a.name}="${a.name === "class" ? plainValue(a.value, at, true) : plainValue(a.value, at)}"`;
}

// `tail`: what follows the tag on its line when it stays on one - `/>`, or `>`, text and end tag.
function startTag(el, kind, pad, tail) {
  const attrs = sortAttrs(el, kind);
  let one = `${pad}<${el.tag}`;
  for (const a of attrs) one += ` ${attrText(a, kind, one.length + 1)}`;
  if (!one.includes("\n") && one.length + tail <= WIDTH) return { text: one, multi: false };
  const inner = `${pad}  `;
  return { text: `${pad}<${el.tag}${attrs.map((a) => `\n${inner}${attrText(a, kind, inner.length)}`).join("")}`, multi: true };
}

// What an element is, from where it sits: @lumilang/xml's SPEC.md, Elements.
function kindOf(el, parents) {
  const [p, gp] = parents;
  if (!p) return "lumilang";
  if (p === "lumilang" && (el.tag === "classes" || el.tag === "components" || el.tag === "layer")) return el.tag;
  if (p === "classes") return "class";
  if (p === "components") return "component";
  if (SHAPES.has(p) && ["point", "points", "repeat"].includes(el.tag)) return "points";
  return el.tag === "point" && p === "repeat" && SHAPES.has(gp) ? "points" : "node";
}

function pairsBody(xml, el, pad) {
  const pairs = el.texts.flatMap((run) => pairTokens(run.value).map((pair) => escText(pair.text)));
  if (pairs.length <= PAIRS_PER_LINE) return `>${pairs.join(" ")}</${el.tag}>`;
  const rows = [];
  for (let k = 0; k < pairs.length; k += PAIRS_PER_LINE) rows.push(`${pad}  ${pairs.slice(k, k + PAIRS_PER_LINE).join(" ")}`);
  return `>\n${rows.join("\n")}\n${pad}</${el.tag}>`;
}

function element(xml, el, depth, parents) {
  const pad = "  ".repeat(depth);
  const kind = kindOf(el, parents);
  const hasText = el.texts.some((r) => r.value.trim());
  const verbatim = hasText && (el.tag !== "points" || kind !== "points");
  const tail = verbatim ? el.inner[1] - el.inner[0] + el.tag.length + 4 : 2;
  const { text: open, multi } = startTag(el, kind, pad, tail);
  const close = multi ? `\n${pad}` : "";
  if (verbatim) return `${open}${close}>${xml.slice(el.inner[0], el.inner[1])}</${el.tag}>`;
  if (el.tag === "points" && kind === "points") return `${open}${close}${pairsBody(xml, el, pad)}`;
  const items = [...el.kids.map((k) => ({ at: k.start, el: k })), ...el.comments.map((c) => ({ at: c.start, c }))].sort((a, b) => a.at - b.at);
  if (!items.length) return `${open}${multi ? `\n${pad}` : ""}/>`;
  const up = [el.tag, ...parents];
  const body = items.map((it) => (it.el ? element(xml, it.el, depth + 1, up) : `${pad}  ${xml.slice(it.c.start, it.c.end)}`));
  return `${open}${close}>\n${body.join("\n")}\n${pad}</${el.tag}>`;
}

const canon = (v) => JSON.stringify(v, (k, x) => {
  if (k === "expr" && typeof x === "string") return tokens(x).map((t) => t.text).join(" ");
  return isObj(x) ? Object.fromEntries(Object.keys(x).sort().map((y) => [y, x[y]])) : x;
});

/** `v` with every `while` list's repeated conditions folded, as both formatters write it. @req UI-66 */
export function foldLooks(v) {
  if (Array.isArray(v)) return v.map(foldLooks);
  if (!isObj(v)) return v;
  return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, k === "while" && Array.isArray(x) ? collapseWhile(x.map(foldLooks)) : foldLooks(x)]));
}

/** Whether two parsed documents are one document to LumiLang: equal but for key order and expression spacing. */
export const sameDocument = (a, b) => canon(a) === canon(b);

const comments = (el) => el.comments.length + el.kids.reduce((n, k) => n + comments(k), 0);

/** A LumiLang XML document laid out (see @lumilang/xml's SPEC.md, Formatting). Throws XmlError on
 * XML that does not convert, and Error when the result would convert to another document. */
export function formatXml(xml) {
  const before = foldLooks(xmlToJson(xml).json);
  const { root } = parseXml(xml);
  const head = xml.slice(0, root.start).trim(), tail = xml.slice(root.end).trim();
  const out = `${head ? `${head}\n` : ""}${element(xml, root, 0, [])}\n${tail ? `${tail}\n` : ""}`;
  const again = parseXml(out);
  if (again.errors.length || !sameDocument(before, xmlToJson(out).json) || comments(again.root) !== comments(root)) {
    throw new Error("formatting would change this document; left as it is");
  }
  return out;
}
