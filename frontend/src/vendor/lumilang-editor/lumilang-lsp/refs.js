/* References nothing defines, definitions nothing references, faint text; state names only once the state is known. */
import { DiagnosticSeverity } from "vscode-languageserver";
import { findNodeAtLocation } from "jsonc-parser";
import { lowerValues } from "@lumilang/check";
import { isRuleName, scanExpr } from "@lumilang/check/lumiexpr";
import { compileValue } from "@lumilang/check/fvalue";
import { bindingsIn, docExprs, dropNotes, nodeSegs, ownClasses, walkBodies, walkDoc } from "@lumilang/check/lumilangwalk";
import { contrast } from "./colour.js";
import { GROUP_SIZE, pointerSegs, readsGroupSize } from "./value.js";
import { before, closest, nodeStyleRefs, nodeStyleTemplates, nodes, ownObjects, refRange, removeStyle, setAt, span, strRange, val } from "./tree.js";

// `code` names the problem as lumilangcheck's `rule` does; "binding" is lumilangcheck's rule for a name the state lacks.
const warn = (code, range, message, fixes = []) => ({
  range, message, severity: DiagnosticSeverity.Warning, source: "lumilang-lsp", code,
  data: fixes.length ? { fixes } : undefined,
});

const replace = (range, best) => [{ title: `Change to '${best}'`, edits: [{ range, newText: best }] }];

/* Each style table with its component: the document's (null) and every component's own; a use is counted as `component.name` for an own style. */
function styleTables(c) {
  const comps = val(c.tree, "components")?.children || [];
  return [[[], null, val(c.tree, "classes")], ...comps.map((p) => [["components", p.children[0].value], p.children[0].value, val(p.children[1], "classes")])];
}

function unusedStyles(c, used) {
  return styleTables(c).flatMap(([at, comp, table]) => (table?.children || [])
    .filter((p) => !used.has(comp ? `${comp}.${p.children[0].value}` : p.children[0].value)).map((p) => {
      const name = p.children[0].value;
      return warn("style-unused", span(c.doc, p.children[0]), `style '${name}' is never used: it is sent for nothing. Remove it.`,
        [{ title: `Remove style '${name}'`, edits: removeStyle(c.doc, c.tree, [...at, "classes"], name) }]);
    }));
}

