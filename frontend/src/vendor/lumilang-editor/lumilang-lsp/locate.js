/* lumilangcheck's findings placed on the text: a finding's path, property and
 * token name the place, so no message is read. Also the one entry point that
 * checks a JSON document, which lumilang-mcp's `verify` shares. */
import { DiagnosticSeverity } from "vscode-languageserver";
import { applyEdits, modify, parseTree, printParseErrorCode } from "jsonc-parser";
import { checkText, line } from "@lumilang/check";
import { EXPR_FUNCS } from "@lumilang/check/lumiexpr";
import { VALUE_FUNCTIONS } from "@lumilang/check/fvalue";
import { propertiesAt } from "@lumilang/check/schemacheck";
import { pointerSegs } from "./value.js";
import { before, closest, inner, plain, prop, range, removeStyle, setAt, span, strRange, val } from "./tree.js";

const STRICT = { disallowComments: true, allowTrailingComma: false };

function stepInto(value, seg) {
  const key = String(seg);
  if (value?.type === "object") {
    const p = prop(value, key);
    if (p) return { prop: p, value: p.children[1] };
    const kid = /^\d+$/.test(key) && val(value, "children")?.children?.[Number(key)];
    return kid ? { prop: null, value: kid } : null;
  }
  const item = value?.type === "array" && /^\d+$/.test(key) && value.children[Number(key)];
  return item ? { prop: null, value: item } : null;
}

/* As far down `segs` as the tree goes: a node path steps through `children`. */
function resolve(from, segs) {
  let at = null;
  for (const seg of segs) {
    const next = stepInto(at ? at.value : from, seg);
    if (!next) break;
    at = next;
  }
  return at;
}

function home(doc, at) {
  const t = at.value?.type === "object" && prop(at.value, "type");
  if (t) return span(doc, t);
  return span(doc, at.value || at.prop);
}

/* An editor's words for a finding, as lumilangcheck's MESSAGES.md has them: "<what>: <why>. <fix>." */
const said = (message, fix) => (fix ? `${message}. ${fix}${/[.?!]$/.test(fix) ? "" : "."}` : message);
const REFUSED = "the document is refused";
const rename = (c, node, best) => (best ? [{ title: `Change to "${best}"`, edits: [{ range: span(c.doc, node), newText: JSON.stringify(best) }] }] : []);

/* A finding a fix can name, by its `data.code`: range, editor words and fixes. */
const FIXABLE = {
  "unknown-property": (c, f, at) => {
    const key = at.prop.children[0];
    const parent = f.path.split("/").slice(0, -1).join("/");
    /* A fix the checker words itself (a table word, a move, a near word) stands; only the bare refusal is guessed at here. */
    const checkerSpoke = f.fix !== "Remove it, or correct its spelling";
    const [move] = f.fix_ops ?? [];
    const renamed = f.fix_ops?.length === 1 && move.op === "move" && move.from.slice(0, move.from.lastIndexOf("/")) === move.path.slice(0, move.path.lastIndexOf("/")) ? move.path.slice(move.path.lastIndexOf("/") + 1) : null;
    const best = renamed ?? (checkerSpoke ? null : closest(f.data.name, propertiesAt(c.data, `#/${parent}`).map((p) => p.name)));
    return { range: span(c.doc, key), message: said(`\`${f.data.name}\` is not a property of this node: ${REFUSED}`, checkerSpoke ? f.fix : best ? `Did you mean "${best}"?` : f.fix), fixes: rename(c, key, best) };
  },
  enum: (c, f, at) => {
    const options = f.data.options.map(String);
    const best = closest(String(f.data.value), options);
    return { range: home(c.doc, at), message: said(f.message, best ? `Did you mean "${best}"?` : f.fix), fixes: rename(c, at.value, best) };
  },
  "style-scope": (c, f, at) => ({
    range: home(c.doc, at), message: said(f.message, f.fix),
    fixes: f.data.owners.length === 1 ? [{ title: `Move style '${f.data.name}' from component '${f.data.owner}' to the document`,
      edits: moveStyle(c, f.data.name, ["components", f.data.owner, "classes"], ["classes"]) }] : [],
  }),
  "duplicate-id": (c, f, at) => {
    const first = resolve(c.tree, [...f.related.path.split("/"), ...f.related.property]);
    return {
      range: inner(c.doc, at.value), message: said(`the id '${f.data.id}' is already used: events and routes cannot tell the two apart`, "Give each node its own id"),
      related: first ? [{ location: { uri: c.doc.uri, range: inner(c.doc, first.value) }, message: "first used here" }] : undefined,
    };
  },
};

const OPERATOR = /^[&|^!=~<>*]+$/;

