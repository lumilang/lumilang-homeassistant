/* The document's JSON tree, read the way LumiLang nests it. @req WEB-12 */
import { findNodeAtLocation, getNodeValue, modify } from "jsonc-parser";
import { nodeSegs, walkBodies, walkDoc } from "@lumilang/check/lumilangwalk";
import { classResults, compileValue, templatePattern } from "@lumilang/check/fvalue";

export const prop = (obj, name) => (obj?.type === "object"
  ? obj.children.find((p) => p.children[0].value === name) : undefined);
export const val = (obj, name) => prop(obj, name)?.children[1];
export const plain = (node) => (node ? getNodeValue(node) : undefined);

export const range = (doc, from, to) => ({ start: doc.positionAt(from), end: doc.positionAt(to) });
export const span = (doc, node) => range(doc, node.offset, node.offset + node.length);

/** Document offset of character `i` of a JSON string node's value; escapes count as one. */
export function strOffset(text, str, i) {
  let raw = str.offset + 1;
  for (let k = 0; k < i && raw < str.offset + str.length - 1; k++) {
    raw += text[raw] !== "\\" ? 1 : text[raw + 1] === "u" ? 6 : 2;
  }
  return raw;
}

/** Characters `at`..`end` of a string node's value; an empty span takes the next character. */
export function strRange(doc, str, at, end) {
  const text = doc.getText();
  const a = strOffset(text, str, at);
  return range(doc, a, at === end ? a + 1 : strOffset(text, str, end));
}

export const inner = (doc, str) => strRange(doc, str, 0, str.value.length || 0);

/** Each node object with lumilangwalk.js's scope for it, `parents` as tree nodes; `bodies`: the component
 * bodies' too, their scope's `body` true (its state keys, parameters and background are the instance's). */
export function* nodes(tree, data = plain(tree), bodies = false) {
  if (!tree) return;
  const at = (path) => findNodeAtLocation(tree, nodeSegs(path));
  for (const [walked, body] of [[walkDoc(data), false], ...(bodies ? [[walkBodies(data), true]] : [])]) {
    for (const [path, , scope] of walked) {
      const n = at(path);
      if (n?.type === "object") yield [n, { ...scope, path, body, parents: scope.parents.map(at) }];
    }
  }
}

export function* ownObjects(node, path = []) {
  for (const [i, v] of (node.children || []).entries()) {
    const [key, value] = node.type === "object" ? [v.children[0].value, v.children[1]] : [i, v];
    if (!value || (path.length === 0 && key === "children")) continue;
    if (value.type === "object") yield [value, [...path, key]];
    if (value.type === "object" || value.type === "array") yield* ownObjects(value, [...path, key]);
  }
}

/** The class names a class value string writes (the quoted texts its result is picked from), each a ref placed where it stands inside the string; null for a string with no brace, [] for one that does not compile. */
function valueRefs(s) {
  if (!s.value.includes("{")) return null;
  const c = compileValue(s.value);
  return c.kind === "ok" ? classResults(c.ast).literals.map((l) => ({ type: "string", value: l.text, offset: s.offset, length: s.length, within: { str: s, at: l.at, end: l.end } })) : [];
}

/** Where a style ref is written: its own string, or the quoted text inside a class value string. */
export const refRange = (doc, ref) => (ref.within ? strRange(doc, ref.within.str, ref.within.at, ref.within.end) : inner(doc, ref));

export function styleRefs(s, out = []) {
  if (s?.type === "string") out.push(...(valueRefs(s) ?? [s]));
  else if (s?.type === "array") s.children.forEach((x) => styleRefs(x, out));
  else if (s?.type === "object") ["then", "else"].forEach((k) => styleRefs(val(s, k), out));
  return out;
}

/** The patterns of the class names a node's quoted templates (`'k{n}'`) print: the engine builds the name at render, so every style one matches is used. */
export const nodeStyleTemplates = (n) => [val(n, "class"), ...(val(n, "when")?.children || []).map((p) => val(p.children[1], "class"))]
  .flatMap(function strings(s) { return s?.type === "string" ? [s] : s?.type === "array" ? s.children.flatMap(strings) : s?.type === "object" ? ["then", "else"].flatMap((k) => strings(val(s, k))) : []; })
  .filter((s) => s.value.includes("{")).map((s) => compileValue(s.value))
  .flatMap((c) => (c.kind === "ok" ? classResults(c.ast).templates.map((t) => templatePattern(t.parts)) : []));

export const nodeStyleRefs = (n) => [val(n, "class"), ...(val(n, "when")?.children || []).map((p) => val(p.children[1], "class"))]
  .flatMap((s) => styleRefs(s));

/** A key under `classes` at document level, or under a component's. */
export const isStyleDecl = (path) => (path.length === 2 && path[0] === "classes") || (path.length === 4 && path[0] === "components" && path[2] === "classes");

export const isStyleRef = (path) => {
  const s = path.lastIndexOf("class");
  return s >= 0 && path.slice(s + 1).every((p) => typeof p === "number" || p === "then" || p === "else");
};

const FORMAT = { formattingOptions: { insertSpaces: true, tabSize: 2, eol: "\n" } };

export function setAt(doc, path, value, options = {}) {
  return modify(doc.getText(), path, value, { ...FORMAT, ...options })
    .map((e) => ({ range: range(doc, e.offset, e.offset + e.length), newText: e.content }));
}

/** `setAt`'s option placing a new key before `name`, else last. */
export const before = (name) => ({ getInsertionIndex: (keys) => (keys.includes(name) ? keys.indexOf(name) : keys.length) });

/** Edits removing style `name` from the `classes` object at JSON path `at`; the whole `classes` when it is the last. */
export function removeStyle(doc, tree, at, name) {
  const classes = at.reduce((n, seg) => val(n, seg), tree);
  return setAt(doc, classes?.children.length === 1 ? at : [...at, name], undefined);
}

export function closest(word, names) {
  let best = null, bestD = Math.max(1, Math.floor(word.length / 3)) + 1;
  for (const n of new Set(names)) {
    const d = n.toLowerCase() === word.toLowerCase() ? 0 : distance(word, n);
    if (n !== word && d < bestD) { best = n; bestD = d; }
  }
  return best;
}

/* Edits between two words, a swap of neighbours counting one: "txet" is one from "text". */
function distance(a, b) {
  const d = Array.from({ length: a.length + 1 }, (_, i) => Array.from({ length: b.length + 1 }, (_, j) => (i ? (j ? 0 : i) : j)));
  for (let i = 1; i <= a.length; i++) {
    for (let j = 1; j <= b.length; j++) {
      d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1);
    }
  }
  return d[a.length][b.length];
}
