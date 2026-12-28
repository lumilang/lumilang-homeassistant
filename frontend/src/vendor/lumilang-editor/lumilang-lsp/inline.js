/* UI-52's two quick fixes: inline a single-use class into its node's `style`, and extract a `style` into a class. @req UI-52 */
import { CodeActionKind } from "vscode-languageserver";
import { findNodeAtLocation, getLocation, getNodeValue, modify, parseTree } from "jsonc-parser";
import { escAttr, parseXml, classElement, styleText, toJsonOffset } from "@lumilang/xml";
import { isStyleRef, nodeStyleRefs, nodes, prop, range, setAt, span, val } from "./tree.js";

const NAME = /^[a-z][a-z0-9_.]{0,31}$/;
function compact(v) {
  if (Array.isArray(v)) return "[" + v.map(compact).join(", ") + "]";
  if (!v || typeof v !== "object") return JSON.stringify(v);
  const members = Object.entries(v).map(([k, x]) => JSON.stringify(k) + ": " + compact(x));
  return members.length ? "{ " + members.join(", ") + " }" : "{}";
}

/* What the cursor offers: {inline: {node, name, body, rest}} or {extract: {node, name, body}}, on the JSON tree. */
export function styleOffer(text, offset) {
  const tree = parseTree(text, [], { allowTrailingComma: true });
  if (tree?.type !== "object") return null;
  const path = getLocation(text, offset).path;
  const name = classAt(tree, path);
  return typeof name === "string" ? inlineOffer(tree, val(tree, "classes"), name) : extractOffer(tree, path);
}

// A class name under the cursor: a `classes` key, or a name in a node's own `class` (not a `when` patch's).
function classAt(tree, path) {
  if (path[0] === "classes" && typeof path[1] === "string" && path.length <= 2) return path[1];
  const s = path.lastIndexOf("class");
  return s > 0 && isStyleRef(path) && path[s - 2] !== "when" ? findNodeAtLocation(tree, path)?.value : null;
}

function extractOffer(tree, path) {
  for (let k = path.length - 1; k > 0; k--) {
    const node = path[k] === "style" ? findNodeAtLocation(tree, path.slice(0, k)) : null;
    if (node?.type === "object" && val(node, "type") && val(node, "style")?.type === "object") {
      return { extract: { tree, node, name: freshName(tree, node), body: getNodeValue(val(node, "style")) } };
    }
  }
  return null;
}

// The node's id when it can name a class, else its type; numbered past a name already taken.
function freshName(tree, node) {
  const taken = new Set((val(tree, "classes")?.children || []).map((p) => p.children[0].value));
  const id = val(node, "id")?.value, base = typeof id === "string" && NAME.test(id) ? id : val(node, "type").value;
  let n = base;
  for (let i = 2; taken.has(n); i++) n = `${base}${i}`;
  return n;
}

// Only the last class may move after the rest: a class named earlier in `class` would change which value wins.
function inlineOffer(tree, styles, name) {
  const body = val(styles, name);
  if (body?.type !== "object") return null;
  const uses = [...nodes(tree, undefined, true)].flatMap(([n]) => nodeStyleRefs(n).filter((r) => r.value === name).map(() => n));
  const node = uses.length === 1 ? uses[0] : null;
  const s = node && getNodeValue(val(node, "class"));
  const list = typeof s === "string" ? [s] : Array.isArray(s) && s.every((x) => typeof x === "string") ? s : null;
  if (!list || list[list.length - 1] !== name || prop(node, "style")) return null;
  return { inline: { tree, node, name, body: getNodeValue(body), rest: list.slice(0, -1) } };
}

// The separator before a new member: its own line when the one it follows has its own line.
const sepBefore = (text, at) => { const lead = text.slice(text.lastIndexOf("\n", at - 1) + 1, at); return lead.trim() ? " " : `\n${lead}`; };
// After the last class, in the form the ones before it are written; a new `classes` goes through jsonc's formatter.
function addClass(doc, tree, name, body) {
  const last = val(tree, "classes")?.children?.at(-1);
  if (!last) return setAt(doc, ["classes", name], body);
  const end = last.offset + last.length;
  return [{ range: range(doc, end, end), newText: `,${sepBefore(doc.getText(), last.offset)}${JSON.stringify(name)}: ${compact(body)}` }];
}

// Unformatted, so the edit is the member alone and cannot overlap the `class` edit beside it.
const drop = (doc, path) => modify(doc.getText(), path, undefined, {}).map((e) => ({ range: range(doc, e.offset, e.offset + e.length), newText: e.content }));
const action = (title, uri, edits) => ({ title, kind: CodeActionKind.QuickFix, edit: { changes: { [uri]: edits } } });
const pathOf = (node) => { const out = []; for (let n = node; n.parent; n = n.parent) if (n.parent.type === "array") out.unshift(n.parent.children.indexOf(n)); else if (n.type === "property") out.unshift(n.children[0].value); return out; };