/* An expression fault in an editor's words: the token it stopped at, not a position. */
function exprMessage(tok, f, best) {
  const { code, detail } = f.data;
  if (code === "trailing" && OPERATOR.test(tok)) return said(`'${tok}' is not an operator: ${REFUSED}`, "Use one such as ==, !=, <, + or ?:");
  if (code === "trailing") return said(`'${tok}' follows a complete expression: ${REFUSED}`, f.fix);
  if (code === "char") return said(`'${tok}' cannot stand here: ${REFUSED}`, f.fix);
  return said(`${detail}: ${REFUSED}`, best ? `Did you mean '${best}'?` : f.fix);
}

/* A refusal of a value string (FMT-29, `value-...`), or any finding with no `detail` of the expression scanner: lumilangcheck's own words, and the nearest function when a name is not one. */
function valueToken(c, f, str, at) {
  const name = str.value.slice(f.token.at, f.token.end);
  const best = f.data.code === "value-function" && closest(name, Object.keys(VALUE_FUNCTIONS));
  return {
    range: at, message: said(f.message, best ? `Did you mean '${best}'?` : f.fix),
    fixes: best ? [{ title: `Change to '${best}'`, edits: [{ range: at, newText: best }] }] : [],
  };
}

function tokenAt(c, f, target) {
  const str = target.value?.type === "string" ? target.value : val(target.value, "expr");
  if (str?.type !== "string") return null;
  const at = strRange(c.doc, str, f.token.at, f.token.end);
  if (f.rule === "tick-deprecated") return { range: at, fixes: [{ title: "Change to 'g.uptime'", edits: [{ range: at, newText: "g.uptime" }] }] };
  if (!f.data?.code) return { range: at };
  if (f.data.detail === undefined) return valueToken(c, f, str, at);
  const best = f.data.code === "function" && closest(f.data.name, Object.keys(EXPR_FUNCS));
  return {
    range: at, message: exprMessage(str.value.slice(f.token.at, f.token.end), f, best),
    fixes: best ? [{ title: `Change to '${best}'`, edits: [{ range: at, newText: best }] }] : [],
  };
}

/* The property a finding names: a token in its `expr`, a string, a `$` binding, else its node or value. */
function inProperty(c, f, target) {
  const tok = f.token && tokenAt(c, f, target);
  if (tok) return tok;
  if (target.value?.type === "string") return { range: inner(c.doc, target.value) };
  const dollar = val(target.value, "$");
  if (dollar?.type === "string") return { range: inner(c.doc, dollar) };
  return { range: home(c.doc, target) };
}

/* A style moves between the document's `classes` and a component's: the old entry out, the new one in before `root` / `components`. */
function moveStyle(c, name, from, to) {
  const def = from.reduce((n, seg) => val(n, seg), c.tree);
  const body = plain(prop(def, name)?.children[1]);
  return [...removeStyle(c.doc, c.tree, from, name), ...setAt(c.doc, [...to, name], body, before(to.length > 1 ? "root" : "components"))];
}

const STYLE_MOVES = {
  "style-only-in": (c, f) => ({ title: `Move style '${f.data.name}' into component '${f.data.owner}'`,
    edits: moveStyle(c, f.data.name, ["classes"], ["components", f.data.owner, "classes"]) }),
};

function located(c, f) {
  if (f.style) {
    const def = prop(val(c.tree, "classes"), f.style);
    if (!def) return {};
    const fix = STYLE_MOVES[f.data?.code]?.(c, f);
    return { range: span(c.doc, def.children[0]), fixes: fix ? [fix] : undefined };
  }
  const segs = f.path ? f.path.split("/") : [];
  const at = segs.length && prop(c.tree, segs[0]) ? resolve(c.tree, segs) : null;
  if (!at) return {};
  const target = f.property?.length ? resolve(at.value, f.property) || at : at;
  if (FIXABLE[f.data?.code]) return FIXABLE[f.data.code](c, f, target);
  return f.property?.length ? inProperty(c, f, target) : { range: home(c.doc, target) };
}

const valueAt = (root, segs) => segs.reduce((v, seg) => v?.[seg], root);

/** The checker's RFC 6902 operations as edits: applied in turn to the text, then the changed stretch replaces the old one.
 * Built when an action is asked for, not with the diagnostic: it parses the whole text. */
