/* Value strings in an editor (FMT-29): where the braces of one are, what each word inside them is, and what the
 * position a string stands in lets it read. Words come from lumilangcheck's lexExpr, names and functions from its tables;
 * a string that does not compile (one being typed) is read just as well, so completion and hover work while it is wrong. @req WEB-12 @req FMT-29 */
import { lowerValues } from "@lumilang/check";
import { EXPR_FUNC_DOCS, lexExpr } from "@lumilang/check/lumiexpr";
import { docExprs, nodeSegs } from "@lumilang/check/lumilangwalk";
import { VALUE_FUNCTIONS } from "@lumilang/check/fvalue";

export const isValue = (s) => typeof s === "string" && s.includes("{");

/** Whether an expression at `property` of a node of `type` reads `w` and `h` as its shapes group's laid-out size in px:
 * the group's `binding` entries and its shapes' `at`, where lumilangcheck allows them (SPEC.md, shapes `binding`). */
export const GROUP_SIZE = new Set(["w", "h"]);
export const readsGroupSize = (type, property, scope) => (type === "shapes" && property[0] === "binding") || (scope?.inShapes === true && property[0] === "at");

/** The JSON segments of a JSON pointer: `/root/children/0` is `["root", "children", 0]`. */
export const pointerSegs = (p) => p.slice(1).split("/").map((s) => s.replaceAll("~1", "/").replaceAll("~0", "~")).map((s) => (/^\d+$/.test(s) ? Number(s) : s));

/** What a function a value may call is, in words: the checker's table for the shared ones, ours for those it adds. */
export const VALUE_FUNC_DOCS = {
  ...Object.fromEntries(Object.keys(VALUE_FUNCTIONS).filter((n) => EXPR_FUNC_DOCS[n]).map((n) => [n, EXPR_FUNC_DOCS[n]])),
  fixed: { params: ["x", "digits"], doc: "`x` written with `digits` decimals, 0 to 6, in a text" },
  pad: { params: ["x", "digits"], doc: "`x` written with at least `digits` digits, filled with zeros, up to 16, in a text" },
  mix: { params: ["a", "b", "t"], doc: "the colour `t` (0 to 1) of the way from colour `a` to colour `b`; a colour is #rrggbb, a token in quotes ('accent') or a key that holds one" },
  ramp: { params: ["x", "at", "color", "..."], doc: "the colour at `x` on two or more stops, each where it is and its colour, rising: `ramp(hour, 6, #0a1428, 12, #6fb4e8)`; the end colours hold past the ends" },
  has: { params: ["key"], doc: "1 when `key` has a value, 0 while it is absent" },
};

/** The unit a number may carry, and what it says. */
export const UNIT_DOCS = {
  mm: "millimetres: a length on the glass, converted to pixels by the board's dpi",
  "%": "percent of the box a size is in, or of the axis a position is on",
  px: "pixels, as the panel counts them (a position is percent of its box, so pixels are refused there)",
  deg: "degrees of turn, clockwise",
};

/** The braces of a value string: `{open, close, at, end, tokens}` each, `open` the index of its `{` and `close` that of its `}` (null while it is not closed),
 * `at`..`end` the expression between them and `tokens` its words as lexExpr reads them, offsets in `s`. A `\` makes the next character plain text. */
export function braces(s) {
  const out = [];
  for (let i = 0; i < s.length;) {
    if (s[i] === "\\") i += 2;
    else if (s[i] !== "{") i++;
    else {
      const tokens = lexExpr(s.slice(i + 1)).map((t) => ({ ...t, at: t.at + i + 1, end: t.end + i + 1 }));
      const stop = tokens.find((t) => t.type === "bad" && s[t.at] === "}");
      const end = stop ? stop.at : s.length;
      out.push({ open: i, close: stop ? stop.at : null, at: i + 1, end, tokens: tokens.filter((t) => t.end <= end) });
      i = stop ? stop.end : s.length;
    }
  }
  return out;
}

/** The brace the cursor at `k` is in, `open < k <= close` (just before its `}` counts), or undefined. */
export const braceAt = (s, k) => braces(s).find((b) => b.open < k && (b.close === null || k <= b.close));

/** The word of `b` that covers character `k`, `at <= k < end` (a space is none). */
export const wordAt = (b, k) => b.tokens.find((t) => t.type !== "space" && t.at <= k && k < t.end);

/** The innermost call still open at the end of `src`: `{name, arg}`, or null. `known(name)` says which names are functions. */
export function openCall(src, known) {
  const stack = [];
  let called = null;
  for (const t of lexExpr(src)) {
    const tok = src.slice(t.at, t.end);
    if (t.type === "call") called = tok;
    else if (tok === "(") { stack.push({ name: called, arg: 0 }); called = null; }
    else if (tok === ")") stack.pop();
    else if (tok === "," && stack.length) stack[stack.length - 1].arg++;
  }
  for (let i = stack.length - 1; i >= 0; i--) if (stack[i].name && known(stack[i].name)) return stack[i];
  return null;
}

/* A value string stands where its wire form stands: its position, not what it holds, decides what it may read. So the document is read with each
 * one as the wire form of a value (the checker's own lowering of one), a `while` entry's `state` as the entry's own, and lumilangwalk's table of positions answers. */
const WIRE = lowerValues({ root: { type: "box", height: "{x + 1}" } }).doc.root.height;

function standIn(x, segs, held) {
  if (isValue(x)) return WIRE;
  if (Array.isArray(x)) return x.map((v, i) => standIn(v, [...segs, i], held));
  if (x === null || typeof x !== "object") return x;
  const out = {};
  for (const [k, v] of Object.entries(x)) {
    if (k === "state" && isValue(v) && segs[segs.length - 2] === "while") { out.expr = WIRE.expr; held.set(JSON.stringify(segs), [...segs, k]); }
    else out[k] = standIn(v, [...segs, k], held);
  }
  return out;
}

/** The position of every value string in `data`, as lumilangwalk's expression sites: `Map` from the string's JSON segments (as JSON text) to `{path, node, scope, kind, names, state, points}`. */
export function valueSites(data) {
  const held = new Map();
  const sites = new Map();
  for (const site of docExprs(standIn(data, [], held))) {
    const at = [...nodeSegs(site.path), ...site.property];
    sites.set(JSON.stringify(held.get(JSON.stringify(at)) ?? at), site);
  }
  return sites;
}
