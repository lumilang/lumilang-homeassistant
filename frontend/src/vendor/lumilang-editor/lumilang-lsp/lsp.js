/* The language server's protocol-neutral half; server.js (stdio) and worker.js (browser) pick the pipe. */
import {
  CodeActionKind, CompletionItemKind, DiagnosticSeverity, MarkupKind, SymbolKind,
  TextDocuments, TextDocumentSyncKind,
} from "vscode-languageserver";
import { TextDocument } from "vscode-languageserver-textdocument";
import { getLocation, parse, parseTree } from "jsonc-parser";
import { LUMINODE_MAX_DEPTH } from "@lumilang/check";
import { describe, propertiesAt } from "@lumilang/check/schemacheck";
import { COLOUR_KEYS, resolve, rgb, themeOf } from "./colour.js";
import { checkDiagnostics, resolveFix } from "./locate.js";
import { exprComplete, exprSignature, jsonExprAt } from "./expr.js";
import { LEGEND, encode, jsonTokens, xmlTokens } from "./semantic.js";
import { CURVES, curveDoc, richHover } from "./hover.js";
import { references } from "./refs.js";
import { isStyleRef, nodes, prop, range, span, val } from "./tree.js";
import { jsonStyleActions, xmlStyleActions } from "./inline.js";
import { controlKeyHint, convert, hintedFirst, elementHover, isXml, viaJson, xmlComplete, xmlDiagnose, xmlExprAt, xmlResolveFix } from "./xml.js";
import { bodyOf, componentHover, componentNames, definitionNode, instanceAt, instanceKeys, libDefinition, paramNames, styleNames } from "./components.js";
import { visible } from "@lumilang/check/lumilanglib";
import { formatJson, formatXml } from "@lumilang/format";

// The pieces a host that checks without a connection (an MCP server) calls directly.
export { checkDiagnostics } from "./locate.js";
export { xmlDiagnose } from "./xml.js";

const pointer = (path) => "#" + path.map((s) => "/" + s).join("");
const LUMILANG = /\.lumi\.(json|xml)$/;
/* A server diagnostic yields to lumilangcheck's only for the same problem on the same token: another rule there
 * (stable-text on a `$` key) leaves the server's warning and its fix standing. */
const sameProblem = (a, b) => a.range && a.code === b.code && JSON.stringify(a.range) === JSON.stringify(b.range);

/** How deep the brackets of a JSON text nest, counted in one pass without parsing (a string's own brackets do not count). */
export function bracketDepth(text) {
  let depth = 0, deepest = 0, inString = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (inString) { if (ch === "\\") i++; else if (ch === '"') inString = false; }
    else if (ch === '"') inString = true;
    else if (ch === "{" || ch === "[") { if (++depth > deepest) deepest = depth; }
    else if ((ch === "}" || ch === "]") && depth) depth--;
  }
  return deepest;
}

/* Past this the tolerant parser itself would run out of stack: the document is refused unread, as the panel refuses it. */
const PARSE_DEPTH_MAX = 256;

export function diagnose(doc, c = {}) {
  const nest = bracketDepth(doc.getText());
  if (nest > PARSE_DEPTH_MAX) {
    return [{ severity: DiagnosticSeverity.Error, source: "lumilangcheck", code: "depth",
      message: `the JSON nests ${nest} levels deep, past the panel's ${LUMINODE_MAX_DEPTH}: the document is refused. Flatten the nesting` }];
  }
  const { tree, data, diagnostics: found } = checkDiagnostics(doc, { libs: c.libs });
  if (!tree) return found;
  let own;
  try {
    own = references({ ...c, doc, tree, data, styles: [...Object.keys(data.classes || {}), ...visible(data, c.libs).classes.keys()] });
  } catch (e) {
    own = [{ severity: DiagnosticSeverity.Error, source: "lumilang-lsp", message: `the reference check stopped (${e.message}): names here were not checked. Report this document to the lumilang-tools maintainers.` }];
  }
  return [...found, ...own.filter((d) => !found.some((f) => sameProblem(f, d)))];
}

/* What the cursor is on, answered off a tolerant parse: a document being typed is rarely valid JSON. */
function context(doc, position) {
  const text = doc.getText();
  const loc = getLocation(text, doc.offsetAt(position));
  const tree = parseTree(text, [], { allowTrailingComma: true });
  return { loc, text, tree, data: parse(text, [], { allowTrailingComma: true }) ?? {} };
}