export function opsEdits(doc, ops) {
  const old = doc.getText();
  let text = old, json;
  try { json = JSON.parse(old); } catch { return null; }
  const set = (segs, value, insert = false) => {
    const parent = valueAt(json, segs.slice(0, -1));
    const last = segs.at(-1) === "-" ? -1 : segs.at(-1);
    const intoList = insert && Array.isArray(parent);
    text = applyEdits(text, modify(text, segs.slice(0, -1).concat([last]), value, { formattingOptions: { insertSpaces: true, tabSize: 2 }, isArrayInsertion: intoList }));
    if (value === undefined) Array.isArray(parent) ? parent.splice(last, 1) : delete parent[last];
    else if (intoList) parent.splice(last === -1 ? parent.length : last, 0, value);
    else parent[last] = value;
  };
  try {
    for (const operation of ops) {
      const segs = pointerSegs(operation.path);
      if (operation.op === "replace" || operation.op === "add") set(segs, operation.value, operation.op === "add");
      else if (operation.op === "remove") set(segs, undefined);
      else if (operation.op === "move") { const from = pointerSegs(operation.from); const value = valueAt(json, from); set(from, undefined); set(segs, value, true); }
      else return null;
    }
  } catch { return null; }
  let start = 0, endOld = old.length, endNew = text.length;
  while (start < endOld && start < endNew && old[start] === text[start]) start++;
  while (endOld > start && endNew > start && old[endOld - 1] === text[endNew - 1]) { endOld--; endNew--; }
  if (start === endOld && start === endNew) return null;
  /* widened to whole words and their quotes, so a changed name is one token an XML document can carry over */
  while (start > 0 && /[\w.#-]/.test(old[start - 1])) start--;
  while (endOld < old.length && /[\w.#-]/.test(old[endOld])) { endOld++; endNew++; }
  if (old[start - 1] === '"' && old[endOld] === '"' && !old.slice(start, endOld).includes('"')) { start--; endOld++; endNew++; }
  return [{ range: range(doc, start, endOld), newText: text.slice(start, endNew) }];
}

/** A fix with its edits: one the checker gave as operations gets them now. */
export const resolveFix = (doc, fix) => (fix.edits ? fix : { ...fix, edits: opsEdits(doc, fix.ops) ?? [] });

const QUOTED = /`([^`]+)`|"([^"]+)"|'([^']+)'/g;
const quoted = (text) => [...text.matchAll(QUOTED)].map((m) => m[1] ?? m[2] ?? m[3]);
/* The words a fix offers in place of the one the diagnostic covers: the one of "Did you mean 'humidity'?", or each colour a
 * colour refusal names ("Use "fg" ... or "#ffffff""). Other fixes quote keys and roles beside the word, never a replacement. */
function wordFixes(doc, f, at) {
  const meant = /^Did you mean [`'"]([#\w.-]+)[`'"]\?$/.exec(f.fix ?? "");
  const colours = /is not a colour/.test(f.message) ? [...(f.fix ?? "").matchAll(/"([#\w-]+)"/g)].map((m) => m[1]) : [];
  if (!at || (!meant && !colours.length)) return [];
  const covered = doc.getText(at);
  const bare = covered.replace(/^"(.*)"$/, "$1");
  if (!quoted(f.message).includes(bare)) return [];
  const words = [...new Set(meant ? [meant[1]] : colours)].filter((word) => word !== bare);
  return words.map((word) => ({ title: `Change to "${word}"`, safe: words.length === 1 && f.fix_safe === true, edits: [{ range: at, newText: covered.startsWith('"') ? JSON.stringify(word) : word }] }));
}

/** One finding as an LSP diagnostic; one that names nothing has no range, and lsp.js sends it as `lumilang/unlocated`. */
export function diagnostic(doc, tree, data, f) {
  const found = located({ doc, tree, data }, f);
  if (!found.fixes?.length) {
    found.fixes = f.fix_ops?.length ? [{ title: f.fix || "Apply the checker's fix", safe: f.fix_safe === true, ops: f.fix_ops }] : wordFixes(doc, f, found.range);
  }
  return {
    range: found.range, message: found.message ?? (found.range ? said(f.message, f.fix) : line(f)), relatedInformation: found.related,
    severity: f.severity === "warning" ? DiagnosticSeverity.Warning : DiagnosticSeverity.Error,
    source: "lumilangcheck", code: f.rule,
    data: found.fixes?.length || f.ref ? { ...(found.fixes?.length ? { fixes: found.fixes } : {}), ...(f.ref ? { ref: f.ref } : {}) } : undefined,
  };
}

/** A JSON document checked: `{tree, data, diagnostics}`, lumilangcheck's findings other than info
 * (`opts` is check()'s), or only its JSON syntax errors - lumilangcheck is not run on those. */
export function checkDiagnostics(doc, opts = {}) {
  const text = doc.getText();
  const errors = [];
  const tree = parseTree(text, errors, STRICT);
  if (errors.length || !tree) {
    return {
      diagnostics: errors.map((e) => ({
        range: range(doc, e.offset, e.offset + Math.max(e.length, 1)),
        severity: DiagnosticSeverity.Error, source: "json", message: `JSON: ${printParseErrorCode(e.error)}`,
      })),
    };
  }
  const data = JSON.parse(text);
  let findings;
  try {
    findings = checkText(text, opts);   // as the command does: a name said twice in one object is refused first, which the parsed copy no longer shows
  } catch (e) {
    findings = [{ severity: "error", rule: "lumilangcheck", where: null, message: `the checker stopped (${e.message}): nothing here was checked`, fix: "Report this document to the lumilang-tools maintainers" }];
  }
  return { tree, data, diagnostics: findings.filter((f) => f.severity !== "info").map((f) => diagnostic(doc, tree, data, f)) };
}
