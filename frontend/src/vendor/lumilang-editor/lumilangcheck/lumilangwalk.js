/* How a LumiLang document nests: its node trees, the scope each node sees and
 * every expression in it with the context that decides what it may read.
 * Shared by lumilangcheck.js and tools/lumilang-lsp, over a parsed document; a
 * half-typed one is walked as far as it goes. @req WEB-12 */
import { EXPR_CONTEXTS, ruleNames } from "./lumiexpr.js";

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

/** `v` without its `_` members at every depth: a note (`"_doc": "why 62%"`) is read by nothing and reported by nothing. `v` itself when it holds none. */
export function dropNotes(v) {
  if (Array.isArray(v)) {
    const kept = v.map(dropNotes);
    return kept.every((x, i) => x === v[i]) ? v : kept;
  }
  if (!isObj(v)) return v;
  const kept = Object.entries(v).filter(([k]) => !k.startsWith("_")).map(([k, x]) => [k, dropNotes(x)]);
  return kept.length === Object.keys(v).length && kept.every(([k, x]) => x === v[k]) ? v : Object.fromEntries(kept);
}

/** A component's own `classes`, `{}` when it declares none. */
export const ownClasses = (def) => (isObj(def?.classes) ? def.classes : {});

/** Each node tree's root, `[path, node]`: `root`, then `layers/<i>/root`. */
export function* roots(doc) {
  if (!isObj(doc)) return;
  if ("root" in doc) yield ["root", doc.root];
  for (const [i, layer] of (Array.isArray(doc.layers) ? doc.layers : []).entries()) {
    if (isObj(layer) && "root" in layer) yield [`layers/${i}/root`, layer.root];
  }
}

/** The names a shapes group's outer repeat binds its index by (UI-59): `as` and `<as>_total`, or none. */
export const indexNames = (node) => (node.type === "repeat" && typeof node.as === "string" ? [node.as, `${node.as}_total`] : []);

const TOP = { inRepeat: false, inEach: false, inShapes: false, bindings: new Map(), shapes: new Set(), parents: [] };

/** A `binding` map as scope entries: each name against the state key it reads, or null where it reads an expression. */
const boundNames = (binding) => Object.entries(binding).map(([name, value]) => [name, isObj(value) && typeof value.$ === "string" ? value.$ : null]);

/** The `binding` names an expression in `property` of `node` reads. A shapes group's own names are in scope for its
 * `camera` and, through `walk`, for its children (UI-104: "its camera and children"); nowhere else on the group, since
 * lumilangcheck refuses a name a group's other properties read, nor in the `binding` map that declares them. */
export function bindingsIn(scope, node, property) {
  const own = isObj(node) && node.type === "shapes" && property[0] === "camera" ? node.binding : null;
  if (!isObj(own)) return scope.bindings;
  return new Map([...scope.bindings, ...boundNames(own)]);
}

/** `[path, node, scope]` for `node` and every descendant, `path` like `root/0/2`.
 * `scope`: inside a repeat or an `each`, the repeat `binding` and `as` names in scope
 * (name -> the state key it reads, or null) and the ancestors' paths;
 * `inShapes` inside a `shapes` group, whose `binding` names are in scope too and in `shapes`. */
export function* walk(node, path = "root", scope = TOP) {
  if (!isObj(node)) return;
  yield [path, node, scope];
  const b = ["repeat", "shapes"].includes(node.type) && isObj(node.binding) ? node.binding : null, idx = indexNames(node);
  const within = {
    inRepeat: scope.inRepeat || node.type === "repeat",
    inEach: scope.inEach || isObj(node.each),
    inShapes: scope.inShapes || node.type === "shapes",
    // A repeat's own binding of a name hides the group's value by that name.
    shapes: !b ? scope.shapes : node.type === "shapes" ? new Set([...scope.shapes, ...Object.keys(b)])
      : new Set([...scope.shapes].filter((n) => !Object.hasOwn(b, n))),
    bindings: b || idx.length ? new Map([...scope.bindings, ...idx.map((n) => [n, null]), ...boundNames(b || {})]) : scope.bindings,
    parents: [...scope.parents, path],
  };
  const kids = Array.isArray(node.children) ? node.children : [];
  for (const [i, child] of kids.entries()) yield* walk(child, `${path}/${i}`, within);
}

export function* walkDoc(doc) {
  for (const [path, root] of roots(doc)) yield* walk(root, path);
}

/** `[path, node, scope]` for every node in each component body, `path` like `components/knob/root/0`.
 * Not in walkDoc(): a body is checked where an instance writes it out, its params unbound until then. */
export function* walkBodies(doc) {
  for (const [path, root] of componentTrees(doc)) yield* walk(root, path);
}

/** Each component body's root, `[path, root, name]`, `path` like `components/knob/root`. */
export function* componentTrees(doc) {
  for (const [name, def] of Object.entries(isObj(doc?.components) ? doc.components : {})) {
    if (isObj(def) && isObj(def.root)) yield [`components/${name}/root`, def.root, name];
  }
}

/** A node path's JSON segments: `layers/0/root/2` -> ["layers", 0, "root", "children", 2]. */
export function nodeSegs(path) {
  const out = [];
  const parts = path.split("/");
  for (let k = 0; k < parts.length; k++) {
    if (k === 0 && parts[k] === "components") out.push("components", parts[++k]);
    else if (parts[k] === "layers") out.push("layers", Number(parts[++k]));
    else if (/^\d+$/.test(parts[k])) out.push("children", Number(parts[k]));
    else out.push(parts[k]);
  }
  return out;
}