function documentNames(path, tree, data, c) {
  const key = path[path.length - 1];
  if (key === "$") {
    const bindings = [...nodes(tree)].flatMap(([n]) => (val(n, "binding")?.children || []).map((p) => p.children[0].value));
    return [...Object.keys(c.state || {}), ...bindings];
  }
  if (isStyleRef(path)) return styleNames(path, data, c.libs);
  if (path[0] === "use" && (path.length === 2 || path[2] === "lib")) {   //
    return (c.libs || []).flatMap((l) => [`${l.lib}@${l.version.split(".")[0]}`, `${l.lib}@${l.version}`]);
  }
  if (key === "src") return Object.keys(c.manifest?.images || {});   //
  if (path[path.length - 2] === "route" && (key === "from" || key === "to")) {
    return [...nodes(tree)].map(([n]) => val(n, "id")?.value).filter((v) => typeof v === "string");
  }
  return null;
}

export function complete(doc, position, c = {}) {
  const inExpr = jsonExprAt(doc, position);
  if (inExpr) return exprComplete(inExpr, c);
  const { loc, tree, data } = context(doc, position);
  const at = doc.offsetAt(position);
  const typed = loc.previousNode;
  const edit = (newText) => ({ range: typed ? span(doc, typed) : range(doc, at, at), newText });
  const parent = pointer(loc.path.slice(0, -1));
  const item = (label, kind, extra = {}) => ({ label, kind, textEdit: edit(label.startsWith('"') ? label : JSON.stringify(label)), ...extra });
  const inst = instanceAt(data, loc.path.slice(0, -1), c.libs);
  if (loc.isAtPropertyKey && inst) return instanceKeys(inst[1], Object.keys(inst[2]), item);
  if (loc.isAtPropertyKey) {
    const type = loc.path.slice(0, -1).reduce((v, seg) => v?.[seg], data)?.type;
    return hintedFirst(propertiesAt(data, parent).map((p) => ({
      label: p.name, kind: CompletionItemKind.Property, detail: p.type || undefined,
      documentation: p.description || undefined, textEdit: edit(JSON.stringify(p.name)), ...controlKeyHint(type, p.name),
    })));
  }
  const key = loc.path[loc.path.length - 1];
  if (key === "param" && bodyOf(loc.path)) return paramNames(data, bodyOf(loc.path), item);
  const named = documentNames(loc.path, tree, data, c);
  if (named) {
    return [...new Set(named)].map((v) => ({ label: JSON.stringify(v), kind: CompletionItemKind.Reference, textEdit: edit(JSON.stringify(v)) }));
  }
  if (key === "timing-function") {
    return Object.keys(CURVES).map((v) => ({
      label: JSON.stringify(v), kind: CompletionItemKind.EnumMember, textEdit: edit(JSON.stringify(v)),
      documentation: { kind: MarkupKind.Markdown, value: curveDoc(v, 300) },
    }));
  }
  const found = typeof key === "string" ? describe(data, parent, key) : null;
  const words = key === "type" && found ? [...found.values, ...componentNames(data, c.libs)] : found?.values;
  return (words || []).map((v) => ({
    label: JSON.stringify(v), kind: CompletionItemKind.EnumMember, textEdit: edit(JSON.stringify(v)),
  }));
}

function schemaHover(loc, data) {
  const key = loc.path[loc.path.length - 1];
  if (!loc.isAtPropertyKey || typeof key !== "string") return null;
  const found = describe(data, pointer(loc.path.slice(0, -1)), key);
  if (!found) return null;
  const lines = [`**${key}**${found.type ? ` · ${found.type}` : ""}`];
  if (found.description) lines.push(found.description);
  if (found.values.length) lines.push(`one of ${found.values.map((v) => JSON.stringify(v)).join(" | ")}`);
  return lines.join("\n\n");
}

export function hover(doc, position, c = {}) {
  const { loc, text, tree, data } = context(doc, position);
  if (!loc.previousNode) return null;
  const rich = richHover({ ...c, doc, text, tree, data }, doc.offsetAt(position));
  const parts = [schemaHover(loc, data), componentHover(data, loc.path, loc.isAtPropertyKey, c.libs), rich?.markdown].filter(Boolean);
  if (!parts.length) return null;
  return { contents: { kind: MarkupKind.Markdown, value: parts.join("\n\n---\n\n") }, range: span(doc, loc.previousNode) };
}

/* A library component's file as a URI, and the span at JSON path `at` in it; its start when unreadable. */
function inFile(file, at, readText) {
  const uri = /^[a-z][a-z0-9+.-]*:/.test(file) ? file : `file://${encodeURI(file)}`;
  const text = readText(file);
  const tree = typeof text === "string" && parseTree(text, [], { allowTrailingComma: true });
  const target = tree && (at.length ? prop(val(tree, at[0]), at[1])?.children[0] : tree);
  const start = { line: 0, character: 0 };
  return { uri, range: target ? span(TextDocument.create(uri, "json", 0, text), target) : { start, end: start } };
}

/** textDocument/definition: an instance's `type` or parameter, or a `{"param": …}`, to its declaration,
 * a library component's in its own file. `c.readText(file)` reads one, or returns null. */
