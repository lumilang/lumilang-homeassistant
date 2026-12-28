/* Inside an expression - the braces of a value string (FMT-29), or a kept JSON `expr` string (a group's value with an
 * `ease`): completion, signature help and function words, from lumiexpr.js's lexer and context table and fvalue.js's
 * functions, so a name is offered only where it is bound. @req WEB-12 @req WEB-13 @req FMT-29 */
import { CompletionItemKind, MarkupKind } from "vscode-languageserver";
import { getLocation, parse } from "jsonc-parser";
import { EXPR_FUNC_DOCS, EXPR_RULE_NAMES, isExprFunc, lexExpr } from "@lumilang/check/lumiexpr";
import { exprSiteAt } from "@lumilang/check/lumilangwalk";
import { styleNames } from "./components.js";
import { range, strOffset, isStyleRef } from "./tree.js";
import { UNIT_DOCS, VALUE_FUNC_DOCS, braceAt, isValue, openCall, valueSites } from "./value.js";

export const signature = (name, docs = EXPR_FUNC_DOCS) => `${name}(${docs[name].params.join(", ")})`;
export const funcDoc = (name, docs = EXPR_FUNC_DOCS) => `\`${signature(name, docs)}\`: ${docs[name].doc}`;

const shown = (v) => { const s = JSON.stringify(v); return s.length > 60 ? `${s.slice(0, 57)}...` : s; };

/** The expression the cursor is in, at character `k` of the string `value` (the braces of a value string, or a kept `expr` string); else null. `{src, k, docs, known, path, site, data, edit(a)}`:
 * `src` the expression and `k` the cursor in it, `docs` the functions it may call, `path` the string's JSON path, `data` the document, `site` what its place reads, and
 * `edit(a)` the range from character `a` of `src` to the cursor, which `at(i)` gives from character `i` of the string. */
export function exprIn({ value, k, path, data, at, kept = false }) {
  const open = !kept && isValue(value) ? braceAt(value, k) : null;
  if (!kept && !open) return null;
  const from = open ? open.at : 0;
  return {
    src: open ? value.slice(open.at, open.end) : value, k: k - from, path,
    docs: open ? VALUE_FUNC_DOCS : EXPR_FUNC_DOCS, known: open ? (n) => Object.hasOwn(VALUE_FUNC_DOCS, n) : isExprFunc,
    edit: (a) => at(from + a),
    get data() { return data(); },
    get site() { return open ? valueSites(data()).get(JSON.stringify(path)) ?? null : exprSiteAt(data(), path.slice(0, -1)); },
  };
}

/** Where the cursor is in a JSON document's expression: `exprIn`'s answer for the string it is in; else null. */
export function jsonExprAt(doc, position) {
  const text = doc.getText();
  const off = doc.offsetAt(position);
  const loc = getLocation(text, off);
  const str = loc.previousNode;
  if (loc.isAtPropertyKey || str?.type !== "string" || off <= str.offset || off >= str.offset + str.length) return null;
  let k = 0;
  while (k < str.value.length && strOffset(text, str, k + 1) <= off) k++;
  return exprIn({ value: str.value, k, path: loc.path, kept: loc.path[loc.path.length - 1] === "expr",
    data: () => parse(text, [], { allowTrailingComma: true }) ?? {}, at: (i) => range(doc, strOffset(text, str, i), off) });
}

/* A name in scope: a repeat's binding or a shapes group's value (UI-59), and the state key it reads. */
const bindingDetail = (scope, name, key) => {
  const what = scope.shapes?.has(name) ? "shapes group value" : "repeat binding";
  return key ? `${what} over ${key}` : what;
};

/* The word the cursor ends, as lexExpr reads the text before it: a name, a number, or a quoted text still open. */
function endingWord(before) {
  const t = lexExpr(before).findLast((x) => x.type !== "space");
  if (!t || t.end !== before.length) return null;
  if (t.type === "string") return before.length - t.at > 1 && before.endsWith(before[t.at]) ? null : { ...t, open: true };
  return ["name", "call", "number"].includes(t.type) ? t : null;
}

/** What may be typed at `k`: the state and the names in scope where the context reads them, its rule names, the functions; after a number its units; in the quotes of a class its style names. */
export function exprComplete(at, c = {}) {
  const before = at.src.slice(0, at.k), next = at.src[at.k] ?? "";
  const word = endingWord(before);
  let a = word ? word.at : at.k;
  const item = (label, kind, detail, doc, insert = label) => ({
    label, kind, detail, documentation: doc && { kind: MarkupKind.Markdown, value: doc }, textEdit: { range: at.edit(a), newText: insert },
  });
  if (word?.open) {   // inside quotes: a class value names styles, any other text is its own
    a = word.at + 1;
    return !isStyleRef(at.path) ? [] : [...new Set(styleNames(at.path, at.data, c.libs))].map((n) => item(n, CompletionItemKind.Reference));
  }
  if (word?.type === "number") {
    const digits = /^[\d.]*/.exec(before.slice(word.at))[0];
    a = word.at + digits.length;
    return /[\w.%]/.test(next) ? [] : Object.keys(UNIT_DOCS).filter((u) => u.startsWith(before.slice(a)) && u !== before.slice(a))
      .map((u) => item(u, CompletionItemKind.Unit, "unit", UNIT_DOCS[u]));
  }
  const out = [];
  const site = at.site;
  if (!site || site.state) {
    for (const [k, v] of Object.entries(c.state || {})) out.push(item(k, CompletionItemKind.Variable, `state = ${shown(v)}`));
    for (const [name, key] of site?.scope.bindings || []) out.push(item(name, CompletionItemKind.Variable, bindingDetail(site.scope, name, key)));
  }
  for (const n of site?.names || []) if (n !== "tick") out.push(item(n, CompletionItemKind.Constant, "bound by rule", EXPR_RULE_NAMES[n]));
  for (const f of Object.keys(at.docs)) out.push(item(f, CompletionItemKind.Function, signature(f, at.docs), at.docs[f].doc, `${f}(`));
  return out;
}

/** Signature help for the call the cursor is inside. */
export function exprSignature(at) {
  const call = openCall(at.src.slice(0, at.k), at.known);
  if (!call) return null;
  const { params, doc } = at.docs[call.name];
  return {
    signatures: [{ label: signature(call.name, at.docs), documentation: { kind: MarkupKind.Markdown, value: doc }, parameters: params.map((p) => ({ label: p })) }],
    activeSignature: 0, activeParameter: Math.min(call.arg, params.length - 1),
  };
}