function unknownStyle(c, str, comp, own) {
  const name = str.value, at = refRange(c.doc, str), best = closest(name, [...own, ...c.styles]);
  return warn("style-unknown", at, `there is no style '${name}': it styles nothing. ${best ? `Did you mean '${best}'?` : `Define '${name}' in \`classes\`.`}`, [
    ...(best ? replace(at, best) : []),
    { title: `Create style '${name}'`, edits: setAt(c.doc, [...(comp ? ["components", comp] : []), "classes", name], {}, before("root")) },
  ]);
}

const SCENE = new Set(["cuboid", "prism", "extrusion", "face"]);

/* Styles some component owns: used outside it, lumilangcheck reports them, so no "no style named" here. */
const ownedStyles = (data) => new Set(Object.values(data.components || {}).flatMap((d) => Object.keys(ownClasses(d))));

/* A name is known when the state, a binding in scope, the document's `globals` (the keys the panel's firmware feeds), an image's `age` (the panel writes it) or, where `sized`, the group's size provides it. */
const known = (c, name, bindings, sized = false) => !c.state || (sized && GROUP_SIZE.has(name)) || bindings.has(name) || Object.hasOwn(c.state, name)
  || Object.hasOwn(c.data?.globals || {}, name) || c.ages.has(name);

const agesOf = (data) => new Set([...walkDoc(data), ...walkBodies(data)].filter(([, n]) => n.type === "image").map(([, n]) => n.age));

function unknownName(c, str, ref, bindings) {
  const at = strRange(c.doc, str, ref.at, ref.end);
  const best = closest(ref.name, [...Object.keys(c.state || {}), ...bindings.keys()]);
  return warn("binding", at, `nothing named '${ref.name}' is in the state or a repeat: it reads nothing. ${best ? `Did you mean '${best}'?` : "Declare it in the state."}`, best ? replace(at, best) : []);
}

/* `$` keys: a repeat's `binding` and an `each` read the state only. */
function bindingRefs(c, node, scope) {
  const out = [];
  for (const [obj, path] of ownObjects(node)) {
    const str = val(obj, "$");
    if (str?.type !== "string" || str.value.startsWith(".")) continue;
    const bindings = path[0] === "each" || path[0] === "binding" ? new Map() : scope.bindings;
    if (!known(c, str.value, bindings, readsGroupSize(val(node, "type")?.value, path, scope))) out.push(unknownName(c, str, { name: str.value, at: 0, end: str.value.length }, bindings));
  }
  return out;
}

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
/** The keys a value string's wire form (what lowerValues makes of it) reads: its `$`, the names of its `expr`, and those of a pick's branches and a text's parts. */
const wireNames = (w) => (Array.isArray(w) ? w.flatMap(wireNames) : !isObj(w) ? [] : [
  ...(typeof w.$ === "string" ? [w.$] : typeof w.expr === "string" ? scanExpr(w.expr).refs.filter((r) => !r.call && !isRuleName(r.name)).map((r) => r.name) : []),
  ...wireNames(w.then), ...wireNames(w.else)]);

/** Every place `source` reads the key `name`, `{at, end}` each. */
function readsAt(source, name) {
  const out = [];
  (function walk(n) {
    if (Array.isArray(n)) return n.forEach(walk);
    if (!n || typeof n !== "object") return null;
    if (n.t === "var" && n.name === name) out.push({ at: n.at, end: n.end });
    if (n.t === "has" && n.name === name) out.push({ at: n.nameAt, end: n.nameEnd });
    return Object.values(n).forEach(walk);
  })(compileValue(source).ast);
  return out;
}

/* A key no state key or repeat binding provides, read in a value string: the checker lowers every string to the keys it reads (`lowerValues`) and says where
 * in the string each name stands; the node it is in gives the bindings in scope. A name starting `.` or `/` is an item's field or a global, not the state's. */
function valueRefs(c) {
  const low = lowerValues(dropNotes(c.data), c.state);
  const owners = [...nodes(c.tree, c.data)].map(([, scope]) => [nodeSegs(scope.path).map(String), scope]);
  const out = [];
  for (const pointer of low.changed) {
    const segs = pointerSegs(pointer), key = low.spans.get(pointer).key;
    const owner = owners.filter(([own]) => own.every((x, i) => x === String(segs[i]))).sort((a, b) => b[0].length - a[0].length)[0];
    const str = findNodeAtLocation(c.tree, segs);
    if (!owner || str?.type !== "string") continue;
    const entry = key === "state" ? segs.slice(0, -1) : segs;   // a `while` entry's condition is the entry's own wire
    const names = new Set(wireNames(entry.reduce((x, k) => x?.[k], low.doc)));
    const ownerNode = owner[0].reduce((x, k) => x?.[k], c.data), property = segs.slice(owner[0].length);
    const bindings = bindingsIn(owner[1], ownerNode, property);
    const sized = readsGroupSize(ownerNode?.type, property, owner[1]);
    for (const name of names) {
      if (/^[./]/.test(name) || known(c, name, bindings, sized)) continue;
      for (const at of readsAt(str.value, name)) out.push(unknownName(c, str, { name, ...at }, bindings));
    }
  }
  return out;
}

/* A state name no state key or binding in scope provides; a rule name is lumilangcheck's to judge, by the context table. */
function exprRefs(c) {
  const out = [];
  for (const site of c.state ? docExprs(c.data) : []) {
    const str = site.state && findNodeAtLocation(c.tree, [...nodeSegs(site.path), ...site.property, "expr"]);
    if (str?.type !== "string") continue;
    const sized = readsGroupSize(site.node.type, site.property, site.scope);
    const bindings = bindingsIn(site.scope, site.node, site.property);
    for (const ref of scanExpr(site.src, site.points).refs) {
      if (!ref.call && !isRuleName(ref.name) && !known(c, ref.name, bindings, sized)) out.push(unknownName(c, str, ref, bindings));
    }
  }
  return out;
}

export function references(given) {
  const c = { ...given, ages: agesOf(given.data) };
  const out = [], used = new Set(), owned = ownedStyles(c.data);
  for (const [node, scope] of nodes(c.tree, c.data, true)) {
    const comp = scope.body ? scope.path.split("/")[1] : null;
    const own = Object.keys(ownClasses(c.data.components?.[comp]));
    for (const str of nodeStyleRefs(node)) {
      const mine = own.includes(str.value);
      used.add(mine ? `${comp}.${str.value}` : str.value);
      const ramp = SCENE.has(val(node, "type")?.value)   /* a 3D item's class may name a shade ramp, `wall0`.. (UI-104) */
        ? c.styles.filter((s) => s.startsWith(str.value) && /^\d$/.test(s.slice(str.value.length))) : [];
      ramp.forEach((s) => used.add(s));
      if (!mine && !ramp.length && !c.styles.includes(str.value) && !owned.has(str.value)) out.push(unknownStyle(c, str, comp, own));
    }
    for (const pattern of nodeStyleTemplates(node)) {
      own.filter((s) => pattern.test(s)).forEach((s) => used.add(`${comp}.${s}`));
      c.styles.filter((s) => pattern.test(s)).forEach((s) => used.add(s));
    }
    if (!scope.body) out.push(...bindingRefs(c, node, scope));   // a body's keys are its instance's
    const low = contrast(c, node, scope);
    if (low) out.push(low);
  }
  return [...out, ...exprRefs(c), ...(c.state ? valueRefs(c) : []), ...unusedStyles(c, used)];
}