export function definition(doc, position, c = {}) {
  const { loc, tree, data } = context(doc, position);
  const lib = libDefinition(data, loc.path, loc.isAtPropertyKey, c.libs);
  if (lib) return inFile(lib.file, lib.at, c.readText ?? (() => null));
  const node = tree && definitionNode(tree, data, loc.path, loc.isAtPropertyKey);
  return node ? { uri: doc.uri, range: span(doc, node) } : null;
}

/** A diagnostic's fixes with their edits; one whose edits cannot be built here is left out. */
export const fixesOf = (doc, d) => (d.data?.fixes || []).map((f) => (isXml(doc) ? xmlResolveFix(doc, f) : resolveFix(doc, f))).filter((f) => f?.edits.length);

export function codeActions(doc, diagnostics, at) {
  const fixes = diagnostics.flatMap((d) => fixesOf(doc, d).map((f) => ({
    title: f.title, kind: CodeActionKind.QuickFix, diagnostics: [d], edit: { changes: { [doc.uri]: f.edits } },
  })));
  if (!at) return fixes;
  return [...fixes, ...(isXml(doc) ? xmlStyleActions(doc, at, convert(doc)) : jsonStyleActions(doc, at))];
}

export function colours(doc, c = {}) {
  const tree = parseTree(doc.getText(), [], { allowTrailingComma: true });
  const { dir, mode } = themeOf(c.theme);
  const out = [];
  const visit = (n) => {
    if (!n) return;
    if (n.type === "property" && COLOUR_KEYS.has(n.children[0].value) && n.children[1]?.type === "string") {
      const hex = resolve(n.children[1].value, dir, mode);
      if (hex) {
        const [red, green, blue] = rgb(hex).map((v) => v / 255);
        out.push({ range: span(doc, n.children[1]), color: { red, green, blue, alpha: 1 } });
      }
    }
    (n.children || []).forEach(visit);
  };
  visit(tree);
  return out;
}

const hex2 = (v) => Math.round(v * 255).toString(16).padStart(2, "0");

function nodeSymbol(doc, node) {
  if (!node || node.type !== "object") return null;
  const t = val(node, "type")?.value;
  if (typeof t !== "string") return null;
  const id = val(node, "id")?.value;
  const kids = [...(val(node, "children")?.children || []), val(node, "each")];
  return {
    name: typeof id === "string" && id ? id : t, detail: t, kind: SymbolKind.Object,
    range: span(doc, node), selectionRange: span(doc, prop(node, "type")),
    children: kids.map((k) => nodeSymbol(doc, k)).filter(Boolean),
  };
}

export function symbols(doc) {
  const tree = parseTree(doc.getText(), [], { allowTrailingComma: true });
  if (!tree || tree.type !== "object") return [];
  return [val(tree, "root"), ...(val(tree, "layers")?.children || []).map((l) => val(l, "root"))]
    .map((n) => nodeSymbol(doc, n)).filter(Boolean);
}

function xmlHover(doc, position, c) {
  return elementHover(doc, position) || viaJson(doc, position, (j, p, back) => {
    const h = hover(j, p, c);
    return h && { ...h, range: h.range && back(h.range) };
  });
}

/** textDocument/formatting: the whole document laid out by @lumilang/format, or no edit
 * when it is formatted already or does not parse. */
export function formatting(doc) {
  const text = doc.getText();
  let out;
  try {
    out = isXml(doc) ? formatXml(text) : formatJson(text);
  } catch {
    return [];
  }
  return out === text ? [] : [{ range: { start: doc.positionAt(0), end: doc.positionAt(text.length) }, newText: out }];
}

const mapSymbol = (s, back) => ({ ...s, range: back(s.range), selectionRange: back(s.selectionRange), children: s.children.map((k) => mapSymbol(k, back)) });

/** `readState(url)`: the parsed `<name>.state.json` beside a file: document, or null; `findLibs(uri)`: the libraries
 * a document's `use` resolves against, unless `lumilang/context` gave `libs`; `readText(file)`: a library file's text.
 * server.js reads the disk; a worker has none. */