export function jsonStyleActions(doc, r) {
  const text = doc.getText();
  const offer = styleOffer(text, doc.offsetAt(r.start));
  if (offer?.inline) {
    const { tree, node, name, body, rest } = offer.inline;
    const sp = prop(node, "class");
    const dropStyles = val(tree, "classes").children.length === 1;
    const style = `"style": ${compact(body)}`;
    const nodeEdit = rest.length
      ? { range: span(doc, sp.children[1]), newText: `${JSON.stringify(rest.length === 1 ? rest[0] : rest)},${sepBefore(text, sp.offset)}${style}` }
      : { range: span(doc, sp), newText: style };
    return [action(`Inline single-use style '${name}'`, doc.uri, [nodeEdit, ...drop(doc, dropStyles ? ["classes"] : ["classes", name])])];
  }
  if (offer?.extract) {
    const { tree, node, name, body } = offer.extract;
    const sp = prop(node, "class"), st = prop(node, "style");
    const s = sp && getNodeValue(sp.children[1]);
    const edits = sp
      ? [{ range: span(doc, sp.children[1]), newText: compact([...(Array.isArray(s) ? s : [s]), name]) },
        ...drop(doc, [...pathOf(node), "style"])]
      : [{ range: span(doc, st), newText: `"class": ${JSON.stringify(name)}` }];
    return [action(`Extract inline style to class '${name}'`, doc.uri, [...edits, ...addClass(doc, tree, name, body)])];
  }
  return [];
}

/* The same two fixes on LumiLang XML: decided on the converted JSON, written as attribute and element edits. */
export function xmlStyleActions(doc, r, x) {
  if (!x || x.error) return [];
  const xml = doc.getText();
  const offer = styleOffer(x.conv.text, toJsonOffset(x.conv, doc.offsetAt(r.start)));
  if (!offer) return [];
  const root = parseXml(xml).root;
  const el = find(root, x.conv.map.get("/" + pathOf((offer.inline || offer.extract).node).join("/"))?.value[0]);
  if (!el) return [];
  const c = { doc, xml, root, el, styles: root.kids.find((k) => k.tag === "classes"), attr: (n) => el.attrs.find((a) => a.name === n) };
  return offer.inline ? xmlInline(c, offer.inline) : xmlExtract(c, offer.extract);
}

const at = (doc, a, b, newText) => ({ range: range(doc, a, b), newText });

function xmlInline({ doc, xml, styles, attr }, { name, body, rest }) {
  const cls = attr("class"), def = styles?.kids.find((k) => k.attrs.find((a) => a.name === "name")?.value === name);
  if (!cls || !def || attr("style")) return [];
  const css = `style="${escAttr(styleText(body))}"`;
  const clsEdit = rest.length ? at(doc, cls.span[0], cls.span[1] + 1, `${rest.join(" ")}" ${css}`) : at(doc, cls.nameSpan[0], cls.span[1] + 1, css);
  return [action(`Inline single-use style '${name}'`, doc.uri, [clsEdit, lineCut(doc, xml, styles.kids.length === 1 ? styles : def)])];
}

function xmlExtract({ doc, xml, root, styles, attr }, { name, body }) {
  const sa = attr("style"), cls = attr("class");
  if (!sa) return [];
  const edits = cls
    ? [at(doc, cls.span[1], cls.span[1], ` ${name}`), at(doc, wsBefore(xml, sa.nameSpan[0]), sa.span[1] + 1, "")]
    : [at(doc, sa.nameSpan[0], sa.span[1] + 1, `class="${escAttr(name)}"`)];
  const line = classElement(name, body, 2);
  const end = styles?.kids.length && lineStart(xml, styles.inner[1]);
  const add = end ? at(doc, end, end, `${line}\n`) : !styles && at(doc, root.inner[0], root.inner[0], `\n  <classes>\n${line}\n  </classes>`);
  return add ? [action(`Extract inline style to class '${name}'`, doc.uri, [...edits, add])] : [];
}

const find = (el, start) => (!el ? null : el.start === start ? el : el.kids.map((k) => find(k, start)).find(Boolean) || null);
const lineStart = (text, at) => text.lastIndexOf("\n", at - 1) + 1;
const wsBefore = (text, at) => { while (at > 0 && " \t".includes(text[at - 1])) at--; return at; };

// An element alone on its lines goes with them.
function lineCut(doc, text, el) {
  const a = lineStart(text, el.start);
  const alone = !text.slice(a, el.start).trim() && (text[el.end] === "\n" || el.end === text.length);
  return { range: range(doc, alone ? a : el.start, alone ? Math.min(el.end + 1, text.length) : el.end), newText: "" };
}