/** A position's coordinates by name: [x, y], {x, y} or {radius, angle}. @req UI-50 */
export function positionCoords(item) {
  if (Array.isArray(item)) return Object.fromEntries(item.slice(0, 2).map((c, j) => [["x", "y"][j], c]));
  if (isObj(item) && !("repeat" in item)) {
    return Object.fromEntries(["x", "y", "radius", "angle"].filter((k) => k in item).map((k) => [k, item[k]]));
  }
  return {};
}

// [name, JSON segment, value] per coordinate: an array's are indices.
const coordEntries = (item) => Object.entries(positionCoords(item))
  .map(([name, c]) => [name, Array.isArray(item) ? ["x", "y"].indexOf(name) : name, c]);

const exprOf = (v) => (isObj(v) && typeof v.expr === "string" ? v.expr : null);

/** Every condition object in a `class`, with its JSON segments below `class`. */
export function classConditions(ref) {
  const out = [];
  const find = (s, segs) => {
    if (Array.isArray(s)) s.forEach((x, i) => find(x, [...segs, i]));
    else if (isObj(s)) {
      out.push([s, segs]);
      find(s.then, [...segs, "then"]);
      find(s.else, [...segs, "else"]);
    }
  };
  find(ref, []);
  return out;
}
const BOUND = ["width", "height", "rotate", "hidden", "disabled", "checked", "text", "src", "value"];

/** Every expression a node holds: `{property, suffix, src, kind}`, `property` the
 * JSON segments from the node to the object holding `expr`, `suffix` how
 * lumilangcheck's CLI names that place after the node path, `kind` its EXPR_CONTEXTS row. */
/* A bound property, a conditional class's `expr` and a group's named value: no trigger of their own. */
function* boundExprs(node) {
  const sites = [...BOUND.map((k) => [[k], "", node[k]]),
    ...(Array.isArray(node.text) ? node.text.map((part, i) => [["text", i], `.text[${i}]`, part]) : []),   /* a text list's parts, UI-132 */
    ...classConditions(node.class).map(([cond, segs]) => [["class", ...segs], ".class", cond]),
    ...(isObj(node.style) ? [[["style", "opacity"], ".style.opacity", node.style.opacity]] : []),   /* a shape's own fade, UI-50 */
    ...Object.entries(node.type === "shapes" && isObj(node.binding) ? node.binding : {})
      .map(([name, entry]) => [["binding", name], `.binding.${name}`, entry])];
  for (const [i, en] of (Array.isArray(node.while) ? node.while : []).entries()) sites.push([["while", i], `.while[${i}]`, en]);
  if (isObj(node.on?.change)) sites.push([["on", "change"], ".on.change", node.on.change]);
  if (isObj(node.motion)) sites.push([["motion", "value"], ".motion.value", node.motion.value]);
  for (const [property, suffix, v] of sites) {
    const src = exprOf(v);
    if (src !== null) yield { property, suffix, src, kind: "bound" };
  }
}

export function* nodeExprs(node) {
  yield* boundExprs(node);
  for (const [name, seg, c] of isObj(node.at) || Array.isArray(node.at) ? coordEntries(node.at) : []) {
    const src = exprOf(c);
    if (src !== null) yield { property: ["at", seg], suffix: `.at.${name}`, src, kind: "at" };
  }
  for (const [i, item] of (Array.isArray(node.points) ? node.points : []).entries()) {
    const coords = coordEntries(item);
    for (const [name, seg, c] of coords) {
      const src = exprOf(c);
      if (src !== null) yield { property: ["points", i, seg], suffix: `.points[${i}].${name}`, src, kind: "points" };
    }
    if (coords.length || !isObj(item?.repeat)) continue;
    for (const axis of ["x", "y"]) {
      const src = exprOf(item.repeat[axis]);
      if (src !== null) yield { property: ["points", i, "repeat", axis], suffix: `.points[${i}].repeat.${axis}`, src, kind: "point_repeat" };
    }
  }
  yield* setExprs(node);
}

/* A tap's or hold's `set` values that are expressions. */
function* setExprs(node) {
  for (const trigger of ["tap", "hold"]) {
    const set = node.on?.[trigger]?.set;
    for (const [key, v] of isObj(set) ? Object.entries(set) : []) {
      const src = exprOf(v);
      if (src !== null) yield { property: ["on", trigger, "set", key], suffix: `.on.${trigger}.set.${key}`, src, kind: "set" };
    }
  }
}

/** The document's `on.swipe` `set` values that are expressions, read at the swipe with nothing but state bound. */
export function* swipeSetExprs(doc) {
  for (const [dir, act] of Object.entries(isObj(doc.on?.swipe) ? doc.on.swipe : {})) {
    for (const [key, v] of isObj(act?.set) ? Object.entries(act.set) : []) {
      const src = exprOf(v);
      if (src !== null) {
        yield { path: "on", property: ["swipe", dir, "set", key], suffix: `.swipe.${dir}.set.${key}`, src, kind: "set",
          names: ruleNames("set", false, false) };
      }
    }
  }
}

/** The expression whose holding object is at JSON segments `segs`, or null. */
export function exprSiteAt(doc, segs) {
  const want = JSON.stringify(segs);
  for (const site of docExprs(doc)) if (JSON.stringify([...nodeSegs(site.path), ...site.property]) === want) return site;
  return null;
}

/** Every expression in the document, with its node and what it may read:
 * `{path, node, scope, property, suffix, src, kind, points, state, names}`. */
export function* docExprs(doc) {
  for (const [path, node, scope] of walkDoc(doc)) {
    for (const site of nodeExprs(node)) {
      const { points, state } = EXPR_CONTEXTS[site.kind];
      const inShapes = scope.inShapes || (node.type === "shapes" && site.property[0] === "binding");
      yield { path, node, scope, ...site, points, state, names: ruleNames(site.kind, scope.inRepeat, inShapes) };
    }
  }
}