export function serve(connection, { readState = () => null, findLibs = () => [], readText = () => null } = {}) {
  const siblingState = (uri) => (uri.startsWith("file:") && LUMILANG.test(uri) ? readState(new URL(uri.replace(LUMILANG, ".state.json"))) : null);
  const docs = new TextDocuments(TextDocument);
  const given = new Map();
  const ctx = (uri) => {
    const c = stateCtx(uri);
    return { ...c, readText, libs: c.libs ?? findLibs(uri) };
  };
  const stateCtx = (uri) => {
    const g = given.get(uri) || {};
    const open = docs.get(uri.replace(LUMILANG, ".state.json"));
    if (g.state !== undefined) return g;
    if (!open) return { ...g, state: siblingState(uri) };
    try {
      return { ...g, state: JSON.parse(open.getText()) };
    } catch {
      return { ...g, state: null };
    }
  };
  const check = (doc) => (isXml(doc) ? xmlDiagnose(doc, ctx(doc.uri), diagnose) : diagnose(doc, ctx(doc.uri)));
  const publish = (doc) => {
    let all;
    try {
      all = check(doc);
    } catch (e) {
      all = [{ severity: DiagnosticSeverity.Error, source: "lumilang-lsp", message: `the check stopped (${e.message}): nothing here was checked. Report this document to the lumilang-tools maintainers.` }];
    }
    connection.sendNotification("lumilang/unlocated", { uri: doc.uri, version: doc.version,
      findings: all.filter((d) => !d.range).map(({ severity, message }) => ({ severity, message })) });
    connection.sendDiagnostics({ uri: doc.uri, version: doc.version, diagnostics: all.filter((d) => d.range) });
  };
  const on = (fn) => (p) => {
    const doc = docs.get(p.textDocument.uri);
    if (!doc) return null;
    try {
      return fn(doc, p, ctx(doc.uri));
    } catch {
      return null;   // one request this text cannot answer (a document nested thousands deep) must not stop the server
    }
  };
  connection.onInitialize(() => ({
    capabilities: {
      textDocumentSync: TextDocumentSyncKind.Incremental,
      completionProvider: { triggerCharacters: ['"', "<", ".", "{"] },
      signatureHelpProvider: { triggerCharacters: ["(", ","] },
      semanticTokensProvider: { legend: LEGEND, full: true },
      hoverProvider: true, documentSymbolProvider: true, colorProvider: true, documentFormattingProvider: true, definitionProvider: true,
      codeActionProvider: { codeActionKinds: [CodeActionKind.QuickFix] },
    },
  }));
  docs.onDidChangeContent(({ document }) => {
    if (!document.uri.endsWith(".state.json")) return publish(document);
    for (const ext of [".lumi.json", ".lumi.xml"]) {
      const lumilang = docs.get(document.uri.replace(/\.state\.json$/, ext));
      if (lumilang) publish(lumilang);
    }
  });
  docs.onDidClose(({ document }) => connection.sendDiagnostics({ uri: document.uri, diagnostics: [] }));
  /* The docs page's state, board, theme and manifest for one document; any omitted key keeps its last value. */
  connection.onNotification("lumilang/context", ({ uri, ...rest }) => {
    given.set(uri, { ...given.get(uri), ...rest });
    const doc = docs.get(uri);
    if (doc) publish(doc);
  });
  // "<" and "." are XML's triggers; in JSON they would pop the list up inside "1.5mm", and a "{" only inside a value string.
  connection.onCompletion(on((doc, p, c) => (isXml(doc) ? xmlComplete(doc, p.position, c)
    : ['"', undefined].includes(p.context?.triggerCharacter) || (p.context?.triggerCharacter === "{" && jsonExprAt(doc, p.position)) ? complete(doc, p.position, c) : null)));
  connection.onSignatureHelp(on((doc, p) => {
    const at = isXml(doc) ? xmlExprAt(doc, p.position) : jsonExprAt(doc, p.position);
    return at && exprSignature(at);
  }));
  connection.languages.semanticTokens.on(on((doc, p, c) => {
    const tokens = isXml(doc) ? xmlTokens(doc, c) : jsonTokens(doc.getText(), c);
    return tokens && encode(doc, tokens);
  }));
  connection.onHover(on((doc, p, c) => (isXml(doc) ? xmlHover(doc, p.position, c) : hover(doc, p.position, c))));
  connection.onDefinition(on((doc, p, c) => (isXml(doc)
    ? viaJson(doc, p.position, (j, at, back) => { const d = definition(j, at, c); return d && (d.uri === j.uri ? { uri: doc.uri, range: back(d.range) } : d); })
    : definition(doc, p.position, c))));
  connection.onDocumentSymbol(on((doc) => (isXml(doc) ? viaJson(doc, { line: 0, character: 0 }, (j, _, back) => symbols(j).map((s) => mapSymbol(s, back))) : symbols(doc))));
  connection.onCodeAction(on((doc, p) => codeActions(doc, p.context.diagnostics, p.range)));
  connection.onDocumentColor(on((doc, p, c) => (isXml(doc)
    ? viaJson(doc, { line: 0, character: 0 }, (j, _, back) => colours(j, c).map((x) => ({ ...x, range: back(x.range) })))
    : colours(doc, c))));
  connection.onDocumentFormatting(on((doc) => formatting(doc)));
  connection.onColorPresentation(({ color }) => [{ label: `#${[color.red, color.green, color.blue].map(hex2).join("")}` }]);
  docs.listen(connection);
  connection.listen();
}
