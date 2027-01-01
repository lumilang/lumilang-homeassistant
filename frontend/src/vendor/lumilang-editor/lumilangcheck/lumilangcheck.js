/* lumilangcheck: refuses a LumiLang document the panel would refuse or draw wrong,
 * before it is sent. `check()` returns structured findings; cli.js prints them
 * and @lumilang/lsp places them. test_lumilangcheck.mjs holds each rule. */
import { EXPR_BUILTINS, EXPR_CONTEXTS, isExprFunc, isRuleName, lexExpr, scanExpr } from "./lumiexpr.js";
import { ARC_KEYS, DEVICE_CLASSES, LAYOUT_KEYS, LINE_KEYS } from "./lumilangnames.js";
import { hitFaults } from "./hitshape.js";
import { classConditions, componentTrees, docExprs, dropNotes, indexNames, nodeExprs, ownClasses, positionCoords, roots, swipeSetExprs, walk, walkDoc } from "./lumilangwalk.js";
import { MAX_DEPTH, PLACEMENT, WRITTEN_MAX, componentOf, expand, isParamRef, valueNames } from "./lumilangexpand.js";
import { isOldName, liftPaint, snakeCount, styleCount, unlift, unrename } from "./paintonnode.js";
import { init, schemaErrors } from "./schemacheck.js";
import { inlineLibraries } from "./lumilanglib.js";
import { keepApplicable, pointerOfPath, pointerOf, propertyOf, segmentsOf } from "./fixops.js";
import { FLAG_KEYS, editDistance, nearest } from "./lumilangwords.js";
import { TOUCH, touchFaults } from "./touch.js";
import { iconIndex, iconVerdicts, isLink } from "./icons.js";
import { ACTION_KEYS, LOOK_PROPS, TIMING_KEYS, collapsesInto, lookProps, looksOf, repeats, whileCondition } from "./looks.js";
import { lumilangSchema, globalsData, kindKeys, motionData, routeData, themeContract } from "#data";
import { explainTokens, schemaFor } from "./themecontract.js";
import { unfence } from "./unfence.js";
import { VALUE_LIMITS, compileValue } from "./fvalue.js";
import { writtenFixes } from "./writtenfixes.js";
import { lowerValues, oldValueForms, readsOf } from "./valuesyntax.js";
import { lowerKinds } from "./lower.js";
/** A document with every value string written in the wire form the checks read (`{doc, problems, warnings, changed, spans, alias, textReads}`: `doc` is the same object when nothing changed), for a caller that runs one check on a document's values as written. `lowerValues(doc, state = null)`: `state` tells a text key from a number. check() calls it itself. */
export { lowerValues };

export { lumilangSchema, globalsData, motionData, themeContract, unfence };
export { TOUCH } from "./touch.js";

init(lumilangSchema);

// panel/main/luminode.h's, restated; test_lumilang.py holds the two equal.
export const LUMINODE_MAX_DEPTH = 32;
/** lumilang.h's LUMILANG_MAX_DEPTH: widget levels a build may nest, an instance one and its definition's root
 * another, as the build's tree_add() counts them; the panel refuses deeper with F108 (DEV-21). */
export const LUMILANG_MAX_DEPTH = 14;
export const MAX_ROUTES = routeData.max_routes;
// panel/main/lumilang_shapes.inc's LUMILANG_SHAPES_MAX, restated; test_lumilang.py holds the two equal.
export const SHAPES_MAX = 1024;
/** lumilang_local.inc's LUMILANG_LOCAL_MAX: the keys one action's `set` writes; the panel drops the rest. */
export const SET_KEYS_MAX = 16;
/** lumilang_internal.h's LUMILANG_REPEAT_MAX_COUNT: a `repeat` builds at most this many copies. */
export const REPEAT_COUNT_MAX = 255;

// --- findings ---------------------------------------------------------------

/* A finding, worded to MESSAGES.md: `severity` error, warning or info; `rule` the check, a stable code;
 * `message` what is wrong and why it matters on the panel, `<what>: <why>`; `fix` the one action that
 * mends it; `ref` the requirement or issue behind it, kept out of the message. `where` is what the CLI
 * prints before it, or null. For an editor: `path` (a node path or a JSON pointer), `property` (JSON
 * segments below it) and `token` ({at, end} inside that property's `expr`), or the `style` or `state`
 * key it names; `related` a second place, `data` what a fix needs. */
function finding(severity, rule, loc, what, why, fix, extra = {}) {
  const f = { severity, rule, where: loc.where ?? null, message: `${what}: ${why}`, fix };
  for (const k of ["path", "property", "token", "style", "state"]) if (loc[k] !== undefined) f[k] = loc[k];
  return Object.assign(f, extra);
}
const err = (rule, loc, what, why, fix, extra) => finding("error", rule, loc, what, why, fix, extra);
const warn = (rule, loc, what, why, fix, extra) => finding("warning", rule, loc, what, why, fix, extra);
const info = (rule, loc, what, why, fix, extra) => finding("info", rule, loc, what, why, fix, extra);

/** A node path (or pointer), printed as the CLI's location. */
const here = (path, more = {}) => ({ path, where: path, ...more });

/** Bytes as a reader wants them: "640 B" under a kilobyte, else "2.2 KB". */
const kbText = (bytes) => (Math.abs(bytes) < 1024 ? `${Math.round(bytes)} B` : `${Math.round(bytes / 102.4) / 10} KB`);

/* A class by name; an inline `style` is the class `<node path>/style` (UI-52), named in a finding by its
 * node, the way every other finding names a place. `what` reads after the name: "'dot' sets ...". */
function styleLoc(name) {
  if (name.endsWith("/style")) {
    const node = name.slice(0, -"/style".length);
    return [{ path: node, property: ["style"], where: `${node}.style` }, "this style"];
  }
  return [{ style: name }, `style '${name}'`];
}
function styleFinding(make, rule, name, what, why, fix, extra) {
  const [loc, subject] = styleLoc(name);
  return make(rule, loc, `${subject} ${what}`, why, fix, extra);
}

/**
 * Findings with the unknown properties of one node folded into one refusal that lists every name with what
 * to write instead: a node written in CSS habits is told once, not once per key. A finding of that kind stays
 * one finding per key from check() (an editor marks each key); this is for a reader of the whole list. The
 * fix of the folded finding is the list, so it runs past the one-action length MESSAGES.md sets a single fix.
 */
export function groupUnknownNames(findings) {
  const unknown = (f) => f.rule === "schema" && f.data?.code === "unknown-property" && typeof f.path === "string";
  const nodeOf = (f) => (f.path.includes("/") ? f.path.slice(0, f.path.lastIndexOf("/")) : "");
  const byNode = new Map();
  for (const f of findings.filter(unknown)) byNode.set(nodeOf(f), [...(byNode.get(nodeOf(f)) ?? []), f]);
  const out = [];
  const folded = new Set();
  for (const f of findings) {
    const group = unknown(f) ? byNode.get(nodeOf(f)) : null;
    if (!group || group.length < 2) { out.push(f); continue; }
    if (folded.has(nodeOf(f))) continue;
    folded.add(nodeOf(f));
    const names = group.map((g) => `\`${g.data.name}\``);
    const thing = /is not a property of ([^:]+):/.exec(f.message)?.[1] ?? "here";
    /* One operation set for the node: every key's, a container two keys share added once. */
    const ops = group.every((g) => g.fix_ops?.length) ? group.flatMap((g) => g.fix_ops).filter((op, index, all) => all.findIndex((other) => JSON.stringify(other) === JSON.stringify(op)) === index) : [];
    const { fix_ops: firstOps, fix_safe: firstSafe, ...whole } = f;
    out.push({ ...whole, message: `${names.join(", ")} are not properties of ${thing}: the document is refused`, fix: group.map((g) => `${g.data.name}: ${g.fix}`).join("; "),
      data: { code: "unknown-properties", names: group.map((g) => g.data.name), items: group.map((g) => ({ name: g.data.name, fix: g.fix, fix_ops: g.fix_ops ?? [] })) },
      ...(ops.length ? { fix_ops: ops, fix_safe: group.every((g) => g.fix_safe) } : {}) });
  }
  return out;
}

/** The CLI's word for a finding: its rule when it refuses, else warn or info. */
export const label = (f) => (f.severity === "error" ? f.rule : f.severity === "warning" ? "warn" : "info");
/** The CLI's line for a finding: where, what and why, then the fix. */
export const line = (f) => {
  const text = f.fix ? `${f.message}. ${f.fix}${/[.?!]$/.test(f.fix) ? "" : "."}` : f.message;   /* "Did you mean 'x'?" ends itself */
  return f.where ? `${f.where}: ${text}` : text;
};

// --- motion (lumilang/motion.py) --------------------------------------------

const CAP_MS = motionData.transition_cap_ms;
function animates(display) { return !!motionData.classes[display].animate; }
function ambientKinds(display) {
  return animates(display) ? Object.keys(motionData.ambient).filter((k) => k !== "_") : [];
}

const MOTION_CURVES = motionData.curves;
const MOTION_ROLES = Object.keys(motionData.roles).filter((k) => k !== "_");
const MOTION_CLASSES = Object.keys(motionData.classes).filter((k) => k !== "_");
const FOLLOW = motionData.roles.follow;
const REVEAL = motionData.reveal;
const FLOW_LOOP = motionData.ambient.flow.loop_ms;
const MOTION_STILL = [0, "step-end"];

function motionFor(role, display, periodMs = 0) {
  if (!(role in motionData.roles)) throw new Error(role);
  if (!animates(display)) return MOTION_STILL;
  if (role === "follow") {
    return periodMs > 0 ? [Math.min(periodMs, FOLLOW.cap_ms), FOLLOW.curve] : motionFor("value", display);
  }
  const r = motionData.roles[role];
  return [r.ms, r.curve];
}

function revealDelayMs(index, display) {
  if (!animates(display)) return 0;
  const latest = Math.max(0, REVEAL.total_ms - motionData.roles.reveal.ms);
  return Math.min(Math.max(index, 0) * REVEAL.stagger_ms, latest);
}

function checkMotionRoles() {
  const bad = [];
  for (const role of MOTION_ROLES) {
    const r = motionData.roles[role];
    if (!MOTION_CURVES.includes(r.curve)) bad.push(`${role}: curve ${JSON.stringify(r.curve)} is not one of ${JSON.stringify(MOTION_CURVES)}`);
    if (role !== "follow" && r.ms > CAP_MS) bad.push(`${role}: ${r.ms} ms is past the cap`);
  }
  if (motionData.roles.press_down.ms >= motionData.press_floor_ms) {
    bad.push("press_down must acknowledge inside the press floor (TOUCH.md 6)");
  }
  if (motionData.roles.history.ms !== 0 || motionData.roles.history.curve !== "step-end") {
    bad.push("history steps, never eases");
  }
  if (!(FLOW_LOOP[0] > FLOW_LOOP[1] && FLOW_LOOP[1] > 0)) {
    bad.push("flow: loop_ms must run slow-at-min to fast-at-max");
  }
  if (REVEAL.total_ms < motionData.roles.reveal.ms || REVEAL.stagger_ms <= 0) {
    bad.push("reveal: total_ms must cover one reveal and the stagger must be positive");
  }
  return bad;
}

function checkMotionStillClasses() {
  const bad = [];
  for (const d of MOTION_CLASSES.filter((d) => !animates(d))) {
    for (const role of MOTION_ROLES) {
      const [ms, curve] = motionFor(role, d, 500);
      if (ms !== MOTION_STILL[0] || curve !== MOTION_STILL[1]) bad.push(`${d}: ${role} does not snap`);
    }
    if (ambientKinds(d).length || revealDelayMs(3, d)) bad.push(`${d}: advertises an ambient kind or delays a reveal`);
  }
  return bad;
}

/** motion.json's own invariants - mirrors `python3 motion.py check`; not a document check. */
export function checkMotionModel() {
  return [...checkMotionRoles(), ...checkMotionStillClasses(), ...checkWhileSchema()];
}

/* The schema's `while` states motion.json's numbers, which are the ones the renderer is held to. */
function checkWhileSchema() {
  const D = lumilangSchema.$defs, bad = [];
  if (!D.look_duration.anyOf.every((b) => (b.items ?? b).maximum === motionData.ease_cap_ms)) bad.push(`look duration max is not ease_cap_ms (${motionData.ease_cap_ms})`);
  const looks = Object.keys(D).filter((k) => k.startsWith("look_") && k !== "look_duration").map((k) => k.slice(5));
  if (JSON.stringify(looks) !== JSON.stringify(motionData.while.props)) bad.push("the schema's look properties are not while.props");
  for (const e of D.while_entry.oneOf) {
    const keys = Object.keys(e.properties).filter((k) => motionData.while.props.includes(k));
    if (JSON.stringify(keys) !== JSON.stringify(motionData.while.props)) bad.push("a while entry does not take every while.props");
  }
  return bad;
}

// --- route (lumilang/route.py) -----------------------------------------------

/** route.json's own invariants - mirrors `python3 route.py check`. */
export function checkRouteModel() {
  const bad = [];
  if (!(routeData.curve_segments >= 2 && routeData.curve_segments <= 30)) {
    bad.push("curve_segments must leave room inside LUMILANG_LINE_MAX_POINTS");
  }
  if (routeData.gap_mm <= 0 || routeData.curve_reach_px <= 0) {
    bad.push("gap and reach must be positive");
  }
  return bad;
}

// --- walkers -----------------------------------------------------------------

// A `repeat` node's literal count (UI-51), or null for any other node.
function nodeRepeatCount(node) {
  if (node.type !== "repeat") return null;
  const c = node.count;
  return (Number.isInteger(c) && c >= 0) ? c : null;
}

// How many times a node's subtree is built: a repeat's count (0 is none), an
// `each` its limit, without one the rows a scrolling list builds, else once.
function nodeCopies(node) {
  const c = nodeRepeatCount(node);
  if (c !== null) return c;
  return node.each ? (node.each.limit || eachRoom(node.each)) : 1;
}

/* Every object under `v` with the copies it is built in; `visit` true stops the descent. */
function walkCopies(v, keys, parent, mult, visit) {
  if (Array.isArray(v)) {
    v.forEach((x, i) => walkCopies(x, [...keys, i], parent, mult, visit));
    return;
  }
  if (typeof v !== "object" || v === null) return;
  if ("type" in v) mult *= nodeCopies(v);
  if (visit(v, keys, parent, mult)) return;
  for (const [k, x] of Object.entries(v)) walkCopies(x, [...keys, k], v, mult, visit);
}

// The siblings a parent lays out: a repeat node is its children, count times; held near LAID_OUT_MAX, as nested counts multiply without end.
const LAID_OUT_MAX = 4096;
function laidOut(kids) {
  const out = [];
  for (const k of kids || []) {
    if (out.length >= LAID_OUT_MAX) break;
    const c = nodeRepeatCount(k);
    if (c === null) { out.push(k); continue; }
    const inner = laidOut(k.children);
    for (let n = 0; n < c && inner.length && out.length < LAID_OUT_MAX; n++) for (const one of inner) out.push(one);
  }
  return out;
}

// --- bindings ------------------------------------------------------------

/** Each name an expression reads, not calls, with its first token {at, end}, those `keep` passes. */
function readNames(src, keep) {
  const out = new Map();
  for (const t of lexExpr(src)) {
    const name = src.slice(t.at, t.end);
    if (t.type === "name" && !out.has(name) && keep(name)) out.set(name, { at: t.at, end: t.end });
  }
  return out;
}

/** The state names an expression reads: rule names the compiler binds and functions are not state.
 * Memoised per source string, read-only to callers: a document repeats its expressions and several checks re-read them. */
const NAME_MEMO = new Map();
function exprRead(src) {
  let r = NAME_MEMO.get(src);
  if (!r) {
    if (NAME_MEMO.size > 50000) NAME_MEMO.clear();
    const tokens = readNames(src, (n) => !EXPR_BUILTINS.includes(n) && !isExprFunc(n));
    r = { tokens, names: new Set(tokens.keys()) };
    NAME_MEMO.set(src, r);
  }
  return r;
}
const exprNameTokens = (src) => exprRead(src).tokens;
const exprNames = (src) => exprRead(src).names;

function keysRead(v, out) {
  if (Array.isArray(v)) { v.forEach((x) => keysRead(x, out)); return; }
  if (v && typeof v === "object") {
    const k = v.$;
    if (typeof k === "string" && k && !k.startsWith(".")) out.add(k);
    if (typeof v.expr === "string") exprNames(v.expr).forEach((n) => out.add(n));
    for (const x of Object.values(v)) keysRead(x, out);
  }
}

/* A binding: `prop` how a message names the property, `key` the state key or
 * name it reads, `property` the JSON segments to the object holding its `$`
 * or `expr`, `token` the name inside that `expr`. */
function* whenBindings(node) {
  for (const [cls, patch] of Object.entries(node.when || {})) {
    if (patch && typeof patch === "object") {
      const rest = Object.fromEntries(Object.entries(patch).filter(([k]) => k !== "when"));
      for (const b of bindingsOf(rest)) yield { ...b, prop: `when.${cls}.${b.prop}`, property: ["when", cls, ...b.property] };
    }
  }
}

/* An `at`'s coordinates that read state. */
function* atBindings(at) {
  for (const [name, c] of Object.entries(positionCoords(at))) {
    const seg = Array.isArray(at) ? ["x", "y"].indexOf(name) : name;
    for (const b of propBindings(name, c)) yield { ...b, prop: `at.${name}`, property: ["at", seg] };
  }
}

function* propBindings(k, v) {
  if (!v || typeof v !== "object") return;
  if (k === "at") { yield* atBindings(v); return; }
  if (Array.isArray(v)) {
    if (k === "text") for (const [i, part] of v.entries()) for (const b of propBindings(k, part)) yield { ...b, property: [k, i] };
    return;
  }
  if ("$" in v) { yield { prop: k, key: v.$, property: [k] }; return; }
  if (typeof v.expr === "string") {
    for (const [key, token] of exprNameTokens(v.expr)) yield { prop: k, key, property: [k], token };
  }
}

/* A `while` entry's condition and a watched `on.change`. */
function* whileBindings(node) {
  const sites = (Array.isArray(node.while) ? node.while : []).map((en, i) => [en, `while.${i}`, ["while", i]]);
  const ch = node.on?.change;
  if (ch && typeof ch === "object") sites.push([ch, "on.change", ["on", "change"]]);
  for (const [en, prop, property] of sites) {
    if (!en || typeof en !== "object") continue;
    if ("$" in en) yield { prop, key: en.$, property };
    else if (typeof en.expr === "string") {
      for (const [key, token] of exprNameTokens(en.expr)) yield { prop, key, property, token };
    }
  }
}

/* A conditional class reads its `$`, or every name its `expr` reads (UI-59). */
function* classBindings(node) {
  for (const [cond, segs] of styleConditions(node)) {
    const property = ["class", ...segs];
    if (typeof cond.expr !== "string") yield { prop: "class", key: cond.$, property };
    else for (const [key, token] of exprNameTokens(cond.expr)) yield { prop: "class", key, property, token };
  }
}

/* A group's named values read state like any binding. */
function* shapesBindings(node) {
  const b = node.type === "shapes" && node.binding && typeof node.binding === "object" ? node.binding : {};
  for (const [name, entry] of Object.entries(b)) {
    for (const x of propBindings(name, entry)) yield { ...x, prop: `binding.${name}`, property: ["binding", name] };
  }
}

function* bindingsOf(node) {
  yield* classBindings(node);
  yield* shapesBindings(node);
  const own = ([k]) => k !== "class" && k !== "while" && !(k === "binding" && node.type === "shapes");
  yield* whileBindings(node);
  for (const [k, v] of Object.entries(node).filter(own)) {
    yield* propBindings(k, v);
    if (k === "on" && v && typeof v === "object") {
      for (const [trig, act] of Object.entries(v)) {
        if (act && typeof act === "object" && act.emit && typeof act.emit === "object") {
          yield { prop: `on.${trig}`, key: act.emit.$, property: ["on", trig, "emit"] };
        }
      }
    }
  }
  yield* whenBindings(node);
  const trend = node.trend;
  if (trend && typeof trend === "object" && trend.value && typeof trend.value === "object") {
    yield { prop: "trend.value", key: trend.value.$, property: ["trend", "value"] };
  }
}

function styleRefs(node) {
  const out = [];
  const flat = (s) => {
    if (typeof s === "string") out.push(s);
    else if (Array.isArray(s)) s.forEach(flat);
    else if (s && typeof s === "object") for (const k of ["then", "else"]) if (k in s) flat(s[k]);
  };
  flat(node.class);
  return out;
}

// UI-52: every rule reads a node's `style` as the class it is, named by its path.
function inlineAsClasses(doc) {
  const out = structuredClone(doc);
  out.classes = { ...(out.classes || {}) };
  for (const [path, n] of walkDoc(out)) {
    if (!n.style) continue;
    const name = `${path}/style`;
    out.classes[name] = n.style;
    const add = (s) => (s == null ? name : [...(Array.isArray(s) ? s : [s]), name]);
    n.class = add(n.class);
    for (const p of Object.values(n.when || {})) if (p && typeof p === "object" && "class" in p) p.class = add(p.class);
    delete n.style;
  }
  return out;
}

const styleConditions = (node) => classConditions(node.class);

/* A label among a 2D group's children, in a repeat too: a 3D scene draws its own. */
const groupText = (children) => (children || []).some((child) => child?.type === "label" || (child?.type === "repeat" && groupText(child.children)));
/* A line or polygon among a 2D group's children, in a repeat too: a group of boxes alone draws without the line code. */
const groupLines = (children) => (children || []).some((child) => ["line", "polygon"].includes(child?.type) || (child?.type === "repeat" && groupLines(child.children)));

/* A drag's parts by name, and whether one of them states `key`. */
const objectOr = (value) => (value && typeof value === "object" ? value : {});
const dragParts = (n) => ["x", "y", "angle", "radius"].map((axis) => objectOr(n.drag)[axis]).filter((part) => part && typeof part === "object");
const dragPartStates = (n, key) => dragParts(n).some((part) => key in part);
const boundControl = (n, ...types) => types.includes(n.type) && "bind" in n;

/* An image's sources (both of a `then`/`else` pick), and the keys that size its box: its picture lies there at its own
 * size only where the box hugs it, or a fit of none places it. */
const imageSources = (n) => (n.src && typeof n.src === "object" && ("then" in n.src || "else" in n.src) ? [n.src.then, n.src.else] : [n.src]);
const isPicture = (source) => (source && typeof source === "object" && "data" in source) || (typeof source === "string" && /^https?:\/\/./.test(source));
const IMAGE_BOX = ["width", "height", "min-width", "min-height", "max-width", "max-height", "grow"];
const turnsOrScales = (n) => [n.while || []].flat().some((entry) => entry && typeof entry === "object" && ("rotate" in entry || "scale" in entry));

/* A feature a panel lacks refuses the node that uses it; `scroll`, `each`, `lines`, `routes`, `flows`, `paths`, `shape_text`
 * and the `scene_*` and `input_*` ones are the engine's parts of those names (lumilang-engine UI-208): a 2D group's `line`
 * or `polygon` (alone, each is a type), a line's `route` (its `points` win), a `motion` flow, a group's `path`, a 2D group's `label`, in a 3D scene a label lying on a face, a
 * solid's `cast`, a polyline's `lead`, a press on 3D items and a camera `angle` that is no number, which turns, and a
 * field of that kind and a text field's `pattern`; `drag` takes a bound slider or arc too, and `drag_polar`,
 * `drag_fling`, `drag_spring`, `drag_threshold` and `drag_ease` are a drag's own parts: an `angle` or `radius` part
 * (or a bound arc), `release: fling`, `release: spring`, a `threshold` (`past`, `on.threshold`) and a part's `ease`;
 * `pictures` and `image_transform` are an image's: a `src` of inline `data` or a link (or a picture not in A8,
 * capabilityImage()), and a box it may be scaled to or a look that turns or scales it. */
export const FEATURES = {
  scroll: (n) => ["x", "y", "both"].includes(n.scroll),
  wrap: (n) => "wrap" in n,
  snap: (n) => "scroll-snap" in n,
  overflow: (n) => ["text-overflow", "max-lines", "text-align"].some((k) => k in n),
  each: (n) => "each" in n,
  style_if: (n) => styleConditions(n).length > 0,
  hold: (n) => "hold" in (n.on || {}),
  mm: (n) => Object.values(n).some((v) => typeof v === "string" && v.endsWith("mm")),
  transition: (n) => "transition-property" in n || "transition-duration" in n,
  grid: (n) => "columns" in n || "span" in n,
  checked: (n) => "checked" in n,
  drag: (n) => "drag" in n || boundControl(n, "slider", "arc"),
  drag_polar: (n) => "angle" in objectOr(n.drag) || "radius" in objectOr(n.drag) || boundControl(n, "arc"),
  drag_fling: (n) => objectOr(n.drag).release === "fling",
  drag_spring: (n) => objectOr(n.drag).release === "spring",
  drag_threshold: (n) => "drag" in n && ("past" in objectOr(n.drag) || "threshold" in objectOr(n.on) || dragPartStates(n, "threshold")),
  drag_ease: (n) => dragPartStates(n, "ease"),
  scene3d: (n) => "camera" in n,
  scene_text: (n) => n.type === "label" && n.lie === true,
  scene_shadows: (n) => ["cuboid", "prism", "extrusion"].includes(n.type) && "cast" in n,
  scene_leads: (n) => n.type === "polyline" && "lead" in n,
  scene_press: (n) => "hit-items" in n,
  scene_turn: (n) => "camera" in n && n.camera?.angle !== undefined && typeof n.camera.angle !== "number",
  lines: (n) => n.type === "shapes" && !("camera" in n) && groupLines(n.children),
  routes: (n) => n.type === "line" && "route" in n && !("points" in n),
  flows: (n) => n.motion?.kind === "flow",
  paths: (n) => n.type === "path",
  shape_text: (n) => n.type === "shapes" && !("camera" in n) && groupText(n.children),
  pictures: (n) => n.type === "image" && imageSources(n).some(isPicture),
  image_transform: (n) => n.type === "image" && ((n.fit !== "none" && IMAGE_BOX.some((key) => key in n)) || turnsOrScales(n)),
  input_select: (n) => n.type === "input" && n.kind === "select",
  input_multiselect: (n) => n.type === "input" && n.kind === "multiselect",
  input_segmented: (n) => n.type === "input" && n.kind === "segmented",
  input_number: (n) => n.type === "input" && n.kind === "number",
  input_patterns: (n) => n.type === "input" && (n.kind ?? "text") === "text" && n.pattern in INPUT_PATTERNS,
};

// --- schema ------------------------------------------------------------

const TEXT_PART_KEYS = ["$", "expr", "step", "digits"];
const RESERVE_FIX = "Give the label a `reserve` text as wide as its longest line", PICK_FIX = "Pick between two words with a pick as the whole text";
const TEXT_PART_FIX = { min: RESERVE_FIX, max: RESERVE_FIX, ease: "Remove `ease`: a text snaps to its value", then: PICK_FIX, else: PICK_FIX };

/** What is wrong with a `text` list, in the author's terms, or null when it is a list the schema accepts. */
export function textListFault(list) {
  const fault = (code, what, why, fix) => ({ code, what, why, fix });
  if (!list.length) return fault("text-list-empty", "this text list is empty", "it shows nothing and the document is refused", "Add a string, a `$` or an `expr`, or write a plain string");
  if (list.length > 8) return fault("text-list-long", `this text list has ${list.length} parts`, "a list joins at most 8 and the document is refused", "Write the words as one string, or split the line over two labels");
  for (const [i, part] of list.entries()) {
    const at = `part ${i + 1} of this text list`;
    if (typeof part === "string") continue;
    if (Array.isArray(part)) return fault("text-part-nested", `${at} is a list`, "parts do not nest and the document is refused", "Write all the parts in one flat list");
    if (!isObj(part)) return fault("text-part-type", `${at} is ${part === null ? "null" : `a ${typeof part}`}`, "a part is a string, a `$` or an `expr` and the document is refused", "Write the value as a string, or read a key with `$`");
    if ("$" in part && "expr" in part) return fault("text-part-both", `${at} has both \`$\` and \`expr\``, "a part reads a key or computes a number, not both, and the document is refused", "Keep one of them");
    if (!("$" in part || "expr" in part)) {
      const pick = ["then", "else"].find((k) => k in part);
      return fault(pick ? "text-part-pick" : "text-part-empty", `${at} has ${pick ? `\`${pick}\`` : "neither `$` nor `expr`"}`,
        pick ? "a pick is a whole text, not a part, and the document is refused" : "it reads nothing and the document is refused",
        pick ? TEXT_PART_FIX[pick] : "Write a string, `{\"$\": key}` or `{\"expr\": ...}`");
    }
    const stray = Object.keys(part).find((k) => !TEXT_PART_KEYS.includes(k));
    if (stray !== undefined) return fault("text-part-key", `${at} has \`${stray}\``, "a part takes `$` or `expr`, `step` and `digits`, and the document is refused", TEXT_PART_FIX[stray] ?? `Remove \`${stray}\``);
    if ("digits" in part && !(Number.isInteger(part.digits) && part.digits >= 1 && part.digits <= 10)) {
      return fault("text-part-digits", `${at} has \`digits\` ${JSON.stringify(part.digits)}`, "digits are a whole number of 1 to 10 and the document is refused", "Write a whole number from 1 to 10");
    }
    if ("step" in part && !(typeof part.step === "number" && part.step > 0)) {
      return fault("text-part-step", `${at} has \`step\` ${JSON.stringify(part.step)}`, "a step is a number above 0 and the document is refused", "Write the step as 1, 0.1 or 0.01");
    }
  }
  return null;
}


/** check() refuses on any finding here before running anything downstream. */
export function checkSchema(doc, problems, manifest = null) {
  const listsSaid = new Set();
  for (const { pointer, what, why, fix, data, fix_ops: fixOps, fix_safe: fixSafe } of schemaErrors(doc, manifest)) {
    const p = pointer.startsWith("#") ? pointer.slice(1) : pointer;
    const ptr = (p.startsWith("/") ? p.slice(1) : p) || "root";
    const where = !p ? "the document" : ptr.replace(/\/(children|each)\/(?=\d)/g, "/").replace(/\/each$/, "/each");   /* printed as a node path */
    const valueAtPointer = (pointer) => pointer.split("/").slice(1).reduce((o, k) => (isObj(o) || Array.isArray(o) ? o[k.replace(/~1/g, "/").replace(/~0/g, "~")] : undefined), doc);
    // The schema says `$` is missing where an `expr` was written: say what was written (#1142).
    const v = valueAtPointer(p);
    /* A text list's parts are judged as the list, once: the schema's own word is the nearest branch it failed. */
    const list = /^(.*\/text)(?:\/\d+(?:\/.*)?)?$/.exec(p);
    const listValue = list ? valueAtPointer(list[1]) : undefined;
    if (list && Array.isArray(listValue)) {
      if (listsSaid.has(list[1])) continue;
      const fault = textListFault(listValue);
      if (fault) {
        listsSaid.add(list[1]);
        const listPtr = list[1].slice(1);
        problems.push(err("schema", { path: listPtr, where: listPtr.replace(/\/(children|each)\/(?=\d)/g, "/") }, fault.what, fault.why, fault.fix, { data: { code: fault.code }, ref: "UI-132" }));
        continue;
      }
    }
    if (data?.code === "required" && data.name === "$" && isObj(v) && "expr" in v) {
      const text = /\/text$/.test(p);   /* a label's own value string computes: what is refused here is a parameter's or an object's */
      problems.push(err("schema", { path: ptr, where }, text ? "this text cannot be calculated this way" : "a calculation cannot go here", "the document is refused",
        text ? "Write one string with braces in the label's own `text`" : `Write one key in braces, such as \`"{${/[a-z][\w.]*/i.exec(String(v.expr))?.[0] ?? "level"}}"\``, { data: { code: "bare-expr" }, ref: "#1142" }));
    } else problems.push(err("schema", { path: ptr, where }, what, why, fix, { ...(data ? { data } : {}), ...(fixOps ? { fix_ops: fixOps, fix_safe: fixSafe } : {}) }));
  }
}

/* The children of a parsed JSON value, for the walks below that must not recurse: a document nests as deep as its author
 * wrote it, and 5,000 levels are no reason for a stack trace. */
const childrenOf = (value) => (Array.isArray(value) ? value : value && typeof value === "object" ? Object.values(value) : []);

/** How deep `value` nests (a scalar is 1), counted without recursion. */
export function jsonDepth(value) {
  let deepest = 0;
  const stack = [[value, 1]];
  while (stack.length) {
    const [v, depth] = stack.pop();
    if (depth > deepest) deepest = depth;
    for (const kid of childrenOf(v)) stack.push([kid, depth + 1]);
  }
  return deepest;
}

// The keys down to one value at the deepest level (the first of equals), found without recursion in one pass.
function deepestPath(value) {
  let best = { depth: 0, at: null };
  const stack = [{ v: value, depth: 1, key: null, up: null }];
  while (stack.length) {
    const here = stack.pop();
    if (here.depth > best.depth) best = { depth: here.depth, at: here };
    const kids = Array.isArray(here.v) ? here.v.map((v, i) => [String(i), v]) : here.v && typeof here.v === "object" ? Object.entries(here.v) : [];
    for (let i = kids.length - 1; i >= 0; i--) stack.push({ v: kids[i][1], depth: here.depth + 1, key: kids[i][0], up: here });
  }
  const keys = [];
  for (let at = best.at; at?.up; at = at.up) keys.unshift(at.key);
  return keys;
}

/** The widget depth the build's tree_add() counts: a node is a level, an instance a level and its definition's root
 * another; a repeat's and an `each`'s first child are walked, a `shapes` group's children are not. */
export function widgetDepth(doc) {
  const rootLevels = new Map();
  const level = (node, seen) => {
    if (!isObj(node) || seen > 2 * LUMINODE_MAX_DEPTH) return 0;
    const def = componentOf(doc, node, NODE_TYPES);
    if (isObj(def)) {
      // Each definition is walked once; 0 while its own walk runs, so a cycle ends there (checkComponents refuses it).
      if (!rootLevels.has(node.type)) {
        rootLevels.set(node.type, 0);
        rootLevels.set(node.type, level(def.root, seen + 1));
      }
      return 1 + rootLevels.get(node.type);
    }
    if (node.type === "shapes") return 1;
    const kids = Array.isArray(node.children) ? (isObj(node.each) ? node.children.slice(0, 1) : node.children) : [];
    return 1 + kids.reduce((deepest, kid) => Math.max(deepest, level(kid, seen + 1)), 0);
  };
  return Math.max(0, ...[...roots(doc)].map(([, root]) => level(root, 0)));
}

function checkWidgetDepth(doc, problems) {
  const depth = widgetDepth(doc);
  if (depth > LUMILANG_MAX_DEPTH) {
    problems.push(err("depth", here("root"), `widgets nest ${depth} levels deep, past the panel's ${LUMILANG_MAX_DEPTH}`,
      "the panel refuses it and keeps the screen it has", "Flatten the tree; a component instance counts as two levels",
      { ref: "DEV-21" }));
  }
}

export function checkDepth(doc, problems) {
  const depth = jsonDepth(doc);
  if (depth > LUMINODE_MAX_DEPTH) {
    problems.push(err("depth", here(deepestPath(doc).slice(0, LUMINODE_MAX_DEPTH).join("/")), `the JSON nests ${depth} levels deep here, past the panel's ${LUMINODE_MAX_DEPTH}`,
      "the document is refused", "Flatten the nesting here"));
  }
}

// --- capability -------------------------------------------------------------

function patched(doc, node, cls) {
  const out = {};
  for (const body of classBodies(doc, node, cls)) {
    for (const [k, v] of Object.entries(body)) if (CLASS_LAYOUT_KEYS.has(k)) out[k] = v;
    const p = cls ? (body.when || {})[cls] : null;
    if (p && typeof p === "object") for (const [k, v] of Object.entries(p)) if (CLASS_LAYOUT_KEYS.has(k)) out[k] = v;
  }
  Object.assign(out, node);
  const p2 = cls ? (node.when || {})[cls] : null;
  if (p2 && typeof p2 === "object") Object.assign(out, p2);
  return out;
}

function swipeCapability(doc, features, actions, problems) {
  const swipes = Object.values(doc.on?.swipe || {});
  const at = here("on", { where: "on.swipe", property: ["swipe"] });
  if (swipes.length && features && !features.has("swipe")) {
    problems.push(err("capability", at, "`on.swipe` needs swipes, and this panel has none", "no swipe would ever fire",
      "Offer the same actions on buttons"));
  }
  for (const verb of new Set(swipes.flatMap((act) => Object.keys(act)))) {
    if (!actions.has(verb)) problems.push(err("capability", at, `a swipe uses '${verb}', which this panel does not do`, "that swipe would do nothing", `Remove '${verb}', or target a panel that has it`));
  }
  /* UI-53: a panel without the cap drops the set and sends the emit alone. */
  if (swipes.some((act) => "set" in act) && features && !features.has("swipe_set")) {
    problems.push(err("capability", at, "a swipe's `set` needs swipe_set, which this panel lacks", "it would send the emit and skip the set",
      "Move the state change to the server's answer to the emit", { ref: "UI-53" }));
  }
}

/* A string trigger is the emit shorthand; an object's motion and watched-change keys are no actions. */
const actionNames = (act) => (typeof act === "string" ? ["emit"] : Object.keys(act).filter((k) => ACTION_KEYS.includes(k)));

function capabilityStyles(doc, man, problems) {
  const fonts = new Set(man.fonts || []);
  const tokens = new Set(man.tokens || []);
  const styleKeys = new Set(man.style_keys || []);
  const classes = new Set(man.classes || []);
  const states = new Set(man.states || []);
  function whileEntries(name, list) {
    for (const en of Array.isArray(list) ? list : []) {
      if (!isObj(en)) continue;
      if (typeof en.state === "string" && !states.has(en.state)) {
        problems.push(styleFinding(err, "capability", name, `looks for the state '${en.state}', which this panel lacks`, "the look never shows", "Use a state the panel lists"));
      }
      for (const [k, t] of lookProps(en)) {
        for (const v of [t.to, t.from]) if (v !== undefined) lookToken(name, k, v);
      }
    }
  }
  function lookToken(name, k, v) {
    if (COLOUR_PROPS.has(k) && typeof v === "string" && !v.startsWith("#") && !tokens.has(v)) {
      problems.push(styleFinding(err, "capability", name, `uses the colour '${v}', which this panel's theme lacks`, "the document is refused", "Use a theme colour name or a #rrggbb value"));
    }
  }
  function styleValue(name, k, v) {
    if (!styleKeys.has(k)) problems.push(styleFinding(err, "capability", name, `sets \`${k}\`, which this panel does not style`, "the document is refused", `Remove \`${k}\`, or target a panel that has it`));
    if (k === "font" && !fonts.has(v)) problems.push(styleFinding(err, "capability", name, `uses the font '${v}', which this panel lacks`, "the document is refused", "Use a font role the panel lists, such as body or title"));
    if (["background-color", "color", "border-color", "tint", "shadow-color"].includes(k) && typeof v === "string" && !v.startsWith("#") && !tokens.has(v)) {
      problems.push(styleFinding(err, "capability", name, `uses the colour '${v}', which this panel's theme lacks`, "the document is refused", "Use a theme colour name or a #rrggbb value"));
    }
  }
  function styleBody(name, body) {
    for (const [k, v] of Object.entries(body)) {
      if (k === "while") {
        if (!styleKeys.has(k)) problems.push(styleFinding(err, "capability", name, "has `while` looks, which this panel does not play", "the document is refused", "Remove the `while` list, or target a newer panel"));
        whileEntries(name, v);
      } else if (k === "when") {
        for (const [cls, patch] of Object.entries(v)) {
          if (!classes.has(cls)) problems.push(styleFinding(info, "capability", name, `has a \`when.${cls}\` variant, which never applies on this panel`, "it costs nothing here", `Nothing to do; it applies on ${cls} panels`));
          if (patch && typeof patch === "object") styleBody(name, patch);
        }
      } else {
        styleValue(name, k, v);
      }
    }
  }
  for (const [name, style] of Object.entries(doc.classes || {})) styleBody(name, style);
}

function capabilityRefs(doc, man, path, n, problems) {
  const actions = new Set(man.actions || []);
  const styles = doc.classes || {};
  if (!new Set(man.types || []).has(n.type)) problems.push(err("capability", here(path), `this panel cannot draw a ${n.type}`, "the document is refused", "Use a node type the panel lists"));
  const ramp = (r) => SCENE_TYPES.has(n.type) && isRamp(styles, r);   /* a 3D item's class may name a shade ramp (UI-104) */
  for (const ref of styleRefs(n).filter((r) => !(r in styles) && !ramp(r))) {
    problems.push(err("capability", here(path), `the class '${ref}' is not defined`, "the document is refused", `Define '${ref}' in \`classes\`, or correct the name`));
  }
  for (const verb of Object.values(n.on || {}).flatMap(actionNames).filter((v) => !actions.has(v))) {
    problems.push(err("capability", here(path), `'${verb}' is an action this panel does not do`, "the document is refused", `Remove '${verb}', or target a panel that has it`));
  }
}

// LVGL's colour-format byte by name, for a finding a person reads.
const IMAGE_CF = { 0x07: "I1", 0x08: "I2", 0x09: "I4", 0x0e: "A8", 0x0f: "RGB888", 0x10: "ARGB8888", 0x11: "XRGB8888",
  0x12: "RGB565", 0x14: "RGB565A8" };

/** An image's format as the device will see it, or null until a binding or a delivery says. */
function imageFormat(man, at, src, problems, icons) {
  if (typeof src === "string" && src.startsWith("sha256:")) {
    if (!/^sha256:[0-9a-f]{64}$/.test(src)) problems.push(err("image", at, "this `sha256:` source is not 64 lower-case hex digits", "the panel cannot fetch the picture", "Copy the full sha256 of the image file"));
    return null;
  }
  if (typeof src === "string") {
    if (isLink(src)) return null;   // a picture the panel fetches (PLG-95); its format arrives with it
    const b = Object.hasOwn(man.images || {}, src) ? man.images[src] : null;
    if (b) return b.cf;
    // A name the `icons` block supplies is an A8 icon; only a device with an icon_store reads the block.
    if (man.icon_store && (Object.hasOwn(icons?.pushed ?? {}, src) || icons?.provider)) return "A8";
    problems.push(man.icon_store
      ? err("capability", at, `the icon '${src}' comes from nowhere`, "the panel shows no picture", "Push it in `icons`, or name an icon provider")
      : err("capability", at, `this panel has no built-in image '${src}'`, "the document is refused", "Use an image the panel lists, or send its data"));
    return null;
  }
  if (typeof src?.data !== "string") return null;
  let head = "";
  try { head = atob(src.data.slice(0, 16)); } catch { /* reported below */ }
  if (head.charCodeAt(0) !== 0x19) {
    problems.push(err("image", at, "`data` is not a panel image file in base64", "the panel shows no picture", "Convert the picture with the image tool, then base64 it"));
    return null;
  }
  const cf = head.charCodeAt(1);
  return IMAGE_CF[cf] || `0x${cf.toString(16)}`;
}

function capabilityImage(doc, man, path, n, features, problems) {
  const at = here(path);
  const picked = n.src && typeof n.src === "object" && ("then" in n.src || "else" in n.src);   // UI-66
  const cfs = (picked ? [n.src.then, n.src.else].filter((s) => s !== undefined) : [n.src])
    .map((s) => imageFormat(man, at, s, problems, doc.icons));
  const cf = cfs.find(Boolean) ?? null;
  if (cf && !(man.image_formats || []).includes(cf)) problems.push(err("capability", at, `this is a ${cf} image, which this panel cannot draw`, "the document is refused", "Convert it to a format the panel lists"));
  else if (cf && cf !== "A8" && features && !features.has("pictures")) problems.push(err("capability", at, `this ${cf} icon uses pictures, which this panel lacks`, "the document is refused", "Convert the icon to A8, or target a panel that has pictures"));
  if (features && !features.has("image_transform") && !turnsOrScales(n) && classBodies(doc, n, null).some(turnsOrScales)) {
    problems.push(err("capability", at, "a class's look turns or scales this image, which uses image_transform, which this panel lacks", "the document is refused", "Drop the look's rotate and scale, or target a panel that has image_transform"));
  }
  if ("tint" in n && cf && cf !== "A8") problems.push(err("image", at, `\`tint\` is set on a ${cf} image`, "only an A8 (alpha-only) image takes a tint", "Convert the image to A8, or drop the tint"));
  // A bound tint is checked when the state is; a condition names its tokens here.
  const tints = typeof n.tint === "string" ? [n.tint] : [n.tint?.then, n.tint?.else].filter((t) => typeof t === "string");
  for (const t of tints.filter((x) => !x.startsWith("#") && !new Set(man.tokens || []).has(x))) {
    problems.push(err("capability", at, `the tint '${t}' is not a colour in this panel's theme`, "the document is refused", "Use a theme colour name or a #rrggbb value"));
  }
}

function capabilityNode(doc, man, path, n, features, problems) {
  capabilityRefs(doc, man, path, n, problems);
  if (n.type === "image") capabilityImage(doc, man, path, n, features, problems);
  const classes = new Set(man.classes || []);
  for (const cls of Object.keys(n.when || {}).filter((c) => !classes.has(c))) {
    problems.push(info("capability", here(path), `the \`when.${cls}\` variant never applies on this panel`, "it costs nothing here", `Nothing to do; it applies on ${cls} panels`));
  }
  const eff = features && patched(doc, n, null);
  for (const [name, uses] of features ? Object.entries(FEATURES) : []) {
    if (uses(eff) && !features.has(name)) problems.push(err("capability", here(path), `this node uses ${name}, which this panel lacks`, "the document is refused", `Drop the ${name} properties, or target a panel that has them`));
  }
  if (features && !features.has("image_transform") && n.type === "row" && "columns" in eff) gridImages(doc, path, n, problems);
  if (man.each_max && n.each?.limit > man.each_max) {   // none, or 0: the panel states no limit
    problems.push(err("capability", here(path), `each.limit ${n.each.limit} is past this panel's ${man.each_max} items`, "the document is refused", `Set each.limit to ${man.each_max} or less`));
  }
}

/* An image child of grid `n` that states no width or no height: the grid stretches it over its cell, so its fit scales
 * its picture unless the fit is none (lumilang-engine UI-208); a stated `fill` is FEATURES.image_transform's. */
function gridImages(doc, path, n, problems) {
  for (const [index, child] of (Array.isArray(n.children) ? n.children : []).entries()) {
    const eff = isObj(child) ? patched(doc, child, null) : null;
    if (eff?.type !== "image" || eff.fit === "none" || FEATURES.image_transform(eff) || !["width", "height"].some((key) => eff[key] === undefined)) continue;
    problems.push(err("capability", here(`${path}/${index}`), "the grid stretches this image over its cell, which uses image_transform, which this panel lacks",
      "the document is refused", "Size the image, set its fit to none, or target a panel with image_transform"));
  }
}

/* A fill the panel's image was built without: `fill_ramp` for the keys, `fill_pattern` for the conic ramp and every pattern. */
function capabilityFill(doc, features, problems) {
  if (!features) return;
  for (const [name, body] of Object.entries(doc.classes || {})) {
    for (const [, view] of paintViews(body)) {
      const wants = !FILL_KEYS.some((k) => k in view) ? null : view["gradient-shape"] === "conic" || "fill-pattern" in view ? "fill_pattern" : "fill_ramp";
      if (wants && !features.has(wants) && !(wants === "fill_ramp" && features.has("fill_pattern"))) {
        const what = wants === "fill_pattern" ? "uses the conic ramp or a `fill-pattern`" : "paints a fill from its place";
        problems.push(styleFinding(err, "capability", name, `${what}, which this panel's image lacks (${wants})`, "the document is refused",
          wants === "fill_pattern" ? "Use a linear or radial ramp, or target a panel with patterns" : "Use a plain `gradient-to`, or target a panel with fills"));
        break;
      }
      const part = Object.entries(FILL_PARTS).find(([feature, [uses]]) => wants && uses(view) && !features.has(feature));
      if (part) {
        problems.push(styleFinding(err, "capability", name, `states ${part[1][1]}, which this panel's image lacks (${part[0]})`, "the document is refused", `Drop ${part[1][1]}, or target a panel with it`));
        break;
      }
    }
  }
}

/* The parts of a fill an image may leave out (lumilang-engine UI-208): what states each, and its key. */
const FILL_PARTS = {
  fill_radial: [(view) => view["gradient-shape"] === "radial", "`gradient-shape: radial`"],
  fill_grain: [(view) => view["fill-grain"] > 0, "`fill-grain`"],
  fill_glow: [(view) => view["fill-glow"] > 0, "`fill-glow`"],
};

/* A shadow the panel's image was built without: the panel refuses the whole document, so lumilangcheck does too. */
function capabilityShadow(doc, features, problems) {
  if (!features || features.has("shadow")) return;
  const classes = doc.classes || {};
  for (const [name, body] of Object.entries(classes)) {   /* check() has lifted every inline style into a class */
    if (!hasShadow(body)) continue;
    problems.push(styleFinding(err, "capability", name, "states a shadow, which this panel's image lacks (shadow)", "the document is refused", "Drop the `shadow-*` keys, or target a panel with shadows"));
  }
}

export function checkCapability(doc, man, problems) {
  capabilityStyles(doc, man, problems);
  const features = man.features == null ? null : new Set(man.features);
  capabilityFill(doc, features, problems);
  capabilityShadow(doc, features, problems);
  if (doc.layers && doc.layers.length && features && !features.has("layers")) {
    problems.push(err("capability", here("layers"), "this panel has no layers", "the sheets and pop-ups would never show", "Put the layers' content on the main screen"));
  }
  swipeCapability(doc, features, new Set(man.actions || []), problems);
  const maxLayers = man.max_layers;
  if (maxLayers && (doc.layers || []).length > maxLayers) {
    problems.push(err("capability", here("layers"), `${doc.layers.length} layers is past this panel's ${maxLayers}`, "the document is refused", `Merge layers down to ${maxLayers}`));
  }
  for (const [path, n] of walkDoc(doc)) capabilityNode(doc, man, path, n, features, problems);
}

/** The `icons` block against the device's icon_store (icons.js); `index` a provider's icon list, or null. */
export function checkIcons(doc, man, index, problems) {
  for (const { severity, rule, what, why, fix, ...loc } of iconVerdicts(doc, man, index && !(index instanceof Map) ? iconIndex(index) : index)) {
    const place = loc.path ? here(loc.path, loc.property ? { property: loc.property, where: `${loc.path}.${loc.property.join(".")}` } : {}) : {};
    problems.push(finding(severity, rule, place, what, why, fix, { ref: "UI-85" }));
  }
}

// --- route --------------------------------------------------------------

function routeEnd(spec) {
  if (spec.length > 2 && spec[spec.length - 2] === "." && "nesw".includes(spec[spec.length - 1])) {
    return [spec.slice(0, -2), spec[spec.length - 1]];
  }
  return [spec, null];
}

/* The words an author may write for a port, with the letter a panel reads (tools rewrite the word; corners and the centre are no port). */
const PORT_WORDS = new Map([["top", "n"], ["right", "e"], ["bottom", "s"], ["left", "w"]]);

/** `house.Top` as [`house`, `n`]: the id before the last dot and the letter of the port word after it, in any case or separator style; null for any other end, and for one that is itself an id in `ids`. */
function portWordEnd(spec, ids) {
  const dot = typeof spec === "string" ? spec.lastIndexOf(".") : -1;
  const letter = dot > 0 ? PORT_WORDS.get(spec.slice(dot + 1).toLowerCase().replace(/[-_\s]/g, "")) : undefined;
  return letter === undefined || ids.has(spec) ? null : [spec.slice(0, dot), letter];
}

/** The refusal of an end that spells its port as a word, or null; its fix names the port alone, since `spec` may carry an instance's prefix the author never wrote. */
function portWordFinding(path, k, spec, ids) {
  const end = portWordEnd(spec, ids);
  return end === null ? null : err("route", here(path, { property: ["route", k] }), `route.${k} '${spec}' spells its port as a word`,
    "a panel reads only n, e, s and w, so the line is not drawn", `Replace '${spec.slice(end[0].length)}' with '.${end[1]}'`);
}

/** Such an end is refused beside the schema's own refusals (checkRoute is not reached while it refuses), and the schema's refusal of the end itself (`House.Top` is no name) gives way to it. */
function replacePortWordRefusals(doc, problems) {
  const ids = new Map();
  for (const [path, n] of walkDoc(doc)) if ("id" in n) ids.set(n.id, path);
  for (const [path, n] of walkDoc(doc)) {
    if (n.type !== "line" || "points" in n || !isObj(n.route)) continue;
    for (const k of ["from", "to"]) {
      const said = portWordFinding(path, k, n.route[k], ids);
      const refusal = problems.findIndex((f) => f.rule === "schema" && f.where === `${path}/route/${k}`);
      if (said === null) continue;
      if (refusal >= 0) problems[refusal] = said;
      else problems.push(said);
    }
  }
}

function routeIndex(path, parent) {
  return parseInt(path.slice(parent.length + 1).split("/")[0], 10);
}

function routeNodeRefused(path, n, problems) {
  if (n.type !== "line") {
    problems.push(err("route", here(path), `\`route\` is set on a ${n.type}`, "only a line draws a route", "Move `route` to a line node"));
    return true;
  }
  if ("points" in n) {
    problems.push(info("route", here(path), "this line has both `points` and `route`", "the points are drawn and the route is ignored", "Remove one of them"));
    return true;
  }
  if (!("id" in n)) {
    problems.push(err("route", here(path), "this routed line has no `id`", "the panel orders routes by id and refuses one without", "Give the line an `id`"));
  }
  return false;
}

function checkRouteEnd(path, parent, k, target, ids, virtualSet, problems) {
  const at = ids.get(target);
  const end = here(path, { property: ["route", k] });
  if (at == null) {
    problems.push(err("route", end, `route.${k} names '${target}', which no node has as its id`, "the line has nothing to attach to", "Correct the id"));
  } else if (!at.startsWith(parent + "/")) {
    problems.push(err("route", end, `route.${k} '${target}' (${at}) is outside the line's parent`,
      "a route only joins nodes under its own parent", "Move the line into the two nodes' common parent"));
  } else if ([...virtualSet].some((v) => at === v || at.startsWith(v + "/"))) {
    problems.push(err("route", end, `route.${k} '${target}' is inside an \`each\` list`,
      "list items come and go as it scrolls, so there is nothing fixed to attach to", "Attach the route to a node outside the list"));
  } else if (routeIndex(at, parent) < routeIndex(path, parent)) {
    problems.push(err("route", here(path), `'${target}' is listed before the line that joins it`,
      "the line would be drawn over it", "List the line before the nodes it joins"));
  }
}

export function checkRoute(doc, problems) {
  const ids = new Map();
  const virtualSet = new Set();
  const routes = [];
  for (const [path, n] of walkDoc(doc)) {
    if ("id" in n) ids.set(n.id, path);
    if ("each" in n) virtualSet.add(path);
  }
  for (const [path, n] of walkDoc(doc)) {
    if (!("route" in n)) continue;
    routes.push(path);
    const parent = path.slice(0, path.lastIndexOf("/"));
    if (routeNodeRefused(path, n, problems)) continue;
    const ends = ["from", "to"].map((k) => (portWordEnd(n.route[k], ids) ?? routeEnd(n.route[k]))[0]);
    if (ends[0] === ends[1]) problems.push(err("route", here(path), `this route runs from '${ends[0]}' to itself`, "there is no line to draw", "Point `to` at a different node"));
    ["from", "to"].forEach((k, i) => {
      const said = portWordFinding(path, k, n.route[k], ids);
      if (said !== null) problems.push(said);
      checkRouteEnd(path, parent, k, ends[i], ids, virtualSet, problems);
    });
    if ([...virtualSet].some((v) => path === v || path.startsWith(v + "/"))) {
      problems.push(err("route", here(path), "this routed line is inside an `each` list", "it would be built again for every item", "Move the line outside the list"));
    }
  }
  if (routes.length > MAX_ROUTES) {
    problems.push(err("route", here(routes[MAX_ROUTES]), `this is route ${MAX_ROUTES + 1} of ${routes.length} on one screen`,
      `the panel draws at most ${MAX_ROUTES}`, `Cut the routes to ${MAX_ROUTES}, or draw the rest as lines with points`));
  }
}

// --- motion ---------------------------------------------------------------

function motionWalk(doc, man, problems) {
  const stillKeys = new Set();
  const moving = [];
  const display = (man && man.display) || "colour";
  const drawn = (man && man.motion_kinds) || ambientKinds(display);
  const motionKinds = [...new Set(["none", "reveal", ...Object.keys(motionData.ambient).filter((name) => name !== "_"), ...(man?.motion_kinds ?? [])])];
  for (const [path, n] of walk(doc.root)) {
    const kind = (n.motion && typeof n.motion === "object") ? (n.motion.kind || "none") : "none";
    const near = kind === "none" ? null : motionKinds.find((known) => known !== kind && editDistance(kind, known) <= 2);
    if (near && !motionKinds.includes(kind)) {
      problems.push(warn("motion-kind", here(path, { property: ["motion", "kind"] }), `'${kind}' is not a motion kind this panel draws`, "it plays nothing, and may be a misspelling", `Did you mean '${near}'?`));
      continue;
    }
    const ambient = kind !== "none" && kind !== "reveal";
    if (ambient && (!animates(display) || !drawn.includes(kind))) {
      problems.push(info("motion", here(path), `motion '${kind}' does not play on a ${display} panel`, "the node is drawn still", "Nothing to do; it plays on panels that animate"));
    }
    if (ambient) {
      const keys = new Set();
      keysRead(n.motion, keys);
      moving.push([path, kind, keys]);
    } else {
      for (const [k, v] of Object.entries(n)) if (!["motion", "children", "on"].includes(k)) keysRead(v, stillKeys);
    }
    const ms = n["transition-duration"];
    if (Number.isInteger(ms) && ms > CAP_MS) {
      problems.push(err("capability", here(path), `transition-duration is ${ms} ms, past the ${CAP_MS} ms limit`, "the document is refused", `Use ${CAP_MS} ms or less`, { ref: "UI-35" }));
    }
  }
  return [stillKeys, moving];
}

export function checkMotion(doc, man, problems, strict = false) {
  strict = strict || !!doc.still;
  const [stillKeys, moving] = motionWalk(doc, man, problems);
  for (const [path, kind, keys] of moving) {
    const lost = [...keys].filter((k) => !stillKeys.has(k)).sort();
    if (!lost.length) continue;
    const what = `only motion '${kind}' shows ${lost.join(", ")}`, why = "on a panel that does not animate, that value is never seen";
    const fix = `Also show ${lost.join(", ")} as text or a bar`;
    if (strict) problems.push(err("motion", here(path), what, why, fix));
    else problems.push(info("motion", here(path), what, why, fix));
  }
}

// --- budget -----------------------------------------------------------------

const VIRT_VIEW_LINES = 14;

/* The rows a scrolling `each` builds: its window, the lines in view and `overscan` either side. */
function eachRoom(each) {
  const margin = Number.isInteger(each.overscan) ? each.overscan : (each.overflow === "page" ? 0 : 1);
  return VIRT_VIEW_LINES + 1 + 2 * Math.max(margin, 0);
}

/* An `each`'s charged items: a `limit` or `overscan` that is not a number falls back as each_params() does, and a
 * `wrap` anywhere keeps a stated limit whole. A list without one is charged its window: its length is the state's. */
function eachWindow(node, classes = {}) {
  const each = node.each;
  const room = eachRoom(each), limit = each.limit > 0 ? each.limit : 0;
  if (limit && nodeOrClassStates(node, classes, (o) => states(o, "wrap", (v) => v === true))) return limit;
  return limit ? Math.min(limit, room) : room;
}

/* LVGL pool a records build holds for any document, by pointer width: no widget (a widget is a record in LumiLang's heap).
 * lumilang_budget.inc's LUMILANG_RECORDS_POOL_BYTES and lumilang.h's LUMILANG_POOL_RESERVE, which lumilang/test_lumilangcheck.mjs holds
 * these to. */
export const RECORDS_POOL_BYTES = { 4: 928, 8: 1504 };
export const POOL_RESERVE = 2048;
/* LVGL pool an `ease` holds while it sweeps, by pointer width: lv_anim_start()'s list node, lv_anim_t with two links and
 * the pool's block header; every one of EASE_SLOTS is kept for any document. lumilang_budget.inc's LUMILANG_EASE_POOL_BYTES.
 * */
export const EASE_POOL_BYTES = { 4: 108, 8: 160 };

const states = (o, key, want) => !!o && (want(o[key]) || Object.values(o.when || {}).some((p) => p && want(p[key])));
const SHADOW_KEYS = ["shadow-x", "shadow-y", "shadow-blur", "shadow-spread", "shadow-color", "shadow-opacity"];
const hasShadow = (o) => !!o && (SHADOW_KEYS.some((k) => k in o) || Object.values(o.when || {}).some((p) => p && SHADOW_KEYS.some((k) => k in p)));

/* Every class a `class` names, every branch of a conditional one: a ceiling must not depend on the state. */
function namedClasses(ref, out = []) {
  if (typeof ref === "string") out.push(ref);
  else if (Array.isArray(ref)) ref.forEach((r) => namedClasses(r, out));
  else if (ref && typeof ref === "object") { namedClasses(ref.then, out); namedClasses(ref.else, out); }
  return out;
}

/* The node, its style, or any class it or a `when` patch names: node_or_class_states(). */
function nodeOrClassStates(node, classes, pred) {
  if (pred(node) || pred(node.style)) return true;
  const refs = [node.class, ...Object.values(node.when || {}).map((p) => p && p.class)];
  return namedClasses(refs).some((n) => pred(classes[n]));
}

/* A page: `hidden: {expr: "KEY != N"}` and no `when`, shown only while KEY is N, so siblings on one KEY with a
 * different N each show one at a time; lumilang_budget.inc's page_of(). */
const PAGE_EXPR = /^ *([A-Za-z_.][A-Za-z0-9_.]*) *!= *(-?\d{1,6}) *$/;
export function pageOf(node) {
  if (!isObj(node) || "when" in node || node.type === "repeat") return null;
  const m = typeof node.hidden?.expr === "string" ? PAGE_EXPR.exec(node.hidden.expr) : null;
  return m ? { key: m[1], n: Number(m[2]) } : null;
}

/* Children counted against the records' limit: a run of pages on one KEY counts its page with the most widgets, or every page
 * when two share an N; any other child its own. */
function costKids(kids, classes) {
  let nodes = 0;
  kids.forEach((k, i) => {
    const pg = pageOf(k);
    if (pg && kids.slice(0, i).some((j) => pageOf(j)?.key === pg.key)) return;
    const run = pg ? kids.filter((j) => pageOf(j)?.key === pg.key) : [k];
    const ns = run.map((j) => pageOf(j)?.n), each = run.map((j) => cost(j, classes));
    nodes += new Set(ns).size === ns.length ? Math.max(...each) : each.reduce((a, b) => a + b, 0);
  });
  return nodes;
}

/* A node's widgets, counted against the records' limit (an instance as its definition in its own scope, which is what
 * the expanded document holds); a button or an arc with `text` is two. */
function cost(node, classes) {
  const kids = widgetChildren(node);
  const c = nodeRepeatCount(node);
  if (c !== null) return c * kids.reduce((a, k) => a + cost(k, classes), 0);
  const nodes = ["button", "arc"].includes(node.type) && "text" in node ? 2 : 1;
  if ("each" in node && kids.length) return nodes + eachWindow(node, classes) * cost(kids[0], classes);
  return nodes + costKids(kids, classes);
}

export function countNodes(node) {
  return cost(node, {});
}

/* The pool every load must find free, the same for any document: the records' own blocks, every ease slot sweeping and
 * the reserve. lumilang_budget.inc's LUMILANG_LOAD_POOL_BYTES; the panel refuses a load short of it with F241. */
export const loadPoolBytes = (pointerBytes) => {
  const width = pointerBytes === 8 ? 8 : 4;
  return RECORDS_POOL_BYTES[width] + EASE_SLOTS * EASE_POOL_BYTES[width] + POOL_RESERVE;
};

/* What is statically knowable of a load: its widgets against the records' limit, and the panel's pool against the fixed
 * figure every load needs. LumiLang's heap is the panel's to refuse as it builds (F110); no document is costed. */
export function checkBudget(doc, man, problems) {
  const classes = doc.classes || {};
  let nodes = 3 * (doc.layers || []).length;
  for (const [, r] of roots(doc)) nodes += cost(r, classes);
  const limit = man.max_nodes;
  if (limit && nodes > limit) {
    problems.push(err("budget", here("root"), `the document has ${nodes} widgets, past this panel's ${limit}`,
      "the document is refused", `Cut ${nodes - limit} widgets, or use a repeat or a list`, { ref: "CAP-1" }));
  }
  const pool = man.pool_bytes, bytes = loadPoolBytes(man.pointer_bytes);
  if (pool && bytes > pool) {
    problems.push(err("budget", here("root"), `a load needs ${bytes} B of the panel's drawing memory; this panel has ${pool} B of it`,
      "the document is refused", "Send it to a panel with more drawing memory", { ref: "CAP-1", data: { bytes, pool } }));
  }
}

// --- expr (UI-42/UI-43) -------------------------------------------------

const tokenOf = (x) => ({ at: x.at, end: x.end });

/* Whether `src` compiles, and within the node budget; `loc` names its place,
 * the finding's token the offending characters as typed. */
function exprFindings(src, loc, problems, points = false) {
  const e = scanExpr(src, points).error;
  if (!e) return;
  const at = { ...loc, token: tokenOf(e) };
  if (e.code === "budget" || e.code === "depth") problems.push(err("budget", at, e.what, e.why, e.fix));
  else problems.push(err("schema", at, e.what, e.why, e.fix, { data: { code: e.code, name: e.name, detail: e.detail } }));
}

/* `tick` still reads the panel's uptime, under the name `g.uptime` replaces (UI-89). */
/* Each `expr` string with the node path it sits under and the property segments below that node. */
function* exprSites(v, path, node = path, prop = []) {
  if (Array.isArray(v)) { for (let i = 0; i < v.length; i++) yield* exprSites(v[i], `${path}/${i}`, node, [...prop, i]); return; }
  if (!isObj(v)) return;
  if (typeof v.type === "string") [node, prop] = [path, []];
  if (typeof v.expr === "string") yield [node, [...prop, "expr"], v.expr];
  for (const [k, x] of Object.entries(v)) yield* exprSites(x, path ? `${path}/${k}` : k, node, [...prop, k]);
}

export function checkTickAlias(doc, problems) {
  for (const [path, property, src] of exprSites(doc, "")) {
    const token = readNames(src, (n) => n === "tick").get("tick");
    if (token) problems.push(warn("tick-deprecated", here(path, { property, token }),
      "this expression reads 'tick', the deprecated name of the panel's uptime", "the name is kept only so older documents still run",
      "Write g.uptime instead of tick", { ref: "UI-89" }));
  }
}

export function checkExpr(src, where, problems) {
  exprFindings(src, here(where), problems);
}

// vw/vh/mm/pct/progress: resolved before the state, so a state key by that name is never read.
const SHADOWING = EXPR_CONTEXTS.point_repeat.names.filter((n) => !EXPR_BUILTINS.includes(n));

/** The rule names an expression reads that its context does not bind, each with its first token. */
const unboundRuleNames = (src, names) => readNames(src, (n) => isRuleName(n) && !names.has(n));
/* A rule name the state holds too: whoever wrote it means the state's value, so the way out is another name, not less of the expression. */
const heldWord = (name, state, why, fix) => (state && Object.hasOwn(state, name)
  ? [`'${name}' is a word of the language, so the state's '${name}' is not read here`, `Rename the state key, for example '${name}_value', and what reads and sets it`] : [why, fix]);
const byName = (m) => [...m].sort(([a], [b]) => a.localeCompare(b));

// --- bindings ---------------------------------------------------------------

function boundKeys(doc, textReads = []) {
  const keys = new Set(textReads);
  keysRead(doc, keys);
  return keys;
}

/* A key globals.json lists is the host's, never the state's (UI-89). */
const isGlobal = (k) => Object.hasOwn(globalsData.keys, k);
class StateKeys extends Set { has(k) { return isGlobal(k) || super.has(k); } }

/* A state key named like a name a line's point expression binds (vw, vh, mm, pct, progress) is shadowed only
 * where such an expression reads that name: elsewhere the state key reads as written. */
function checkReservedNameCollisions(doc, state, problems) {
  const declared = new StateKeys(Object.keys(state || {}).filter((k) => !isGlobal(k)));
  for (const k of Object.keys(state || {}).filter(isGlobal).sort()) {
    problems.push(warn("global", { state: k }, `state '${k}' is a global the panel supplies`, "the value in the state is never read",
      `Rename the state key, or drop it and read the panel's '${k}'`, { ref: "UI-89" }));
  }
  const shadowed = new Map();
  for (const site of docExprs(doc)) {
    for (const n of exprNames(site.src)) if (SHADOWING.includes(n) && site.names.has(n) && !shadowed.has(n)) shadowed.set(n, `${site.path}${site.suffix}`);
  }
  for (const name of [...declared].filter((n) => shadowed.has(n)).sort()) {
    problems.push(warn("binding", { state: name }, `state '${name}' has the name a line's point expression gives its own value (${shadowed.get(name)})`,
      "that expression reads the line's value, never the state", "Rename the state key"));
  }
  const sized = new Map();
  for (const site of docExprs(doc)) {
    if (!site.scope.inShapes && !site.points) continue;
    const names = exprNames(site.src);
    for (const n of ["w", "h"]) if (names.has(n) && declared.has(n) && !(names.has(n === "w" ? "h" : "w") && !declared.has(n === "w" ? "h" : "w")) && !sized.has(n)) sized.set(n, `${site.path}${site.suffix}`);
  }
  for (const [name, place] of [...sized].sort()) {
    problems.push(warn("binding", { state: name }, `state '${name}' has the name of the drawing's ${name === "w" ? "width" : "height"} (${place})`,
      "that expression reads the size, never the state", `Rename the state key, for example '${name}_value', and what reads and sets it`));
  }
  for (const [, key] of ageKeys(doc)) declared.add(key);   // the panel writes it: the state need not hold it
  return declared;
}

/** Every image's `age`, the state key the panel writes its picture's age to: [path, key, node, scope]. */
function* ageKeys(doc) {
  for (const [path, n, scope] of walkDoc(doc)) if (n.type === "image" && typeof n.age === "string") yield [path, n.age, n, scope];
}

/** An `age` is one image's own key, and an image that hides by its age goes on loading, or it never shows again (PLG-95). */
export function checkImageAges(doc, problems) {
  const writers = new Map();
  for (const [path, key, n, scope] of ageKeys(doc)) {
    const at = here(path, { property: ["age"] });
    if (key.length > DRAG_KEY_MAX) problems.push(err("image", at, `\`age\` writes '${key}', longer than ${DRAG_KEY_MAX} characters`, "the panel cannot hold the value locally", `Shorten the key to ${DRAG_KEY_MAX} characters`, { ref: "PLG-95" }));
    const other = writers.get(key) ?? (scope.inEach ? "every row of its list" : scope.inRepeat ? "every copy of its repeat" : null);
    if (other) problems.push(warn("image", at, `\`age\` writes '${key}', which ${other} also writes`, "the key holds the age of the picture that loaded last, whichever it is", "Give each image its own key", { ref: "PLG-95" }));
    writers.set(key, path);
    if (n.pause === true && keysReadIn(n.hidden).has(key)) problems.push(warn("image", here(path, { property: ["pause"] }), `this image hides by its age '${key}' and never loads`,
      "once hidden it never shows again", "Remove `pause`", { ref: "PLG-95" }));
  }
}

const keysReadIn = (value) => { const keys = new Set(); keysRead(value, keys); return keys; };

/** A repeat's `binding` names are in scope for its subtree, not state keys:
 * name -> its state array, or null (UI-51). */
function repeatBindingNames(path, node, declared, state, problems) {
  const b = node.type === "repeat" ? node.binding : null;
  const arrays = new Map(indexNames(node).map((n) => [n, null]));
  if (typeof b !== "object" || b === null || Array.isArray(b)) return arrays;
  for (const [name, entry] of Object.entries(b)) {
    const key = entry && typeof entry === "object" ? entry.$ : null;
    const arr = state != null && typeof key === "string" ? state[key] : null;
    arrays.set(name, Array.isArray(arr) ? arr : null);
    if (state != null && typeof key === "string") {
      checkBindingArray(here(path, { property: ["binding", name] }), `repeat.binding.${name}`, key, node.count, declared, state, problems);
    }
  }
  return arrays;
}

/** One entry's `$` target: declared, an array, one element per instance. */
function checkBindingArray(loc, what, key, count, declared, state, problems) {
  const arr = state[key];
  if (!declared.has(key)) {
    problems.push(err("binding", loc, `${what} reads '${key}', which the state does not declare`, "the document is refused", `Declare '${key}' in the state, or correct the name`));
  } else if (!Array.isArray(arr)) {
    problems.push(err("binding", loc, `${what} reads '${key}', which is not a list in the state`, "the document is refused", `Make '${key}' a list`));
  } else if (Number.isInteger(count) && arr.length < count) {
    problems.push(err("binding", loc, `${what} reads '${key}', a list of ${arr.length} for ${count} copies`,
      `copies ${arr.length + 1} to ${count} read nothing`, `Give '${key}' ${count} items, or lower the count`));
  }
}

/* `shape`: the node is placed in a shapes group, whose `at` reads the group's size as `w` and `h`. */
function* walkNames(node, path, repeatNames, declared, state, problems, shape = false) {
  const active = new Map([...repeatNames, ...repeatBindingNames(path, node, declared, state, problems)]);
  if (node.type === "repeat") for (const name of ["i", "total"]) active.set(name, null);   /* the rule names every repeat binds */
  yield [path, node, active, shape];
  if (node.type === "shapes") for (const name of Object.keys(node.binding || {})) active.set(name, null);
  const inside = node.type === "shapes" || (shape && node.type === "repeat");
  const children = node.children || [];
  for (let i = 0; i < children.length; i++) {
    yield* walkNames(children[i], `${path}/${i}`, active, declared, state, problems, inside);
  }
}

function checkEach(path, n, declared, state, problems) {
  if ((n.children || []).length !== 1) {
    problems.push(err("schema", here(path), `this \`each\` list has ${(n.children || []).length} children`, "it takes exactly one, the template for every item", "Keep one child and put the rest inside it"));
  }
  const key = n.each.$;
  const at = here(path, { property: ["each"] });
  if (state != null) {
    if (!declared.has(key)) problems.push(err("binding", at, `\`each\` reads '${key}', which the state does not declare`, "the document is refused", `Declare '${key}' as a list in the state`));
    else if (!Array.isArray(state[key])) problems.push(err("binding", at, `\`each\` reads '${key}', which is not a list in the state`, "the document is refused", `Make '${key}' a list`));
  }
}

/** Every name an `expr` anywhere in one node's own properties reads. */
function nodeExprNames(v, out = new Set()) {
  if (Array.isArray(v)) {
    v.forEach((x) => nodeExprNames(x, out));
  } else if (v && typeof v === "object") {
    if (typeof v.expr === "string") exprNames(v.expr).forEach((n) => out.add(n));
    Object.entries(v).filter(([k]) => k !== "children").forEach(([, x]) => nodeExprNames(x, out));
  }
  return out;
}

/** An expression reads a binding entry as a number; a non-number element
 * resolves to nothing on the device (UI-51). */
function checkExprNumbers(path, n, repeatNames, problems) {
  for (const name of [...nodeExprNames(n)].sort()) {
    const arr = repeatNames.get(name);
    if (arr && arr.some((x) => typeof x !== "number")) {
      problems.push(err("binding", here(path), `an expression reads '${name}', whose list holds values that are not numbers`,
        "those copies compute nothing", `Make every item of '${name}' a number`, { ref: "UI-51" }));
    }
  }
}

/** The declared key a misspelt `name` is one or two letters from, as the fix, else the plain one. */
const REPEAT_INDEX = "Read a repeat's index as `i`, 0 first, and its count as `total`";

function undeclaredFix(name, declared) {
  const reach = name.length <= 3 ? 1 : 2;
  const near = [...declared].map((key) => [editDistance(name, key), key]).filter(([distance]) => distance > 0 && distance <= reach).sort((a, b) => a[0] - b[0])[0];
  return near ? `Did you mean '${near[1]}'?` : `Declare '${name}' in the state, or correct the name`;
}

/** A `set` expression reads the state from before the action: every name it reads is declared. */
function checkSetReads(doc, declared, problems) {
  const sites = [...docExprs(doc)].filter((site) => site.kind === "set").concat([...swipeSetExprs(doc)]);
  for (const site of sites) {
    for (const [name, token] of exprNameTokens(site.src)) {
      if (name.startsWith(".") || isRuleName(name) || declared.has(name) || site.scope?.bindings.has(name)) continue;   // a repeat or shapes name is the scope's, not state
      const at = here(site.path, { where: site.path + site.suffix, property: site.property, token });
      problems.push(err("binding", at, `this \`set\` reads '${name}', which the state does not declare`, "the document is refused", undeclaredFix(name, declared)));
    }
  }
}

/** The list item fields of the `each` over `listKey`: the members its items carry in the state. */
const itemFieldCache = new WeakMap();
function itemFields(state, listKey) {
  const list = state?.[listKey];
  if (!Array.isArray(list)) return new Set();
  if (!itemFieldCache.has(list)) itemFieldCache.set(list, new Set(list.flatMap((item) => (isObj(item) ? Object.keys(item) : []))));
  return itemFieldCache.get(list);
}

/* What a binding reads of a state value, by the property it sits on: a number (a flag is one: zero is off), or an image's name or picture; an `expr` reads numbers wherever it sits. */
const NUMBER_KINDS = { kinds: ["number"], text: "a number" };
const PICTURE_KINDS = { kinds: ["string", "object"], text: "a string or an object" };
const NUMBER_PROPS = new Set(["pause", "width", "height", "value", "rotate", "at.x", "at.y", "at.radius", "at.angle", "hidden", "disabled", "checked"]);

/* A state value of another kind than the place that reads it: the panel reads the place's default and draws that. */
function checkStateKind(at, node, binding, value, problems) {
  const place = binding.prop.replace(/^when\.[^.]+\./, "");
  const holder = binding.property.reduce((object, segment) => object?.[segment], node);
  const picks = isObj(holder) && ("then" in holder || "else" in holder);   // a pick reads its `$` as a condition: a number
  const wanted = binding.token || picks || NUMBER_PROPS.has(place) ? NUMBER_KINDS : place === "src" ? PICTURE_KINDS : null;
  if (!wanted || (place === "value" && node.type === "input") || wanted.kinds.includes(kindOf(value))) return;
  problems.push(err("state-kind", at, `'${binding.prop}' reads '${binding.key}', a ${kindOf(value)} in the state, where it takes ${wanted.text}`,
    "the panel reads that place's default, not the value", `Make '${binding.key}' ${wanted.text} in the state, or read another key`,
    { ref: "UI-142", data: { code: "state-kind", key: binding.key, property: binding.prop, got: kindOf(value), wanted: wanted.text } }));
}

function checkNodeBindings(path, n, eachKey, repeatNames, declared, state, problems, shape = false) {
  const inside = eachKey !== undefined;
  checkExprNumbers(path, n, repeatNames, problems);
  for (const binding of bindingsOf(n)) {
    const { prop, key, property, token } = binding;
    const at = here(path, token ? { property, token } : { property });
    if (typeof key === "string" && key.startsWith(".")) {
      if (!inside) problems.push(err("binding", at, `'${prop}' reads the list item field '${key}' outside an \`each\``, "there is no item here to read", repeatNames.has("i") ? REPEAT_INDEX : "Move the node into the list's template"));
      continue;
    }
    const sized = (shape && prop.startsWith("at.")) || (n.type === "shapes" && prop.startsWith("binding."));   // the group's size (UI-31)
    if (repeatNames.has(key) || (sized && Object.hasOwn(GROUP_SIZE, key))) continue;
    if (state != null && !declared.has(key)) {
      if (inside && itemFields(state, eachKey).has(key)) {
        problems.push(err("binding", at, `'${prop}' reads '${key}', which is a field of each list item`, "without the dot it names a state key, and there is none", `Write '.${key}'`,
          { data: { code: "each-field", name: key }, fixLater: { op: "replace", property: [...property, "$"], value: `.${key}`, safe: true } }));
      } else {
        const fix = undeclaredFix(key, declared);
        problems.push(err("binding", at, `'${prop}' reads '${key}', which the state does not declare`, "the document is refused", repeatNames.has("i") && !fix.startsWith("Did") ? `${REPEAT_INDEX}, or declare '${key}' in the state` : fix));
      }
    } else if (state != null && Object.hasOwn(state, key)) checkStateKind(at, n, binding, state[key], problems);
  }
}

export function checkBindings(doc, state, problems, textReads) {
  const declared = checkReservedNameCollisions(doc, state, problems);
  /* A class's `while` conditions read state as a node's do. */
  for (const [name, st] of Object.entries(isObj(doc.classes) ? doc.classes : {})) {
    (Array.isArray(st?.while) ? st.while : []).forEach((en, i) => {
      const keys = !isObj(en) ? [] : typeof en.$ === "string" ? [[en.$, null]] : typeof en.expr === "string" ? [...exprNameTokens(en.expr)] : [];
      for (const [key, token] of keys) {
        if (state != null && !key.startsWith(".") && !declared.has(key)) {
          problems.push(styleFinding(err, "binding", name, `reads '${key}' in while.${i}, which the state does not declare`,
            "the document is refused", `Declare '${key}' in the state, or correct the name`, { property: ["while", i], ...(token ? { token } : {}) }));
        }
      }
    });
  }
  for (const [rootPath, root] of roots(doc)) {
    const eaches = [];   // the `each` nodes around the node walked, innermost last: [path, the list it reads]
    for (const [path, n, repeatNames, shape] of walkNames(root, rootPath, new Map(), declared, state, problems)) {
      while (eaches.length && !path.startsWith(`${eaches.at(-1)[0]}/`)) eaches.pop();
      const enclosing = eaches.at(-1);
      if ("each" in n) {
        eaches.push([path, n.each.$]);
        checkEach(path, n, declared, state, problems);
      }
      checkNodeBindings(path, n, enclosing?.[1], repeatNames, declared, state, problems, shape);
    }
  }
  (doc.layers || []).forEach((layer, i) => {
    const rest = Object.fromEntries(Object.entries(layer).filter(([k]) => k !== "root"));
    for (const { prop, key, property, token } of bindingsOf(rest)) {
      if (state != null && !declared.has(key)) {
        problems.push(err("binding", here(`layers/${i}`, token ? { property, token } : { property }), `'${prop}' reads '${key}', which the state does not declare`,
          "the document is refused", `Declare '${key}' in the state, or correct the name`));
      }
    }
  });
  if (state != null) checkSetReads(doc, declared, problems);
  if (state != null) {
    const bound = boundKeys(doc, textReads);
    for (const [, key] of ageKeys(doc)) bound.add(key);   // unread, it still keeps the hidden image loading
    for (const unused of [...declared].filter((k) => !bound.has(k)).sort()) {
      problems.push(info("binding", { state: unused }, `state '${unused}' is declared and nothing reads it`, "it is sent for nothing", `Remove '${unused}' from the state`));
    }
  }
}

// --- globals ------------------------------------------------------------

const GLOBAL_KEYS = Object.keys(globalsData.keys);
const didYouMean = (k) => {
  const near = GLOBAL_KEYS.map((g) => [editDistance(k, g), g]).sort((a, b) => a[0] - b[0])[0];
  return near && near[0] <= 3 ? near[1] : null;
};

/* Every key a `set` action, a drag part or an image's `age` writes, with where. */
function* writtenKeys(doc) {
  for (const [path, n] of walkDoc(doc)) {
    for (const [part, d] of Object.entries(isObj(n.drag) ? n.drag : {})) {
      if (isObj(d) && typeof d.set === "string") yield [here(path, { property: ["drag", part, "set"] }), d.set];
    }
    if (typeof n.bind?.$ === "string") yield [here(path, { property: ["bind", "$"] }), n.bind.$];
    for (const flag of ["pressed", "past"]) {
      if (isObj(n.drag) && typeof n.drag[flag] === "string") yield [here(path, { property: ["drag", flag] }), n.drag[flag]];
    }
    for (const [trig, act] of Object.entries(isObj(n.on) ? n.on : {})) {
      for (const key of Object.keys(isObj(act?.set) ? act.set : {})) yield [here(path, { property: ["on", trig, "set", key] }), key];
    }
    if (n.type === "image" && typeof n.age === "string") yield [here(path, { property: ["age"] }), n.age];
    if (isObj(n.side) && typeof n.side.set === "string") yield [here(path, { property: ["side", "set"] }), n.side.set];
  }
}

/** The host's globals (UI-89): a `g.` key read is declared in `globals`, each declared key is one globals.json
 * lists, its default in the key's type and range, and none is written. `man.globals`: the keys a panel provides. */
export function checkGlobals(doc, man, problems) {
  const declared = isObj(doc.globals) ? doc.globals : {};
  const read = new Set([...boundKeys(doc)].filter((k) => isGlobal(k) || k in declared));
  for (const k of [...read].sort()) {
    if (globalsData.keys[k]?.declare === "never") {
      problems.push(err("global-expr-only", { path: "globals", where: "globals", property: [k] },
        `the document reads '${k}' outside an expression`, "only an expression reads it, so it never moves", `Read it as {"expr": "${k}"}`, { ref: "UI-89" }));
    } else if (!(k in declared)) {
      problems.push(err("global", { path: "globals", where: "globals", property: [k] },
        `the document reads the global '${k}' and does not declare it`, "the panel supplies only declared globals", `Add '${k}' to \`globals\` with a default`, { ref: "UI-89" }));
    }
  }
  const provides = man && Array.isArray(man.globals) ? new Set(man.globals) : null;
  for (const [k, dflt] of Object.entries(declared)) {
    const at = { path: "globals", where: `globals/${k}`, property: [k] };
    const spec = globalsData.keys[k];
    if (!spec) {
      const near = didYouMean(k);
      const shaped = /^g\.[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$/.test(k);
      problems.push(err("global", at, shaped ? `'${k}' is not a global any panel supplies` : `'${k}' is not a global's name`,
        "the document is refused", near ? `Did you mean '${near}'?` : shaped ? "Use a global the panel lists" : "Name a global `g.` and dotted lower-case words",
        { ref: "UI-89" }));
      continue;
    }
    if (spec.declare === "never") {
      problems.push(err("global-expr-only", at, `'${k}' is declared`, "the panel supplies it to every expression without a declaration", `Remove '${k}' from \`globals\``, { ref: "UI-89" }));
      continue;
    }
    const num = typeof dflt === "number";
    const [fits, wanted] = { integer: [num && Number.isInteger(dflt), "a whole number"], number: [num, "a number"], string: [typeof dflt === "string", "a string"] }[spec.type];
    if (!fits) {
      problems.push(err("global", at, `the default of '${k}' is ${JSON.stringify(dflt)}, not ${wanted}`, "the document is refused", `Give ${wanted} as the default`));
    } else if (num && (dflt < spec.min || dflt > spec.max)) {
      problems.push(err("global", at, `the default of '${k}' is ${dflt}, outside ${spec.min} to ${spec.max}`, "the document is refused", `Give a default from ${spec.min} to ${spec.max}`));
    }
    if (!read.has(k)) problems.push(info("global", at, `the global '${k}' is declared and nothing reads it`, "the panel feeds it for nothing", `Remove '${k}' from \`globals\``));
    if (provides && !provides.has(k)) problems.push(warn("global", at, `this panel does not supply '${k}'`, `it always shows the default, ${JSON.stringify(dflt)}`, "Check the default reads well, or target a panel that supplies it"));
  }
  for (const [at, key] of writtenKeys(doc)) {
    if (isGlobal(key) || key in declared) problems.push(err("global", at, `this writes '${key}', a global the panel supplies`, "a document may only read a global", "Write a state key of your own instead"));
  }
}

/** Shared state (PRO-7): each `shared` key is a state key the document uses, never a global, and one a panel can hold
 * (at most 4, 31 bytes: the schema). A key nothing reads or writes is noted. */
export function checkShared(doc, problems, textReads) {
  if (!Array.isArray(doc.shared)) return;
  const used = new Set([...boundKeys(doc, textReads), ...[...writtenKeys(doc)].map(([, k]) => k)]);
  for (const [i, k] of doc.shared.entries()) {
    const at = { path: "shared", where: `shared/${k}`, property: [k] };
    if (typeof k !== "string") continue;
    if (doc.shared.indexOf(k) !== i) problems.push(err("shared", at, `'${k}' is listed twice in \`shared\``, "the document is refused", "Remove the second entry"));
    if (isGlobal(k) || /^g\./.test(k)) problems.push(err("shared", at, `'${k}' in \`shared\` is a global`, "the panel supplies globals, so no one else writes them", `Remove '${k}' from \`shared\``, { ref: "PRO-7" }));
    else if (!used.has(k)) problems.push(info("shared", at, `'${k}' is shared and nothing reads or writes it`, "sharing it does nothing", `Remove '${k}' from \`shared\``));
  }
}

// --- ids ----------------------------------------------------------------

/** `base` if no node uses it, else `base_2`, `base_3` and so on. */
function freshId(base, taken) {
  let id = base, count = 2;
  while (taken.has(id)) id = `${base}_${count++}`;
  taken.add(id);
  return id;
}

/* CSS `object-position` in words and percentages, as the panel reads it: two words may come `y x`. */
function objectPosition(text) {
  const words = text.trim().split(/ +/);
  const axis = (w) => w === "left" || w === "right" ? "x" : w === "top" || w === "bottom" ? "y" : w === "center" || /^(-?\d+(\.\d*)?%|0)$/.test(w) ? "" : null;
  const axes = words.map(axis);
  if (words.length > 2 || axes.includes(null)) return false;
  if (words.length === 1) return true;
  const word = (w) => /^[a-z]+$/.test(w), [a, b] = axes;
  if (a === "y" || b === "x") return word(words[0]) && word(words[1]) && a !== "x" && b !== "y";
  return true;
}

/* A written `object-position` the panel cannot read; a value string has been lowered to "…" by now. */
function checkObjectPositions(doc, problems) {
  for (const [path, n] of walkDoc(doc)) {
    const place = n["object-position"];
    if (typeof place === "string" && place !== "…" && !objectPosition(place)) {
      problems.push(err("image", here(path), `\`object-position\` '${place}' is not a position`, "the picture stays centred", "Write one or two of left, center, right, top, bottom or percentages"));
    }
  }
}

export function checkIds(doc, problems) {
  const seen = new Map();
  (doc.layers || []).forEach((layer, i) => seen.set(layer.id, `layers/${i}`));
  let taken = null;   // every id the document uses, built when the first one is wanted
  const fresh = (base) => freshId(base, taken ??= new Set([...(doc.layers || []).map((layer) => layer.id), ...[...walkDoc(doc)].map(([, n]) => n.id)].filter((id) => typeof id === "string")));
  for (const [path, n] of walkDoc(doc)) {
    if (!("id" in n)) {
      if (isObj(n.on) ? Object.keys(n.on).length : n.on) {
        const id = fresh(typeof n.type === "string" ? n.type : "node");
        problems.push(err("schema", here(path), "this node has `on` actions and no `id`", "the panel cannot say which node sent an event", `Give it an \`id\`, such as "${id}"`,
          { fixLater: { op: "add", property: ["id"], value: id } }));
      }
      continue;
    }
    if (seen.has(n.id)) {
      const id = fresh(String(n.id));
      problems.push(err("schema", here(path, { property: ["id"] }), `the id '${n.id}' is also used at ${seen.get(n.id)}`, "events and routes cannot tell the two apart", `Give each node its own id, such as "${id}"`,
        { related: { path: seen.get(n.id), property: ["id"] }, data: { code: "duplicate-id", id: n.id }, fixLater: { op: "replace", property: ["id"], value: id } }));
    }
    seen.set(n.id, path);
  }
}

/* A text field (SPEC 7, Text entry; UI-106): its text is the device's, so a document cannot ask for more than a
 * field holds, preload a password, put a field where its id is not one node's, or leave enter doing nothing. */
export const INPUT_MAX_FIELDS = 8;
const INPUT_DEFAULT_LENGTH = 32;
export function checkInput(doc, problems) {
  let fields = 0;
  for (const [path, n, scope] of walkDoc(doc)) {
    if (n.type !== "input") continue;
    fields++;
    const at = (property) => here(path, property ? { property: [property] } : {});
    const most = n["max-length"] ?? INPUT_DEFAULT_LENGTH, least = n["min-length"] ?? 0;
    if (scope.inRepeat || scope.inEach) {
      problems.push(err("input", at(), "this text field sits inside a `repeat` or an `each`", "every copy would share one id, and what one typed would show in another", "Write each field out with its own id"));
    }
    if (least > most) {
      problems.push(err("input", at("min-length"), `min-length ${least} is more than max-length ${most}`, "enter could never submit", "Make min-length at most max-length"));
    }
    if (n.kind === "password" && "value" in n) {
      problems.push(err("input", at("value"), "a password field has a `value`", "a password is never sent to the panel, and would sit in its state for anything to read", "Remove `value`; the field starts empty"));
    }
    checkNumberField(n, at, problems);
    checkChoiceField(n, at, problems);
    checkPattern(n, at, problems);
    if (typeof n.value === "string") {
      if ([...n.value].length > most) {
        problems.push(err("input", at("value"), `the value has ${[...n.value].length} characters, past max-length ${most}`, "the panel keeps the first ones only", "Shorten the value or raise max-length"));
      }
      if (n.kind === "pin" && !/^[0-9]*$/.test(n.value)) {
        problems.push(err("input", at("value"), "a pin's value is not digits only", "the panel keeps its digits and drops the rest", "Use digits only"));
      }
    }
    const submit = n.on?.submit;
    if (submit === undefined) {
      problems.push(warn("input", at("on"), "this text field has no on.submit", "enter closes the keyboard and nobody hears what was typed", "Add on.submit with the emit that takes the text"));
    } else if (isObj(submit) && "set" in submit && "emit" in submit) {
      problems.push(err("input", here(path, { property: ["on", "submit"] }), "on.submit has both `set` and `emit`", "the emit carries the field's text, not the numbers the set wrote", "Keep the emit, and set the other keys from the server's answer"));
    }
  }
  if (fields > INPUT_MAX_FIELDS) {
    problems.push(err("input", here("root"), `the document has ${fields} text fields, past ${INPUT_MAX_FIELDS}`, "each holds up to 257 bytes of text on the panel", `Split it into documents of at most ${INPUT_MAX_FIELDS} fields`));
  }
}

/* A text field's pattern (UI-112): only a text field reads it, and a literal value must already match. */
export const INPUT_PATTERNS = {
  email: /^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$/,
  digits: /^[0-9]*$/,
  hostname: /^[A-Za-z0-9.-]*$/,
  hexadecimal: /^[0-9A-Fa-f]*$/,
};
function checkPattern(n, at, problems) {
  if (!("pattern" in n)) return;
  if ((n.kind ?? "text") !== "text") {
    problems.push(warn("input", at("pattern"), `\`pattern\` on a ${n.kind} field`, "only a text field reads it", "Remove it"));
    return;
  }
  const rule = INPUT_PATTERNS[n.pattern];
  if (rule && typeof n.value === "string" && n.value && !rule.test(n.value)) {
    problems.push(err("input", at("value"), `the value "${n.value}" does not match pattern ${n.pattern}`, "enter would refuse the field's own starting text", "Fix the value, or the pattern"));
  }
}

/* A choice field (kind `select` or `segmented`, UI-109): its options are distinct, a literal value is
 * one of them, a segmented row holds at most 5, and only these kinds read options. */
export const SEGMENTED_MAX = 5;
function checkChoiceField(n, at, problems) {
  const choice = n.kind === "select" || n.kind === "segmented" || n.kind === "multiselect";
  if (!choice) {
    if ("options" in n) problems.push(warn("input", at("options"), `\`options\` on a ${n.kind ?? "text"} field`, "only a `select` or `segmented` field reads them", "Remove them, or make the field `kind: \"select\"`"));
    return;
  }
  const values = (n.options ?? []).map((o) => (typeof o === "string" ? o : o?.value));
  if (!Array.isArray(n.options)) {
    problems.push(err("input", at(), `a ${n.kind} field has no \`options\``, "there is nothing to choose", "Add 2 to 12 options"));
    return;
  }
  const twice = values.find((v, i) => values.indexOf(v) !== i);
  if (twice !== undefined) problems.push(err("input", at("options"), `the option "${twice}" is there twice`, "two choices would report the same value", "Give each option its own value"));
  if (n.kind === "segmented" && values.length > SEGMENTED_MAX) problems.push(err("input", at("options"), `a segmented field has ${values.length} options, past ${SEGMENTED_MAX}`, "the segments would be too narrow to hit", "Use `kind: \"select\"`, or fewer options"));
  if (n.kind === "multiselect") {
    const comma = values.find((v) => typeof v === "string" && v.includes(","));
    if (comma !== undefined) problems.push(err("input", at("options"), `the option "${comma}" holds a comma`, "a multiselect reports its values joined by commas, so this one would read as two", "Use a value without a comma"));
    const unknown = typeof n.value === "string" && n.value ? n.value.split(",").find((v) => !values.includes(v)) : undefined;
    if (unknown !== undefined) problems.push(err("input", at("value"), `the value "${unknown}" is not one of the options`, "the field would show it unticked", "Use the options' values, joined by commas"));
    return;
  }
  if (typeof n.value === "string" && !values.includes(n.value)) problems.push(err("input", at("value"), `the value "${n.value}" is not one of the options`, "the field would show nothing chosen", "Use one of the options' values"));
}

/* A number field (kind `number`): its range must hold a value, its literal must be a number inside it, and the
 * number words mean nothing on another kind. */
export const INPUT_NUMBER_RANGE = { min: 0, max: 100 };
function checkNumberField(n, at, problems) {
  const numeric = n.kind === "number";
  if (!numeric) {
    const stray = ["min", "max", "decimals"].filter((key) => key in n);
    if (stray.length) problems.push(warn("input", at(stray[0]), `\`${stray.join("`, `")}\` on a ${n.kind ?? "text"} field`, "only a `number` field reads them; this one ignores them", "Remove them, or make the field `kind: \"number\"`"));
    if (typeof n.value === "number") problems.push(err("input", at("value"), `a ${n.kind ?? "text"} field has a number as its value`, "its value is text; the panel would show nothing", `Write it as text ("${n.value}"), or make the field \`kind: "number"\``));
    return;
  }
  const min = n.min ?? INPUT_NUMBER_RANGE.min, max = n.max ?? INPUT_NUMBER_RANGE.max;
  if (min >= max) problems.push(err("input", at("min"), `min ${min} is not below max ${max}`, "no number could ever be entered", "Make min less than max"));
  if (typeof n.value === "string") problems.push(err("input", at("value"), "a number field has text as its value", "the panel reads a number and would show nothing", "Write the value as a number"));
  else if (typeof n.value === "number" && (n.value < min || n.value > max)) {
    problems.push(err("input", at("value"), `the value ${n.value} is outside min ${min} to max ${max}`, "enter would refuse the field's own starting value", "Move the value into the range, or widen it"));
  }
  if ("min-length" in n) problems.push(warn("input", at("min-length"), "min-length on a number field", "a number field is held to min and max, not to a count of characters", "Remove min-length; min says the least value"));
}

/* A held stepper (on.repeat, UI-108): only a button runs it, the run repeats a tap, so it needs
 * one, and a drag that takes the press would never let the hold start. */
export function checkHeldRepeat(doc, problems) {
  for (const [path, n] of walkDoc(doc)) {
    const on = isObj(n.on) ? n.on : null;
    if (!on || !("repeat" in on)) continue;
    const at = here(path, { property: ["on", "repeat"] });
    if (n.type !== "button") {
      problems.push(err("repeat", at, `on.repeat on a ${n.type}`, "only a button runs it; the panel would just tap at the lift", "Make it a button, or remove on.repeat"));
      continue;
    }
    if (!("tap" in on)) problems.push(err("repeat", at, "on.repeat without on.tap", "a short press would do nothing, and only a hold would step", "Add on.tap with the same step"));
    if ("hold" in on) problems.push(err("repeat", at, "this node has on.repeat and on.hold", "the hold answers the long press and ends it, so the run never starts", "Keep one: on.repeat for a stepper, on.hold for a second action"));
    if (n.drag?.start === "press") problems.push(err("repeat", at, "this node has on.repeat and a drag that starts on press", "the drag takes the press as the finger lands, so the hold never starts", "Remove on.repeat, or drop `start: press`"));
  }
}

// --- layout -----------------------------------------------------------------

/* A percent in hundredths, so shares add up exactly; null when `v` is none. */
function pct(v) { return (typeof v === "string" && v.endsWith("%")) ? Math.round(parseFloat(v) * 100) : null; }

export function checkPercent(doc, problems) {
  for (const [path, raw] of walkDoc(doc)) {
    const kids = laidOut(raw.children);
    const n = patched(doc, raw, null);
    if (!["row", "col"].includes(n.type) || kids.length < 2 || n.scroll) continue;
    if ("columns" in n) continue;
    const axis = n.type === "row" ? "width" : "height";
    const shares = kids.map((k) => pct(patched(doc, k, null)[axis]));
    if (shares.some((s) => s === null)) continue;
    const total = shares.reduce((a, b) => a + b, 0);
    const gap = n.gap ?? 0;
    if (total > 10000 || (total === 10000 && gap)) {
      problems.push(warn("percent", here(path), `the children ask for ${total / 100}% of the ${axis}${gap ? ` plus ${JSON.stringify(gap)} gaps` : ""}`,
        "the last one spills past the edge", "Size them with `fill` and `grow` instead"));
    }
  }
}

/* A new document keeps a list's place by its id; without one only by its place in the tree. */
export function checkScrollIds(doc, problems) {
  for (const [path, raw] of walkDoc(doc)) {
    const n = patched(doc, raw, null);
    if ("id" in n || !((typeof n.scroll === "string" && n.scroll !== "none") || n.each)) continue;
    problems.push(warn("scroll-id", here(path), `this ${n.each ? "`each` list" : "scrolling container"} has no \`id\``,
      "if a node is added before it, a new document loses its scroll position", "Give it an `id`", { ref: "HA-2" }));
  }
}

/* What a node paints under its children: a plain colour, or a ramp, a fill or a picture no copy can be laid over. */
const groundOf = (doc, n) => {
  const view = { ...[...nodeStyleNames(n)].reduce((v, name) => ({ ...v, ...(doc.classes || {})[name] }), {}), ...n.style, ...n };
  if (n.type === "image" || "gradient-to" in view || FILL_KEYS.some((k) => k in view)) return "painted";
  return "background-color" in view && (view["background-opacity"] ?? 100) >= 100 ? "plain" : null;
};

/* A cached surface is blitted only while nothing inside it moves: a list scrolling in it never lets it. A glow covers none
 * of its box, so as its own surface its copy lies over the one plain colour under it; over anything else the panel
 * refuses the copy and draws it directly. */
export function checkCache(doc, problems) {
  const cached = [], nodes = new Map();
  for (const [path, raw, scope] of walkDoc(doc)) {
    const n = patched(doc, raw, null);
    nodes.set(path, n);
    if (n.cache === true) cached.push(path);
    if (n.cache === true && nodeOrClassStates(n, doc.classes || {}, (o) => states(o, "fill-glow", (v) => typeof v === "number" && v > 0))) {
      const under = [...scope.parents].reverse().map((p) => groundOf(doc, nodes.get(p) || {})).find((g) => g);
      if (under === "painted") {
        problems.push(warn("cache", here(path), "this cached glow has no plain ground",
          "a glow covers none of its box, so the panel draws it uncached", "Lay the glow on a plain `background-color` ground, or drop `cache`",
          { ref: "UI-134" }));
      }
    }
    const scrolls = (typeof n.scroll === "string" && n.scroll !== "none") || n.each;
    const holder = scrolls && cached.find((p) => path === p || path.startsWith(`${p}/`));
    if (holder) {
      problems.push(warn("cache", here(holder), "this cached surface holds a scrolling list",
        "the list changes it at every scroll step, so the cached copy only takes memory", "Cache the still backdrop under the list instead",
        { ref: "UI-94" }));
    }
  }
}

export function checkGrowAxis(doc, problems) {
  for (const [path, raw] of walkDoc(doc)) {
    const kids = laidOut(raw.children);
    for (const [i, kid] of kids.entries()) {
      const k = patched(doc, kid, null);
      const kt = k.type;
      if (!["row", "col"].includes(kt) || "columns" in k) continue;
      const grandkids = laidOut(kid.children);
      if (!grandkids.some((gk) => patched(doc, gk, null).grow != null)) continue;
      const axis = kt === "row" ? "width" : "height";
      const size = k[axis];
      if (size !== undefined && size !== null && size !== "hug") continue;
      const pt = patched(doc, raw, null).type;
      if (pt === kt && k.grow != null) continue;
      if (pt === "box" || (["row", "col"].includes(pt) && pt !== kt)) continue;
      problems.push(warn("grow", here(`${path}/${i}`), `a child has \`grow\`, and this ${kt} has no ${axis} of its own`,
        "there is no spare space, so the child does not grow", `Give the ${kt} \`${axis}: "fill"\` or a length`));
    }
  }
}

// --- margin (UI-7) -----------------------------------------------------------

export const MARGIN_KEYS = ["margin", "margin-top", "margin-right", "margin-bottom", "margin-left"];
/* A row's and a col's main-axis margins, [before, after] a node. */
const MAIN_MARGINS = { row: ["margin-left", "margin-right"], col: ["margin-top", "margin-bottom"] };
const MAIN_SIZE = { row: "width", col: "height" };

/** Whether `node` (classes merged) takes a share of free space along `flow`: `grow`, `fill`, or a spacer with no size along it. */
function growsAlong(node, flow) {
  const size = node[MAIN_SIZE[flow]];
  if (node.type === "spacer" && size == null) return true;
  if (node.grow != null) return node.grow > 0;
  return size === "fill";
}

/** Whether a kind with no content of its own draws at 0 along `axis` of `own` (a node with classes and patch merged). */
function zeroAlong(own, axis, flow) {
  const main = MAIN_SIZE[flow] === axis, minimum = axis === "width" ? "min-width" : "min-height";
  return own[axis] == null && own[minimum] == null && !(main && own.grow > 0);
}

/** A slider, bar, scale or arc takes its length from its size alone: left out, it draws nothing and says nothing. The finding is on the node: the key it lacks is not there to point at. */
export function checkZeroSize(doc, problems) {
  const axes = { slider: ["width"], bar: ["width"], scale: ["width", "height"], arc: ["width", "height"] };
  function visit(node, path, parent) {
    if (!isObj(node)) return;
    const isRepeat = nodeRepeatCount(node) !== null;
    const flow = parent ? patched(doc, parent, null).type : null;
    const empty = !isRepeat && (axes[node.type] || []).find((axis) => zeroAlong(patched(doc, node, null), axis, flow));
    if (empty) problems.push(warn("zero-size", here(path), `this ${node.type} has no \`${empty}\``,
      "it has no content to take a size from, so it draws 0 px and nothing reports it", `Give it a \`${empty}\``, { ref: "UI-7" }));
    (node.children || []).forEach((child, index) => visit(child, `${path}/${index}`, isRepeat ? parent : node));
  }
  for (const [path, root] of roots(doc)) visit(root, path, null);
}

/** The margin keys `own` states. */
const marginsStated = (own) => MARGIN_KEYS.filter((key) => key in own);
/** One finding of a margin where nothing keeps room for it, for `own` (the node as one size class sees it). */
function marginFinding(doc, own, path, parent, sizeClass) {
  const stated = marginsStated(own);
  if (!stated.length) return null;
  const holder = parent ? patched(doc, parent, sizeClass) : null, flow = holder?.type;
  if (flow !== "row" && flow !== "col") {
    return err("margin", here(path, { property: [stated[0]] }), `this ${own.type} has \`${stated[0]}\` and sits in ${parent ? withArticle(flow) : "no parent"}`,
      "only a row, col or grid keeps room for a margin, so the panel ignores it", "Use the parent's `padding`, or put the node in a row or col", { ref: "UI-7" });
  }
  if ("columns" in holder || !growsAlong(own, flow)) return null;
  const along = stated.find((key) => key === "margin" || MAIN_MARGINS[flow].includes(key));
  return along ? err("margin", here(path, { property: [along] }), `this ${own.type} grows along its ${flow} and has \`${along}\``,
    "its share of the free space leaves no room for it", `Put the margin on a neighbour, or use the ${flow}'s \`gap\``, { ref: "UI-7" }) : null;
}
/** A margin where nothing keeps room for it: outside a row, col or grid, or along a growing node's main axis, in any size class. */
export function checkMargin(doc, problems) {
  function visit(node, path, parent) {
    if (!isObj(node)) return;
    const isRepeat = nodeRepeatCount(node) !== null;
    if (!isRepeat) {
      const seen = new Set();
      for (const sizeClass of [null, ...Object.keys(isObj(node.when) ? node.when : {})]) {
        const finding = marginFinding(doc, patched(doc, node, sizeClass), path, parent, sizeClass);
        if (finding && !seen.has(finding.message)) { seen.add(finding.message); problems.push(finding); }
      }
    }
    (node.children || []).forEach((child, index) => visit(child, `${path}/${index}`, isRepeat ? parent : node));
  }
  for (const [path, root] of roots(doc)) visit(root, path, null);
}

// A bound number that changes length moves what is laid out beside it (UI-7).
const definite = (w) => w != null && w !== "hug";

export function checkStableText(doc, problems) {
  const dragged = new Set(), numeric = new Set();
  for (const [, n] of walkDoc(doc)) {
    for (const part of Object.values(isObj(n.drag) ? n.drag : {})) if (isObj(part) && typeof part.set === "string") dragged.add(part.set);
    if (typeof n.bind?.$ === "string") dragged.add(n.bind.$);
    for (const act of Object.values(isObj(n.on) ? n.on : {})) {
      for (const [key, v] of Object.entries(isObj(act?.set) ? act.set : {})) if (typeof v === "number" || isObj(v)) numeric.add(key);
    }
  }
  for (const act of Object.values(isObj(doc.on?.swipe) ? doc.on.swipe : {})) {
    for (const [key, v] of Object.entries(isObj(act?.set) ? act.set : {})) if (typeof v === "number" || isObj(v)) numeric.add(key);
  }
  for (const [path, raw] of walkDoc(doc)) {
    const pn = patched(doc, raw, null);
    if (!["row", "col"].includes(pn.type)) continue;
    const kids = laidOut(raw.children);
    for (const [i, kid] of kids.entries()) {
      const k = { ...patched(doc, kid, null), ...(isObj(kid.style) ? kid.style : {}) };
      const t = kid.text;
      if (k.type !== "label" || !(isObj(t) || Array.isArray(t))) continue;
      const at = here(`${path}/${i}`, { property: ["text"] });
      const held = "reserve" in k || definite(k.width) || (kids.length === 1 && definite(pn[pn.type === "row" ? "width" : "height"]));
      /* `laidOut` flattens a `repeat` into `count` copies of its one child, at positions past the raw
       * array it names: `here()` can no longer point at one copy, so the new checks below (not the
       * existing number one, left as it was) skip a position `raw.children` does not hold as is. */
      const anchorable = raw.children[i] === kid;
      if (Array.isArray(t)) {   /* */
        if (anchorable && i !== kids.length - 1 && !held && t.some(isObj)) {
          problems.push(warn("stable-text", at, "this text joins values whose width changes", `the ${pn.type} shifts what is beside it as they change`,
            "Give the label a `width`, or a `reserve`", { ref: "UI-7" }));
        }
        continue;
      }

      /* A pick (`then`/`else`) shows one of two written strings, chosen by a condition - not a number - and,
       * unlike a number's `min`/`max`, nothing reserves its width for it. Only what comes after it in this
       * row or column actually shifts, so a pick (or a string, below) with no sibling after it is fine as is. */
      if ("then" in t || "else" in t) {
        if (!anchorable || i === kids.length - 1 || held) continue;
        const words = [t.then, t.else].filter((v) => typeof v === "string");
        const longest = words.length ? words.reduce((a, b) => (b.length > a.length ? b : a)) : null;
        problems.push(warn("stable-text", at, `this text picks between ${words.map((w) => `'${w}'`).join(" and ")}`,
          `the ${pn.type} shifts what is beside it when it picks the longer one`,
          longest ? `Give the label a \`width\`, or a \`reserve\` sized for "${longest}"` : "Give the label a `width`, or a `reserve`",
          { ref: "UI-7" }));
        continue;
      }
      if (typeof t.$ !== "string") continue;

      const drag = dragged.has(t.$);
      const numberish = drag || numeric.has(t.$) || ["min", "max", "step"].some((p) => p in t);
      if (!numberish) {
        /* Nothing here says this binding is a number; its text can be as wide as anything written to it. */
        if (anchorable && i !== kids.length - 1 && !held) {
          problems.push(warn("stable-text", at, `this text shows '${t.$}', whose width is not held`,
            `the ${pn.type} shifts what is beside it as the text changes`, "Give the label a `width`, or a `reserve`", { ref: "UI-7" }));
        }
        continue;
      }
      if (drag && !("step" in t)) {
        problems.push(warn("stable-text", at, `this text shows '${t.$}', which a drag writes, with no \`step\``,
          "its decimals come and go, so it jumps in width as the finger moves", "Give the binding the drag part's `step`", { ref: "UI-7" }));
      }
      if (!(held || ("min" in t && "max" in t))) {
        problems.push(warn("stable-text", at, `this number's width changes with its value`,
          `the ${pn.type} shifts what is beside it on every change`, "Give the binding `min` and `max`, or the label a `width`", { ref: "UI-7" }));
      }
    }
  }
}

// --- grid -------------------------------------------------------------------

const GRID_MAX_ROWS = 16;
const CLASS_LAYOUT_KEYS = new Set(LAYOUT_KEYS);

function classBodies(doc, node, cls = null) {
  const styles = doc.classes || {};
  const patch = cls ? (node.when || {})[cls] : null;
  const src = (patch && typeof patch === "object" && "class" in patch) ? patch : node;
  return styleRefs(src).filter((r) => styles[r] && typeof styles[r] === "object").map((r) => styles[r]);
}

function allClassBodies(doc, node) {
  const out = [...classBodies(doc, node)];
  for (const cls of DEVICE_CLASSES) {
    for (const body of classBodies(doc, node, cls)) if (!out.includes(body)) out.push(body);
  }
  return out;
}

function gridRows(doc, node, cls, cols) {
  let row = 0;
  let col = 0;
  const kids = laidOut(node.children);
  const n = ("each" in node && kids.length) ? (node.each.max ?? 16) : null;
  const seq = n !== null ? Array(n).fill(kids[0]) : kids;
  for (const k of seq) {
    const span = Math.min(Math.max(parseInt(patched(doc, k, cls).span ?? 1, 10), 1), cols);
    if (col + span > cols) { row += 1; col = 0; }
    col += span;
    if (col >= cols) { col = 0; row += 1; }
  }
  return Math.max(row + (col ? 1 : 0), 1);
}

function gridShape(e, path, out) {
  if (e.type !== "row") {
    out.push(err("grid", here(path), `\`columns\` is set on a ${e.type}`, "only a row lays its children out as a grid", "Make the node a row, or drop `columns`"));
    return false;
  }
  if (e.wrap) {
    out.push(err("grid", here(path), "this grid also has `wrap`", "`columns` already sets where the rows break", "Delete `wrap`"));
  }
  if (e.justify === "space-between") {
    out.push(err("grid", here(path), "this grid has `justify: space-between`", "its columns are already even, so there is nothing to spread", "Delete the `justify`"));
  }
  return true;
}

function gridFindings(doc, n, cls, path) {
  const out = [];
  const kids = laidOut(n.children);
  const e = patched(doc, n, cls);
  const cols = e.columns;

  if (cols == null) {
    if (kids.some((k) => "span" in patched(doc, k, cls))) {
      out.push(err("grid", here(path), "a child has `span`, and this container has no `columns`", "only a grid has cells to span", "Give the container `columns`, or drop the `span`"));
    }
    return out;
  }
  if (!gridShape(e, path, out)) return out;

  kids.forEach((k, i) => {
    const span = patched(doc, k, cls).span;
    if (span != null && span > cols) {
      out.push(err("grid", here(`${path}/${i}`), `\`span\` is ${span} in a grid ${cols} columns wide`, "the cell cannot be wider than the grid", `Use a span of ${cols} or less`));
    }
  });

  const rows = gridRows(doc, e, cls, cols);
  if (rows > GRID_MAX_ROWS) {
    out.push(err("grid", here(path), `${kids.length} children in ${cols} columns make ${rows} rows, past the panel's ${GRID_MAX_ROWS}`,
      "the panel lays them out as a plain row instead", "Add columns, or split the grid"));
  }

  let col = 0;
  kids.forEach((k, i) => {
    const span = Math.min(Math.max(parseInt(patched(doc, k, cls).span ?? 1, 10), 1), cols);
    if (col + span > cols) {
      out.push(warn("grid", here(`${path}/${i}`), `a span of ${span} does not fit the ${cols - col} ${cols - col === 1 ? "column" : "columns"} left on its row`,
        "it starts a new row and leaves a gap", "Reorder the children, or change the span"));
      col = 0;
    }
    col = (col + span) % cols;
  });

  kids.forEach((k, i) => {
    for (const axis of ["width", "height"]) {
      if (pct(patched(doc, k, cls)[axis]) !== null) {
        out.push(warn("grid", here(`${path}/${i}`), `\`${axis}\` is a percentage inside a grid`, "it is a share of the whole grid, not of the cell", `Use \`${axis}: "fill"\` to fill the cell`));
      }
    }
  });
  return out;
}

function patchedClasses(doc, n) {
  const whens = [n.when || {}, ...laidOut(n.children).map((k) => k.when || {})];
  for (const node of [n, ...laidOut(n.children)]) {
    whens.push(...allClassBodies(doc, node).map((b) => b.when || {}));
    whens.push(Object.fromEntries(Object.entries(node.when || {})
      .filter(([, patch]) => patch && typeof patch === "object" && "class" in patch)));
  }
  return DEVICE_CLASSES.filter((c) => whens.some((w) => c in w));
}

export function checkGrid(doc, problems) {
  for (const [path, n] of walkDoc(doc)) {
    const base = gridFindings(doc, n, null, path);
    problems.push(...base);
    const seen = new Set(base.map(line));
    for (const cls of patchedClasses(doc, n)) {
      for (const f of gridFindings(doc, n, cls, path)) {
        if (seen.has(line(f))) continue;
        seen.add(line(f));
        problems.push({ ...f, message: `on ${cls} panels, ${f.message}` });
      }
    }
  }
}

// --- style dup ----------------------------------------------------------

function plainRefs(node) {
  const s = node.class;
  if (s == null) return [];
  if (typeof s === "string") return [s];
  if (Array.isArray(s) && s.every((x) => typeof x === "string")) return [...s];
  return null;
}

const MISSING = Symbol("missing");
function effective(styles, refs, key) {
  let out = MISSING;
  for (const r of refs) {
    const st = styles[r];
    if (st && typeof st === "object" && key in st) out = st[key];
  }
  return out;
}

// lumilang.schema.json's own $defs/style property list.
export const STYLE_KEYS = new Set(Object.keys(lumilangSchema.$defs.style.properties));

export function checkStyleDup(doc, problems) {
  const styles = doc.classes || {};
  for (const [path, n] of walkDoc(doc)) {
    const refs = plainRefs(n);
    for (const k of refs ? [...STYLE_KEYS].sort() : []) {
      if (!(k in n) || effective(styles, refs, k) !== n[k]) continue;
      problems.push(warn("style-dup", here(path), `\`${k}: ${JSON.stringify(n[k])}\` repeats what the class '${refs.join(" ")}' sets`,
        "this copy decides nothing, and hides the class's value if it changes", `Delete \`${k}\` here`));
    }
  }
}

// --- font roles ---------------------------------------------------------

const DIGIT_ONLY_ROLES = { display: "hearth_display_62", numeral: "hearth_numeral_44" };
const DIGIT_GLYPHS = new Set("0123456789:.,-–°%+ ".split(""));

export function checkFontRoles(doc, problems) {
  const styles = doc.classes || {};
  const roles = {};
  for (const [name, st] of Object.entries(styles)) {
    if (st && typeof st === "object" && typeof st.font === "string") roles[name] = st.font;
  }
  for (const [path, n] of walkDoc(doc)) {
    const refs = styleRefs(n).filter((r) => r in roles);
    if (!refs.length) continue;
    const role = roles[refs[refs.length - 1]];
    if (role in DIGIT_ONLY_ROLES && typeof n.text === "string") {
      const bad = [...new Set(n.text.split(""))].filter((c) => !DIGIT_GLYPHS.has(c)).sort();
      if (bad.length) {
        const face = DIGIT_ONLY_ROLES[role];
        problems.push(warn("font", here(path), `the font '${role}' has only digits and punctuation, and this text has '${bad.join("")}'`,
          "those letters fall back to a small 14 px font", "Use a text font such as title for words", { data: { face } }));
      }
    }
  }
}

// --- arcs -----------------------------------------------------------------

function styleNames(ref, depth = 0) {
  const out = [];
  if (depth > 8) return out;
  if (typeof ref === "string") out.push(ref);
  else if (Array.isArray(ref)) ref.forEach((r) => out.push(...styleNames(r, depth + 1)));
  else if (ref && typeof ref === "object") {
    for (const k of ["then", "else"]) out.push(...styleNames(ref[k], depth + 1));
  }
  return out;
}

function nodeStyleNames(n) {
  const names = new Set(styleNames(n.class));
  for (const patch of Object.values(n.when || {})) {
    if (patch && typeof patch === "object") styleNames(patch.class).forEach((x) => names.add(x));
  }
  return names;
}

function classesOf(doc, ...kinds) {
  const names = new Set();
  for (const [, n] of walkDoc(doc)) {
    if (!kinds.includes(n.type)) continue;
    nodeStyleNames(n).forEach((x) => names.add(x));
  }
  return names;
}

function checkArcSweep(name, body, problems) {
  const blocks = [["", body]];
  for (const [cond, patch] of Object.entries(body.when || {})) {
    if (patch && typeof patch === "object") blocks.push([` when ${cond}`, patch]);
  }
  for (const [where, block] of blocks) {
    const hasFrom = "from" in block;
    const hasTo = "to" in block;
    if (hasFrom === hasTo) continue;
    const one = hasFrom ? "from" : "to";
    const other = hasFrom ? "to" : "from";
    problems.push(styleFinding(warn, "arc", name, `sets \`${one}\` without \`${other}\`${where}`,
      "the other end falls back to the panel's 135 to 45 degree gauge", `Set \`${other}\` too; equal values draw a full circle`));
  }
}

export function checkArc(doc, problems) {
  const arcClasses = classesOf(doc, "arc");
  for (const [name, body] of Object.entries(doc.classes || {})) {
    checkArcSweep(name, body, problems);
    if (ARC_KEYS.some((k) => k in body) && !arcClasses.has(name)) {
      problems.push(styleFinding(info, "arc", name, "sets arc properties and no arc uses it", "those properties do nothing", "Delete them, or use the class on an arc"));
    }
  }
}

// --- repeat (UI-51), nested one level in a shapes group (UI-59) ----------------------

const hasKey = (v, key) => (Array.isArray(v) ? v.some((x) => hasKey(x, key))
  : isObj(v) && (Object.hasOwn(v, key) || Object.values(v).some((x) => hasKey(x, key))));

// render.wasm and callgrind on 32x32 cells (measured on the engine).
const NEST_NOTE = ["this repeat holds a repeat", "each state change redraws it about 10% slower than flat repeats, for about 4 KB less memory",
  "Keep it to save memory, or flatten it if the shapes change often"];

/* A repeat in group `group`, `depth` repeats deep: its `as`, and what holding a repeat asks of it. */
function checkGroupRepeat(node, path, depth, group, problems) {
  const at = here(path, { property: ["as"] });
  if (typeof node.as === "string" && depth) problems.push(err("schema", at, "an inner repeat has `as`", "only the outer repeat names its index; the inner one is `i`", "Delete `as` here"));
  const binds = (n) => isObj(n.binding) && Object.hasOwn(n.binding, node.as);
  if (typeof node.as === "string" && (isRuleName(node.as) || binds(group) || [...walk(node)].some(([, n]) => n.type === "repeat" && binds(n)))) {
    problems.push(err("schema", at, `\`as\` '${node.as}' is already a name in this expression's scope`, "the two would clash", "Pick another name for the index"));
  }
  if (depth || !(node.children || []).some((k) => isObj(k) && k.type === "repeat")) return;
  if (typeof node.as !== "string") problems.push(err("schema", here(path), "this repeat holds a repeat and has no `as`", "inside, `i` is the inner repeat's index, so the outer one has no name", "Name the outer index with `as`", { ref: "UI-59" }));
  if ("binding" in node) problems.push(err("schema", here(path, { property: ["binding"] }), "this repeat holds a repeat and has a `binding`", "the inner repeat's names hide it", "Move the `binding` to the inner repeat", { ref: "UI-59" }));
  if (hasKey(node.children, "ease")) problems.push(err("schema", here(path), "something under a nested repeat has `ease`", "the panel cannot ease a node two repeats deep", "Remove the `ease`", { ref: "UI-59" }));
  problems.push(info("repeat", here(path), NEST_NOTE[0], NEST_NOTE[1], NEST_NOTE[2], { ref: "UI-59" }));
}

/** A repeat with several elements builds them together for every instance, one instance after another. */
export function checkRepeatElements(doc, problems) {
  for (const [path, n] of walkDoc(doc)) {
    const count = n.type === "repeat" && Array.isArray(n.children) ? n.children.length : 0;
    if (count > 1) {
      problems.push(info("repeat-elements", here(path, { property: ["children"] }), `this repeat builds ${count} elements per instance`,
        `instance 0's ${count} come first, then instance 1's ${count}, and so on`, "Keep one element in `children` if you want one node per instance"));
    }
  }
}

export function checkRepeat(doc, problems) {
  function walkR(node, path, depth, inEach, group) {
    const isRepeat = node.type === "repeat";
    // Restated for a caller using checkRepeat alone, without schemacheck's own minimum/maximum.
    if (isRepeat && !(nodeRepeatCount(node) !== null && node.count <= REPEAT_COUNT_MAX)) {
      problems.push(err("schema", here(path), `this repeat's count is not a whole number from 0 to ${REPEAT_COUNT_MAX}`, "the document is refused", `Write the count as a number from 0 to ${REPEAT_COUNT_MAX}`));
    }
    if (isRepeat && (inEach || (depth && !group))) {
      problems.push(err("schema", here(path), inEach ? "this repeat is inside an `each` list's template" : "this repeat is inside another repeat, outside a shapes group",
        "the document is refused", inEach ? "Write the copies out, or use a nested list" : "Flatten them into one repeat, or use a shapes group", { ref: "UI-51" }));
    } else if (isRepeat && depth > 1) {
      problems.push(err("schema", here(path), "this repeat is two levels deep in a shapes group", "the panel draws repeats one level deep at most", "Flatten it into its parent repeat", { ref: "UI-59" }));
    }
    if (isRepeat && group) checkGroupRepeat(node, path, depth, group, problems);
    const childInEach = inEach || isObj(node.each);
    const kids = Array.isArray(node.children) ? node.children : [];
    kids.forEach((child, i) => isObj(child) && walkR(child, `${path}/${i}`, node.type === "shapes" ? 0 : depth + isRepeat,
      childInEach, node.type === "shapes" ? node : group));
  }
  for (const [path, root] of roots(doc)) {
    if (root.type === "repeat") problems.push(err("schema", here(path), "the root is a repeat", "a repeat needs a parent to place its copies in", "Wrap the repeat in a box, row or col"));
    walkR(root, path, 0, false, null);
  }
}

/* In `points`, `i` and `total` are the point's own (UI-43): a written-out point gets one fixed number, the same in every copy.
 * Only a shapes group's outer repeat hands its `as` to its shapes' points. */
function pointIndexReads(shape, path, repeat, problems) {
  const sizes = shape.points.map(linePtItemCount);
  const pointsBefore = (entry) => sizes.slice(0, entry).reduce((sum, size) => sum + size, 0);
  for (const site of nodeExprs(shape)) {
    const entry = site.property[1];
    if (site.property[0] !== "points" || (site.kind === "point_repeat" && sizes[entry] !== 1)) continue;
    for (const [name, token] of readNames(site.src, (read) => read === "i" || read === "total")) {
      const index = name === "i", value = pointsBefore(index ? entry : sizes.length);
      const as = repeat.outer && typeof repeat.node.as === "string" ? (index ? repeat.node.as : `${repeat.node.as}_total`) : null;
      const fix = as ? `Read the repeat's ${index ? "index" : "count"} as '${as}' here instead`
        : repeat.outer ? "Name the repeat's index with `as`, and read that name here"
          : `Step the copies with \`at\` or \`rotate\`, where '${name}' is the repeat's`;
      problems.push(warn("point-index", here(path, { where: path + site.suffix, property: site.property, token }),
        `this point reads '${name}', ${index ? "its own index" : "the number of points"}, not the repeat's`,
        `every copy gets ${value} here`, fix, { ref: "UI-43", ...(repeat.outer ? { data: { code: "point-index", name, repeat: repeat.path } } : {}) }));
    }
  }
}

//
export function checkPointIndex(doc, problems) {
  const visit = (node, path, repeat, inGroup) => {
    if (!isObj(node)) return;
    if (repeat && SHAPES.includes(node.type) && Array.isArray(node.points)) pointIndexReads(node, path, repeat, problems);
    const inner = node.type === "repeat" ? { node, path, outer: inGroup && !repeat } : node.type === "shapes" ? null : repeat;
    (Array.isArray(node.children) ? node.children : [])
      .forEach((child, position) => visit(child, `${path}/${position}`, inner, inGroup || node.type === "shapes"));
  };
  for (const [path, root] of roots(doc)) visit(root, path, null, false);
}

// --- unrolled runs that could be a repeat (UI-51) ---------------------------------

/* Keys whose numbers may step from one sibling to the next. Never `points`: there `i` is the point's own index (UI-43, #952). */
const RUN_STEP_KEYS = new Set(["at", "width", "height", "rotate"]);
const RUN_MIN = 3, RUN_NOTE_BYTES = 256;

const jsonValues = (v) => (Array.isArray(v) ? 1 + v.reduce((s, x) => s + jsonValues(x), 0)
  : v !== null && typeof v === "object" ? 1 + Object.values(v).reduce((s, x) => s + jsonValues(x), 0) : 1);
const runShape = (v) => (Array.isArray(v) ? `[${v.map(runShape)}]`
  : v !== null && typeof v === "object" ? `{${Object.keys(v).sort().map((k) => `${JSON.stringify(k)}:${runShape(v[k])}`)}}`
    : typeof v === "number" ? "#" : JSON.stringify(v));
const runBlocked = (n) => n === null || typeof n !== "object" || "each" in n || n.type === "repeat" || n.type === "shapes"
  || (Array.isArray(n.children) && n.children.some(runBlocked));

function* numberLeaves(v, path = []) {
  if (typeof v === "number") yield [path, v];
  else if (Array.isArray(v)) for (const [k, x] of v.entries()) yield* numberLeaves(x, [...path, k]);
  else if (v !== null && typeof v === "object") for (const k of Object.keys(v).sort()) yield* numberLeaves(v[k], [...path, k]);   // runShape's order
}

/* Inside a repeat `i` and `total` are the instance's: a sibling that reads a state key by either name would change meaning. */
const readsIndex = (n) => /"(\$|expr)":"[^"]*\b(i|total)\b/.test(JSON.stringify(n));

/* A sibling's shape and number leaves, once: a run is looked for from every sibling, and each is read in turn as the first, the second and a later one. `null` for one a run cannot hold. */
const kidInfo = new WeakMap();
function infoOf(n) {
  if (n === null || typeof n !== "object") return null;
  if (!kidInfo.has(n)) kidInfo.set(n, !runBlocked(n) && !("id" in n) && !readsIndex(n) ? { shape: runShape(n), leaves: [...numberLeaves(n)] } : null);
  return kidInfo.get(n);
}

/* The run from kids[i], stepping as kids[i] to kids[i + 1] does: its end and the steps as [path, first, step], or null. */
function runFrom(kids, i) {
  const first = i + 2 >= kids.length ? null : infoOf(kids[i]), second = first && infoOf(kids[i + 1]);
  if (!first || !second || second.shape !== first.shape) return null;
  const a = first.leaves;
  const steps = second.leaves.map(([p, v], k) => [p, a[k][1], v - a[k][1]]);
  if (steps.some(([p, , d]) => d !== 0 && !RUN_STEP_KEYS.has(p[0]))) return null;
  let j = i + 2;
  for (; j < kids.length; j++) {
    const kid = infoOf(kids[j]);
    if (!kid || kid.shape !== first.shape) break;
    if (!steps.every(([, a0, d], k) => Math.abs(kid.leaves[k][1] - (a0 + (j - i) * d)) <= 1e-9)) break;
  }
  const moving = steps.filter(([, , d]) => d !== 0);
  return j - i >= RUN_MIN && moving.length ? { end: j, steps: moving } : null;
}

const exprNum = (x) => String(Number(x.toFixed(6)));
const aboutBytes = (b) => (b >= 1024 ? `${(b / 1024).toFixed(1)} KB` : `${Math.floor(b / 100) * 100} B`);

/** A note on each run of 3 or more siblings that differ only by a constant step in `at`, `width`, `height` or `rotate`. */
export function checkRepeatRuns(doc, problems) {
  let small = 0, smallBytes = 0;
  for (const [path, node, scope] of walkDoc(doc)) {
    const kids = node.children;
    if (scope.inRepeat || scope.inEach || node.type === "repeat" || "each" in node || !Array.isArray(kids)) continue;
    for (let i = 0; i < kids.length;) {
      const run = runFrom(kids, i);
      if (!run) { i++; continue; }
      const { end: j, steps } = run;
      const len = j - i, reps = Math.ceil(len / 16);
      const saved = kids.slice(i, j).reduce((s, k) => s + jsonValues(k), 0) - reps * (4 + jsonValues(kids[i]) + steps.length);
      const bytes = 4 * saved - 48 * reps;   // fitted to wasm32 heap_live on lumilang/examples, 2026-10-05
      if (bytes > 0 && bytes < RUN_NOTE_BYTES) { small++; smallBytes += bytes; }
      if (bytes >= RUN_NOTE_BYTES) {
        const [p, a, d] = steps[0];
        problems.push(info("repeat", here(`${path}/${i}`), `children ${i} to ${j - 1} differ only by a fixed step in \`${p[0]}\``,
          `${reps === 1 ? "a repeat" : `${reps} repeats`} would save about ${aboutBytes(bytes)} of memory`,
          `Write them as a repeat with ${p.join(".")}: "${exprNum(a)} ${d < 0 ? "-" : "+"} i * ${exprNum(Math.abs(d))}"`, { ref: "UI-51" }));
      }
      i = j;
    }
  }
  if (smallBytes >= 1024) {
    problems.push(info("repeat", here("root"), `${small} shorter runs of siblings also differ only by a fixed step`,
      `as repeats they would save about ${aboutBytes(smallBytes)} of memory in all`, "Write the longest runs as repeats", { ref: "UI-51" }));
  }
}

// --- shapes (UI-59) -----------------------------------------------------------

// A shape is drawn by its group: it takes no touch and joins no layout, so a class it names says neither.
const SHAPE_REFUSED_KEYS = [...LAYOUT_KEYS.filter((k) => k !== "width" && k !== "height"), "padding", "while"];

function checkShapeClasses(doc, path, n, problems) {
  const styles = doc.classes || {};
  for (const name of nodeStyleNames(n)) {
    const body = styles[name];
    const bodies = body && typeof body === "object" ? [body, ...Object.values(body.when || {})] : [];
    const refused = [...new Set(bodies.flatMap((b) => Object.keys(b || {}).filter((k) => SHAPE_REFUSED_KEYS.includes(k))))];
    if (refused.length) {
      problems.push(err("shapes", here(path, { property: ["class"] }), `the class '${name}' sets ${refused.join(", ")} on a shape in a group`,
        "a shape takes no touch and joins no layout, so the document is refused", `Use a class without ${refused.join(", ")} here`));
    }
  }
  const bodies = [...nodeStyleNames(n)].map((name) => styles[name]).filter(isObj);
  if (n.type !== "box" || !bodies.some((b) => states(b, "fill-glow", (v) => typeof v === "number" && v > 0))) return;
  const dropped = LIGHT_DROPS.filter((key) => bodies.some((b) => states(b, key, (v) => v !== undefined)));   /* */
  if (dropped.length) {
    problems.push(warn("light", here(path, { property: ["class"] }), `this light's classes set ${dropped.map((k) => `\`${k}\``).join(", ")}`,
      "a light is a soft ellipse in one colour, with no ramp, border, corner or shadow", `Move ${dropped.length > 1 ? "them" : "it"} to a class the light does not name`, { ref: "UI-134" }));
  }
}

/* What a box in a shapes group that states `fill-glow`, a light, does not draw. A corner is not said: the light is the ellipse in its box either way. */
const LIGHT_DROPS = ["gradient-to", "border-width", ...SHADOW_KEYS];

/** A node's children that are widgets: a group draws its own. */
function widgetChildren(node) {
  return node.type === "shapes" ? [] : node.children || [];
}

/** A group's shapes once every repeat is expanded, and the points they hold: lumilang_shapes.inc's shapes_count(). */
function shapesIn(kids) {
  let shapes = 0, points = 0;
  for (const k of kids) {
    const c = nodeRepeatCount(k);
    const part = c === null ? { shapes: 1, points: Array.isArray(k.points) ? k.points.length : 0 } : shapesIn(k.children || []);
    shapes += (c ?? 1) * part.shapes;
    points += (c ?? 1) * part.points;
  }
  return { shapes, points };
}

// lumilang_shapes.inc's SHAPES_REPS_MAX: a shape past it would lose its outer repeat's index.
const REPS_MAX = 255;

/** The repeat entries a group's shapes take at most, shapes_count()'s `reps`: one per repeat, or with `as` one per
 * instance of each repeat or run of shapes inside it. */
const repeatEntries = (kids) => kids.filter((k) => nodeRepeatCount(k) !== null).reduce((sum, k) => {
  const inside = (k.children || []).filter(isObj), parts = inside.filter((s) => s.type === "repeat").length;
  return sum + (typeof k.as === "string" ? k.count : 1) * (parts + (inside.length > parts ? 1 : 0));
}, 0);


/** Every `{"$": name}` under `v`. */
function dollarNames(v, out = []) {
  if (Array.isArray(v)) v.forEach((x) => dollarNames(x, out));
  else if (isObj(v)) {
    if (typeof v.$ === "string") out.push(v.$);
    Object.values(v).forEach((x) => dollarNames(x, out));
  }
  return out;
}

/** A shapes group in a repeat reads that repeat's names in its own shapes; the panel resolves them for those shapes
 * alone, so a repeat the group holds, or the group's own `binding`, reading one of them would read no value (UI-59). */
function outerNamesRead(group, path, scope) {
  const outer = new Set(scope.bindings.keys());
  const bound = isObj(group.binding) ? group.binding : {};
  const names = (node) => [...[...nodeExprs(node)].flatMap((site) => scanExpr(site.src, site.points).refs.map((r) => r.name)), ...dollarNames(node)];
  const unseen = (list, own) => [...new Set(list)].filter((name) => outer.has(name) && !own.has(name) && !Object.hasOwn(bound, name));
  const flag = (at, name, what) => err("shapes", here(at), `${what} reads '${name}', which the repeat around the group binds`,
    "only the group's own shapes can read it, so the document is refused", "Read it in a shape of the group itself, or hide the whole group by it");
  const out = unseen([...names({ type: "shapes", binding: bound }), ...dollarNames(bound)], new Set())
    .map((name) => flag(`${path}/binding`, name, "this group's `binding`"));
  for (const [i, kid] of (Array.isArray(group.children) ? group.children : []).entries()) {
    if (kid?.type !== "repeat") continue;
    const own = new Set([...Object.keys(isObj(kid.binding) ? kid.binding : {}), ...indexNames(kid)]);
    const read = [...walk(kid, `${path}/${i}`)].flatMap(([, n]) => names(n));
    out.push(...unseen(read, own).map((name) => flag(`${path}/${i}`, name, "this repeat in the group")));
  }
  return out;
}

/* The group's laid-out size, which its `binding` reads as `w` and `h` (UI-31). */
const GROUP_SIZE = { w: "width", h: "height" };

/* Written group `group` with its binding `from` named `to`, and every `$`, `expr` and "{...}" under it that reads it so,
 * down to a repeat that binds `from` itself; null when a text template mixes it in (no safe rename). */
/* A written-out point in a group's outer repeat that reads `i` or `total` means the repeat's: it reads the repeat's `as` instead,
 * and a repeat without one is given one. The written value string is changed, token by token. */
function pointIndexFixes(written, found, state) {
  const taken = new Set([...Object.keys(isObj(state) ? state : {}), ...exprNamesOf(written)]);
  for (const finding of found.filter((each) => each.data?.code === "point-index")) {
    const repeatAt = pointerOfPath(written, finding.data.repeat, []), at = pointerOfPath(written, finding.path, finding.property);
    const repeat = repeatAt === null ? null : valueAtPointer(written, repeatAt), source = at === null ? null : valueAtPointer(written, at);
    if (!isObj(repeat) || typeof source !== "string" || !/^\{[^{}]*\}$/.test(source)) continue;
    let as = typeof repeat.as === "string" ? repeat.as : null;
    if (!as) for (let number = 1; !as; number++) { const name = number === 1 ? "copy" : `copy_${number}`; if (!taken.has(name) && !taken.has(`${name}_total`)) as = name; }
    const to = finding.data.name === "i" ? as : `${as}_total`, inner = source.slice(1, -1);
    const renamed = scanExpr(inner, true).refs.filter((ref) => ref.name === finding.data.name && !ref.call).reduceRight((text, ref) => text.slice(0, ref.at) + to + text.slice(ref.end), inner);
    finding.fix_ops = [...(typeof repeat.as === "string" ? [] : [{ op: "add", path: `${repeatAt}/as`, value: as }]), { op: "replace", path: at, value: `{${renamed}}` }];
    finding.fix_safe = true;
  }
}

/* A drag's `emit` means the value it reports, which `on.drag-end` sends on release: it moves there, where nothing else is said. */
function dragEmitFixes(written, found) {
  for (const finding of found.filter((each) => each.data?.code === "unknown-property" && each.data.name === "emit" && /\/drag\/emit$/.test(each.path ?? ""))) {
    const at = `/${finding.path}`, nodeAt = at.slice(0, -"/drag/emit".length), node = valueAtPointer(written, nodeAt), emit = valueAtPointer(written, at);
    if (!isObj(node) || emit === undefined) continue;
    const ending = isObj(node.on) ? node.on["drag-end"] : undefined;
    if (ending !== undefined && JSON.stringify(ending) !== JSON.stringify(emit) && !(isObj(ending) && JSON.stringify(ending.emit) === JSON.stringify(emit))) continue;
    finding.fix_ops = [...(ending !== undefined ? [] : isObj(node.on) ? [{ op: "add", path: `${nodeAt}/on/drag-end`, value: { emit } }] : [{ op: "add", path: `${nodeAt}/on`, value: { "drag-end": { emit } } }]), { op: "remove", path: at }];
    finding.fix_safe = true;
  }
}

/* A value written without its braces, where a plain word or number is refused anyway: a size, a position, a flag, a group's named value. It is the
 * expression it spells when it reads only names the document declares. */
const BARE_KEYS = new Set(["width", "height", "rotate", "hidden", "disabled", "opacity"]);
function bareValueFixes(written, found, state) {
  const stateNames = Object.keys(isObj(state) ? state : {});
  /* The names a place may read: the state's, and those the groups and repeats it stands in bind. */
  const declaredAt = (steps) => {
    const declared = new Set(stateNames);
    let value = written;
    for (const step of steps) {
      if (isObj(value) && typeof value.type === "string") {
        if (value.type === "shapes") { declared.add("w"); declared.add("h"); }
        if (value.type === "repeat") { declared.add("i"); declared.add("total"); if (typeof value.as === "string") { declared.add(value.as); declared.add(`${value.as}_total`); } }
        if ((value.type === "shapes" || value.type === "repeat") && isObj(value.binding)) Object.keys(value.binding).forEach((name) => declared.add(name));
      }
      value = isObj(value) || Array.isArray(value) ? value[step] : undefined;
    }
    return declared;
  };
  for (const finding of found.filter((each) => each.severity === "error" && each.rule === "schema" && typeof each.path === "string")) {
    let steps = finding.path.split("/");
    if (steps.at(-1) === "$" && steps.at(-3) === "binding") steps = steps.slice(0, -1);   // {"$": "a + b"} reads one name; an expression is a plain binding
    const at = `/${steps.join("/")}`, entry = valueAtPointer(written, at), value = isObj(entry) && Object.keys(entry).join() === "$" ? entry.$ : entry;
    const place = BARE_KEYS.has(steps.at(-1)) || steps.at(-2) === "binding" || steps.at(-2) === "at" || steps.at(-3) === "points";
    if (!place || typeof value !== "string" || value.includes("{") || !/[A-Za-z_]/.test(value)) continue;
    const compiled = compileValue(`{${value}}`);
    if (compiled.kind === "refused" || !compiled.ast) continue;
    const reads = readsOf(compiled.ast), read = [...reads.num, ...reads.any, ...reads.rules], declared = declaredAt(steps.slice(0, -1));
    if (!read.length || !read.every((name) => declared.has(name) || name.startsWith("g."))) continue;
    finding.fix_ops = [{ op: "replace", path: at, value: `{${value}}` }];
    finding.fix_safe = true;
  }
}

/* A box places its children by `at` and reads no `align` or `justify`: both `center` around one child mean it at the middle, which `at` says. Any other
 * value leaves a child's edge where `at`, which places a centre, cannot say. */
function centredBoxFixes(written, found) {
  for (const finding of found.filter((each) => each.rule === "kind-key" && /^a box never reads `(align|justify)`/.test(each.message))) {
    const at = pointerOfPath(written, finding.path, []), box = at === null ? null : valueAtPointer(written, at);
    if (!isObj(box) || box.type !== "box" || box.align !== "center" || box.justify !== "center") continue;
    const children = Array.isArray(box.children) ? box.children : [];
    if (children.length !== 1 || !isObj(children[0]) || "at" in children[0] || children[0].type === "repeat" || isObj(children[0].each)) continue;   // several may have meant a centred column
    finding.fix_ops = [{ op: "remove", path: `${at}/align` }, { op: "remove", path: `${at}/justify` }, ...children.map((_, position) => ({ op: "add", path: `${at}/children/${position}/at`, value: [50, 50] }))];
    finding.fix_safe = true;
  }
}

/* Every name an expression of the document reads or a group binds, so a new name takes none of them. */
function exprNamesOf(written) {
  const names = new Set();
  (function walkValue(value) {
    if (typeof value === "string") { for (const [, inner] of value.matchAll(/\{([^{}]*)\}/g)) for (const ref of scanExpr(inner, true).refs) names.add(ref.name); return; }
    if (Array.isArray(value)) return value.forEach(walkValue);
    if (!isObj(value)) return;
    for (const [key, each] of Object.entries(value)) { if ((key === "binding" || key === "state") && isObj(each)) Object.keys(each).forEach((name) => names.add(name)); if (key === "as" && typeof each === "string") names.add(each); walkValue(each); }
  })(written);
  return names;
}

function groupRenamed(group, { from, to }) {   //
  let whole = true;
  const rename = (src, points) => scanExpr(src, points).refs.filter((r) => r.name === from && !r.call)
    .reduceRight((text, r) => text.slice(0, r.at) + to + text.slice(r.end), src);
  const value = (v, points) => {
    if (typeof v === "string") {
      if (/^[^{}]*(\{[^{}]*\}[^{}]*)*$/.test(v)) return v.replace(/\{([^{}]*)\}/g, (_, src) => `{${rename(src, points)}}`);   // each {…} of a text is an expression
      if (v.includes("{") && v.includes(from)) whole = false;
      return v;
    }
    if (Array.isArray(v)) return v.map((item) => value(item, points));
    if (!isObj(v)) return v;
    return Object.fromEntries(Object.entries(v).map(([k, item]) => [k, k === "expr" && typeof item === "string" ? rename(item, points)
      : k === "$" && item === from ? to : value(item, points || k === "points")]));
  };
  const node = (n, top) => {
    if (!isObj(n) || (!top && isObj(n.binding) && Object.hasOwn(n.binding, from))) return n;
    return Object.fromEntries(Object.entries(n).map(([k, v]) => [k, k === "children" && Array.isArray(v) ? v.map((kid) => node(kid, false))
      : k === "binding" && top ? Object.fromEntries(Object.entries(v).map(([name, entry]) => [name === from ? to : name, value(entry, false)]))
      : k === "type" ? v : value(v, k === "points")]));
  };
  const renamed = node(group, true);
  return whole ? renamed : null;
}

//
export function checkShapes(doc, problems) {
  for (const [path, n, scope] of walkDoc(doc)) {
    if (n.type === "shapes") {
      if (scope.inEach) {
        problems.push(err("shapes", here(path), "this shapes group is inside an `each` list",
          "a group redraws apart from the row that built it, so the document is refused", `Move the group outside, and repeat the shapes inside it`));
      } else if (scope.inRepeat) {
        problems.push(...outerNamesRead(n, path, scope));
      }
      const { shapes, points } = shapesIn(n.children || []);
      if (shapes > SHAPES_MAX) {
        problems.push(err("shapes", here(path, { property: ["children"] }), `this group draws ${shapes} shapes, past the panel's ${SHAPES_MAX}`,
          "the panel draws none of it", "Split it into two groups, or draw fewer shapes", { ref: "CAP-1" }));
      }
      const reps = repeatEntries(n.children || []);
      if (reps > REPS_MAX) {
        problems.push(err("shapes", here(path, { property: ["children"] }), `this group's repeats make ${reps} copies, past the panel's ${REPS_MAX}`,
          "the panel draws none of it", "Use fewer repeats, or split the group", { ref: "UI-59" }));
      }
      for (const name of Object.keys(n.binding || {}).filter((k) => isRuleName(k))) {
        let to = `${name}_value`;
        while (Object.hasOwn(n.binding, to)) to += "_";
        problems.push(err("shapes", here(path, { property: ["binding", name] }), `the binding '${name}' has a name expressions already use`,
          `an expression reads the built-in '${name}', never this binding`, `Rename the binding and what reads it, to '${to}'`, { data: { code: "rule-name-binding", from: name, to } }));
      }
      for (const name of Object.keys(isObj(n.binding) ? n.binding : {}).filter((k) => Object.hasOwn(GROUP_SIZE, k))) {   //
        let to = `${GROUP_SIZE[name]}_value`;
        while (Object.hasOwn(n.binding, to)) to += "_";
        problems.push(err("shapes", here(path, { property: ["binding", name] }), `the binding '${name}' has the name of the group's ${GROUP_SIZE[name]}`,
          `the group reads '${name}' as its laid-out ${GROUP_SIZE[name]} in px, never this binding`,
          `Rename the binding and what reads it, to '${to}'`, { data: { code: "group-size-name", from: name, to } }));
      }
    }
    if (scope.inShapes) checkShapeClasses(doc, path, n, problems);
    checkBoundOpacity(doc, path, n, scope, problems);
  }
  for (const [name, body] of Object.entries(isObj(doc.classes) ? doc.classes : {})) {
    if (!name.endsWith("/style") && isObj(body) && readsValue(body.opacity)) {   /* a node's own style is checked where it stands */
      problems.push(err("schema", here(`classes/${name}`, { property: ["opacity"] }), `the class '${name}' reads state in \`opacity\``,
        "a class's opacity is a fixed number, so the document is refused", "Write the number in the class, or bind `opacity` on each shape that fades", { ref: "UI-50" }));
    }
  }
}

/* The kinds that read their own bound `opacity`: a shapes child's, not a camera group's item. */
const FADING_SHAPES = new Set(["box", "path", "polygon", "line", "label"]);

/* A value that reads: a binding, or a value string before it is read as one. */
const readsValue = (value) => isObj(value) || (typeof value === "string" && value.includes("{"));

function checkBoundOpacity(doc, path, n, scope, problems) {
  const own = doc.classes?.[`${path}/style`];   /* a node's own style, as inlineAsClasses() keeps it */
  if (!isObj(own) || !readsValue(own.opacity)) return;
  if (scope.inShapes && FADING_SHAPES.has(n.type) && !("position" in n)) return;
  problems.push(err("schema", here(path, { property: ["style", "opacity"] }), "`opacity` reads state off a shape in a `shapes` group",
    "only a shape in a group fades by a value, so the document is refused",
    "Write the number itself, or use a `while` look to fade a widget", { ref: "UI-50" }));
}

// --- what a kind reads (FMT-24) ----------------------------------

/* kind-keys.json's cells, `kind.place.key`; a `*` is fnmatch's, as the table's writer and lumilanggen read it. */
const cellPattern = (cell) => new RegExp(`^${cell.replace(/[.+?^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*")}$`);
const INERT_CELLS = kindKeys.inert.flatMap((entry) => entry.cells.map(cellPattern));
const STRUCTURAL_KEYS = new Set(kindKeys.structural);
/* kind -> place -> the keys read there. */
const READS = Object.fromEntries(Object.entries(kindKeys.reads).map(([kind, places]) =>
  [kind, Object.fromEntries(Object.entries(places).map(([place, keys]) => [place, new Set(keys)]))]));

/** Whether a `kind` uses `key` set in `place` (node, class or when): the panel reads it, or it is inert by design. */
function kindUses(kind, place, key) {
  const reads = READS[kind];
  if (!reads || STRUCTURAL_KEYS.has(key) || reads[place]?.has(key)) return true;
  return INERT_CELLS.some((pattern) => pattern.test(`${kind}.${place}.${key}`));
}

/** Whether a node of `kind` may state `key` itself; a size-class patch carries only that. */
const ownKey = (kind, key) => !lumilangSchema.$defs[`node_${kind}`] || key in lumilangSchema.$defs[`node_${kind}`].properties;

/** How a finding names a kind: a group's shapes by what they are in. */
const kindWord = (kind) => (kind.startsWith("shapes/") ? `${kind.slice("shapes/".length)} in a shapes group` : kind);
const withArticle = (word) => `${/^[aeiou]/.test(word) ? "an" : "a"} ${word}`;
/** Words in a list: "a", "a or b", "a, b or c". */
const either = (words) => (words.length > 1 ? `${words.slice(0, -1).join(", ")} or ${words.at(-1)}` : words[0]);

/** Where `key` is read instead, as the fix: this kind's other place, else the few kinds that read it there. */
function kindKeyFix(kind, place, key) {
  if (place !== "node" && kindUses(kind, "node", key)) return `Set \`${key}\` on the node itself`;
  if (place !== "class" && kindUses(kind, "class", key)) return `Move \`${key}\` into a class the node names`;
  const readers = Object.keys(READS).filter((other) => !other.includes("/") && READS[other][place]?.has(key));
  return readers.length && readers.length <= 3 ? `Remove \`${key}\`, or set it on ${withArticle(either(readers))}` : `Remove \`${key}\``;
}

/** A node's kind as kind-keys.json names it, or null where a 3D scene draws it. */
function tableKind(node, scope, cameras) {
  if (scope.parents.some((parent) => cameras.has(parent))) return null;
  return scope.inShapes && node.type !== "shapes" ? `shapes/${node.type}` : node.type;
}

/** A key the node's kind never reads, set on the node, in its size-class patch, or in a class only such kinds name. */
export function checkKindKeys(doc, problems) {
  const cameras = new Set(), users = new Map();
  for (const [path, n, scope] of walkDoc(doc)) {
    if (n.type === "shapes" && "camera" in n) cameras.add(path);   // a group is walked before its items
    const kind = tableKind(n, scope, cameras);
    if (!kind || !kindKeys.reads[kind]) continue;
    for (const name of nodeStyleNames(n)) users.set(name, (users.get(name) || new Set()).add(kind));
    const unused = (place, body) => Object.keys(isObj(body) ? body : {}).filter((key) => !kindUses(kind, place, key));
    for (const key of unused("node", n)) {
      problems.push(err("kind-key", here(path, { property: [key] }), `${withArticle(kindWord(kind))} never reads \`${key}\``,
        "it changes nothing on the panel, so the document is refused", kindKeyFix(kind, "node", key)));
    }
    for (const [size, patch] of Object.entries(isObj(n.when) ? n.when : {})) {
      for (const key of Object.keys(isObj(patch) ? patch : {}).filter((key) => !STRUCTURAL_KEYS.has(key) && !ownKey(kind, key))) {
        problems.push(err("patch-key", here(path, { property: ["when", size, key] }), `${withArticle(kindWord(kind))} takes no \`${key}\` of its own`,
          "its size-class patch may not set one either, so the document is refused", `Remove \`${key}\` from the patch`));
      }
      for (const key of unused("when", patch).filter((key) => ownKey(kind, key))) {
        problems.push(err("kind-key", here(path, { property: ["when", size, key] }), `${withArticle(kindWord(kind))} never reads \`${key}\` from a size-class patch`,
          "it changes nothing on the panel, so the document is refused", kindKeyFix(kind, "when", key)));
      }
    }
  }
  for (const [name, kinds] of users) {
    const body = doc.classes?.[name];
    if (!isObj(body)) continue;
    const keys = new Set([body, ...Object.values(isObj(body.when) ? body.when : {})].flatMap((b) => Object.keys(isObj(b) ? b : {})));
    const named = [...kinds].sort();
    for (const key of keys) {
      if (named.some((kind) => kindUses(kind, "class", key))) continue;
      // a warning: a class is shared by design (a palette, a library's), so its author may not be this document's
      problems.push(styleFinding(warn, "kind-key", name, `sets \`${key}\`, which no ${either(named.map(kindWord))} naming it reads`,
        "it changes nothing on the panel", kindKeyFix(named[0], "class", key)));
    }
  }
}

/* What each motion kind the panel draws reads; a kind no panel draws yet keeps its own keys. */
const MOTION_KEYS = { flow: ["kind", "value", "count"], reveal: ["kind"], none: ["kind"] };
/* A bound value's range on the panel: whole numbers, its fraction cut. */
const BOUND_SITES = { arc: [["value"]], bar: [["value"]], slider: [["value"]], line: [["needle", "value"], ["motion", "value"], ["trend"]] };

/** A value the panel reads and does nothing with, where the key alone is one its kind reads. */
export function checkDeadValues(doc, problems) {
  for (const [path, n] of walkDoc(doc)) {
    const transition = n["transition-property"];
    if (transition === "stroke-color" || transition === "stroke-width") {
      problems.push(warn("stroke-transition", here(path, { property: ["transition-property"] }), `this node eases \`${transition}\``,
        "a line repaints its stroke at once, so nothing eases", "Ease `opacity`, or remove the transition"));
    }
    if ("transition-duration" in n && !("transition-property" in n)) {
      problems.push(warn("lone-duration", here(path, { property: ["transition-duration"] }), "this `transition-duration` names no `transition-property`",
        "nothing eases, and the time is never used", "Name the property it eases, or remove it"));
    }
    for (const key of isObj(n.motion) ? Object.keys(n.motion).filter((key) => !(MOTION_KEYS[n.motion.kind] ?? [key]).includes(key)) : []) {
      problems.push(err("motion-key", here(path, { property: ["motion", key] }), `a \`${n.motion.kind}\` motion never reads \`${key}\``,
        "it changes nothing on the panel, so the document is refused", `Remove \`${key}\``));
    }
    if (isObj(n.motion) && n.motion.kind === "flow" && n.type !== "line" && n.type !== "polyline") {
      problems.push(err("flow-off-line", here(path, { property: ["motion"] }), `this ${n.type} has a \`flow\` motion`,
        "dots flow along a line alone, so the document is refused", "Move the motion onto the line it runs along"));
    }
    if ("scroll-snap" in n && !("scroll" in n) && ![...nodeStyleNames(n)].some((name) => isObj(doc.classes?.[name]) && "scroll" in doc.classes[name])) {
      problems.push(warn("lone-snap", here(path, { property: ["scroll-snap"] }), "this `scroll-snap` is on a node that does not scroll",
        "it settles nothing", "Give the node `scroll`, or remove `scroll-snap`"));
    }
    const scrolls = "scroll" in n || [...nodeStyleNames(n)].some((name) => isObj(doc.classes?.[name]) && "scroll" in doc.classes[name]);
    if (("pull" in (n.on || {}) || "refreshing" in n) && (!scrolls || "scroll-snap" in n)) {   //
      problems.push(err("lone-pull", here(path, { property: "refreshing" in n && !("pull" in (n.on || {})) ? ["refreshing"] : ["on", "pull"] }),
        `this ${"pull" in (n.on || {}) ? "on.pull" : "`refreshing`"} is on a node that ${scrolls ? "snaps" : "does not scroll"}`,
        "only a scroller that does not snap is pulled, so the document is refused", "Put it on the scroller of the list, without `scroll-snap`"));
    }
    for (const site of BOUND_SITES[n.type] || []) {
      const bound = site.reduce((value, part) => (isObj(value) ? value[part] : undefined), n);
      for (const end of isObj(bound) ? ["min", "max"] : []) {
        if (typeof bound[end] === "number" && !Number.isInteger(bound[end])) {
          problems.push(err("whole-range", here(path, { property: [...site, end] }), `this bound \`${end}\` is ${bound[end]}`,
            "the panel cuts a bound range to whole numbers, so the document is refused", "Bind the value scaled, as an `expr`, with whole `min` and `max`"));
        }
      }
    }
  }
}

// --- 3D scenes (UI-104) -------------------------------------------------------

/* What a `camera` group draws; lumilang_scene3d.inc's limits (SCENE3D_*), past which it draws none of the scene. */
const SCENE_SOLIDS = new Set(["cuboid", "prism", "extrusion"]);
export const SCENE_TYPES = new Set([...SCENE_SOLIDS, "face", "polyline"]);
/** A class name that is a shade ramp: `name0`, `name1`, ... are classes (lumilang_scene3d.inc's s3_ramp_of). */
const isRamp = (styles, r) => r.length <= 30 && `${r}0` in styles;
/** Whether `v` holds an `ease` anywhere: a scene reads its bindings' targets and runs no ease. */
const hasEase = (v) => Array.isArray(v) ? v.some(hasEase) : isObj(v) && ("ease" in v || Object.values(v).some(hasEase));
const SCENE_ITEMS_MAX = 4096, SCENE_VERTICES_MAX = 1024 * 2 * 16, SCENE_FACES_MAX = 1024 * (16 + 2), SCENE_RAMPS_MAX = 16;

/** What one item and its children add to a scene, as lumilang_scene3d.inc's scene_count() sizes it. */
function sceneCount(k, sum) {
  const p = Array.isArray(k.points) ? Math.min(k.points.length, 16) : 0;
  const [v, f] = k.cast === true && SCENE_SOLIDS.has(k.type) ? [k.type === "cuboid" ? 8 : k.type === "prism" ? 6 : 2 * p, 1]
    : { cuboid: [8, 5], prism: [6, 2], extrusion: [2 * p, p + 2], face: [p, 1], box: [1, 0], label: [1, 0] }[k.type] ?? [p, 0];
  sum.items++;
  sum.vertices += v + (k.type === "polyline" && Array.isArray(k.lead) ? 2 : 0);
  sum.faces += f;
  for (const c of k.children || []) sceneCount(c, sum);
}

/** A solid's face corners at `index`: a cuboid's and a prism's are always 4; an extrusion's side faces are 4, its two
 * end caps as many as its profile (UI-136, lumilang_scene3d.inc's s3_faces()). */
function sceneFaceCorners(k, index) {
  if (k.type === "extrusion") {
    const p = Math.min((k.points || []).length, 16);
    return index < p ? 4 : p;
  }
  return 4;
}

/** Whether a solid's face at `index` is level (every corner one world z): a cuboid's top, index 4, the only one
 * among the solids UI-136 reads today - `lie` has no "up" of its own there (lumilang_scene3d.inc's s3_face_level()). */
function sceneFaceLevel(k, index) {
  return k.type === "cuboid" && index === 4;
}

/** A `camera` group holds only 3D items, boxes and labels, within the panel's limits; a 3D item sits in one; a label is
 * placed by `at` outside one, by `position` in one, or lies flat in a solid's face with `lie`; a `hit-items` target
 * names a 3D item and takes a press.
 * */
export function checkScene3d(doc, problems) {
  const styles = doc.classes || {}, items = new Set();
  const inner = (kids, path, fn) => (kids || []).forEach((k, i) => { fn(k, `${path}/${i}`); inner(k.children, `${path}/${i}`, fn); });
  const scenes = [...walkDoc(doc)].filter(([, n]) => n.type === "shapes" && isObj(n.camera)).map(([path]) => `${path}/`);
  for (const [path, n] of walkDoc(doc)) {
    if (SCENE_TYPES.has(n.type) && !scenes.some((s) => path.startsWith(s))) {
      problems.push(err("scene3d", here(path), `a ${n.type} is drawn only in a shapes group with a \`camera\``, "the document is refused", "Move it into a 3D scene's group", { ref: "UI-104" }));
    }
    if (n.type === "label" && ("position" in n || "on-face" in n) && !scenes.some((s) => path.startsWith(s))) {
      problems.push(err("scene3d", here(path, { property: ["position" in n ? "position" : "on-face"] }), "a label is placed by `position` or `on-face` only in a shapes group with a `camera`", "the panel centres it on `at`", "Place it with `at`", { ref: "UI-130" }));
    }
    if (n.type !== "shapes" || !isObj(n.camera)) continue;
    const sum = { items: 0, vertices: 0, faces: 0 }, ramps = new Set();
    (n.children || []).forEach((k, i) => {
      if (!SCENE_TYPES.has(k.type) && k.type !== "box" && k.type !== "label") {
        problems.push(err("scene3d", here(`${path}/${i}`), `a 3D scene draws cuboid, prism, extrusion, face, polyline, box and label, not ${k.type}`, "the panel leaves it out", "Draw it as one of those, or in a group of its own", { ref: "UI-104" }));
      }
      if (k.type === "label" && "on-face" in k) {
        problems.push(err("scene3d", here(`${path}/${i}`, { property: ["on-face"] }), "a top-level label has no solid whose face it shows with", "the panel ignores `on-face`", "Make it a solid's child, or remove `on-face`", { ref: "UI-130" }));
      }
      const faces = k.cast === true ? 0 : { cuboid: 5, prism: 2, extrusion: Math.min((k.points || []).length, 16) + 2 }[k.type] ?? 0;
      (SCENE_SOLIDS.has(k.type) ? k.children || [] : []).forEach((d, j) => {
        if (d.type === "label" && d["on-face"] >= faces) {
          problems.push(err("scene3d", here(`${path}/${i}/${j}`, { property: ["on-face"] }), `face ${d["on-face"]} is past this ${k.type}'s ${faces} faces`, "the panel ignores `on-face`", `Name a face below ${faces}`, { ref: "UI-130" }));
        } else if (d.type === "label" && d.lie && Number.isInteger(d["on-face"]) && sceneFaceCorners(k, d["on-face"]) !== 4) {
          problems.push(err("scene3d", here(`${path}/${i}/${j}`, { property: ["lie"] }), `face ${d["on-face"]} of this ${k.type} has ${sceneFaceCorners(k, d["on-face"])} corners, not 4`, "the panel leaves the text undrawn", "Lie the text on a cuboid, a prism, or an extrusion's side, or remove `lie`", { ref: "UI-136" }));
        } else if (d.type === "label" && d.lie && sceneFaceLevel(k, d["on-face"])) {
          problems.push(err("scene3d", here(`${path}/${i}/${j}`, { property: ["lie"] }), `face ${d["on-face"]} of this ${k.type} is level, with no "up" of its own`, "the panel leaves the text undrawn", "Lie the text on a side face, not the top", { ref: "UI-136" }));
        }
      });
      sceneCount(k, sum);
    });
    inner(n.children, path, (k, at) => {
      if (typeof k.id === "string") items.add(k.id);
      if (k.type !== "polyline" && k.type !== "box") for (const r of styleRefs(k)) if (isRamp(styles, r)) ramps.add(r);
      if (k.type === "polyline" && !("lead" in k) && (k.points || []).length < 2) {
        problems.push(err("scene3d", here(at, { property: ["points"] }), "this polyline has one point and no `lead`", "nothing is drawn", "Give it a second point, or a `lead`", { ref: "UI-104" }));
      }
      if (k.type === "label" && "at" in k) {
        problems.push(err("scene3d", here(at, { property: ["at"] }), "a label in a 3D scene is not placed by `at`", "the panel ignores `at`", "Put it after the group, over the scene", { ref: "UI-130" }));
      } else if (k.type === "label" && !k.lie) {
        problems.push(warn("scene3d", here(at), "an upright label inside a 3D scene is not drawn", "the panel draws a scene's text only flat on a solid's side", "Put it after the group, over the scene, or give it `on-face` and `lie`", { ref: "UI-130" }));
      }
      if (k.type === "label" && k.lie && !("on-face" in k)) {
        problems.push(err("scene3d", here(at, { property: ["lie"] }), "this label has no face to lie on", "the panel leaves the text undrawn", "Give it `on-face` on a solid, or put it after the group, over the scene", { ref: "UI-136" }));
      }
      if (k.type === "label" && k.lie && "position" in k) {
        problems.push(err("scene3d", here(at, { property: ["position"] }), "a label that lies on a face takes its quad from that face, not `position`", "the panel ignores `position`", "Remove `position`, or remove `lie`", { ref: "UI-136" }));
      }
      if (k.type === "polyline" && "side" in k && !("lead" in k)) {
        problems.push(err("scene3d", here(at, { property: ["side"] }), "this polyline publishes a side and has no `lead`", "the key is never written", "Add a `lead`, or remove `side`", { ref: "UI-104" }));
      }
    });
    const own = isObj(n.camera.ramps) ? n.camera.ramps : {};
    for (const r of [...ramps].filter((r) => `${r}1` in styles && !Array.isArray(n.camera.levels) && !Array.isArray(own[r]))) {
      problems.push(err("scene3d", here(path, { property: ["camera"] }), `the ramp '${r}' has several colours and the camera no \`levels\``, `every face draws '${r}0'`, `Give the camera \`levels\`, or \`ramps.${r}\``, { ref: "UI-104" }));
    }
    if (hasEase(n.camera) || hasEase(n.children) || hasEase(n.binding)) {
      problems.push(err("scene3d", here(path), "a 3D scene has a binding with `ease`", "the scene jumps to each value; it runs no ease", "Remove the `ease`", { ref: "UI-104" }));
    }
    for (const [what, count, max] of [["items", sum.items, SCENE_ITEMS_MAX], ["corners", sum.vertices, SCENE_VERTICES_MAX], ["faces", sum.faces, SCENE_FACES_MAX], ["shade ramps", ramps.size, SCENE_RAMPS_MAX]]) {
      if (count > max) problems.push(err("scene3d", here(path, { property: ["children"] }), `this scene has ${count} ${what}, past the panel's ${max}`, what === "shade ramps" ? "the items past it draw in a flat colour" : "the panel draws none of it", "Split the scene, or draw it with fewer", { ref: "UI-104" }));
    }
  }
  for (const [path, n] of walkDoc(doc)) {
    if (!("hit-items" in n)) continue;
    const at = here(path, { property: ["hit-items"] }), on = n.on || {};
    if (!("tap" in on || "hold" in on || "drag" in n)) problems.push(err("scene3d", at, "this node has `hit-items` and takes no press", "there is nothing to aim", "Add on.tap, on.hold or a drag, or remove `hit-items`", { ref: "UI-104" }));
    if ("hit" in n || "zone" in n || n.drag?.zone) problems.push(err("scene3d", at, "this node has `hit-items` beside a `hit` shape or a touch zone", "the 3D items are its whole touch area", "Remove the `hit` or the zone", { ref: "UI-104" }));
    for (const id of [n["hit-items"]].flat().filter((x) => !items.has(x))) {
      problems.push(err("scene3d", at, `'${id}' is no 3D item's id`, "a press here lands nowhere", "Name a cuboid, prism, extrusion, face or box in a `camera` group", { ref: "UI-104" }));
    }
  }
}

// --- at (UI-51) ----------------------------------------------------------------

// Stated `hug`, or unstated where the default is content.
function hugs(node, parent, axis) {
  if (axis in node) return node[axis] === "hug";
  const kind = parent ? parent.type : null;
  return kind === "row" ? axis === "width" : kind === "col" ? axis === "height" : kind === "box" || kind === "shapes";
}

//
export function checkAt(doc, problems) {
  const seen = new Map(), kids = new Map();
  function walkA(node, path, parent, inRepeat) {
    seen.set(node, [path, parent]);
    if ("at" in node && (!parent || !["box", "shapes"].includes(parent.type))) {
      problems.push(err("schema", here(path), `this node has \`at\` and sits in ${parent ? `a ${parent.type}` : "no parent"}`,
        "`at` places a node only inside a box or a shapes group", "Move the node into a box, or drop `at`"));
    }
    const isRepeat = nodeRepeatCount(node) !== null;
    if (parent && !isRepeat) { if (!kids.has(parent)) kids.set(parent, []); kids.get(parent).push("at" in node); }
    (node.children || []).forEach((child, i) => walkA(child, `${path}/${i}`, isRepeat ? parent : node, inRepeat || isRepeat));
  }
  for (const [path, root] of roots(doc)) walkA(root, path, null, false);
  for (const [box, flags] of kids) {
    const [path, parent] = seen.get(box);
    const sized = patched(doc, box, null);   // a size its class states is its own (#1008)
    const hugging = hugs(sized, parent, "width") || hugs(sized, parent, "height");
    const empty = box.type === "shapes" && !("padding" in sized) ? ["width", "height"].filter((axis) => unsized(doc, box, sized, parent, axis)) : [];
    if (empty.length) {
      problems.push(err("shapes", here(path), `this shapes group has no ${empty.join(" and no ")}`,
        "shapes take no space, so the group is 0 px and draws nothing", empty.length > 1 ? 'Give the group width "fill" and height "fill", or millimetres' : `Give the group ${empty[0]} "fill", or millimetres`,
        { fixLater: empty.map((axis) => ({ op: "add", property: [axis], value: "fill", safe: empty.length === 2 })) }));   // a group with no size at all means its parent's
    } else if (box.type === "box" && flags.every(Boolean) && hugging) {
      problems.push(warn("at", here(path), "this box sizes to its children, and they all use `at`, which takes no space",
        "the box shrinks and stacks them at its centre", "Give the box a width and a height"));
    } else if (box.type === "shapes" && hugging && "padding" in sized) {
      problems.push(warn("at", here(path), "this shapes group sizes to what it draws, and shapes have no size of their own",
        "it shrinks to nothing", "Give the group a width and a height"));
    }
  }
}

/* Whether `axis` is left to the node's content in every size class: not stated (here, in a class or a patch), no
 * `grow` along its parent's flow, no grid cell, and not stretched across a flow, which only a container is (`leaf`
 * is not); the root hugs, as in a box. */
function unsized(doc, node, sized, parent, axis, leaf = false) {
  if (DEVICE_CLASSES.some((cls) => axis in patched(doc, node, cls) && patched(doc, node, cls)[axis] !== "hug")) return false;
  const main = parent?.type === "row" ? "width" : parent?.type === "col" ? "height" : null;
  if (parent && "columns" in parent) return false;
  if (axis === main && Number(sized.grow) > 0) return false;
  return hugs(sized, leaf ? { type: "box" } : parent ?? { type: "box" }, axis);
}

// --- what a first draft expects and does not get: a bare button, an arc with no value, a polar ring ----------

/* A node's paint as its classes and inline style give it, later classes over earlier ones. */
const paintOf = (doc, node) => Object.assign({}, ...classBodies(doc, node));
/* Keys that draw a box's or a button's own body; without one only its text shows. */
const drawsBody = (paint) => Object.keys(paint).some((key) => key === "background-color" || key === "gradient-to" || key.startsWith("fill-") || key.startsWith("shadow-")
  || (key === "border-width" && paint[key] !== 0 && paint[key] !== "0mm"));

/* A button, or a tappable box, whose look paints nothing but its text: a first draft expects a filled control and sees a word. */
export function checkTextOnly(doc, problems) {
  for (const [path, node] of walkDoc(doc)) {
    const tappable = node.type === "button" || (node.type === "box" && isObj(node.on) && Object.keys(node.on).some((event) => ["tap", "hold", "press"].includes(event)));
    /* `hit-items`: the solids it names are the shape to tap */
    if (!tappable || node["hit-items"] !== undefined || (node.type === "box" && !Array.isArray(node.children))) continue;
    const kids = Array.isArray(node.children) ? node.children : [];
    const text = typeof node.text === "string" || kids.some((kid) => isObj(kid) && kid.type === "label");
    if (!text || kids.some((kid) => !isObj(kid) || kid.type !== "label" || drawsBody(paintOf(doc, kid)))) continue;
    /* a size class may paint it where this rest look does not */
    if (drawsBody(paintOf(doc, node)) || [node, ...classBodies(doc, node)].some((body) => Object.values(isObj(body.when) ? body.when : {}).some((patch) => isObj(patch) && drawsBody(patch)))) continue;
    problems.push(warn("text-only", here(path), `this ${node.type} paints no background or border`, "only its text shows, with no shape to tap",
      "Give it `background-color` or a `border-width`"));
  }
}

/* An arc with no `value` draws the panel's default value: a partial sweep where a ring was meant. */
export function checkArcValue(doc, problems) {
  for (const [path, node] of walkDoc(doc)) {
    if (node.type !== "arc" || "value" in node || "bind" in node || Object.values(node.when || {}).some((patch) => isObj(patch) && "value" in patch)) continue;
    const paint = paintOf(doc, node);
    if (paint["arc-knob"] === false && (paint["track-color"] ?? "surface-3") === (paint["arc-color"] ?? "accent")) continue;   /* the sweep cannot be told from the track */
    problems.push(warn("arc-value", here(path), "this arc has no `value`", "it draws a default partial sweep in `arc-color` over its track",
      "Bind `value`; for a full ring, equal `from` and `to`, `track-color` as `arc-color`, `arc-knob` false"));
  }
}

/* One side of a node in px, from its parent's side: a whole number, millimetres on a board with a dpi, `fill` or a percent of a known parent;
 * else null (hug, grow, a size class, `fill` in a row or col, which is a share). The root takes the panel's side. */
function sidePixels(doc, node, axis, parentSide, manifest, isRoot, parentType = "box") {
  if (Object.values(node.when || {}).some((patch) => isObj(patch) && axis in patch)) return null;
  const size = patched(doc, node, null)[axis], dpi = manifest?.panel?.dpi;
  if (size === undefined) return isRoot ? parentSide : null;
  if (Number.isInteger(size) && size > 0) return size;
  const mm = typeof size === "string" ? /^(\d+(?:\.\d+)?)mm$/.exec(size) : null;
  if (mm) return dpi > 0 ? (Number(mm[1]) * dpi) / 25.4 : null;
  if (parentSide === null) return null;
  if (size === "fill") return ["row", "col"].includes(parentType) ? null : parentSide;
  const percent = typeof size === "string" ? /^(\d+(?:\.\d+)?)%$/.exec(size) : null;
  return percent ? (parentSide * Number(percent[1])) / 100 : null;
}

/* A box's padding in px when it is a plain number, 0 when unstated, null otherwise. */
function paddingPixels(doc, node) {
  const padding = { ...paintOf(doc, node), ...node }.padding;
  return padding === undefined ? 0 : Number.isFinite(padding) ? padding : null;
}

/* A child placed by a polar `at`: in a box that is not square its radius reads per axis, so a ring of them is an ellipse; a literal radius
 * that puts the child past the box's edge is cut by the box, which clips what it places. */
export function checkPolar(doc, manifest, problems) {
  const panel = manifest?.panel?.w > 0 && manifest?.panel?.h > 0 ? [manifest.panel.w, manifest.panel.h] : [null, null];
  const told = new Set();
  function visit(node, path, parent, box) {
    if (!isObj(node)) return;
    if (parent && isObj(node.at) && "radius" in node.at && ["box", "shapes"].includes(parent.type) && !told.has(path)) {
      told.add(path);
      const [width, height] = box, radius = node.at.radius, literal = typeof radius === "number";
      if (width !== null && height !== null && Math.abs(width - height) > 1 && !(literal && radius === 0)) {
        const [w, h] = [Math.round(width), Math.round(height)];
        problems.push(warn("polar-ellipse", here(path, { property: ["at", "radius"] }), `this child sits at a polar radius in a ${w} x ${h} px box`,
          "the radius is per axis, so the ring is an ellipse", `Place it in a square holder box, such as ${Math.min(w, h)} x ${Math.min(w, h)} px`));
      }
      const side = width !== null && height !== null ? Math.min(width, height) : null;
      const child = [sidePixels(doc, node, "width", null, manifest, false), sidePixels(doc, node, "height", null, manifest, false)];
      const reach = side !== null && child.every((x) => x !== null) ? Math.max(...child) : null;
      const cut = literal && radius > 0 && (side !== null && reach !== null ? (radius / 50) * (side / 2) + reach / 2 > side / 2 + 0.5 : radius >= 50);
      if (cut) {
        const most = side === null || reach === null ? 45 : reach < side ? Math.floor((50 * (side - reach)) / side) : null;
        problems.push(warn("polar-edge", here(path, { property: ["at", "radius"] }), `this child at polar radius ${radius} reaches past its box's edge`,
          "the box clips what it places, so part is cut off", most === null ? "Place it in a larger holder box" : `Use radius ${most} or less, or a larger holder box`));
      }
    }
    const isRepeat = node.type === "repeat";
    let inner = box;
    if (!isRepeat) {
      const root = parent === null, padding = paddingPixels(doc, node);
      const sides = ["width", "height"].map((axis, axisIndex) => sidePixels(doc, node, axis, root ? panel[axisIndex] : box[axisIndex], manifest, root, parent?.type));
      inner = sides.map((side) => (side === null || padding === null ? null : Math.max(0, side - 2 * padding)));
    }
    (Array.isArray(node.children) ? node.children : []).forEach((kid, childIndex) => visit(kid, `${path}/${childIndex}`, isRepeat ? parent : node, inner));
  }
  for (const [path, root] of roots(doc)) visit(root, path, null, panel);
}

/* A line or polygon outside a shapes group scales its `points` into its own box, which is 24 px square when no size is
 * stated, so the drawing is a speck in the corner (#3712). */
function checkPointsSize(doc, problems) {
  function visit(node, path, parent, inShapes) {
    if (!isObj(node)) return;
    if (SHAPES.includes(node.type) && "points" in node && !inShapes) {
      const sized = patched(doc, node, null);
      if (["width", "height"].every((axis) => unsized(doc, node, sized, parent, axis, true))) {
        problems.push(err("line", here(path), `this ${node.type} has \`points\` and no width or height`,
          "its points scale into its own box, then 24 px square: a speck in the corner",
          'Give it width "fill" and height "fill", or a size in mm',
          { fixLater: ["width", "height"].map((axis) => ({ op: "add", property: [axis], value: "fill" })) }));
      }
    }
    const isRepeat = nodeRepeatCount(node) !== null;
    (node.children || []).forEach((child, i) => visit(child, `${path}/${i}`, isRepeat ? parent : node, inShapes || node.type === "shapes"));
  }
  for (const [path, root] of roots(doc)) visit(root, path, null, false);
}

// --- expressions, each where it sits (UI-41/UI-43/UI-44/UI-50/UI-51) --------

/* A bound `height`/`rotate`/`hidden`/`disabled`/`checked`: no per-frame or resize trigger. */
export function checkHExprOne(path, h, problems, inRepeat = false, prop = "height", property = [prop], where = undefined, names = null, state = null) {
  exprFindings(h.expr, here(path, where ? { where, property } : { property }), problems);
  const refused = unboundRuleNames(h.expr, names ?? new Set(inRepeat ? EXPR_CONTEXTS.bound.repeat : []));
  for (const [name, token] of byName(refused)) {
    const [why, fix] = heldWord(name, state, "the value would freeze until the next state change", `Remove '${name}', or move it where it is updated`);
    problems.push(err("schema", here(path, { property, token }), `the \`${prop}\` expression reads '${name}', which never changes here`,
      why, fix));
  }
}

/* A `%` in a bound size is of the parent's content box, read as its own part:
 * inside a function it would not scale with that box. */
function checkSizePct(path, prop, src, problems) {
  const calls = [];
  let call = false;
  for (const t of lexExpr(src)) {
    const text = src.slice(t.at, t.end);
    if (t.type === "call") call = true;
    else if (text === "(") { calls.push(call); call = false; }
    else if (text === ")") calls.pop();
    else if (t.type === "number" && text.endsWith("%") && calls.includes(true)) {
      problems.push(err("schema", here(path, { property: [prop], token: { at: t.at, end: t.end } }),
        `\`${text}\` is inside a function in a \`${prop}\` expression`, "a percentage there does not follow the parent's size", `Keep the \`${text}\` outside the function`, { ref: "UI-55" }));
    }
  }
}

/* A `%` or `mm` on a number where the key is already percent of its box: the panel reads it as another number. A shape's
 * `at` reads its group's `w` and `h` in pixels, so a length in mm is one more of them there. */
function checkNoUnits(site, problems) {
  const key = site.suffix.slice(1);
  const refused = site.kind === "at" && site.scope.inShapes ? /%$/ : /(%|mm)$/;
  for (const token of lexExpr(site.src)) {
    const text = site.src.slice(token.at, token.end);
    if (token.type === "number" && refused.test(text)) {
      problems.push(err("unit", here(site.path, { where: site.path + site.suffix, property: site.property, token: { at: token.at, end: token.end } }),
        `\`${text}\` in the \`${key}\` expression`, "a bare number there is already percent of the box, so the panel reads the suffix as another number",
        "Write the position as a bare number of percent of the box", { ref: "UI-139" }));
    }
  }
}

/* A points coordinate: desugared units; `progress` only in a `repeat` block, bound by its `period`. */
function checkPointsExpr(site, problems, state) {
  const loc = here(site.path, { where: site.path + site.suffix, property: site.property });
  exprFindings(site.src, loc, problems, true);
  if (scanExpr(site.src, true).error) return;
  for (const [name, token] of unboundRuleNames(site.src, site.names)) {
    const [why, fix] = heldWord(name, state, "it is always 0 here", `Move it into a repeat block with a \`period\`, or remove '${name}'`);
    problems.push(err("schema", { ...loc, token }, `this point reads '${name}' outside a repeat block with a \`period\``,
      why, fix));
  }
  const progress = readNames(site.src, (n) => n === "progress").get("progress");
  if (progress && site.names.has("progress") && !site.node.points[site.property[1]].repeat.period) {
    problems.push(err("schema", { ...loc, token: progress }, "this point reads 'progress' and its repeat block has no `period`",
      "progress stays 0, so nothing moves", "Give the repeat block a `period` in ms"));
  }
}

/* A `set` value, read once at the tap: state, and in a repeat its instance's `i`, `total` and `binding` names. */
function checkSetExpr(site, problems, state) {
  const loc = here(site.path, { where: site.path + site.suffix, property: site.property });
  exprFindings(site.src, loc, problems);
  for (const [name, token] of byName(unboundRuleNames(site.src, site.names))) {
    const [why, fix] = heldWord(name, state, "it reads state, and a repeat's `i`, `total` and `binding` names", `Remove '${name}' from the expression`);
    problems.push(err("schema", { ...loc, token }, `this \`set\` reads '${name}', which has no value at the ${site.path === "on" ? "swipe" : "tap"}`,
      why, fix));
  }
}

export function checkExprs(doc, problems, state = null) {
  for (const site of swipeSetExprs(doc)) checkSetExpr(site, problems, state);
  for (const site of docExprs(doc)) {
    if (site.kind === "set") {
      checkSetExpr(site, problems, state);
      continue;
    }
    const prop = site.property[0];
    if (site.kind === "bound") {
      checkHExprOne(site.path, { expr: site.src }, problems, site.scope.inRepeat, prop, site.property, prop === "text" ? site.path + site.suffix : undefined, site.names, state);
    } else if (site.kind === "at") {
      checkHExprOne(site.path, { expr: site.src }, problems, site.scope.inRepeat, site.suffix.slice(1), site.property,
        site.path + site.suffix, site.names, state);
    }
    if (EXPR_CONTEXTS[site.kind].units === false) checkNoUnits(site, problems);
    if (site.kind === "bound" && (prop === "width" || prop === "height")) checkSizePct(site.path, prop, site.src, problems);
    if (/\btransition\s*\(/.test(site.src) && (site.points || site.scope.inShapes || site.scope.inEach || site.node.type === "shapes" || (site.scope.inRepeat && prop === "value"))) {
      problems.push(warn("transition-jumps", here(site.path, { property: site.property }), "this glide jumps to each new value",
        "no ease slot is kept for a line's point, a group, a list row or a plain repeat's value",
        "Read it outside them, or in a component"));
    }
    if (site.points) checkPointsExpr(site, problems, state);
  }
  /* A class's `while` conditions read state as a node's do. */
  for (const [name, st] of Object.entries(isObj(doc.classes) ? doc.classes : {})) {
    (Array.isArray(st?.while) ? st.while : []).forEach((en, i) => {
      if (isObj(en) && typeof en.expr === "string") {
        checkHExprOne(`classes/${name}`, { expr: en.expr }, problems, false, "while", ["while", i], `style '${name}'.while[${i}]`, null, state);
      }
    });
  }
}

// --- lines --------------------------------------------------------------

const SHAPES = ["line", "polygon", "path"];
const LINE_SHAPES = ["points", "needle", "ticks"];

function checkLineShapes(doc, problems) {
  for (const [path, n] of walkDoc(doc)) {
    if (n.type !== "line") continue;
    const stated = LINE_SHAPES.filter((k) => k in n);
    if (stated.length > 1) {
      const [winner, ...losers] = stated;
      const named = stated.length === 2
        ? `both \`${stated[0]}\` and \`${stated[1]}\``
        : `${stated.slice(0, -1).map((k) => `\`${k}\``).join(", ")} and \`${stated[stated.length - 1]}\``;
      const verb = losers.length === 1 ? "is" : "are";
      const losersNamed = losers.map((k) => `\`${k}\``).join(" and ");
      problems.push(err("line", here(path), `this line has ${named}`, `only \`${winner}\` is drawn; ${losersNamed} ${verb} dropped`,
        `Move ${losersNamed} to a second line with the same size and \`at\``));
    }
  }
}

/* `trend` reads its own `min`/`max`, beside `value`, not the value binding's - unlike `needle` and
 * `arc`, which read a bound range off the binding itself (resolve_bound_range(), lumilang_build.inc). A
 * document that puts them on the binding gets the trend's 0..100 default and a flat trace. */
function checkTrendValueRange(doc, problems) {
  for (const [path, n] of walkDoc(doc)) {
    if (n.type !== "line" || !isObj(n.trend) || !isObj(n.trend.value)) continue;
    const found = ["min", "max"].filter((k) => k in n.trend.value);
    if (!found.length) continue;
    const named = found.length === 2 ? "`min` and `max`" : `\`${found[0]}\``;
    problems.push(warn("trend-range", here(path, { property: ["trend", "value"] }),
      `this trend's value binding has ${named}`,
      "`trend` reads its own `min`/`max`, so the trace stays flat at its default range",
      `Move ${named} onto \`trend\` itself, beside \`value\``));
  }
}

function checkLineStyleRefs(doc, problems) {
  const lineClasses = new Set();
  for (const [, n] of walkDoc(doc)) {
    if (![...SHAPES, "path", "arc", "cuboid", "prism", "extrusion", "face", "polyline"].includes(n.type)) continue;   // what paints `fill-color` or `stroke-color`
    styleNames(n.class).forEach((x) => lineClasses.add(x));
    for (const patch of Object.values(n.when || {})) {
      if (patch && typeof patch === "object") styleNames(patch.class).forEach((x) => lineClasses.add(x));
    }
  }
  for (const [name, body] of Object.entries(doc.classes || {})) {
    const keys = LINE_KEYS.filter((k) => k in body && !(k === "fill-color" && "fill-pattern" in body));   /* a pattern's ink is a box's */
    if (keys.length && !lineClasses.has(name)) {
      problems.push(styleFinding(info, "line", name, `sets ${keys.join(", ")}, and no line or polygon uses it`,
        "those properties do nothing", "Delete them, or use the class on a line"));
    }
  }
}

const LUMILANG_POINTS_MAX_EXPANDED = 256;
/** lumilang_shadow_math.h's SHADOW_POINTS_MAX: a polygon past it casts no shadow. */
const SHADOW_POINTS_MAX = 16;

function linePtItemCount(item) {
  if (Object.keys(positionCoords(item)).length) return 1;
  if (item && typeof item === "object" && item.repeat && typeof item.repeat === "object") {
    const count = item.repeat.count ?? 1;
    return (Number.isInteger(count) && count >= 1) ? count : 1;
  }
  return 0;
}

function lineStyleHas(doc, n, key) {
  const styles = doc.classes || {};
  const names = nodeStyleNames(n);
  return [...names].some((nm) => styles[nm] && typeof styles[nm] === "object" && key in styles[nm]);
}

// schemacheck.js checks a node's own properties only; $defs/position, restated.
function checkPositionShape(path, i, item, problems) {
  const c = positionCoords(item);
  const cart = "x" in c && "y" in c, polar = "radius" in c && "angle" in c;
  if (!Array.isArray(item) && cart === polar) {
    problems.push(err("schema", here(path, { where: `${path}.points[${i}]`, property: ["points", i] }),
      "this point is neither {x, y} nor {radius, angle}", "the document is refused", "Give it x and y, or radius and angle"));
  } else if (typeof c.radius === "number" && !(c.radius >= 0 && c.radius <= 50)) {
    problems.push(err("schema", here(path, { where: `${path}.points[${i}].radius`, property: ["points", i, "radius"] }),
      `the radius ${c.radius} is outside 0 to 50`, "the document is refused", "Use a radius from 0 to 50 (percent of the box)"));
  }
}

function checkLinePoints(doc, problems) {
  for (const [path, n] of walkDoc(doc)) {
    if (!SHAPES.includes(n.type)) continue;
    const pts = n.points;
    if (!Array.isArray(pts)) continue;
    let total = 0;
    pts.forEach((item, i) => {
      total += linePtItemCount(item);
      if (Object.keys(positionCoords(item)).length) checkPositionShape(path, i, item, problems);
    });
    const least = n.type === "polygon" ? 3 : 2;
    if (total < least) {
      problems.push(err("schema", here(path), `this ${n.type} has ${total} ${total === 1 ? "point" : "points"}`, `it needs at least ${least} to draw`, `Give it ${least} points or more`));
    }
    if (total > LUMILANG_POINTS_MAX_EXPANDED) {
      problems.push(err("budget", here(path), `this shape has ${total} points, past the panel's ${LUMILANG_POINTS_MAX_EXPANDED}`, "the document is refused",
        `Use ${LUMILANG_POINTS_MAX_EXPANDED} points or fewer, or split it into shapes`));
    }
    if (n.type === "line" && lineStyleHas(doc, n, "fill-color")) {
      problems.push(warn("line", here(path), "this line gets a `fill-color`", "a line is an open stroke and never fills", "Make it a polygon to fill it", { ref: "UI-50" }));
    }
  }
}

/* The key that paints what a `fill-color` on `kind` meant: a polygon's own, a label's text as in SVG, an arc's lit part, else the background. */
const fillKeyFor = (kind) => ({ polygon: "fill-color", line: "stroke-color", label: "color", arc: "arc-color", scale: "scale-color" })[kind] ?? "background-color";

/* The kinds that draw nothing of a `fill-color` but a `fill-pattern`'s marks (lumilang/SPEC.md section 5). */
const UNFILLED = new Set(["box", "row", "col", "label", "button", "bar", "slider", "toggle", "arc", "scale", "input"]);

/* A `fill-color` where it is the only paint asked for, on a kind that draws nothing of it. A class shared with polygons sets both. */
function checkFillColor(doc, problems) {
  for (const [path, n] of walkDoc(doc)) {
    if (!UNFILLED.has(n.type)) continue;
    const target = fillKeyFor(n.type), own = isObj(n.style) ? n.style : {};
    const has = (key) => key in own || lineStyleHas(doc, n, key);
    const part = n.type === "bar" || n.type === "slider";
    if (!has("fill-color") || has("fill-pattern") || (!part && has(target))) continue;
    if (part) {   // with a `background-color` beside it, it means the filled part, which no key colours
      problems.push(warn("paint", here(path), `this ${n.type} gets a \`fill-color\``, "its filled part is always the theme's accent",
        n.type === "bar" ? "Remove it, or draw the bar as a box in a box whose width follows the value" : "Remove it, or set the theme's `accent`"));
      continue;
    }
    problems.push(warn("paint", here(path), `this ${n.type} gets a \`fill-color\``, "only a polygon or fill-pattern marks read it", `Write \`${target}\` instead`));
  }
}

//
function checkShapeSize(doc, problems) {
  for (const [path, n] of walkDoc(doc)) {
    if (!SHAPES.includes(n.type)) continue;
    for (const axis of ["width", "height"]) {
      if (n[axis] === "hug") {
        problems.push(err("schema", here(path), `this ${n.type} has \`${axis}: "hug"\``, "a shape has no content to size to", `Give \`${axis}\` a length, a percentage or "fill"`));
      }
    }
  }
}

/* Decimals in a position: two at most, and a plain number says what `{"expr": "13.5"}` would. */
const PLAIN_NUMBER = /^\s*(\d+(?:\.\d+)?)\s*$/;
const decimals = (v) => { const m = /\.(\d+)(?:e|$)/i.exec(String(v)); return m ? m[1].length : 0; };

function checkCoordNumbers(doc, problems) {
  for (const [path, n] of walkDoc(doc)) {
    const items = [];
    if ("at" in n) items.push(["at", n.at]);
    if (Array.isArray(n.points) && SHAPES.includes(n.type)) n.points.forEach((p, i) => items.push([`points[${i}]`, p]));
    for (const [where, item] of items) {
      const head = where === "at" ? ["at"] : ["points", Number(/\d+/.exec(where)[0])];
      for (const [name, c] of Object.entries(positionCoords(item))) {
        const seg = Array.isArray(item) ? ["x", "y"].indexOf(name) : name;
        const loc = here(path, { where: `${path}.${where}.${seg}`, property: [...head, seg] });
        if (typeof c === "number" && !Number.isFinite(c)) {
          problems.push(err("schema", loc, `${c} is not a finite number`, "the document is refused", "Write a plain number"));
        } else if (typeof c === "number" && name !== "angle" && decimals(c) > 2) {
          problems.push(err("schema", loc, `${c} has more than two decimals`, "the panel draws whole pixels, so the rest is lost", `Round it to ${Number(c.toFixed(2))}`, { fixLater: { op: "replace", property: [...head, seg], value: Number(c.toFixed(2)), safe: true } }));
        } else if (c && typeof c === "object" && typeof c.expr === "string" && Object.keys(c).length === 1) {
          const m = PLAIN_NUMBER.exec(c.expr), v = m && Number(m[1]);
          const top = name === "radius" ? 50 : name === "angle" ? Infinity : 100;
          if (m && v <= top && decimals(m[1]) <= 2) {
            problems.push(info("expr", loc, `\`{${m[1]}}\` is a constant`, "a value in braces costs memory a number does not", `Write ${m[1]}`));
          }
        }
      }
    }
  }
}

/* A `path`'s commands, as the panel's reader takes them (lumilang_path.inc): absolute M, L, C and Z, numbers the format's
 * decimals (no exponent, at most nine decimals, within int32 unscaled), spaces or commas between; pairs after an M are lines. `{commands, contours, points}` or `{error, at}`. */
export const PATH_COMMANDS_MAX = 255;
const PATH_ARGS = { M: 2, L: 2, C: 6, Z: 0 };
export function parsePathData(d) {
  const number = /[-+]?(?:\d+(?:\.\d*)?|\.\d+)/y, points = [];
  let at = 0, commands = 0, contours = 0, letter = null;
  const skip = () => { while (at < d.length && /[\s,]/.test(d[at])) at++; };
  for (skip(); at < d.length; skip()) {
    if (/[A-Za-z]/.test(d[at])) {
      letter = d[at];
      if (!(letter in PATH_ARGS)) return { error: `the command '${letter}' is not one the panel reads`, at };
      if (letter !== "M" && !contours) return { error: `'${letter}' comes before any M`, at };
      at++;
      if (letter === "M") contours++;
      if (letter === "Z") { commands++; letter = null; continue; }
    } else if (letter === null) return { error: "a number stands where a command letter belongs", at };
    for (let k = 0; k < PATH_ARGS[letter]; k++) {
      skip();
      number.lastIndex = at;
      const m = number.exec(d);
      if (!m) return { error: `'${letter}' needs ${PATH_ARGS[letter]} numbers`, at };
      const digits = m[0].replace(/^[-+]/, ""), fraction = digits.split(".")[1] ?? "";
      if (fraction.length > 9 || Number(digits.replace(".", "")) > 2147483647) return { error: "a number has more than nine decimals or ten digits", at };
      points.push(Number(m[0]));   /* x, y alternate */
      at = number.lastIndex;
      if (/[eE]/.test(d[at] ?? "")) return { error: "a number has an exponent", at };
    }
    commands++;
    if (letter === "M") letter = "L";
  }
  if (!contours) return { error: "it holds no M", at: 0 };
  return { commands, contours, points };
}

/* A `path`: its `d` read as the panel reads it, its command budget, and `view` a rectangle its points stay near. */
function checkPaths(doc, problems) {
  for (const [path, n] of walkDoc(doc)) {
    if (n.type !== "path" || typeof n.d !== "string") continue;
    const where = here(path, { property: ["d"] });
    const read = parsePathData(n.d);
    if (read.error) {
      problems.push(err("path-data", where, `this path's d: ${read.error} (at character ${read.at})`, "the panel draws nothing of it",
        "Write absolute M, L, C and Z only; lumilang-icons converts any SVG path"));
      continue;
    }
    if (read.commands > PATH_COMMANDS_MAX) {
      problems.push(err("budget", where, `this path has ${read.commands} commands, past the panel's ${PATH_COMMANDS_MAX}`, "the document is refused",
        `Split it into paths of ${PATH_COMMANDS_MAX} commands or fewer`));
    }
    const view = Array.isArray(n.view) && n.view.length === 4 ? n.view : [0, 0, 100, 100];
    if (!(view[2] > 0 && view[3] > 0)) {
      problems.push(err("schema", here(path, { property: ["view"] }), `this path's view is ${view[2]} by ${view[3]}`, "it shows nothing",
        "Give view a positive width and height: [x, y, width, height]"));
      continue;
    }
    const far = read.points.findIndex((v, i) => { const t = (v - view[i % 2]) / view[2 + (i % 2)]; return t < -4 || t >= 4; });
    if (far >= 0) {
      problems.push(err("path-data", where, `this path's point ${read.points[far]} lies over four views from its view`, "the panel draws nothing of it",
        "Keep the points within the view, or widen view"));
    }
  }
}

export function checkLine(doc, problems) {
  checkPaths(doc, problems);
  checkShapeSize(doc, problems);
  checkLineShapes(doc, problems);
  checkTrendValueRange(doc, problems);
  checkLineStyleRefs(doc, problems);
  checkLinePoints(doc, problems);
  checkFillColor(doc, problems);
  checkCoordNumbers(doc, problems);
}

// --- gradients --------------------------------------------------------------

export function checkGrad(doc, problems) {
  const fillClasses = classesOf(doc, "bar", "slider");
  for (const [name, body] of Object.entries(doc.classes || {})) {
    if ("gradient-direction" in body && !("gradient-to" in body)) {
      problems.push(styleFinding(warn, "gradient", name, "sets `gradient-direction` and no `gradient-to`", "with no far colour, no gradient is drawn", "Add `gradient-to`"));
    }
    if ("gradient-to" in body && !("background-color" in body) && !fillClasses.has(name)) {
      problems.push(styleFinding(warn, "gradient", name, "sets `gradient-to` and no `background-color`", "the gradient has no near colour to start from", "Add `background-color`"));
    }
  }
}

// --- procedural fill (UI-134) ---------------------------------------------------

const PATTERN_PARAMS = ["fill-level", "fill-pitch", "fill-angle", "fill-jitter", "fill-alpha", "fill-count"];
const FILL_KEYS = ["gradient-shape", "gradient-via", "gradient-via-at", "fill-dither", "fill-grain", "fill-seed", "fill-pattern", "fill-glow", "fill-blur", ...PATTERN_PARAMS];

/* A class's keys read together: its own, then each size class's patch over them. */
function paintViews(body) {
  const views = [["", body]];
  for (const [cond, patch] of Object.entries(body.when || {})) {
    if (patch && typeof patch === "object") views.push([` when ${cond}`, { ...body, ...patch }]);
  }
  return views;
}

function checkFillKeys(name, where, v, problems) {
  const say = (what, why, fix) => problems.push(styleFinding(warn, "fill", name, `${what}${where}`, why, fix));
  const ramp = "gradient-to" in v;
  const shaped = v["gradient-shape"] === "radial" || v["gradient-shape"] === "conic";
  if (("gradient-via" in v || shaped) && !ramp) {   /* fill-dither alone may switch another class's ramp */
    const key = "gradient-via" in v ? "gradient-via" : "gradient-shape";
    say(`sets \`${key}\` and no \`gradient-to\``, "a ramp with one end draws flat", "Add `gradient-to`");
  }
  if ("gradient-via-at" in v && !("gradient-via" in v)) {
    say("sets `gradient-via-at` and no `gradient-via`", "the stop it places does not exist", "Add `gradient-via`");
  }
  if ("fill-seed" in v && !v["fill-grain"] && !("fill-pattern" in v)) say("sets `fill-seed` and no `fill-grain`", "nothing is grained, so the seed is unused", "Add `fill-grain`");
  const absent = PATTERN_PARAMS.filter((k) => k in v);
  if (absent.length && !("fill-pattern" in v)) {
    say(`sets \`${absent[0]}\` and no \`fill-pattern\``, "there are no marks to size", "Add `fill-pattern`");
  } else if ("fill-angle" in v && !["lines", "grid", "streaks"].includes(v["fill-pattern"])) {
    say(`sets \`fill-angle\` on \`${v["fill-pattern"]}\``, "only lines, grid and streaks have a direction", "Remove `fill-angle`");
  }
  if ("fill-blur" in v && !("fill-pattern" in v)) say("sets `fill-blur` and no `fill-pattern`", "there is no mark edge to soften, so it blurs nothing", "Remove `fill-blur`; for soft light use `fill-glow`");
  if (v["fill-glow-at"] === 50 && v["fill-glow"]) say("sets `fill-glow-at` at its default, 50", "the light is brightest at its centre already", "Remove `fill-glow-at`");
  if (FILL_KEYS.some((k) => k in v) && !("background-color" in v) && !ramp) {   /* a ramp with no near colour is checkGrad's */
    say("paints a fill and sets no `background-color`", "the fill has no near colour to start from", "Add `background-color`");
  }
}

export function checkPaint(doc, problems) {
  for (const [name, body] of Object.entries(doc.classes || {})) {
    const paints = (o) => o && (FILL_KEYS.some((k) => k in o) || "fill-glow-at" in o);
    if (!paints(body) && !Object.values(body.when || {}).some(paints)) continue;
    for (const [where, view] of paintViews(body)) checkFillKeys(name, where, view, problems);
  }
  for (const [path, n] of walkDoc(doc)) {   /* a focus may sit in a class of its own beside the light's */
    const bodies = [...nodeStyleNames(n)].map((name) => (doc.classes || {})[name]).filter(isObj);
    if (!bodies.some((b) => states(b, "fill-glow-at", (v) => v !== undefined)) || bodies.some((b) => states(b, "fill-glow", (v) => !!v))) continue;
    problems.push(warn("fill", here(path, { property: ["class"] }), "this node's classes set `fill-glow-at` and no `fill-glow`", "there is no light to place",
      "Add `fill-glow`, or remove `fill-glow-at`", { ref: "UI-134" }));
  }
}

// --- shadow and glow (UI-137) -------------------------------------------------

/* The shadow keys a node's own style and its classes state together, a later one over an earlier. */
function shadowView(doc, n) {
  const view = {};
  const styles = doc.classes || {};
  for (const body of [...[...nodeStyleNames(n)].map((name) => styles[name]), n.style]) {
    if (body && typeof body === "object") for (const key of SHADOW_KEYS) if (key in body) view[key] = body[key];
    if (body && Object.values(body.when || {}).some((patch) => patch && "shadow-opacity" in patch)) view.patched_opacity = true;
  }
  return view;
}

/* Whether a closed outline of literal points turns the same way at every corner. */
function convexLiteral(points) {
  if (!points.every((p) => Array.isArray(p) && p.length === 2 && p.every(Number.isFinite))) return true;
  let sign = 0;
  for (let at = 0; at < points.length; at++) {
    const [ax, ay] = points[at], [bx, by] = points[(at + 1) % points.length], [cx, cy] = points[(at + 2) % points.length];
    const turn = (bx - ax) * (cy - by) - (by - ay) * (cx - bx);
    if (turn) { if (sign && Math.sign(turn) !== sign) return false; sign = Math.sign(turn); }
  }
  return true;
}

/** A shadow only where the engine draws one, and every form it leaves out named. */
export function checkShadow(doc, problems) {
  const classes = doc.classes || {};
  for (const [path, n] of walkDoc(doc)) {
    if (!nodeOrClassStates(n, classes, hasShadow)) continue;
    const at = here(path);
    const view = shadowView(doc, n);
    if (n.type === "line" || n.type === "polygon") {
      const total = Array.isArray(n.points) ? n.points.reduce((sum, item) => sum + linePtItemCount(item), 0) : 0;
      if (n.type === "line" && "ticks" in n) {
        problems.push(err("shadow", at, "this line draws `ticks` and states a shadow", "the marks are many strokes and cast none, so the document is refused", "Draw each mark as its own line with a shadow, or drop the shadow"));
      } else if (n.type === "line" && "points" in n && total > 2) {
        problems.push(err("shadow", at, `this line of ${total} points states a shadow`, "only a line of two points has one (its capsule), so the document is refused", "Cast it from a polygon, or from two-point lines"));
      } else if (n.type === "polygon" && total > SHADOW_POINTS_MAX) {
        problems.push(err("shadow", at, `this polygon of ${total} points states a shadow`, `a polygon casts one from ${SHADOW_POINTS_MAX} points at most, so the document is refused`, `Cast it from a polygon of ${SHADOW_POINTS_MAX} points or fewer under this one`));
      } else if (n.type === "polygon" && Array.isArray(n.points) && !convexLiteral(n.points)) {
        problems.push(info("shadow", at, "this polygon is not convex", "its shadow follows the convex hull of its points", "Split it into convex polygons to shadow each"));
      }
    }
    if (view["shadow-opacity"] === 0 && !view.patched_opacity) {
      problems.push(info("shadow", at, "this shadow has `shadow-opacity` 0", "it draws nothing, and its node is still charged the shadow's pool bytes", "Remove the shadow keys, or give it an opacity"));
    }
    if (["label", "arc", "image", "scale"].includes(n.type)) {
      const what = n.type === "label" ? "the box the text sits in, not its glyphs" : `its box's rounded rectangle, not the ${n.type}'s own outline`;
      problems.push(info("shadow", at, `this ${n.type} states a shadow`, `the shadow is ${what}`, "Put the shadow on a box of the shape you want round it"));
    }
  }
}

/* A key as a device in `set` reads it (SPEC.md "Which value wins"): the node's patch, the node, then each class last to first. */
function cascadeKey(doc, node, key, set) {
  const active = DEVICE_CLASSES.filter((cls) => set.includes(cls)).reverse();
  const answer = (body) => {
    for (const cls of active) if (isObj(body.when?.[cls]) && key in body.when[cls]) return body.when[cls][key];
    return body[key];
  };
  const own = answer(node);
  if (own !== undefined) return own;
  const styles = doc.classes || {};
  for (const name of styleNames(node.class).reverse()) {
    const value = isObj(styles[name]) ? answer(styles[name]) : undefined;
    if (value !== undefined) return value;
  }
  return undefined;
}

/* A box length in px: a number, or a `%` of `whole`; null for mm, fill, hug or a binding. */
function lengthPx(value, whole) {
  if (Number.isFinite(value)) return value;
  const percent = pct(value);
  return percent !== null && whole !== null ? (percent / 10000) * whole : null;
}

/* A child's centre as percent of its box's content: [x, y] or {radius, angle}; null for a bound one. */
function centrePercent(at) {
  const coords = positionCoords(at);
  if ([coords.x, coords.y].every(Number.isFinite)) return [coords.x, coords.y];
  if (![coords.radius, coords.angle].every(Number.isFinite)) return null;
  const turn = (coords.angle * Math.PI) / 180;
  return [50 + coords.radius * Math.cos(turn), 50 + coords.radius * Math.sin(turn)];
}

/* How far, in px, the shadow of `child` in `box` passes each edge of the box, for one device class set; null where it cannot tell. */
function shadowOvershoot(doc, child, box, set) {
  const read = (node, key) => cascadeKey(doc, node, key, set);
  if (read(box, "type") !== "box" || read(child, "hidden") === true || read(child, "shadow-opacity") === 0) return null;
  const padding = read(box, "padding") ?? 0, boxWidth = read(box, "width"), boxHeight = read(box, "height");
  if (![padding, boxWidth, boxHeight].every(Number.isFinite)) return null;
  const contentWidth = boxWidth - 2 * padding, contentHeight = boxHeight - 2 * padding;
  const centre = centrePercent(read(child, "at"));
  const width = lengthPx(read(child, "width"), contentWidth), height = lengthPx(read(child, "height"), contentHeight);
  if (!centre || width === null || height === null) return null;
  const number = (key) => (Number.isFinite(read(child, key)) ? read(child, key) : 0);
  const grow = Math.max(number("shadow-spread"), 0) + number("shadow-blur");
  const left = padding + (centre[0] / 100) * contentWidth - width / 2 - grow + number("shadow-x");
  const top = padding + (centre[1] / 100) * contentHeight - height / 2 - grow + number("shadow-y");
  return { left: -left, top: -top, right: left + width + 2 * grow - boxWidth, bottom: top + height + 2 * grow - boxHeight };
}

/* The panels a set of CLASS_SETS keys covers, by size class; `round` only where the rectangular panel differs. */
function panelsNamed(keys) {
  if (keys.size === CLASS_SETS.length) return "every panel";
  const named = [...keys].map((key) => {
    const classes = key.split(" "), rectangular = classes.filter((cls) => cls !== "round").join(" ");
    const size = classes.filter((cls) => ["compact", "regular", "wide"].includes(cls)).join(" ");
    return classes.includes("round") && !keys.has(rectangular) ? `round ${size}` : size;
  });
  return `${[...new Set(named)].sort().join(", ").replace(/, ([^,]*)$/, " and $1")} panels`;
}

/** A shadow or glow past the box its parent clips it to ends in a straight line: said, with the edge, the px and the classes. */
export function checkShadowClip(doc, problems) {
  const visit = (node, path, parent, depth) => {
    if (!isObj(node)) return;
    const isRepeat = nodeRepeatCount(node) !== null;
    if (depth > 1 && !isRepeat && nodeOrClassStates(node, doc.classes || {}, hasShadow) && "at" in node) {
      const worst = new Map();
      for (const set of CLASS_SETS) {
        const overshoot = shadowOvershoot(doc, node, parent, set);
        for (const [edge, px] of Object.entries(overshoot || {})) {
          if (px < 1) continue;
          const seen = worst.get(edge) || { px: 0, sets: new Set() };
          seen.px = Math.max(seen.px, Math.round(px));
          seen.sets.add(set.join(" "));
          worst.set(edge, seen);
        }
      }
      const [edge, seen] = [...worst].sort((a, b) => b[1].px - a[1].px)[0] || [];
      if (edge) {
        problems.push(warn("shadow", here(path), `this ${node.type}'s shadow reaches ${seen.px} px past its parent box's ${edge} edge on ${panelsNamed(seen.sets)}`,
          "a box clips its children to its box, so the shadow ends in a straight line there",
          "Grow the parent box and pad it by the overshoot, or shrink the shadow", { ref: "UI-189" }));
      }
    }
    (node.children || []).forEach((child, index) => visit(child, `${path}/${index}`, isRepeat ? parent : node, isRepeat ? depth : depth + 1));
  };
  for (const [path, root] of roots(doc)) visit(root, path, null, 0);
}

// --- ease (UI-49) ------------------------------------------------------------

// panel/main/lumilang_prop.inc's LUMILANG_EASE_SLOTS; test_lumilang.py holds the two equal.
export const EASE_SLOTS = 16;
const EASE_PROPS = lumilangSchema.$defs.ease.oneOf[1].properties;

/* schemacheck.js validates a node's own properties, not inside a binding. */
function easeShapeOk(e) {
  if (e === "follow") return true;
  if (typeof e !== "object" || e === null || Array.isArray(e)) return false;
  const tf = EASE_PROPS["timing-function"], d = EASE_PROPS.duration;
  return Object.entries(e).every(([k, v]) => (k === "timing-function" ? tf.enum.includes(v)
    : k === "duration" && Number.isInteger(v) && v >= d.minimum && v <= d.maximum));
}

function eased(v, keys, parent, mult, out) {
  walkCopies(v, keys, parent, mult, (x, k, p, m) => {
    const is = "ease" in x && ("$" in x || "expr" in x) && !("type" in x);
    if (is) out.push([k, p, m, x]);
    return is;
  });
}

function easeSlots(keys, parent, mult) {
  const key = keys[keys.length - 1];
  if (["binding", "at"].includes(keys[keys.length - 2]) || ["width", "height", "rotate"].includes(key)) return mult;
  if (key === "value" && ("type" in parent || keys[keys.length - 2] === "needle")) return 1;
  return null;
}

//
export function checkEase(doc, problems) {
  const found = [];
  let slots = 0;
  for (const [path, root] of roots(doc)) eased(root, [path], {}, 1, found);
  for (const [keys, parent, mult, binding] of found) {
    const at = here(keys.join("/"));
    const key = keys[keys.length - 1];
    const patched = keys.indexOf("when");        // a size class's ease stands in place of the node's own: one slot either way
    const own = patched > 0 && found.some(([other]) => other.join("/") === [...keys.slice(0, patched), ...keys.slice(patched + 2)].join("/"));
    const n = own ? 0 : easeSlots(keys, parent, mult);
    if (!easeShapeOk(binding.ease)) {
      problems.push(err("schema", at, "this `ease` is neither \"follow\" nor {timing-function, duration}", "the document is refused",
        `Write "follow", or a duration up to ${EASE_PROPS.duration.maximum} ms and a timing-function`));
      continue;
    }
    if (n === null) {
      problems.push(err("ease", at, `\`${key}\` has an \`ease\``, "the panel eases only value, width, height, at, rotate and repeat bindings",
        "Remove the `ease`, or move it to one of those", { ref: "UI-49" }));
      continue;
    }
    if (slots <= EASE_SLOTS && slots + n > EASE_SLOTS) {
      problems.push(err("ease", at, `this ease brings the screen to ${slots + n} eased values, past the panel's ${EASE_SLOTS}`,
        "the ones past it jump instead of easing", "Ease fewer values on this screen", { ref: "UI-49" }));
    }
    slots += n;
    if (key === "height" || key === "width") {
      problems.push(warn("ease", at, `\`${key}\` is eased`, "its parent lays out again on every frame of the sweep, which is slow",
        "Ease a `value` or a line's points instead, where the design allows", { ref: "UI-49" }));
    }
  }
}

// --- drag (UI-57) -------------------------------------------------------------

const DRAG_EVENTS = ["drag", "drag-end", "drag-cancel"];
const DRAG_PARTS = ["x", "y", "angle", "radius"];
// panel/main/lumilang_expr.h's LUMIEXPR_NAME_LEN - 1: the longest key local state keeps.
const DRAG_KEY_MAX = 15;
const DRAG_FLAG_NAME = new RegExp(lumilangSchema.$defs.name.pattern);

/* One part's range, step and key, `name` its place in the message. */
function checkPartRange(at, name, p, problems) {
  if (!(p.min < p.max)) problems.push(err("drag", at, `${name} runs from ${p.min} to ${p.max}`, "the range is empty, so the drag cannot move", "Make `min` lower than `max`"));
  if (p.step > p.max - p.min) problems.push(err("drag", at, `${name}'s step ${p.step} is larger than its range`, "the value could never move", `Use a step under ${p.max - p.min}`));
  if (p.set.length > DRAG_KEY_MAX) {
    problems.push(err("drag", at, `${name} writes '${p.set}', longer than ${DRAG_KEY_MAX} characters`, "the panel cannot hold the value locally", `Shorten the key to ${DRAG_KEY_MAX} characters`));
  }
}

/* One drag's parts: a range that runs forwards, a step inside it, one key each. */
function checkDragParts(path, drag, problems) {
  if (("x" in drag || "y" in drag) && ("angle" in drag || "radius" in drag)) {
    problems.push(err("drag", here(path, { property: ["drag"] }), "this drag has both x/y and angle/radius parts", "one finger is read one way only", "Keep x/y or angle/radius"));
  }
  const keys = new Set();
  for (const part of DRAG_PARTS.filter((p) => p in drag)) {
    const p = drag[part];
    const at = here(path, { property: ["drag", part] });
    checkPartRange(at, `drag.${part}`, p, problems);
    if (keys.has(p.set)) problems.push(err("drag", at, `drag.${part} writes '${p.set}', which another part of this drag also writes`, "one value would overwrite the other", "Give each part its own key"));
    keys.add(p.set);
  }
  for (const flag of ["pressed", "past"].filter((f) => typeof drag[f] === "string")) {
    if (!DRAG_FLAG_NAME.test(drag[flag])) {
      problems.push(err("drag", here(path, { property: ["drag", flag] }), `drag.${flag} '${drag[flag]}' is not a state key name`, "the panel cannot hold the flag locally", `Use lower-case words joined by _, up to ${DRAG_KEY_MAX} characters`));
      continue;
    }
    if (keys.has(drag[flag])) problems.push(err("drag", here(path, { property: ["drag", flag] }), `drag.${flag} '${drag[flag]}' is also a part's key`, "the flag and the value would overwrite each other", `Give drag.${flag} its own key`));
  }
  if (drag.pressed !== undefined && drag.pressed === drag.past) problems.push(err("drag", here(path, { property: ["drag", "past"] }), "drag.past and drag.pressed write the same key", "the two flags would overwrite each other", "Give each flag its own key"));
  checkDragRelease(path, drag, problems);
  checkDragZone(path, drag, problems);
  checkDragGesture(path, drag, problems);
}

/* The least interval of `throttle` and `debounce`, the panel's DRAG_CLOCK_FLOOR_MS: SPEC "Change reports". */
const DRAG_CLOCK_FLOOR_MS = 100;

/* A drag's `on.change`: it emits, on one clock, in a form the panel reads, and `on.drag` is not reported beside it; a watched key's motion takes no clock. */
function checkDragChange(path, on, problems) {
  if (!("change" in on)) return;
  const at = (...more) => here(path, { property: ["on", "change", ...more] });
  const change = isObj(on.change) ? on.change : { emit: on.change };
  const watched = "$" in change || "expr" in change;   // a watched key's motion: no action, so no emit and no clock
  if ("drag" in on) problems.push(err("drag", at(), "this drag has on.change and on.drag", "both report the value during the drag", "Keep on.change", { ref: "UI-140" }));
  if (!watched && change.emit === undefined) problems.push(err("drag", at(), "on.change on a drag has no emit", "a drag writes its own keys, and a report is all on.change adds", "Add `emit`", { ref: "UI-140" }));
  for (const key of ["set", "nav"].filter((k) => k in change)) problems.push(err("drag", at(key), `on.change on a drag has \`${key}\``, "only its emit is read", `Remove \`${key}\``, { ref: "UI-140" }));
  if ("throttle" in change && "debounce" in change) problems.push(err("drag", at(), "on.change has both `throttle` and `debounce`", "a value leaves on one clock", "Keep one", { ref: "UI-140" }));
  for (const key of ["throttle", "debounce"].filter((k) => k in change)) {
    const interval = /^(\d{1,6})ms$/.exec(change[key]);
    if (watched) problems.push(err("drag", at(key), `${key} beside a watched key's change`, "a motion has no clock; only an emit reports", `Remove \`${key}\``, { ref: "UI-140" }));
    else if (!interval) problems.push(err("drag", at(key), `${key} ${JSON.stringify(change[key])} is no interval`, "the panel would log it and run at the floor", "Write it as `300ms`", { ref: "UI-140" }));
    else if (Number(interval[1]) < DRAG_CLOCK_FLOOR_MS) problems.push(err("drag", at(key), `${key} ${change[key]} is under the floor of ${DRAG_CLOCK_FLOOR_MS} ms`, "the panel would log it and run at the floor", `Write \`${DRAG_CLOCK_FLOOR_MS}ms\` or more`, { ref: "UI-140" }));
  }
}

/* `rest` and `threshold` inside the part's range, `rest` only where a spring reads it, one threshold a drag. */
function checkDragRelease(path, drag, problems) {
  const parts = DRAG_PARTS.filter((p) => isObj(drag[p]));
  for (const part of parts) {
    const p = drag[part];
    const at = here(path, { property: ["drag", part] });
    if (p.rest !== undefined && drag.release !== "spring") problems.push(err("drag", at, `drag.${part} has a \`rest\` and the drag does not spring back`, "only `release: spring` reads `rest`", "Set `release: spring`, or remove `rest`", { ref: "UI-91" }));
    if (p.rest !== undefined && !(p.rest >= p.min && p.rest <= p.max)) problems.push(err("drag", at, `drag.${part}'s rest ${p.rest} is outside ${p.min} to ${p.max}`, "the spring would leave the range", `Put \`rest\` from ${p.min} to ${p.max}`, { ref: "UI-91" }));
    if (p.threshold !== undefined && !(p.threshold > p.min && p.threshold < p.max)) {
      problems.push(err("drag", at, `drag.${part}'s threshold ${p.threshold} is not inside ${p.min} to ${p.max}`, "no finger can pass it", `Put the threshold between ${p.min} and ${p.max}`, { ref: "UI-91" }));
    }
  }
  if (parts.filter((p) => drag[p].threshold !== undefined).length > 1) problems.push(err("drag", here(path, { property: ["drag"] }), "more than one part of this drag has a threshold", "on.threshold fires once per gesture", "Keep one threshold", { ref: "UI-91" }));
  if (drag.past !== undefined && !parts.some((p) => drag[p].threshold !== undefined)) problems.push(err("drag", here(path, { property: ["drag", "past"] }), "drag.past is set and no part has a threshold", "the flag would never turn on", "Give a part a `threshold`, or remove `past`", { ref: "UI-91" }));
}

/* A length's millimetres, or null for device pixels: two lengths compare only in one unit. */
const mmOf = (v) => (typeof v === "string" ? parseFloat(v) : null);

/* The keys only a circled angle reads, as a knob's drag states them: none of them does anything there. */
const ringKeys = (drag) => [["mode", drag.mode], ["zone.ring", drag.zone?.ring], ...["min-radius", "max-radius"].map((key) => [key, drag[key]]), ...["min-angle", "max-angle", "direction"].map((key) => [key, drag.angle[key]])].filter(([, value]) => value !== undefined).map(([key]) => `\`${key}\``);

/* An angle part is a knob, moved by the finger's height, unless it circles or a radius part is beside it. */
function checkDragGesture(path, drag, problems) {
  if (!isObj(drag.angle)) return;
  const at = here(path, { property: ["drag", "angle"] });
  const { gesture, travel } = drag.angle;
  if (gesture === "vertical" && "radius" in drag) problems.push(err("drag", at, "drag.angle is `gesture: vertical` beside a radius part", "a vertical drag reads the finger's height alone", "Remove `gesture`, or the radius part", { ref: "UI-68" }));
  const circles = gesture !== "vertical" && (gesture === "circle" || "radius" in drag);
  if (circles && travel !== undefined) problems.push(err("drag", at, "drag.angle circles and has `travel`", "a circled value follows the finger's angle, so there is no distance to state", "Remove `travel`", { ref: "UI-68" }));
  const unread = circles ? [] : ringKeys(drag);
  if (unread.length) problems.push(warn("drag", at, `this knob states ${unread.join(", ")}`, "a knob is dragged up and down and reads none of them", "Set `gesture: circle` for an arc slider, or remove them", { ref: "UI-68" }));
}

/* The ring and `travel`: one spelling of the ring, on a polar drag, running outwards; travel of an x, y or radius part only in relative mode, where the engine reads it. */
function checkDragZone(path, drag, problems) {
  const at = here(path, { property: ["drag"] });
  const ring = drag.zone?.ring;
  const polar = "angle" in drag || "radius" in drag;
  if ("min-radius" in drag && drag["min-radius"] >= (drag["max-radius"] ?? 50)) {
    problems.push(err("drag", at, "the drag's min-radius is not below its max-radius", "no finger position falls inside", "Make min-radius smaller than max-radius"));
  }
  if (ring && ("min-radius" in drag || "max-radius" in drag)) {
    problems.push(err("drag", at, "the drag has both zone.ring and min-radius/max-radius", "they set the same ring twice", "Keep zone.ring, in millimetres"));
  }
  if (ring && !polar) problems.push(err("drag", at, "the drag has a zone.ring and no angle or radius part", "only those parts read the ring", "Remove zone.ring, or drag by angle or radius"));
  const [inner, outer] = [ring?.inner, ring?.outer];
  if (inner !== undefined && outer !== undefined && (mmOf(inner) === null) === (mmOf(outer) === null)
      && (mmOf(inner) ?? inner) >= (mmOf(outer) ?? outer)) {
    problems.push(err("drag", at, `the ring's inner edge ${inner} is not inside its outer edge ${outer}`, "the ring is empty", "Make inner smaller than outer"));
  }
  for (const part of DRAG_PARTS.filter((p) => drag[p]?.travel !== undefined)) checkTravel(here(path, { property: ["drag", part] }), `drag.${part}`, drag[part].travel, problems);
  const absoluteMaps = { x: "the node's own width", y: "the node's own height", radius: "the finger's own distance from the centre" };
  for (const part of DRAG_PARTS.filter((p) => p !== "angle" && drag[p]?.travel !== undefined && drag.mode !== "relative")) {
    problems.push(err("drag", here(path, { property: ["drag", part] }), `drag.${part} has \`travel\` and the drag is not relative`, `an absolute drag maps ${absoluteMaps[part]}`, "Set `mode: relative`, or remove `travel`"));
  }
}

/* A travel is read with no state and divides the finger's way, so it is a literal length above 0. */
function checkTravel(at, what, travel, problems) {
  if (typeof travel === "object") problems.push(err("drag", at, `${what}'s \`travel\` is an expression`, "the panel reads a travel with no state, so it would use the default", "Write a length such as `40mm`", { ref: "UI-68" }));
  else if (parseFloat(travel) === 0) problems.push(err("drag", at, `${what}'s \`travel\` is 0`, "no finger movement could set the value", "Write a length above 0, or remove `travel`", { ref: "UI-68" }));
}

/* `bind` is a one-part drag on the control's own axis, so a drag's limits hold it, and it replaces `value`. */
function checkBind(path, n, scope, problems) {
  const at = here(path, { property: ["bind"] });
  if ("value" in n) problems.push(err("bind", at, "this control has both `bind` and `value`", "`bind` already reads the key, so one of them would be ignored", "Keep `bind`, or remove it for a read-only gauge"));
  if ("drag" in n) problems.push(err("bind", at, "this control has both `bind` and `drag`", "one finger drives one drag", "Keep `bind`"));
  for (const e of ["tap", "change"].filter((k) => k in (n.on || {}))) {
    problems.push(err("bind", here(path, { property: ["on", e] }), `this bound control also has on.${e}`, "every press belongs to the bind, so it never fires", `Remove on.${e}: \`bind\` stays on the panel`));
  }
  if (scope.inEach || scope.inRepeat) problems.push(err("bind", at, `this \`bind\` is inside ${scope.inEach ? "an `each` list" : "a repeat"}`, "every copy would write the same key", "Use a component instance per control instead"));
  if (path.startsWith("layers/")) problems.push(err("bind", at, "this `bind` is in a layer", "the panel cannot redraw a layer as the finger moves", "Move the control to the main screen", { ref: "#715" }));
  if ("travel" in n.bind) checkTravel(at, "`bind`", n.bind.travel, problems);
  if (n.type !== "arc") for (const key of ["gesture", "travel"].filter((k) => k in n.bind)) problems.push(err("bind", at, `this slider's \`bind\` has \`${key}\``, "a slider is dragged along its own axis", `Remove \`${key}\``, { ref: "UI-68" }));
  if (n.type === "arc" && "travel" in n.bind && n.bind.gesture !== "vertical") problems.push(err("bind", at, "this arc's `bind` circles and has `travel`", "a circled value follows the finger's angle, so there is no distance to state", "Set `gesture: vertical`, or remove `travel`", { ref: "UI-68" }));
  checkPartRange(at, "bind", { min: 0, max: 100, ...n.bind, set: String(n.bind.$) }, problems);
}

/* A drag's own events are emits; a tap beside it is refused in v1, a change only as the drag's own on.change (UI-140), and so is a hold beside a drag
 * that takes the press as it lands, and any report from one whose value is put back on release or that has no part to report. */
function checkDragEvents(path, n, problems) {
  const on = n.on || {};
  checkDragChange(path, on, problems);
  for (const e of ["tap"].filter((k) => k in on)) {
    problems.push(err("drag", here(path, { property: ["on", e] }), `this drag node also has on.${e}`, "every press belongs to the drag, so it never fires", `Move on.${e} to another node`));
  }
  if (n.drag.start === "press" && "hold" in on) {
    problems.push(err("drag", here(path, { property: ["on", "hold"] }), "this node has on.hold and a drag that starts on press", "the drag takes the press as the finger lands, so a hold never fires", "Remove on.hold, or drop `start: press`"));
  }
  for (const e of DRAG_EVENTS.filter((k) => k in on && !DRAG_PARTS.some((part) => part in n.drag))) {
    problems.push(err("drag", here(path, { property: ["on", e] }), `this drag has on.${e} and no x, y, angle or radius part`, "the panel never sends it", `Remove on.${e}; only an app's Python can read the \`pressed\` key`, { ref: "UI-91" }));
  }
  const local = ["restore", "clear", "spring"].includes(n.drag.release);
  for (const e of [...DRAG_EVENTS, "change"].filter((k) => local && k in on)) {
    problems.push(err("drag", here(path, { property: ["on", e] }), `this drag reports on.${e} and puts its value back on release`, "the reported value would never stick", `Remove on.${e}, or use \`release: keep\``, { ref: "UI-91" }));
  }
  const crossing = DRAG_PARTS.some((p) => n.drag[p]?.threshold !== undefined);
  if (crossing !== ("threshold" in on)) {
    problems.push(crossing
      ? err("drag", here(path, { property: ["drag"] }), "a drag part has a threshold and the node has no on.threshold", "passing it does nothing", "Add on.threshold, or remove the threshold", { ref: "UI-91" })
      : err("drag", here(path, { property: ["on", "threshold"] }), "this node has on.threshold and no drag part has a threshold", "it never fires", "Give a part a `threshold`", { ref: "UI-91" }));
  }
  const act = on.threshold;
  if (isObj(act) && Object.keys(act).some((k) => k !== "emit" && k !== "set")) {
    problems.push(err("drag", here(path, { property: ["on", "threshold"] }), "on.threshold has an action other than emit and set", "the document is refused", "Keep only `emit` and `set`"));
  }
  for (const e of DRAG_EVENTS.filter((k) => k in on)) {
    const act = on[e];
    if (typeof act === "object" && !("emit" in act)) {
      problems.push(err("drag", here(path, { property: ["on", e] }), `on.${e} has ${Object.keys(act)[0]} and no emit`, "a drag event only reports its value", "Use `emit`"));
    } else if (typeof act === "object" && "set" in act) {
      problems.push(err("drag", here(path, { property: ["on", e] }), `on.${e} has a set beside its emit`, "a drag event only reports its value, so the set writes nothing", "Remove `set`; the drag's `pressed` key tells whether a finger is on it, its `release` what the value does at the lift, an axis's `step` what it rounds to"));
    }
  }
}

/* The device's fast-patch table cap (LUMILANG_FAST_ENTRIES); a main-side test holds the two equal.
 * The table is heap, one 12-byte entry per bound property, while the screen is up. */
export const FAST_PATCH_ENTRIES = 256;
const FAST_PATCH_ENTRY_BYTES = 12;
const FAST_PATCH_NOTE = 48;
const SIZE_KEYS = new Set(["width", "height"]);
const NOT_PATCHED = new Set(["type", "id", "children", "class", "when", "drag", "each", "on", "binding", "style", "at", "points"]);
const NESTED_VALUES = ["needle", "motion", "trend"];

/* Whether a value reads state: a `$` key, or an `expr` naming more than i and total. */
function readsState(v) {
  if (Array.isArray(v)) return v.some(readsState);   /* a text list reads state when a part does */
  if (!isObj(v)) return false;
  if (typeof v.$ === "string") return !v.$.startsWith(".");
  return typeof v.expr === "string" && [...exprNames(v.expr)].some((n) => n !== "i" && n !== "total");
}

/* A conditional class: one entry, plus the deeper of the branches the device may take. */
function classEntries(ref) {
  if (Array.isArray(ref)) return ref.reduce((sum, r) => sum + classEntries(r), 0);
  if (!isObj(ref) || !("then" in ref || "else" in ref)) return 0;
  return (readsState(ref) ? 1 : 0) + Math.max(classEntries(ref.then), classEntries(ref.else));
}

/* A line's points take one entry when an expression in them reads state and none animates them. */
function pointsEntries(points) {
  const names = new Set();
  keysRead(points, names);
  return names.has("g.uptime") || names.has("tick") || names.has("progress") || ![...names].some((k) => !isRuleName(k)) ? 0 : 1;
}

/* One node's entries, as the device's build records them. */
function ownPatchEntries(n) {
  const bound = ([k, v]) => !NOT_PATCHED.has(k) && (SIZE_KEYS.has(k) ? isObj(v) && ("$" in v || "expr" in v) : readsState(v));
  let own = Object.entries(n).filter(bound).length;
  if (isObj(n.at) && Object.values(positionCoords(n.at)).some(readsState)) own++;
  if (Array.isArray(n.points)) own += pointsEntries(n.points);
  own += NESTED_VALUES.filter((k) => readsState(n[k]?.value)).length;
  // A button's or an arc's text label is styled by the same classes, and records them again.
  own += classEntries(n.class) * (["button", "arc"].includes(n.type) && "text" in n ? 2 : 1);
  own += Object.values(n.on || {}).filter((a) => isObj(a) && isObj(a.emit) && readsState(a.emit)).length;
  return own;
}

/* A node as a device in `classes` builds it: its `when` patches applied in order. */
function patchedFor(node, classes) {
  let out = node;
  for (const cls of DEVICE_CLASSES.filter((c) => classes.includes(c) && isObj(node.when?.[c]))) out = { ...out, ...node.when[cls] };
  return out;
}

/* The entries a build on a device in `classes` records; a node hidden outright records none.
 * `shapes` holds a `shapes` group's answer for the next class set to ask. */
export function countPatchEntries(node, classes, shapes = new Map()) {
  if (!isObj(node)) return 0;
  const n = patchedFor(node, classes);
  if (n.hidden === true) return 0;
  const kids = Array.isArray(n.children) ? n.children : [];
  const inner = kids.reduce((sum, k) => sum + countPatchEntries(k, classes, shapes), 0);
  const c = nodeRepeatCount(n);
  if (c !== null) return c * inner;
  if (n.type === "shapes") {
    if (!shapes.has(n)) {
      const names = new Set();
      keysRead(n, names);
      shapes.set(n, names.size ? 1 : 0);
    }
    return shapes.get(n);
  }
  return ownPatchEntries(n) + inner;
}

/* Every device a document may meet, as its additive classes: shape, size, orientation. */
const CLASS_SETS = [[], ["round"]].flatMap((shape) => [["compact"], ["regular"], ["regular", "wide"], ["compact", "wide"]]
  .flatMap((size) => [["portrait"], ["landscape"]].map((o) => [...shape, ...size, ...o])));

/* A screen built again on every state change: a look on a state key rides each build instead of a patch. */
function checkRebuiltLooks(doc, problems, why) {
  const watched = (n) => isObj(n.on?.change) && ("$" in n.on.change || "expr" in n.on.change);
  const used = new Set([...walkDoc(doc)].flatMap(([, n]) => styleNames(n.class)));
  const read = ([at]) => !at.startsWith("classes/") || used.has(at.split("/")[1]);   /* a class no node uses is never built */
  const data = [...whileLists(doc)].some((wl) => read(wl) && wl[1].some((en) => isObj(en) && ("$" in en || "expr" in en)))
    || [...walkDoc(doc)].some(([, n]) => watched(n));
  if (!data) return;
  problems.push(info("while", here("root"), `this screen has ${why}, so every state change builds it again`,
    "its state looks carry over smoothly, but each change costs a full build", "Nothing to do unless changes come often; then drop the list or layers", { ref: "UI-66" }));
}

/* The most a build records, every state-hidden node counted as shown. */
export function checkFastPatch(doc, problems) {
  const why = [[...walkDoc(doc)].some(([, n]) => "each" in n) && "an `each` list", (doc.layers || []).length && "`layers`"];
  if (why.some(Boolean)) {
    checkRebuiltLooks(doc, problems, why.filter(Boolean).join(" and "));
    return;
  }
  const shapes = new Map();
  const [classes, n] = CLASS_SETS.map((c) => [c, countPatchEntries(doc.root, c, shapes)]).reduce((a, b) => (b[1] > a[1] ? b : a));
  const where = `this screen has up to ${n} state-bound properties on a ${classes.join(" ")} panel`;
  if (n > FAST_PATCH_ENTRIES) {
    problems.push(warn("budget", here("root"), `${where}, past the panel's ${FAST_PATCH_ENTRIES}`,
      "every state change rebuilds the screen, and a drag shows only on release", "Bind fewer properties, or use repeats and shapes groups", { ref: "UI-57" }));
  } else if (n > FAST_PATCH_NOTE) {
    problems.push(info("budget", here("root"), where, `tracking them takes about ${kbText(n * FAST_PATCH_ENTRY_BYTES)} of memory while it shows`,
      "Nothing to do unless memory is tight", { ref: "UI-57" }));
  }
}

/** The touch floors a document's own numbers break (TOUCH.md 1 and 3), from touch.json; a bare number counts only where `man` gives a dpi. */
export function checkTouch(doc, man, problems) {
  const dpi = man?.panel?.dpi ?? man?.dpi ?? null;
  const faults = touchFaults(doc, dpi);
  for (const { rule, what, why, fix, ref, data, ...place } of faults.slice(0, TOUCH.max_findings)) {
    const loc = place.style !== undefined ? { style: place.style } : here(place.path, { property: place.property });
    problems.push(warn(rule, loc, what, why, fix, { data, ref }));
  }
  const more = faults.length - TOUCH.max_findings;
  if (more > 0) problems.push(info("touch-more", { where: null }, `${more} more touch findings are not listed`, "they have the same cause", "Fix these, then check again"));
}

/* A hit shape needs a press to shape, no grab pad beside it, and pieces the panel will build. */
export function checkHit(doc, problems) {
  for (const [path, n] of walkDoc(doc)) {
    if (!("hit" in n)) continue;
    const at = here(path, { property: ["hit"] });
    const on = n.on || {};
    if (!("tap" in on || "hold" in on || "drag" in n)) {
      problems.push(err("hit", at, "this node has a `hit` shape and takes no press", "there is nothing for the shape to shape", "Add on.tap, on.hold or a drag, or remove `hit`", { ref: "UI-88" }));
    }
    if ("zone" in n || n.drag?.zone) {
      problems.push(err("hit", at, "this node has both a `hit` shape and a touch zone", "the shape is its whole touch area, so the zone means nothing", "Remove the zone, and draw the shape larger instead", { ref: "UI-88" }));
    }
    for (const [what, fix] of hitFaults(n.hit)) problems.push(err("hit", at, what, "the document is refused", fix, { ref: "UI-88" }));
  }
}

/** Every action of the document with its place: `[place, trigger, action]`, a node's `on` triggers and the swipes. */
function* actionsOf(doc) {
  for (const [path, node] of walkDoc(doc)) {
    for (const [trigger, action] of Object.entries(isObj(node.on) ? node.on : {})) yield [here(path, { property: ["on", trigger] }), trigger, action];
  }
  for (const [direction, action] of Object.entries(isObj(doc.on?.swipe) ? doc.on.swipe : {})) yield [here("on", { property: ["swipe", direction] }), `swipe.${direction}`, action];
}

/** A number written as text ("page": "1") equals no number: the page or look a `set` should choose never comes, and
 * nothing says so. The fix is offered, not made: the key may be read as a text elsewhere. Seen where a value is the plain compare `KEY != N`, as a page's `hidden` is; the state's own values are
 * held to their kind by checkBindings. */
const NUMBER_MATCH = /^ *([A-Za-z_.][A-Za-z0-9_.]*) *[=!]= *-?\d+(\.\d+)? *$/;
export function checkQuotedNumbers(doc, problems) {
  const compared = new Set([...docExprs(doc)].map((site) => NUMBER_MATCH.exec(site.src)?.[1]));
  for (const [at, , action] of actionsOf(doc)) {
    for (const [key, v] of Object.entries(isObj(action?.set) ? action.set : {})) {
      if (!compared.has(key) || typeof v !== "string" || !/^-?\d+(\.\d+)?$/.test(v) || String(Number(v)) !== v) continue;   // "007" is a text on purpose
      const property = [...at.property, "set", key];
      problems.push(warn("quoted-number", { ...at, property }, `'${key}' is set to the text "${v}" and compared with a number`,
        "a text never equals a number, so the comparison never matches", `Write ${Number(v)} without quotes`,
        { ref: "UI-142", fixLater: { op: "replace", property, value: Number(v) } }));
    }
  }
}

/** One action writes at most SET_KEYS_MAX keys; the panel logs and drops the rest. */
export function checkSetLimits(doc, problems) {
  for (const [at, trigger, action] of actionsOf(doc)) {
    const keys = isObj(action?.set) ? Object.keys(action.set) : [];
    if (keys.length > SET_KEYS_MAX) {
      problems.push(err("set-limit", { ...at, property: [...at.property, "set"] }, `this ${trigger} \`set\` writes ${keys.length} keys`,
        `the panel keeps ${SET_KEYS_MAX} and drops the rest`, `Keep ${SET_KEYS_MAX} keys or fewer in one action`));
    }
  }
}

/** A document that emits the system's way out (`home`, `exit` or `quit` alone or under a system prefix) draws the way out the system already draws; a system document may. */
export function checkSystemVerbs(doc, man, problems) {
  if (man?.kind != null && man.kind !== "app") return;
  for (const [at, trigger, action] of actionsOf(doc)) {
    if (trigger.startsWith("swipe.")) continue;   // a swipe's own rule says it
    const verb = typeof action === "string" ? action : typeof action?.emit === "string" ? action.emit : null;
    if (verb !== null && leavesTheApp(verb)) {
      problems.push(err("system-verb", at, `this ${trigger} emits \`${verb}\``, "the way out is the system's, and an app never draws one", "Remove the control, or use `nav` between your own documents"));
    }
  }
}

//
export function checkDrag(doc, man, problems) {
  const drags = [];
  const unpatched = (doc.layers || []).length > 0 || [...walkDoc(doc)].some(([, n]) => "each" in n);
  for (const [path, n, scope] of walkDoc(doc)) {
    const on = n.on || {};
    if ("zone" in n && !("tap" in on || "hold" in on)) {
      problems.push("drag" in n
        ? err("zone", here(path, { property: ["zone"] }), "this drag node has a `zone`", "a drag reads its touch area from drag.zone", "Move it to drag.zone")
        : err("zone", here(path, { property: ["zone"] }), "this node has a `zone` and takes no press", "a zone widens a touch area, and there is none", "Add on.tap or on.hold, or remove `zone`"));
    }
    if (isObj(n.bind)) {
      checkBind(path, n, scope, problems);
      continue;
    }
    if (n.type === "slider" && isObj(n.value) && typeof n.value.$ === "string" && !("change" in on) && !("drag" in n) && n.disabled !== true
        && !scope.inEach && !scope.inRepeat && !path.startsWith("layers/")) {
      const key = n.value.$;
      problems.push({ ...warn("bind", here(path, { property: ["value"] }), `this slider shows \`${key}\`, and a finger's move changes nothing on the panel`,
        `\`${key}\` and every node reading it wait for the server to send it back`, `Write \`bind\` in place of \`value\` to let the finger set \`${key}\` here`),
      fixLater: { op: "move", from: ["value"], property: ["bind"] } });
    }
    if (!("drag" in n)) {
      for (const e of [...DRAG_EVENTS, "threshold"].filter((k) => k in on)) {
        problems.push(err("drag", here(path, { property: ["on", e] }), `this node has on.${e} and no drag`, "nothing would ever send it", `Add a drag, or remove on.${e}`));
      }
      for (const key of ["throttle", "debounce"].filter((k) => isObj(on.change) && k in on.change)) {
        problems.push(err("drag", here(path, { property: ["on", "change", key] }), `on.change has \`${key}\` and this node has no drag`, "only a drag's on.change reads it so far", `Remove \`${key}\``, { ref: "UI-140" }));
      }
      continue;
    }
    const at = here(path, { property: ["drag"] });
    if (scope.parents.some((p) => drags.includes(p))) problems.push(err("drag", at, "this drag is inside another drag", "one finger drives one drag", "Move one of the drags out"));
    if (scope.inEach || scope.inRepeat) problems.push(err("drag", at, `this drag is inside ${scope.inEach ? "an `each` list" : "a repeat"}`, "every copy would write the same key", "Use a component instance per drag instead"));
    if (path.startsWith("layers/")) problems.push(err("drag", at, "this drag is in a layer", "the panel cannot redraw a layer as the finger moves", "Move the drag to the main screen", { ref: "#715" }));
    drags.push(path);
    checkDragParts(path, n.drag, problems);
    checkDragEvents(path, n, problems);
    if (unpatched) problems.push(info("drag", at, "this document has an `each` list or a layer", "the drag's value shows on release, not as the finger moves", "Drop the list or layers to track the finger live"));
    const display = (man && man.display) || "colour";
    if (!animates(display)) problems.push(info("drag", at, `this drag is on a ${display} panel`, "the value shows on release, not as the finger moves", "Nothing to do; it tracks live on colour panels"));
  }
  checkFingerHidden(doc, problems);
}

/* What the panel builds or tears down in place when a `hidden` or a picked class flips (#1639): the
 * innermost node, the flipping one or an ancestor, that is not the root, not inside a repeat, and sits in a box, row
 * or col whose own width and height do not follow its content (lumilang_virt.inc's gate_open, lumilang_build.inc's
 * apply_size). `gates` maps each node path to that node's path, or to null when no node can hold the flip. */
const CONTAINER_TYPES = new Set(["row", "col", "box", "spacer", "button"]);
function flowOf(p) {
  if (p.type === "row") return p.columns != null ? "grid" : "row";
  return p.type === "col" ? "col" : p.type === "arc" ? "centre" : p.type === "shapes" ? "shapes" : "none";
}
/* One axis's size as the panel sets it: content (follows what is inside), pct100, pct, or len (its own). */
function axisKind(p, axis, pflow) {
  const v = p[axis], w = axis === "width";
  const main = (pflow === "row" && w) || (pflow === "col" && !w);
  if (isObj(v)) return "len";
  if (v === undefined) {
    if (["toggle", "line", "polygon"].includes(p.type) || (!w && ["slider", "bar"].includes(p.type))) return "len";
    return ((pflow === "row" && !w) || (pflow === "col" && w)) && CONTAINER_TYPES.has(p.type) ? "pct100" : "content";
  }
  if (v === "fill") return main || pflow === "grid" ? "content" : "pct100";
  if (v === "hug") return "content";
  if (typeof v === "string" && v.endsWith("%")) return pct(v) === 10000 ? "pct100" : "pct";
  return "len";
}
function gateMap(doc, cls) {
  const gates = new Map();
  const visit = (node, path, ctx) => {
    if (!isObj(node)) return;
    if (node.type === "repeat") {
      (node.children || []).forEach((k, i) => visit(k, `${path}/${i}`, { ...ctx, inRepeat: true }));
      return;
    }
    const p = patched(doc, node, cls);
    const gateable = ctx.depth > 0 && !ctx.inRepeat && ctx.parentSized && ["none", "row", "col"].includes(ctx.pflow);
    const host = gateable ? path : ctx.host;
    gates.set(path, host);
    if (p.type === "shapes") return;
    const sizes = {}, hug = {};
    for (const [i, axis] of ["width", "height"].entries()) {
      const kind = axisKind(p, axis, ctx.pflow), min = p[`min-${axis}`];
      const cross = (ctx.pflow === "col" && i === 0) || (ctx.pflow === "row" && i === 1);
      const floored = min === "hug" || (min === undefined && cross && ctx.hug[i] && kind === "pct100" && !isObj(p[axis]));
      sizes[axis] = kind !== "content" && !floored;
      const main = (ctx.pflow === "row" && i === 0) || (ctx.pflow === "col" && i === 1);
      const grows = p.grow != null ? p.grow > 0 : p[axis] === "fill" && main;
      const shares = (main && grows) || (ctx.pflow === "grid" && (p[axis] === "fill" || p[axis] === undefined));
      hug[i] = min !== undefined ? false : kind.startsWith("pct") ? ctx.hug[i] : kind === "content" && (ctx.hug[i] || !shares);
    }
    const inner = { depth: ctx.depth + 1, inRepeat: ctx.inRepeat, parentSized: sizes.width && sizes.height, pflow: flowOf(p), hug, host };
    (node.children || []).forEach((k, i) => visit(k, `${path}/${i}`, inner));
  };
  visit(doc.root, "root", { depth: 0, inRepeat: false, parentSized: true, pflow: "none", hug: [false, false], host: null });
  return gates;
}

/* A `hidden`, or a class picked by state outside a `shapes` group, that reads a key a finger writes while it is down
 * flips in place, unless no node around it can be rebuilt alone or the one that would be holds the dragged node:
 * then the screen holds still until release. A `while` look shows, hides and recolours in place. */
function checkFingerHidden(doc, problems) {
  const writers = new Map();
  for (const [path, n] of walkDoc(doc)) {
    if (!isObj(n.drag) && !isObj(n.bind)) continue;
    const keys = [...DRAG_PARTS.map((part) => n.drag?.[part]?.set), n.drag?.pressed, n.drag?.past, n.bind?.$].filter((k) => typeof k === "string");
    for (const k of keys) writers.set(k, [...(writers.get(k) ?? []), path]);
  }
  if (!writers.size || (doc.layers || []).length || [...walkDoc(doc)].some(([, n]) => "each" in n)) return;
  const reads = (c) => (!isObj(c) ? [] : typeof c.$ === "string" ? [c.$] : typeof c.expr === "string" ? c.expr.match(/[A-Za-z_][\w.]*/g) || [] : []);
  const within = (path, host) => path === host || path.startsWith(`${host}/`);
  const maps = [null, ...DEVICE_CLASSES].map((cls) => [cls, gateMap(doc, cls)]);
  for (const [path, n, scope] of walk(doc.root)) {
    const sites = [["hidden", n.hidden]];
    if (!scope.inShapes) for (const c of Array.isArray(n.class) ? n.class : [n.class]) sites.push(["class", c]);
    for (const [prop, c] of sites) {
      const key = reads(c).find((k) => writers.has(k));
      if (!key) continue;
      const stuck = maps.map(([cls, gates]) => {
        const host = gates.get(path);
        if (host === undefined) return null;
        if (host === null) return [cls, "nothing around it has a size of its own"];
        return writers.get(key).some((d) => within(d, host)) ? [cls, "the part it rebuilds holds the dragged node"] : null;
      }).filter(Boolean);
      if (!stuck.length) continue;
      const [cls, why] = stuck.find(([k]) => k === null) ?? stuck[0];
      problems.push(warn("drag", here(path, { property: [prop] }), `\`${prop}\` reads '${key}', which a drag writes, and ${why}${cls ? ` on ${cls} panels` : ""}`,
        "the change waits until the finger lifts", "Use a `while` look (opacity or colour), or give its parent a fixed size",
        { ref: "UI-91" }));
    }
  }
}

// --- layers -----------------------------------------------------------------

export function checkLayers(doc, problems) {
  (doc.layers || []).forEach((layer, i) => {
    const at = here(`layers/${i}`);
    const dismiss = layer.dismiss ?? "tap-outside";
    const hasTap = [...walk(layer.root)].some(([, n]) => "tap" in (n.on || {}));
    if (dismiss === "button" && !hasTap) {
      problems.push(err("layer", at, "this layer closes by a button, and nothing in it has on.tap", "nothing can close it", "Add a button with on.tap inside it"));
    }
    if (dismiss === "tap-outside" && !("dismiss" in (layer.on || {}))) {
      problems.push(err("layer", at, "this layer closes by a tap outside it, and has no on.dismiss", "the tap would tell no one to close it", "Add on.dismiss to the layer"));
    }
    if (!(layer.hidden && typeof layer.hidden === "object")) {
      problems.push(info("layer", at, "this layer's `hidden` reads no state", `it is always ${layer.hidden ? "hidden" : "shown"}`, "Bind `hidden` to a state key to open and close it"));
    }
    if (isObj(layer.root) && !paintsGround(doc, layer.root)) {
      problems.push(warn("layer-ground", here(`layers/${i}/root`), "this layer's root has no `background-color`", "its content sits straight on the dimmed scrim", "Give the layer's root a `background-color`"));
    }
  });
}

/* Types that paint a fill of their own with no `background-color`. */
const SELF_PAINTED = new Set(["button", "image"]);

/* Whether a layer's root paints the ground under its content: a fill in any style it takes, or in a component's
 * root when the root is a component. The sheet under it paints nothing. */
function paintsGround(doc, root, depth = 0) {
  const def = componentOf(doc, root, NODE_TYPES);
  if (def) return !(depth < MAX_DEPTH && isObj(def.root)) || paintsGround({ ...doc, classes: { ...ownClasses(def), ...doc.classes } }, def.root, depth + 1);
  if (!NODE_TYPES.has(root.type) || SELF_PAINTED.has(root.type)) return true;
  return [...nodeStyleNames(root)].some((name) => isObj(doc.classes?.[name]) && "background-color" in doc.classes[name]);
}

// --- swipe ------------------------------------------------------------------

const SWIPE_SHADOWS = { left: "back", right: "back", up: "home" };
const SYSTEM_VERBS = new Set(["home", "exit", "quit"]);
/* The prefixes under which a way-out verb is the system's; any other prefix names the app's own thing (`alarm.home` arms at home). */
const SYSTEM_PREFIXES = new Set(["sys", "system", "app", "os", "panel", "screen"]);

/** Whether `verb` is the system's way out: `home`, `exit` or `quit` alone, or under a system prefix (`app.exit`); never a `nav.` verb or a domain's own (`alarm.home`, `mode.home`). */
export function leavesTheApp(verb) {
  const parts = verb.split(".");
  if (parts.length === 1) return SYSTEM_VERBS.has(parts[0]);
  return SYSTEM_PREFIXES.has(parts[0]) && parts.slice(1).some((part) => SYSTEM_VERBS.has(part));
}

/** UI-53: a swipe verb is the app's, never the runtime's `sys.` nor an exit
 * (TOUCH.md 18); the schema already refuses `down` and a bound verb. A
 * `set`-only swipe has no verb to hold. */
export function checkSwipe(doc, problems) {
  for (const [dir, act] of Object.entries(doc.on?.swipe || {})) {
    const at = here("on", { where: `on.swipe.${dir}`, property: ["swipe", dir] });
    const verb = typeof act?.emit === "string" ? act.emit : "";
    if (verb.startsWith("sys.")) {
      problems.push(err("swipe", at, `the swipe sends '${verb}', a name the panel keeps for itself`, "the document is refused", "Drop the `sys.` prefix", { ref: "UI-53" }));
    } else if (leavesTheApp(verb)) {
      problems.push(err("swipe", at, `the swipe sends '${verb}', which leaves the app`, "leaving is the panel's own gesture", "Use another action name", { ref: "UI-53" }));
    }
    problems.push(info("swipe", at, `this swipe replaces the panel's own ${SWIPE_SHADOWS[dir]} gesture`, "users leave through the settings sheet's Home instead", "Nothing to do if that is intended", { ref: "UI-53" }));
  }
}

// --- layout resolution order (SEC-22) --------------------------

const CONTAINERS = new Set(["box", "row", "col"]);

/** A `%` child of a parent sized by its content resolves against the parent measured without it (SPEC.md "Layout
 * resolution order"), 100% along a row or col included, and a wrapping row's `fill` across its lines too: said, since
 * the author likely meant a share of something else. */
export function checkPercentOfHug(doc, problems) {
  const visit = (node, path, parent) => {
    if (!isObj(node)) return;
    const kids = Array.isArray(node.children) ? node.children : [];
    const wraps = node.type === "row" && node.wrap === true;
    kids.forEach((child, i) => {
      if (!isObj(child) || !CONTAINERS.has(node.type)) return;
      for (const axis of ["width", "height"]) {
        const v = child[axis];
        const along = (node.type === "row" && ("columns" in node || axis === "width")) || (node.type === "col" && axis === "height");   // a grid stretches nothing
        const share = typeof v === "string" && /%$/.test(v) && (pct(v) !== 10000 || along);
        const across = wraps && axis === "height" && (v === "fill" || (v === undefined && CONTAINERS.has(child.type)));
        if (!(share || across) || !hugs(node, parent ?? { type: "box" }, axis)) continue;   // the root hugs, as in a box
        problems.push(warn("percent-of-hug", here(`${path}/${i}`, { property: [axis] }),
          `${axis} ${JSON.stringify(v ?? "fill")} is a share of a parent sized by its content`,
          "the parent is measured without it first", `Give the parent a ${axis}`,
          { ref: "SEC-22" }));
      }
    });
    kids.forEach((child, i) => visit(child, `${path}/${i}`, node));
  };
  for (const [path, root] of roots(doc)) visit(root, path, null);
}

// --- while (UI-66) -----------------------------------------------------------
//
// A `while` list - in a class, an inline `style` or a node - holds looks, each
// under one condition: an interaction state, a `$` or an `expr`. Every entry
// that holds applies, layered in list order (a class's first, in `class`
// order, then the node's own). A `tap` or `hold` action, and a watched
// `on.change`, may carry a one-shot motion. motion.json `while` says what may
// move and what motion costs; looks.js says what a condition is.

// Native kinds whose pressed or checked look the renderer already draws.
const OWN_PRESS_LOOK = new Set(["button", "toggle", "slider"]);

const W = motionData.while;
const LAYER_PROPS = new Set(W.layer_props);
const GLYPH_PX = W.rotation_glyph_px;
const FONT_PX = W.font_px;
const COST = W.cost;
/** Per display class that animates: how much motion may run at once. */
export const MOTION_BUDGET = W.budget;
const COLOUR_PROPS = new Set(["background-color", "color", "tint", "border-color", "arc-color", "track-color"]);
const SHAPE_TYPES = new Set(["polygon", "line"]);
const BENCH = "benchmarks/icon-spin-rotation.yml";
const MOTION_TRIGGERS = ["tap", "hold", "change"];
const CONDITIONS = ["state", "$", "expr"];
export { whileCondition } from "./looks.js";

/* A `while` list's entries or an `on` map's actions, each with its place: the shapes the schema
 * says only as "missing required property", said here in the document's own words. */
function* whileLists(doc) {
  for (const [name, st] of Object.entries(isObj(doc.classes) ? doc.classes : {})) {
    if (Array.isArray(st?.while)) yield [`classes/${name}/while`, st.while];
  }
  for (const [path, n] of walkDoc(doc)) {
    if (Array.isArray(n.while)) yield [`${path}/while`, n.while];
    if (isObj(n.style) && Array.isArray(n.style.while)) yield [`${path}/style/while`, n.style.while];
  }
}

/** A `while` entry with no condition or two, or with no look; an `on` motion with no action. */
export function checkWhileShape(doc, problems) {
  const said = new Set();
  const say = (path, what, why, fix) => { said.add(path); problems.push(err("schema", { path, where: path }, what, why, fix, { ref: "UI-66" })); };
  for (const [at, list] of whileLists(doc)) {
    list.forEach((en, i) => {
      if (!isObj(en)) return;
      const which = CONDITIONS.filter((k) => k in en);
      if (which.length !== 1) {
        say(`${at}/${i}`, which.length ? `this while entry has ${which.length} conditions, ${which.map((k) => `\`${k}\``).join(" and ")}` : "this while entry has no condition",
          "the document is refused", "Give it exactly one of `state`, `$` or `expr`");
      } else if (!looksOf(en).length) {
        say(`${at}/${i}`, "this while entry changes nothing", "the document is refused", `Give it a look, such as ${LOOK_PROPS.slice(0, 3).map((k) => `\`${k}\``).join(", ")}`);
      }
    });
  }
  for (const [path, n] of walkDoc(doc)) {
    for (const trig of MOTION_TRIGGERS) {
      const act = isObj(n.on) ? n.on[trig] : undefined;
      if (!isObj(act)) continue;
      const watches = trig === "change" && ("$" in act || "expr" in act);
      if (!watches && !ACTION_KEYS.some((k) => k in act)) {
        say(`${path}/on/${trig}`, `on.${trig} has a motion and no action`, "the document is refused",
          trig === "change" ? "Add `emit`, `nav` or `set`, or watch a key with `$` or `expr`" : "Add `emit`, `nav` or `set`");
      }
      if ("nav" in act && ("emit" in act || "set" in act)) say(`${path}/on/${trig}`, `on.${trig} has \`nav\` beside \`emit\` or \`set\``, "a `nav` must stand alone", "Move the `emit` or `set` to the page it opens");
    }
  }
  return said;
}

// --- reaction (FMT-16) --------------------------------------------------------

/** Every `on` key the schema names, by what starts it; `$`/`expr` or a key missing here makes a watcher. */
export const TRIGGERS = {
  tap: "input", hold: "input", repeat: "input", change: "input", submit: "input", dismiss: "input", swipe: "input",
  drag: "input", "drag-end": "input", "drag-cancel": "input", threshold: "input", pull: "input",
};

/** Only an input runs an action: one on a watcher could start itself again. Returns the paths it spoke for. */
export function checkReaction(doc, problems) {
  const said = new Set();
  for (const [path, node] of walkDoc(doc)) {
    for (const [trigger, entry] of Object.entries(isObj(node.on) ? node.on : {})) {
      if (!isObj(entry)) continue;
      const watched = entry.$ ?? entry.expr ?? (TRIGGERS[trigger] === "input" ? undefined : trigger);
      const actions = actionNames(entry).map((name) => `\`${name}\``).join(" and ");
      if (watched === undefined || !actions) continue;
      const at = `${path}/on/${trigger}`;
      said.add(at);
      problems.push(err("reaction", { path: at, where: at }, `on.${trigger} watches \`${watched}\` and has ${actions}: a state change would run an action`,
        "the document is refused: an action a change starts could start itself again, and LumiLang never loops on its own state",
        "Put the action on a tap, or write the result into the state from outside", { ref: "FMT-16" }));
    }
  }
  return said;
}

/* Units the schema checks; here: `from` where a pass reads it. */
function checkFrom(obj, at, problems, repeating) {
  for (const [prop, t] of lookProps(obj)) {
    if ("from" in t && !repeating) {
      problems.push(warn("while", at, `\`${prop}.from\` is set on a look that does not repeat`, "only a repeating look starts from `from`, so it is ignored", "Remove `from`, or make the look repeat"));
    }
  }
}

/* A list's own entries: a condition written twice, and what only a repeating entry reads. */
function checkWhileList(list, at, problems, owner = "") {
  list.forEach((en, i) => {
    if (!isObj(en)) return;
    const loc = at(i);
    const into = collapsesInto(list, i);
    if (into >= 0) {
      problems.push(warn("while", loc, `${owner}while entries ${into} and ${i} have the same condition, ${whileCondition(en)}`, "they act as one, the later keys winning", "Merge them into one entry"));
    }
    checkFrom(en, loc, problems, repeats(en));
    if ("alternate" in en && !repeats(en)) {
      problems.push(warn("while", loc, "`alternate` is set on a look that does not repeat", "nothing reads it", "Remove `alternate`, or make the look repeat"));
    }
  });
}

/* The node's classes' entries, in `class` order, then its own: what the renderer layers. */
function nodeWhile(n, classes) {
  const out = [];
  for (const name of styleRefs(n)) for (const en of Array.isArray(classes[name]?.while) ? classes[name].while : []) out.push(en);
  for (const en of Array.isArray(n.while) ? n.while : []) out.push(en);
  return out;
}

/* One side of a box in px: a number is px, `Nmm` at the device's dpi; null where layout decides. */
function sidePx(v, dpi) {
  if (Number.isFinite(v)) return v;
  const mm = typeof v === "string" && /^([0-9.]+)mm$/.exec(v);
  return mm ? (Number(mm[1]) * dpi) / 25.4 : null;
}

const dpiOf = (man) => man?.panel?.dpi ?? man?.dpi ?? 150;

/* A node's `width` or `height`: its own, else the last class naming one. */
function sideOf(node, key, classes) {
  let v = node[key];
  for (const r of styleRefs(node)) if (v === undefined && classes[r]?.[key] !== undefined) v = classes[r][key];
  return v;
}

/* The box a node draws a layer of, in px: a fixed size (its own or a class's), a label's glyph or an image's picture,
 * else what its children of known size add up to; null where layout decides (`fill`, a percentage, text). */
function fixedBox(node, ctx, depth = 0) {
  const dpi = dpiOf(ctx.man);
  const side = ["width", "height"].map((k) => sideOf(node, k, ctx.classes));
  const px = side.map((v) => sidePx(v, dpi));
  if (side.some((v, i) => px[i] === null && v !== undefined && v !== "hug")) return null;
  if (px[0] !== null && px[1] !== null) return px;
  const kids = Array.isArray(node.children) ? node.children : [];
  if (!kids.length) {
    const text = node.type === "label" && !fontRole(node, ctx.classes).startsWith("icon");   /* its text's width is layout's */
    const g = text ? null : glyphPx(node, ctx.classes, ctx.man);
    return g === null ? null : [px[0] ?? g, px[1] ?? g];
  }
  if (depth > 8) return null;
  const boxes = kids.map((k) => (isObj(k) ? fixedBox(k, ctx, depth + 1) : null));
  if (boxes.some((b) => b === null)) return null;
  const main = node.type === "row" ? 0 : node.type === "col" ? 1 : -1;   /* a row adds widths, a col heights */
  const along = (i) => (i === main ? boxes.reduce((s, b) => s + b[i], 0) : Math.max(...boxes.map((b) => b[i])));
  return [px[0] ?? along(0), px[1] ?? along(1)];
}

/* The box motion cost is reckoned on: fixedBox, else motion.json's unknown. */
function boxPx(node, ctx) {
  return fixedBox(node, ctx) ?? [COST.unknown_px, COST.unknown_px];
}

/* The glyph a turning node draws, in px: an image's picture (every branch of a pick), a
 * label's font role (the last class naming one, else body); null when not known. */
function glyphPx(node, classes, man) {
  if (node.type === "image") {
    const srcs = typeof node.src === "string" ? [node.src] : [node.src?.then, node.src?.else];
    const sizes = srcs.map((s) => man?.images?.[s]).filter(Boolean).map((b) => Math.max(b.w, b.h));
    return sizes.length ? Math.max(...sizes) : null;
  }
  return node.type === "label" ? FONT_PX[fontRole(node, classes)] ?? null : null;
}

/* A label's font role: the last class naming one, else body. */
function fontRole(node, classes) {
  const roles = styleRefs(node).map((r) => classes[r]?.font).filter((f) => typeof f === "string");
  return roles.length ? roles[roles.length - 1] : "body";
}

/* How a property moves on this node: through a layer, the image's own transform, the shape's points, or paint. */
function moveKind(node, prop) {
  if ((prop === "rotate" || prop === "scale") && node.type === "image") return "image";
  if (prop === "rotate" && SHAPE_TYPES.has(node.type)) return "shape";
  return LAYER_PROPS.has(prop) ? "layer" : "paint";
}

/* What one node's motion costs a frame (% of a 160 MHz core) and in LVGL pool (bytes): one layer
 * for the node however many layered properties move it, sized by its box. */
function nodeCost(node, props, ctx) {
  const [w, h] = boxPx(node, ctx);
  const area = (w * h) / (24 * 24);
  let cpu = 0, bytes = 0, layer = false;
  for (const prop of props) {
    const k = moveKind(node, prop);
    if (k === "layer") layer = true;
    else if (k === "image") cpu += COST.image_turn_pct_24px * area;
    else if (k === "shape") { cpu += COST.shape_turn_pct_48px; bytes += COST.shape_turn_bytes; }
    else cpu += COST.paint_pct;
  }
  if (layer) { cpu += COST.layer_pct_24px * area; bytes += layerBytes(w, h, ctx.man?.panel?.w); }
  return { cpu, bytes };
}

const LAYER = W.layer;
const kb = (bytes) => Math.round(bytes / 102.4) / 10;

/** The pool one transform layer over a `w` x `h` px box takes (motion.json while.layer), its scratch rows included. */
export function layerBytes(w, h, hres = LAYER.hres_px) {
  const pad = 2 * LAYER.pad_px;
  return (w + pad) * (h + pad) * LAYER.bytes_px + LAYER.scratch_bytes_per_hres_px * hres;
}

/* Whether a transform layer the looks draw `node` through fits the pool: held or moving, it is allocated whole
 * when the node is drawn, and the panel draws the node untransformed when it doesn't (#1173). */
function checkLayerFits(node, box, at, ctx) {
  const limit = MOTION_BUDGET[ctx.display]?.layer_max_bytes;
  if (!limit) return;
  const why = "if memory is short, the panel draws the node without the effect", fix = "Give the node a fixed, smaller size, or drop the rotate or scale";
  if (!box) {
    ctx.problems.push(warn("while", at, `this look draws the node through an off-screen copy whose size layout decides; a tile's is 40 to 100 KB, past ${kb(limit)} KB`,
      why, fix, { ref: "#1173" }));
    return;
  }
  const bytes = layerBytes(box[0], box[1], ctx.man?.panel?.w);
  if (bytes > limit) ctx.problems.push(warn("while", at, `this look draws the node through a ${kb(bytes)} KB off-screen copy, past ${kb(limit)} KB`, why, fix, { ref: "#1173" }));
}

/* A node's looks: the layers they draw through, and what its motion that can run at once costs -
 * its repeating entries, and its watched changes, which the server can fire together. */
function checkNodeLooks(node, at, mult, ctx) {
  const list = nodeWhile(node, ctx.classes);
  const layered = new Set(), moving = new Set();
  for (const en of list) {
    for (const [prop] of lookProps(en)) {
      if (moveKind(node, prop) === "layer") layered.add(prop);
      if (repeats(en)) moving.add(prop);
    }
  }
  const watched = isObj(node.on?.change) && ("$" in node.on.change || "expr" in node.on.change) ? node.on.change : null;
  for (const [prop] of lookProps(watched)) moving.add(prop);
  if (moving.size) {
    const c = nodeCost(node, moving, ctx);
    ctx.cpu += c.cpu * mult;
    ctx.bytes += c.bytes * mult;
    ctx.loops += mult;
    const px = glyphPx(node, ctx.classes, ctx.man);
    if (moving.has("rotate") && px !== null && px > GLYPH_PX) {
      ctx.problems.push(warn("while", at, `a ${px} px glyph turns, past ${GLYPH_PX} px`, "it draws blurred, and its cost grows with its area",
        `Turn a glyph of ${GLYPH_PX} px or less`, { data: { bench: BENCH } }));
    }
  }
  for (const prop of layered) {
    ctx.problems.push(warn("while", at, `a look changes \`${prop}\``, "the panel draws the whole node into an off-screen copy, each frame it changes",
      "Prefer a colour or opacity look where the design allows"));
  }
  /* A transform layer, held or moving, a tap's or hold's one-shot included. */
  const oneShots = ["tap", "hold", "change"].map((t) => node.on?.[t]).filter(isObj);
  let transform = false;
  for (const en of [...list, ...oneShots]) for (const [p] of lookProps(en)) transform ||= moveKind(node, p) === "layer";
  if (transform) checkLayerFits(node, fixedBox(node, ctx), at, ctx);
}

/* An `on` trigger's one-shot motion: a round trip, so `from` is read. */
function checkOnMotion(node, at, problems) {
  for (const trig of MOTION_TRIGGERS) {
    const act = isObj(node.on) ? node.on[trig] : undefined;
    if (!isObj(act)) continue;
    const loc = here(at, { property: ["on", trig] });
    checkFrom(act, loc, problems, true);
    if (!looksOf(act).length && TIMING_KEYS.some((k) => k in act)) {
      problems.push(warn("while", loc, `on.${trig} has timing and no look`, "nothing moves", "Add a look, or remove the timing"));
    }
  }
}

/* What a look names that the device must have: its state, and its colour tokens. */
function checkLookDevice(list, at, man, problems) {
  const tokens = new Set(man.tokens || []), states = new Set(man.states || []);
  for (const en of list) {
    if (!isObj(en)) continue;
    if (typeof en.state === "string" && !states.has(en.state)) problems.push(err("capability", at, `a look waits for the state '${en.state}', which this panel lacks`, "the look never shows", "Use a state the panel lists"));
    for (const [k, t] of lookProps(en)) {
      for (const v of [t.to, t.from]) {
        if (COLOUR_PROPS.has(k) && typeof v === "string" && !v.startsWith("#") && !tokens.has(v)) {
          problems.push(err("capability", at, `a look uses the colour '${v}', which this panel's theme lacks`, "the document is refused", "Use a theme colour name or a #rrggbb value"));
        }
      }
    }
  }
}

const tappable = (n) => isObj(n) && isObj(n.on) && ("tap" in n.on || "hold" in n.on);

/* A `pressed` look on the node or under it: the panel lights a node's `pressed` look while the nearest tappable
 * node at or above it is pressed (lumilang_look.inc's look_control), so a child's look answers its parent's press. */
function pressLookWithin(node, classes, top = true) {
  if (!isObj(node) || (!top && (tappable(node) || OWN_PRESS_LOOK.has(node.type)))) return false;
  if (nodeWhile(node, classes).some((en) => en?.state === "pressed")) return true;
  return (Array.isArray(node.children) ? node.children : []).some((k) => pressLookWithin(k, classes, false));
}

/* A tap target should acknowledge the press (TOUCH.md 6). */
function checkPressLook(node, at, classes, problems) {
  const change = isObj(node.on) ? node.on.change : undefined;
  if ("checked" in node && change !== undefined && !(isObj(change) && ("$" in change || "expr" in change))) {
    problems.push(warn("while", here(at, { property: ["checked"] }), "this node has `checked` and an on.change action",
      "a tap already reports the flip with on.tap, so it would be reported twice", "Remove the on.change action"));
  }
  if (!tappable(node) || OWN_PRESS_LOOK.has(node.type) || pressLookWithin(node, classes)) return;
  problems.push(warn("while", here(at), "this tap target has no `pressed` look", "nothing shows the press, and on e-paper that is the only feedback",
    node["hit-items"] !== undefined
      ? "Give a label in it a pressed look: \"while\": [{\"state\": \"pressed\", \"color\": \"accent\"}]; a background would cover the scene"
      : "Give it or a child a pressed look: \"while\": [{\"state\": \"pressed\", \"background-color\": \"surface-3\"}]", { ref: "TOUCH.md 6" }));
}

/** `states` and `animate` are gone: say where their looks went. */
export function checkRetiredMotion(doc, problems) {
  const retired = (at, what, fix) => problems.push(err("while", at, what, "the panel no longer reads it and refuses the document", fix, { ref: "UI-66" }));
  for (const [name, st] of Object.entries(isObj(doc.classes) ? doc.classes : {})) {
    if (isObj(st) && "states" in st) {
      retired({ style: name, property: ["states"] }, `style '${name}' uses \`states\`, which is now \`while\``, "Write each state's look as a while entry, {\"state\": \"pressed\", ...}");
    }
  }
  const visit = (n, path) => {
    if (!isObj(n)) return;
    if ("animate" in n) {
      retired(here(path, { property: ["animate"] }), "this node uses `animate`, which is now `while` and `on` motions", "Move held looks to `while` and one-shots to on.tap");
    }
    if (isObj(n.style) && "states" in n.style) {
      retired(here(path, { property: ["style", "states"] }), "this style uses `states`, which is now `while`", "Write each state's look as a while entry");
    }
    (Array.isArray(n.children) ? n.children : []).forEach((c, i) => visit(c, `${path}/${i}`));
    if (isObj(n.root)) visit(n.root, `${path}/root`);
  };
  if (isObj(doc.root)) visit(doc.root, "root");
  (Array.isArray(doc.layers) ? doc.layers : []).forEach((l, i) => visit(l?.root, `layers/${i}/root`));
  for (const [name, def] of Object.entries(isObj(doc.components) ? doc.components : {})) visit(def?.root, `components/${name}/root`);
}

/* The motion a document can run at once, against the budget of the display class it runs on. */
function motionBudget(ctx, display) {
  const budget = MOTION_BUDGET[display];
  if (!animates(display) || !budget || !ctx.loops) return;
  const pct = Math.round(ctx.cpu * 10) / 10, kb = Math.round(ctx.bytes / 102.4) / 10;
  if (ctx.cpu > budget.cpu_pct) {
    ctx.problems.push(warn("while", {}, `${ctx.loops} moving looks can run at once, using about ${pct}% of the processor`,
      `past the ${budget.cpu_pct}% a ${display} panel allows, so animation stutters`, "Make fewer looks repeat, or keep them small", { data: { bench: BENCH } }));
  }
  if (ctx.bytes > budget.layer_bytes) {
    ctx.problems.push(warn("while", {}, `moving looks can hold about ${kb} KB of off-screen copies at once`,
      `past the ${display} panel's ${budget.layer_bytes / 1024} KB, so some draw without effects`, "Move fewer or smaller nodes at once"));
  }
}

//
export function checkWhile(doc, problems, man = null) {
  const classes = doc.classes || {};
  for (const [name, st] of Object.entries(classes)) {
    if (!Array.isArray(st?.while)) continue;
    checkWhileList(st.while, (i) => {
      const [loc] = styleLoc(name);
      return { ...loc, property: [...(loc.property || []), "while", i] };
    }, problems, name.endsWith("/style") ? "" : `in style '${name}', `);
  }
  const ctx = { problems, man, classes, display: man?.display ?? "colour", cpu: 0, bytes: 0, loops: 0 };
  for (const [path, root] of roots(doc)) {
    walkCopies(root, [path], {}, 1, (node, keys, parent, mult) => {
      if (!("type" in node)) return false;
      const at = keys.join("/").replace(/\/children\//g, "/");   /* a node path, as every finding names one */
      if (Array.isArray(node.while)) checkWhileList(node.while, (i) => here(at, { property: ["while", i] }), problems);
      if (man) {
        checkLookDevice(Array.isArray(node.while) ? node.while : [], here(at, { property: ["while"] }), man, problems);
        for (const trig of MOTION_TRIGGERS) {
          if (isObj(node.on?.[trig])) checkLookDevice([node.on[trig]], here(at, { property: ["on", trig] }), man, problems);
        }
      }
      checkNodeLooks(node, here(at), mult, ctx);
      checkOnMotion(node, at, problems);
      checkPressLook(node, at, classes, problems);
      return false;
    });
  }
  motionBudget(ctx, man?.display ?? "colour");
}

/** The motion a document can run at once, for a report: moving nodes, CPU %, layer bytes. */
export function motionLoad(written, man = null) {
  const doc = inlineAsClasses(written);
  const ctx = { problems: [], man, classes: doc.classes || {}, display: man?.display ?? "colour", cpu: 0, bytes: 0, loops: 0 };
  for (const [path, root] of roots(doc)) {
    walkCopies(root, [path], {}, 1, (node, keys, parent, mult) => {
      if ("type" in node) checkNodeLooks(node, here(keys.join("/")), mult, ctx);
      return false;
    });
  }
  return { loops: ctx.loops, cpu_pct: ctx.cpu, layer_bytes: ctx.bytes };
}

// --- components (UI-58) ------------------------------------------------------

/** The core node types; any other `type` names a component or nothing. */
export const NODE_TYPES = new Set(lumilangSchema.$defs.node.properties.type.enum);
const COMPONENT_NAME = new RegExp(lumilangSchema.$defs.component_name.pattern);
const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const kindOf = (v) => (v === null ? "null" : Array.isArray(v) ? "list" : typeof v);
const bindingLike = (v) => isObj(v) && ("$" in v || "expr" in v || "param" in v);

/* Each `{"param": …}` below a node's own keys (not its children), with its JSON segments. */
function* paramRefs(v, segs) {
  if (isParamRef(v)) { yield [segs, v.param]; return; }
  if (!v || typeof v !== "object") return;
  for (const [k, x] of Object.entries(v)) if (!(segs.length === 0 && k === "children")) yield* paramRefs(x, [...segs, k]);
}

function componentUses(doc, root) {
  const out = new Set();
  for (const [, n] of walk(root)) if (componentOf(doc, n, NODE_TYPES)) out.add(n.type);
  return out;
}

/* How many components deep each component's use goes, each definition walked once; `cycle` is the first loop found. */
function componentNesting(doc) {
  const depth = new Map(), trail = [], onTrail = new Set();
  let cycle = null;
  const visit = (name) => {
    if (cycle || depth.has(name)) return depth.get(name) ?? 0;
    if (onTrail.has(name)) { cycle = [...trail.slice(trail.indexOf(name)), name]; return 0; }
    trail.push(name);
    onTrail.add(name);
    const root = doc.components[name]?.root;
    let deepest = 0;
    for (const used of isObj(root) ? componentUses(doc, root) : []) deepest = Math.max(deepest, visit(used));
    trail.pop();
    onTrail.delete(name);
    depth.set(name, 1 + deepest);
    return 1 + deepest;
  };
  for (const name of Object.keys(doc.components)) visit(name);
  return { depth, cycle };
}

function checkParams(name, def, problems) {
  if ("params" in def && !isObj(def.params)) problems.push(err("component", here(`components/${name}`, { property: ["params"] }), "`params` is not an object", "the document is refused", "Write `params` as {name: default, ...}"));
  for (const p of Object.keys(isObj(def.params) ? def.params : {})) {
    const pat = here(`components/${name}`, { property: ["params", p] });
    if (!COMPONENT_NAME.test(p)) problems.push(err("component", pat, `'${p}' is not a valid parameter name`, "the document is refused", "Use lower-case words joined by _, up to 24 characters"));
    if (p === "type" || p === "id" || PLACEMENT.has(p)) problems.push(err("component", pat, `the parameter name '${p}' is taken by every instance`, "it names or places the instance, so it cannot be a parameter", "Rename the parameter"));
  }
}

/* A component's own styles: named like a parameter, qualified `<component>.<style>` in at most 32 bytes (the schema's `name`), clear of the document's. */
function checkOwnClasses(doc, name, def, problems) {
  if (!("classes" in def)) return;
  if (!isObj(def.classes)) { problems.push(err("component", here(`components/${name}`, { property: ["classes"] }), "this component's `classes` is not an object", "the document is refused", "Write `classes` as {name: {style...}, ...}")); return; }
  for (const cls of Object.keys(def.classes)) {
    const at = here(`components/${name}/classes/${cls}`);
    if (!COMPONENT_NAME.test(cls)) problems.push(err("component", at, `'${cls}' is not a valid style name`, "the document is refused", "Use lower-case words joined by _, up to 24 characters"));
    else if (`${name}.${cls}`.length > 32) problems.push(err("component", at, `'${name}.${cls}' is longer than 32 characters`, "the panel stores a component's style under that full name", "Shorten the component or the style name"));
    else if (isObj(doc.classes) && `${name}.${cls}` in doc.classes) problems.push(err("component", at, `'${cls}' clashes with the document's style '${name}.${cls}'`, "both would have the same full name", "Rename one of them"));
  }
}

function checkDefRoot(doc, name, def, nesting, problems) {
  const at = here(`components/${name}/root`);
  if ("id" in def.root) problems.push(err("component", { ...at, property: ["id"] }, "a component's root has an `id`", "the root takes each instance's id", "Remove the `id` from the root"));
  if (componentOf(doc, def.root, NODE_TYPES)) problems.push(err("component", at, "this component's root is another component", "a root must be a core node such as a box or a row", "Wrap the inner component in a box"));
  const depth = nesting.depth.get(name);
  if (!nesting.cycle && depth > MAX_DEPTH) problems.push(err("component", here(`components/${name}`), `'${name}' nests ${depth} components deep, past ${MAX_DEPTH}`, "the document is refused", "Flatten the nesting"));
}

/* The params a default reads, on the document as written: a `{"param"}`, or a name in an `expr` or a value string. */
function* defaultReads(value, key) {
  if (isParamRef(value)) yield value.param;
  else if (value && typeof value === "object") for (const [k, member] of Object.entries(value)) yield* defaultReads(member, k);
  else if (typeof value === "string") yield* key === "expr" ? exprNames(value) : valueNames(value);
}

/* A default that reads itself, directly or through other defaults, has no value: the panel reads nothing or refuses the document.
 * A walk on its own stack, as a document writes any number of params. */
function checkParamCycles(name, def, problems) {
  const params = isObj(def.params) ? def.params : {};
  const done = new Set(), onTrail = new Set(), trail = [], left = [];
  const open = (param) => {
    trail.push(param);
    onTrail.add(param);
    left.push([...defaultReads(params[param])]);
  };
  for (const first of Object.keys(params)) {
    if (!done.has(first)) open(first);
    while (left.length) {
      const read = left.at(-1).pop();
      if (read === undefined) {
        const param = trail.pop();
        left.pop();
        onTrail.delete(param);
        done.add(param);
      } else if (onTrail.has(read)) {
        const loop = trail.slice(trail.indexOf(read));
        problems.push(err("component", here(`components/${name}`, { property: ["params", read] }), `the default of \`${read}\` reads itself: ${[...loop.slice(0, 8), read].join(" > ")}`, "it has no value on the panel", "Break the loop"));
        return;
      } else if (!done.has(read) && Object.hasOwn(params, read)) open(read);
    }
  }
}

function checkDefinition(doc, name, def, nesting, problems) {
  const at = here(`components/${name}`);
  if (!COMPONENT_NAME.test(name)) problems.push(err("component", at, `'${name}' is not a valid component name`, "the document is refused", "Use lower-case words joined by _, up to 24 characters"));
  if (NODE_TYPES.has(name)) problems.push(err("component", at, `the component '${name}' has a core node type's name`, "the panel could not tell the two apart", "Rename the component"));
  if (!isObj(def)) { problems.push(err("component", at, "this component is not an object", "the document is refused", "Write it as {params, classes, root}")); return; }
  for (const k of Object.keys(def)) if (k !== "params" && k !== "classes" && k !== "root") problems.push(err("component", here(`components/${name}`, { property: [k] }), `\`${k}\` is not part of a component`, "the document is refused", "Keep only params, classes and root"));
  checkParams(name, def, problems);
  checkOwnClasses(doc, name, def, problems);
  if (!isObj(def.root) || typeof def.root.type !== "string") problems.push(err("component", at, "this component has no `root` node", "there is nothing to draw", "Add a `root` node"));
  else checkDefRoot(doc, name, def, nesting, problems);
}

function checkInstance(doc, path, n, scope, problems) {
  const def = componentOf(doc, n, NODE_TYPES);
  const declared = isObj(def.params) ? def.params : {};
  if (typeof n.id !== "string") problems.push(err("component", here(path), "this component instance has no `id`", "its keys, actions and ids are named after the instance's id", "Give the instance an `id`"));
  if (scope.inEach) problems.push(err("component", here(path), "this component instance is an `each` template", "a copy per item would build every item at once", "Write the template as plain nodes"));
  for (const [k, v] of Object.entries(n)) {
    if (k === "type" || k === "id" || PLACEMENT.has(k)) continue;
    const at = here(path, { property: [k] });
    if (!(k in declared)) {
      const near = nearest(k, Object.keys(declared).filter((name) => !(name in n)));
      const takes = Object.keys(declared).length ? `; '${n.type}' takes ${Object.keys(declared).map((name) => `\`${name}\``).join(", ")}` : `; '${n.type}' takes no parameters`;
      problems.push(err("component", at, `\`${k}\` is not a parameter of '${n.type}'`, "the document is refused", near ? `Did you mean \`${near}\`?` : `Remove it${takes}`, { data: { code: "unknown-param", name: k, options: Object.keys(declared) } }));
    } else if (declared[k] !== null && !bindingLike(v) && kindOf(v) !== kindOf(declared[k])) {
      problems.push(warn("component", at, `\`${k}\` is a ${kindOf(v)} here and a ${kindOf(declared[k])} by default`, "the component may read it wrongly", `Pass a ${kindOf(declared[k])}`, { data: { code: "param-default-kind" } }));
    }
  }
  for (const [p, dflt] of Object.entries(declared)) {
    if (dflt === null && !(p in n)) problems.push(err("component", here(path), `this '${n.type}' has no \`${p}\``, "the component requires it", `Add \`${p}\``, { data: { code: "missing-param", name: p } }));
  }
}

function checkTree(doc, tree, path, body, problems) {
  const declared = body && isObj(doc.components[body].params) ? doc.components[body].params : {};
  for (const [p, n, scope] of walk(tree, path)) {
    if (componentOf(doc, n, NODE_TYPES)) checkInstance(doc, p, n, scope, problems);
    if (n.type === "repeat" && scope.inRepeat && !scope.inShapes) problems.push(err("component", here(p), "this repeat is inside another repeat", "repeats nest only inside a shapes group", "Flatten them into one repeat, or use a shapes group"));
    if (n.type === "repeat" && "binding" in n && (n.children || []).some((c) => [...walk(c)].some(([, m]) => componentOf(doc, m, NODE_TYPES)))) {
      problems.push(err("component", here(p, { property: ["binding"] }), "this repeat of a component has a `binding`", "a component reads its values from parameters", "Pass each copy's values as parameters instead"));
    }
    for (const [segs, name] of paramRefs(n, [])) {
      const at = here(p, { property: segs });
      if (!body) problems.push(err("component", at, "`param` is used outside a component", "there is no parameter to read here", "Use a literal value or a state key"));
      else if (!(name in declared)) problems.push(err("component", at, `'${body}' has no parameter \`${name}\``, "it reads nothing", `Declare \`${name}\` in the component's params`));
    }
  }
}

function strings(v) {
  if (typeof v === "string") return [v];
  return v && typeof v === "object" ? Object.values(v).flatMap(strings) : [];
}

/* Where each style name is read: a component's name, or null for the document's own trees; as a class or as a string handed to an instance or declared as a default. */
function styleUsers(doc) {
  const users = new Map();
  const add = (name, place) => users.set(name, (users.get(name) ?? new Set()).add(place));
  const scan = (place, tree) => {
    for (const [, n] of walk(tree)) {
      nodeStyleNames(n).forEach((r) => add(r, place));
      if (componentOf(doc, n, NODE_TYPES)) for (const [k, v] of Object.entries(n)) if (k !== "type" && k !== "id") strings(v).forEach((r) => add(r, place));
    }
  };
  for (const [, tree] of roots(doc)) scan(null, tree);
  for (const [, tree, comp] of componentTrees(doc)) scan(comp, tree);
  for (const [comp, def] of Object.entries(doc.components)) {
    for (const v of Object.values(isObj(def?.params) ? def.params : {})) strings(v).forEach((r) => add(r, comp));
  }
  return users;
}

/* A component's style read outside it is an error naming the owner; a document style read only by one component, a warning to move it. */
function checkStyleScope(doc, problems) {
  const owners = new Map();
  for (const [comp, def] of Object.entries(doc.components)) for (const cls of Object.keys(ownClasses(def))) owners.set(cls, [...(owners.get(cls) ?? []), comp]);
  const docStyles = isObj(doc.classes) ? doc.classes : {};
  const trees = [...[...roots(doc)].map(([path, tree]) => [path, tree, null]), ...componentTrees(doc)];
  for (const [path, tree, body] of trees) {
    const own = ownClasses(doc.components[body]);
    for (const [p, n] of walk(tree, path)) {
      for (const ref of nodeStyleNames(n)) {
        if (Object.hasOwn(own, ref) || Object.hasOwn(docStyles, ref) || !owners.has(ref)) continue;
        const who = owners.get(ref);
        problems.push(err("component", here(p), `the style '${ref}' belongs to the component ${who.join(" and ")}`, "nothing outside the component can use it",
          "Define it in the document's `classes` instead",
          { data: { code: "style-scope", name: ref, owner: who[0], owners: who } }));
      }
    }
  }
  const users = styleUsers(doc);
  for (const name of Object.keys(docStyles)) {
    const at = [...(users.get(name) ?? [])];
    if (at.length !== 1 || at[0] === null || Object.hasOwn(ownClasses(doc.components[at[0]]), name)) continue;
    problems.push(warn("component", { style: name }, `style '${name}' is used only by the component ${at[0]}`, "it is visible to the whole document for nothing",
      `Move it into ${at[0]}'s own \`classes\``, { data: { code: "style-only-in", name, owner: at[0] }, ref: "UI-69" }));
  }
}

/** A document's components: each definition, each instance's id and parameters, and every `param`. */
export function checkComponents(doc, problems) {
  if (!isObj(doc.components)) {
    if ("components" in doc) problems.push(err("component", here("components"), "`components` is not an object", "the document is refused", "Write it as {name: {params, root}, ...}"));
    return;
  }
  const nesting = componentNesting(doc);
  if (nesting.cycle) {
    const [first] = nesting.cycle;
    problems.push(err("component", here(`components/${first}`), `'${first}' uses itself: ${nesting.cycle.join(" > ")}`, "it would never stop expanding", "Break the loop"));
  }
  for (const [name, def] of Object.entries(doc.components)) checkDefinition(doc, name, def, nesting, problems);
  for (const [path, tree] of roots(doc)) checkTree(doc, tree, path, null, problems);
  for (const [path, tree, name] of componentTrees(doc)) checkTree(doc, tree, path, name, problems);
  checkStyleScope(doc, problems);
}

const NAMING = new Set(["$", "set", "emit"]);

/* `/key` outside a component: a `$`, a drag or `set` key, an emit. */
function* absoluteNames(v, segs, pk = null) {
  if (!v || typeof v !== "object") return;
  for (const [k, x] of Object.entries(v)) {
    if (segs.length === 0 && k === "children") continue;
    const at = [...segs, k];
    if (typeof x === "string") {
      if ((NAMING.has(k) || pk === "on") && x.startsWith("/")) yield [at, x];
    } else if (k === "set" && isObj(x)) {
      yield* Object.keys(x).filter((key) => key.startsWith("/")).map((key) => [[...at, key], key]);
    } else yield* absoluteNames(x, at, k);
  }
}

export function checkAbsolute(doc, problems) {
  for (const [path, n] of walkDoc(doc)) {
    for (const [segs, name] of absoluteNames(n, [])) {
      problems.push(err("component", here(path, { property: segs }), `'${name}' starts with /, outside any component`, "the / reaches past a component's scope, and there is none here", `Write '${name.slice(1)}'`));
    }
  }
}

/* A path's node segments: a pointer's `children/N` reads as a node path's `N`. */
function nodePathSegs(path) {
  const segs = path.split("/");
  return segs.filter((s, i) => s !== "children" || !/^\d+$/.test(segs[i + 1] ?? ""));
}

/* A finding on the written-out document, placed where its source was written. */
function relocate(f, origin) {
  const segs = f.path ? nodePathSegs(f.path) : [];
  let n = segs.length;
  while (n > 0 && !origin.has(segs.slice(0, n).join("/"))) n--;
  if (n === 0) return f;
  const o = origin.get(segs.slice(0, n).join("/"));
  const path = [o.path, ...segs.slice(n)].join("/");
  const tail = String(f.where ?? "").startsWith(f.path) ? f.where.slice(f.path.length) : "";
  const out = { ...f, path, where: path + tail + (o.instance ? ` (in ${o.instance})` : "") };
  if ((out.fix_ops || out.fixLater) && (path !== nodePathSegs(f.path).join("/") || o.instance)) {   // a fix is for the document as written, where this node is not
    delete out.fix_ops;
    delete out.fix_safe;
    delete out.fixLater;
  }
  if (f.related?.path) out.related = relocate(f.related, origin);
  return out;
}

/* A finding on `<component>.<style>` is the component's own `classes/<style>`, worded as written. */
function relocateOwn(f, written, owned) {
  if (!owned.length) return f;
  const [, q] = /^classes\/([^/]+)/.exec(f.path ?? "") ?? [];
  const name = q ?? f.style ?? "";
  const hit = owned.find(([c, cls]) => name === `${c}.${cls}`);
  let out = f;
  if (hit) {
    const path = `components/${hit[0]}/classes/${hit[1]}${q ? f.path.slice(`classes/${q}`.length) : ""}`;
    const { style, fix_ops: movedOps, fix_safe: movedSafe, fixLater: movedLater, ...rest } = f;   // a fix is for the style under its old name
    out = { ...rest, path, where: path + (q && String(f.where).startsWith(f.path) ? f.where.slice(f.path.length) : "") };
  }
  for (const [c, cls] of owned) {
    const as = `'${c}.${cls}'`;
    if (out.message.includes(as)) out = { ...out, message: out.message.split(as).join(`'${cls}' (in ${c})`) };
  }
  return out;
}

/* The member `segment` of `container`: a numbered segment of a node is its child. */
const child = (container, segment) => (/^\d+$/.test(segment) && !Array.isArray(container) ? container?.children?.[Number(segment)] : container?.[segment]);
const pathValue = (doc, path) => path.split("/").reduce(child, doc);

/* The `expr` a finding's token counts in: its property's string, or that property's `expr`. */
function exprText(doc, f) {
  let value = pathValue(doc, f.path);
  for (const segment of f.property ?? []) value = value?.[segment];
  return typeof value === "string" ? value : typeof value?.expr === "string" ? value.expr : null;
}

/* A token counts in the expression as expanded (scoped names, params filled in); placed on the one
 * written, it moves to the same fault there, or is dropped rather than mark other characters. */
function retoken(g, f, written, expanded) {
  if (!g.token || !f.path) return g;
  const src = exprText(written, g);
  if (src === exprText(expanded, f)) return g;
  const e = f.data?.code && src !== null ? scanExpr(src).error : null;
  const { token, ...rest } = g;
  return e && e.code === f.data.code ? { ...rest, token: tokenOf(e) } : rest;
}

const shown = (value) => (typeof value === "string" ? JSON.stringify(value.length > 16 ? `${value.slice(0, 15)}…` : value) : Array.isArray(value) ? "a list" : isObj(value) ? "an object" : String(value));

/* Who wrote a parameter's value: the instance's key, or the definition's default - the name for a finding and the place it belongs. */
function passedBy(from, expansion) {
  if (from.node) return { who: `\`${from.name}\` of '${from.node.type}' ${from.node.id}`, place: here(expansion.uses.get(from.node) ?? "root", { property: [from.name] }) };
  return { who: `the default of \`${from.name}\` in '${from.component}'`, place: here(`components/${from.component}`, { property: ["params", from.name] }) };
}

/* The parameter whose value fills the place a finding on the written-out document names: `{from, key, value, rest}`, `rest` the segments below that place. */
function parameterSiteOf(finding, expansion) {
  const segments = [...(finding.path ?? "").split("/"), ...(finding.property ?? [])];
  let holder = expansion.doc;
  for (let depth = 0; depth < segments.length; depth++) {
    const from = expansion.sites.get(holder)?.get(segments[depth]);
    if (from) return { from, key: segments[depth], value: holder[segments[depth]], rest: segments.length - depth - 1 };
    holder = child(holder, segments[depth]);
  }
  return null;
}

/* A kind refusal: the schema's general one (a specific one, such as a bare `expr`, says more where it stands) or a state value's. */
const refusesKind = (found) => found.severity === "error" && (found.rule === "state-kind" || (found.rule === "schema" && !found.data?.code));

/* A refusal at a place a parameter filled is said of the parameter, on the instance that passed it. */
function blameParameter(placed, original, expansion) {
  const hit = refusesKind(original) ? parameterSiteOf(original, expansion) : null;
  if (!hit || (original.rule === "schema" && hit.rest > 0)) return placed;
  const { who, place } = passedBy(hit.from, expansion);
  if (original.rule === "state-kind") {
    const { key, property, got, wanted } = original.data;
    return err("state-kind", place, `${who} reads '${key}', a ${got} in the state, where \`${property}\` takes ${wanted}`, "the panel reads that place's default, not the value", original.fix,
      { ref: "UI-142", data: { code: "param-state-kind" } });
  }
  const flag = FLAG_KEYS.has(hit.key);   // a number reaches a flag as a number, which the engine reads as not true
  return err("component", place, `${who} is ${shown(hit.value)}, which \`${hit.key}\` in the component does not take`, flag ? "a flag is true or false or a value string" : "the document is refused",
    flag ? "Pass true, false or a value string such as {x == 1}" : `Pass a value \`${hit.key}\` takes`, { ref: "UI-142", data: { code: "param-kind" } });
}

/* A parameter an expression reads as a number, passed as something else: the panel reads 0. */
function checkMisreads(expansion, problems) {
  const said = new Set();   // a copy of a repeat, or a second read in one expression, says it again
  for (const { from, value } of expansion.misreads) {
    const { who, place } = passedBy(from, expansion);
    const key = `${place.path} ${who}`;
    if (said.has(key)) continue;
    said.add(key);
    problems.push(err("component", place, `${who} is ${shown(value)}, which an expression in the component reads as a number`, "it reads 0", "Pass a number, a state key or an `expr`",
      { ref: "UI-142", data: { code: "param-expr-kind" } }));
  }
}

/* The default-kind warning on a parameter an error already names. */
function withoutSuperseded(problems) {
  const named = new Set(problems.filter((found) => found.data?.code?.startsWith("param-") && found.data.code !== "param-default-kind").map((found) => `${found.path} ${found.property}`));
  return problems.filter((found) => found.data?.code !== "param-default-kind" || !named.has(`${found.path} ${found.property}`));
}

/* A repeat of instances is unrolled before the schema reads it, so a written count past the schema's 0 to 255
 * (or no whole number) is held here: the panel builds 255 copies and logs F171, never the count written. */
function checkInstanceCounts(counts, problems) {
  const { minimum, maximum } = lumilangSchema.$defs.node_repeat.properties.count;
  for (const { count, path } of counts) {
    if (Number.isInteger(count) && count >= minimum && count <= maximum) continue;
    const [what, fix] = !Number.isInteger(count) ? [`${JSON.stringify(count)} is not a whole number`, `Write a whole number from ${minimum} to ${maximum}`]
      : count > maximum ? [`${count} is above the greatest value, ${maximum}`, `Use ${maximum} or less`] : [`${count} is below the least value, ${minimum}`, `Use ${minimum} or more`];
    problems.push(err("schema", here(path, { property: ["count"] }), what, "the document is refused", fix));
  }
}

function checkWithComponents(written, opts) {
  const problems = [];
  checkComponents(written, problems);
  checkAbsolute(written, problems);
  checkWidgetDepth(written, problems);
  if (problems.some((f) => f.severity === "error")) return problems;
  const ex = expand(written, NODE_TYPES);
  if (ex.endless) return [...problems, err("component", here("components"), `the components write out more than ${WRITTEN_MAX} values`, "the panel refuses the document", "Use fewer instances, or defaults that read fewer params")];
  if (ex.tooBig) return [...problems, err("component", here("components"), "nested instance ids add up to over 96 characters", "the panel cannot name the keys inside", "Shorten the instances' ids")];
  checkInstanceCounts(ex.counts, problems);
  checkMisreads(ex, problems);
  const owned = Object.entries(written.components).flatMap(([c, def]) => Object.keys(ownClasses(def)).map((cls) => [c, cls]));
  const seen = new Set();
  for (const f of checkRaw(ex.doc, { ...opts, expanded: true })) {
    if (f.data?.code === "names") continue;   // each parameter is a program of its own on the panel, held to its eight keys where it is written (compileValue)
    const placed = blameParameter(retoken(relocateOwn(relocate(f, ex.origin), written, owned), f, written, ex.doc), f, ex);
    const key = JSON.stringify([placed.rule, placed.path, placed.property, placed.style, placed.message]);
    if (!seen.has(key)) problems.push(placed);
    seen.add(key);
  }
  return withoutSuperseded(problems);
}

/* A finding inside what a library inlined, placed on the `use` entry that brought it, named as the document names it. */
function relocateLib(f, origin) {
  const m = /^components\/([^/]+)/.exec(f.path ?? "");
  const o = m ? origin.components.get(m[1]) : f.style ? origin.classes.get(f.style) : null;
  if (!o) return f;
  const { style, property, token, fix_ops: movedOps, fix_safe: movedSafe, fixLater: movedLater, ...rest } = f;
  const tail = m && typeof f.where === "string" ? f.where.slice(m[0].length) : "";
  return { ...rest, path: o.at, where: `${o.name}${tail} (${o.lib})` };
}

/* A document with `use`: its libraries inlined (FMT-5), then checked as the document written out. */
function checkWithLibraries(written, opts) {
  const r = inlineLibraries(written, opts.libs ?? []);
  if (r.problems.length) return r.problems;
  /* A library's class read by one of its components here is shared by others the document does not use: its place is the library's call. */
  const own = (f) => !(f.data?.code === "style-only-in" && r.origin.classes.has(f.style));
  return checkRaw(r.doc, opts).filter(own).map((f) => relocateLib(f, r.origin));
}

// --- a member name once (SEC-7) --------------------------------

const pointer = (path, name) => `${path}/${String(name).replace(/~/g, "~0").replace(/\//g, "~1")}`;

/** Every member name said twice in one object of the JSON `text`, decoded (`"ty\u0070e"` is `type`), as
 * `{ path, name }`. JSON.parse keeps the last; the panel refuses the document, so a reader keeping either one
 * would have checked another document. `text` must parse. */
export function duplicateKeys(text) {
  const found = [], open = [];
  let key = null;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i], top = open[open.length - 1];
    const at = () => (!top ? "" : top.names ? pointer(top.path, key) : pointer(top.path, top.index));
    if (ch === "{" || ch === "[") open.push({ path: at(), names: ch === "{" ? new Set() : null, index: 0, expectKey: ch === "{" });
    else if (ch === "}" || ch === "]") open.pop();
    else if (ch === "," && top) { if (top.names) top.expectKey = true; else top.index++; }
    else if (ch === '"') {
      const start = i++;
      while (i < text.length && text[i] !== '"') i += text[i] === "\\" ? 2 : 1;
      if (i >= text.length) break;   // unterminated: JSON.parse names the fault
      if (top?.names && top.expectKey) {
        key = JSON.parse(text.slice(start, i + 1));
        if (top.names.has(key)) found.push({ path: pointer(top.path, key), name: key });
        top.names.add(key);
        top.expectKey = false;
      }
    }
  }
  return found;
}

const twiceFindings = (text, what) => duplicateKeys(text).map(({ path, name }) => err("duplicate-key", here(path),
  `'${name}' is named twice in one object of the ${what}`, "the panel refuses it, so the one checked is not the one drawn",
  "Keep one of the two", { ref: "SEC-7" }));

// --- a document that arrives as text ------------------------------------------

/**
 * A document's text as it is read: `{ text, findings }`. A code fence round the document, and a line of text beside
 * the fence, are taken off (`text` is the bare document; one info finding each says so). Text that is not exactly one
 * wrapping fence round a document (two fences, a fence never closed, a fence marked with another language, text
 * beside the document) is an error finding, and `text` stays as given. A document that is already bare is given back
 * with no finding. Every command that reads a document file and every `checkText` call goes through this.
 */
export function documentText(raw) {
  const u = unfence(raw);
  const p = u.problem;
  if (p?.kind === "many") {
    return { text: raw, findings: [err("code-fence-many", {}, `the text holds ${p.count} code fences`, "which one is the document is unclear, so nothing was checked", "Send one document only, with no code fence")] };
  }
  if (p?.kind === "open") {
    return { text: raw, findings: [err("code-fence-open", { where: `line ${p.line}` }, "the code fence is never closed", "where the document ends is unclear, so nothing was checked", "Close the fence, or send the document without one")] };
  }
  if (p?.kind === "tag") {
    return { text: raw, findings: [err("code-fence-tag", { where: `line ${p.line}` }, `the code fence is marked '${p.name}'`, "only a json fence is taken off, so nothing was checked", "Send the document as bare JSON")] };
  }
  if (p?.kind === "text") {
    return { text: raw, findings: [err("document-text", { where: `line ${p.line}` }, `'${p.name}' stands outside the document`, "a document is bare JSON, so the text cannot be read as one", "Send the document only, with no text around it")] };
  }
  if (!u.removed) return { text: raw, findings: [] };
  const findings = [info("code-fence", { where: `line ${u.line}` }, "the document is wrapped in a code fence", "a document is bare JSON, so the fence around it was removed", "Reply with the document only, without a code fence")];
  if (u.prose) {
    findings.push(info("fence-text", { where: `line ${u.prose.line}` }, `'${u.prose.name}' stands outside the code fence`, "a document is bare JSON, so that line was removed with the fence", "Reply with the document only, without text around it"));
  }
  return { text: u.text, findings };
}

/** check() on a document's text and, as `opts.stateText`, its state's: a code fence round the document is taken off
 * first (documentText), and a member name said twice in either is refused before anything else, since a parsed
 * object can no longer show it. */
export function checkText(text, opts = {}) {
  const { stateText, ...rest } = opts;
  const read = documentText(text);
  if (read.findings.some((f) => f.severity === "error")) return read.findings;
  const twice = [...twiceFindings(read.text, "document"), ...(stateText ? twiceFindings(stateText, "state") : [])];
  if (twice.length) return [...read.findings, ...twice];
  return [...read.findings, ...check(JSON.parse(read.text), stateText ? { ...rest, state: JSON.parse(stateText) } : rest)];
}

// --- entry point ------------------------------------------------------------

/** Every check, schema first, as findings (see finding()). `opts`: `manifest`, `state` (parsed), `still`,
 * `libs` (the libraries a `use` resolves against, each with its sha256; libload.js reads them),
 * `icons` (a provider's icon list, `[{name, w, h}]`, so the names an `icons.provider` serves are checked). */
export function check(notes, opts = {}) {
  if (notes === null || typeof notes !== "object") {   // a list is for the schema to name
    return [err("schema", here("root"), `the document is ${notes === null ? "null" : `the ${typeof notes} ${JSON.stringify(notes)}`}`,
      "a document is one JSON object, so nothing was checked", "Write the document as one object, `{ \"lumilang\": 1, ... }`")];
  }
  /* A document nested past the panel's limit is refused first and alone: every check below walks the tree. */
  const tooDeep = [];
  checkDepth(notes, tooDeep);
  if (tooDeep.length) return tooDeep;
  const written = dropNotes(notes);
  const state = opts.state ? { ...opts, state: dropNotes(opts.state) } : opts;
  const low = lowerValues(written, state.state ?? null);
  const libs = state.libs ? readLibraries(written, state.libs) : null;   /* lowering every held library cost more than the document */
  const libLow = libs ? libs.map((lib) => lowerValues(dropNotes(lib), state.state ?? null)) : null;
  /* What the panel would show as written, and what it no longer reads as a value, are all there is to say until they are mended. */
  const used = usedLibraries(written);
  const stop = [...valueRefusals(low.problems), ...(libLow ?? []).flatMap((l, k) => (used.has(dropNotes(libs[k]).lib) ? valueRefusals(l.problems, `${dropNotes(libs[k]).lib}@${dropNotes(libs[k]).version}`) : [])), ...oldFormFindings(written, state.libs)];
  if (stop.length) return [...stop, ...scriptFinding(written)];
  const read = libLow ? { ...state, libs: libLow.map((l) => l.doc) } : state;
  const lift = liftPaint(low.doc);
  const found = [...keepApplicable(written, lift.problems.map(({ rule, path, property, what, why, fix, to }) => {
    const finding = err(rule, here(path, { property }), what, why, fix);
    const from = to ? pointerOfPath(written, path, property) : null;   // a misspelt paint key is its kebab-case word: moved in place, nothing else changes
    return from ? { ...finding, fix_ops: [{ op: "move", from, path: `${from.slice(0, from.lastIndexOf("/"))}/${to}` }], fix_safe: true } : finding;
  })),
    ...intoWritten(onlyWrittenOps(withFixOps(lift.doc, checkRaw(lift.doc, { ...read, textReads: low.textReads })).map((f) => unrename(unlift(f, lift.lifted), lift.renames)), low), low)
      .filter((f) => !(isObj(written) && "script" in written && f.rule === "schema" && f.where === "script"))];
  const taken = new Set([...Object.keys(isObj(state.state) ? state.state : {}), ...exprNamesOf(written)]);
  for (const finding of found.filter((each) => each.data?.code === "group-size-name" || each.data?.code === "rule-name-binding")) {   /* renamed in the forms the document is written in */
    while (taken.has(finding.data.to)) finding.data.to += "_";   // the new name takes no state key and nothing an expression reads
    finding.fix = `Rename the binding and what reads it, to '${finding.data.to}'`;
    /* a repeat's own `i` and `total` inside the group are the built-ins, which a rename would turn into the binding */
    const at = pointerOfPath(written, finding.path, []), renamed = at === null || ["i", "total"].includes(finding.data.from) ? null : groupRenamed(valueAtPointer(written, at), finding.data);
    if (renamed) Object.assign(finding, { fix_ops: [{ op: "replace", path: at, value: renamed }], fix_safe: true });
    taken.add(finding.data.to);
  }
  writtenFixes(written, found);
  pointIndexFixes(written, found, state.state);
  dragEmitFixes(written, found);
  bareValueFixes(written, found, state.state);
  centredBoxFixes(written, found);
  found.push(...uptimeWarnings(low.warnings));
  /* On `written`: lowering reads a default's own params as state keys, the panel reads them as the params. */
  for (const [name, def] of Object.entries(isObj(written?.components) ? written.components : {})) if (isObj(def)) checkParamCycles(name, def, found);
  found.push(...scriptFinding(written));
  const { nodes, keys, first } = styleCount(written);
  if (nodes) found.push(info("style-object", here(first, { property: ["style"] }), `${nodes} node${nodes === 1 ? "" : "s"} write${nodes === 1 ? "s" : ""} paint in a \`style\` object (${keys} key${keys === 1 ? "" : "s"})`,
    "paint keys go straight on the node, and `style` is read for now", "Run `lumilangcheck --fix`, or write the keys on the node"));
  const renames = lift.renames.length ? liftPaint(written).renames : [];   // placed where the document as written has them
  found.push(...oldNameFindings(renames));
  const snake = snakeCount(written);
  /* a warning, so an editor shows it: the panel ignores a snake_case key (its log: "not read here") until --fix renames it */
  if (snake.nodes) {
    const ops = renames.filter(({ from }) => !isOldName(from)).map(renameOp);
    found.push({ ...warn("style-key-snake", here(snake.first, {}), `${snake.nodes} node${snake.nodes === 1 ? "" : "s"} write${snake.nodes === 1 ? "s" : ""} ${snake.keys} word${snake.keys === 1 ? "" : "s"} in snake_case`,
      "LumiLang words are kebab-case, such as `background-color`, and the panel reads only that", "Rename each in kebab-case: `lumilangcheck --fix` does all of them"), ...(ops.length ? { fix_ops: ops, fix_safe: true } : {}) });
  }
  return found;
}

/** liftPaint's rename as a patch operation. They apply in its order: a parent's first, since a child's path already uses the parent's new word. */
const renameOp = ({ from, to, ptr, value }) => {
  const parent = ptr.slice(0, ptr.lastIndexOf("/"));
  return value ? { op: "replace", path: ptr, value: to } : { op: "move", from: `${parent}/${pointerOf([from]).slice(1)}`, path: `${parent}/${pointerOf([to]).slice(1)}` };
};

/** Each key written under the name it had before (old-form-exceptions.json `renamed`): it is drawn, and `--fix` writes the new name. */
const oldNameFindings = (renames) => renames.filter(({ from }) => isOldName(from)).map((rename) => {
  const pointer = `${rename.ptr.slice(0, rename.ptr.lastIndexOf("/"))}/${rename.from}`;
  return warn("old-name", placeOf(pointer), `\`${rename.from}\` is now called \`${rename.to}\``, "the old name is read for now and will stop working", `Write \`${rename.to}\``, { fix_ops: [renameOp(rename)], fix_safe: true });
});

/** g.uptime is milliseconds modulo 15,120,000 (4 h 12 min): a value that repeats with a period that does not divide it jumps where the clock wraps. */
const uptimeWarnings = (warnings) => warnings.map(({ pointer, at, end, period }) => warn("uptime-period", { ...placeOf(pointer), token: { at, end: Math.max(end, at + 1) } },
  `this expression of g.uptime repeats every ${period} ms`, `its period does not divide ${VALUE_LIMITS.uptimeWrap} ms, so it jumps when the clock wraps`,
  `Use a period that divides ${VALUE_LIMITS.uptimeWrap}, such as 1000, 500, 250, 150, 100 or 7000`, { pointer, ref: "UI-89" }));

/** A document with a top-level `script`: LumiLang documents carry none. */
const scriptFinding = (doc) => (isObj(doc) && "script" in doc ? [err("script", here("root"), "this document has a `script`", "LumiLang documents carry no script; drive the screen from outside (state and events)", "Remove `script`, and write state and send events from outside")] : []);

// --- the finding helpers of the value language (FMT-29, V5.1) -------------------------------

/** A finding's place for the JSON pointer of a string: the node it sits on and the properties below it. */
function placeOf(pointer) {
  const segs = segmentsOf(pointer), path = [];
  let i = 0;
  if (segs[0] === "root") { path.push("root"); i = 1; }
  else if ((segs[0] === "layers" || segs[0] === "components") && segs[2] === "root") { path.push(segs[0], segs[1], "root"); i = 3; }
  while (path.length && segs[i] === "children" && /^\d+$/.test(segs[i + 1] ?? "")) { path.push(segs[i + 1]); i += 2; }
  const property = (path.length ? segs.slice(i) : segs.slice(1)).map((seg) => (/^\d+$/.test(seg) ? Number(seg) : seg));
  const node = path.length ? path.join("/") : segs[0] ?? "root";
  return here(node, { where: property.length ? `${node}.${property.join(".")}` : node, property });
}

/** What the panel would show as written, as findings: where the brace stops compiling, or the limit it passes. */
/* A value past one of the engine's sizes (fvalue.js VALUE_LIMITS) names its property and the two ways to make it smaller. */
const OVER_SIZE = new Set(["value-length", "value-texts", "value-program"]);
const SPLIT_VALUE = "Split it into labels shown by `hidden`, or keep the words in a state value";
const sized = (rule, pointer, what, fix) => {
  if (!OVER_SIZE.has(rule)) return [what, fix];
  const key = pointer ? propertyOf(pointer) : "";
  return [key ? what.replace(/^this value /, `\`${key}\` `) : what, SPLIT_VALUE];
};
const valueRefusals = (problems, lib = null) => problems.map(({ rule, pointer, what: said, why, fix: offered, at, end, number }) => {
  const [what, fix] = sized(rule, pointer, said, offered);
  return err(rule, lib ? here(lib, { where: `${lib} ${pointer.slice(1).replaceAll("/", ".")}` }) : { ...placeOf(pointer), ...(at === undefined ? {} : { token: { at, end: Math.max(end, at + 1) } }) }, what, why, fix,
    { pointer, ref: "FMT-29", data: { code: rule, ...(number === undefined ? {} : { number }) } });
});

/** The names of the libraries a document's `use` takes: only those are its to refuse. */
/** The held libraries a document can read: those its `use` names once its kinds are lowered (a `scale` takes std),
 * those they `use` in turn, and every store library (its `use` names an item, not a library). */
export function readLibraries(doc, libs) {
  const bodies = libs.map(dropNotes);
  const read = usedLibraries(lowerKinds(doc, bodies).doc);
  for (const name of read) for (const body of bodies) if (body.lib === name) for (const more of usedLibraries(body)) read.add(more);
  return libs.filter((lib, index) => read.has(bodies[index].lib) || bodies[index].store);
}

const usedLibraries = (doc) => new Set(Object.values(isObj(doc?.use) ? doc.use : {}).map((u) => /^([a-z][a-z0-9_]*)@/.exec(isObj(u) ? u.lib : u)?.[1]).filter(Boolean));

/** One finding for each value still written as an object or a list. */
function oldFormFindings(doc, libs = []) {
  const out = [];
  const one = (pointer, where) => err("old-value-form", where ?? placeOf(pointer), "this value is an object or a list",
    "the panel reads a value as one string, with its expression in braces", "Write a string such as `\"{temp}\"` or `\"Temp {fixed(temp, 1)} °C\"`", { pointer, ref: "FMT-29" });
  for (const { pointer } of oldValueForms(doc)) out.push(one(pointer));
  const used = usedLibraries(doc);
  for (const lib of libs) {
    const body = dropNotes(lib);
    if (!used.has(body.lib)) continue;   /* a library the document does not use is not this document's to refuse */
    for (const { pointer } of oldValueForms({ components: body.components, classes: body.classes })) {
      out.push(one(pointer, here(`${body.lib}@${body.version}`, { where: `${body.lib}@${body.version} ${pointer.slice(1).replaceAll("/", ".")}` })));
    }
  }
  return out;
}

/** The value at JSON pointer `pointer` of `doc`. */
const valueAtPointer = (doc, pointer) => segmentsOf(pointer).reduce((x, k) => (x == null ? undefined : x[k]), doc);

/** A finding on a place lowerValues made out of a string, placed on the string: the property it was written under, and the key it names inside that string. */
function intoWritten(found, low) {
  if (!low?.changed.length) return found;
  return found.map((f) => {
    if (typeof f.path !== "string" || !Array.isArray(f.property)) return f;
    const at = pointerOfPath(low.doc, f.path, f.property);
    if (at === null) return f;
    const own = low.changed.find((c) => at === c || at.startsWith(`${c}/`)) ?? low.alias.get(at.replace(/\/(\$|expr|state)$/, "/$1"));
    if (own === undefined) return f;
    const sp = low.spans.get(own), place = placeOf(own);
    const lowered = valueAtPointer(low.doc, at);
    const names = sp ? Object.keys(sp.names) : [];
    const text = typeof lowered === "string" ? lowered : isObj(lowered) && typeof lowered.expr === "string" ? lowered.expr : null;
    const name = f.token && text !== null ? text.slice(f.token.at, f.token.end) : typeof lowered === "string" && !/\s/.test(lowered) ? lowered
      : isObj(lowered) && typeof lowered.$ === "string" ? lowered.$ : f.data?.key ?? (names.length === 1 ? names[0] : undefined);
    const hit = sp && name !== undefined ? sp.names[name] : undefined;
    const { token: dropped, ...without } = f;
    return { ...without, path: place.path, property: place.property, ...(hit ? { token: { at: hit.at, end: hit.end } } : {}) };
  });
}

/** Fixes that name a place inside a string lowerValues read are for the document as lowered, not as written: a key renamed in a value becomes the string written with the new key. */
function onlyWrittenOps(found, low) {
  if (!low?.changed.length) return found;
  const inside = (path) => low.changed.some((p) => path === p || path.startsWith(`${p}/`));
  return found.map((f) => {
    if (!f.fix_ops?.some((op) => inside(op.path) || (op.from && inside(op.from)))) return f;
    const ops = f.fix_ops.map((op) => {
      const own = op.op === "replace" && op.path.endsWith("/$") ? op.path.slice(0, -2) : null;
      const sp = own !== null && low.changed.includes(own) ? low.spans.get(own) : null;
      const was = own !== null ? valueAtPointer(low.doc, own)?.$ : undefined;
      const hit = sp && was !== undefined ? sp.names[was] : undefined;
      return hit && typeof op.value === "string" ? { op: "replace", path: own, value: sp.source.slice(0, hit.at) + op.value + sp.source.slice(hit.end) } : op;
    });
    if (ops.some((op) => inside(op.path) && !low.changed.includes(op.path) && !(op.from === undefined && low.changed.includes(op.path)))) {
      const { fix_ops: dropped, fix_safe: safe, ...rest } = f;
      return rest;
    }
    return { ...f, fix_ops: ops };
  });
}

/** Each finding that names its fix (`fixLater`) as a ready doc_patch operation on `doc`, `fix_ops`, with `fix_safe` where the change cannot alter what was meant; an operation that does not apply to `doc` is dropped. */
function withFixOps(doc, findings) {
  const kept = findings.map((finding) => {
    if (!finding.fixLater) return finding;
    const { fixLater, ...rest } = finding;
    const ops = [];
    for (const { op, property, value, from } of [fixLater].flat()) {
      const place = op === "add" || op === "move" ? pointerOfPath(doc, finding.path, property.slice(0, -1)) : pointerOfPath(doc, finding.path, property);
      const source = from && pointerOfPath(doc, finding.path, from);
      if (place === null || source === null) return rest;
      if (op === "move") ops.push({ op, from: source, path: `${place}${pointerOf([property.at(-1)])}` });
      else ops.push({ op, path: op === "add" ? `${place}${pointerOf([property.at(-1)])}` : place, value });
    }
    return { ...rest, fix_ops: ops, fix_safe: [fixLater].flat().every((later) => later.safe === true) };
  });
  return isObj(doc) ? keepApplicable(doc, kept) : kept;
}

/* `written` has no notes and `opts.state` none: check() strips them once. */
function checkRaw(written, opts = {}) {
  if (isObj(written) && "use" in written) return checkWithLibraries(written, opts);
  if (isObj(written) && "components" in written) return checkWithComponents(written, opts);
  const problems = [];
  const shaped = new Set();
  if (isObj(written)) {
    checkRetiredMotion(written, problems);
    for (const p of checkWhileShape(written, problems)) shaped.add(p);
    for (const p of checkReaction(written, problems)) shaped.add(p);
  }
  /* Token names are the theme contract's (#1440): another firmware's swaps the schema's enums. */
  const contract = opts.themeContract ?? themeContract, schema = schemaFor(lumilangSchema, contract);
  if (schema !== lumilangSchema) init(schema);
  try { checkSchema(written, problems, opts.manifest ?? null); } finally { if (schema !== lumilangSchema) init(lumilangSchema); }
  explainTokens(schema, contract, written, problems);
  /* A specific word on a `while` entry or an `on` motion stands for the schema's generic ones under it. */
  for (let i = problems.length - 1; i >= 0; i--) {
    const f = problems[i];
    if (f.rule === "schema" && f.data && [...shaped].some((p) => [f.path, f.where].some((at) => at === p || at?.startsWith(`${p}/`)))) problems.splice(i, 1);
  }
  if (problems.some((f) => f.rule === "schema")) {
    if (isObj(written)) replacePortWordRefusals(written, problems);
    return problems;
  }
  const doc = inlineAsClasses(written);
  checkDepth(doc, problems);
  if (!opts.expanded) checkWidgetDepth(doc, problems);
  checkIds(doc, problems);
  checkObjectPositions(doc, problems);
  checkImageAges(doc, problems);
  checkAbsolute(doc, problems);
  checkArc(doc, problems);
  checkLine(doc, problems);
  checkExprs(doc, problems, opts.state ?? null);
  checkEase(doc, problems);
  checkHeldRepeat(doc, problems);
  checkRepeatRuns(written, problems);
  checkShapes(doc, problems);
  checkKindKeys(doc, problems);
  checkDeadValues(doc, problems);
  checkAt(doc, problems);
  checkPolar(doc, opts.manifest ?? null, problems);
  checkTextOnly(doc, problems);
  checkArcValue(doc, problems);
  checkPointsSize(doc, problems);
  checkGrad(doc, problems);
  checkPaint(doc, problems);
  checkShadow(doc, problems);
  checkShadowClip(doc, problems);
  checkRoute(doc, problems);
  checkLayers(doc, problems);
  checkInput(doc, problems);
  checkRepeat(doc, problems);
  checkRepeatElements(doc, problems);
  checkPointIndex(doc, problems);
  checkSwipe(doc, problems);
  checkPercentOfHug(doc, problems);
  checkDrag(doc, opts.manifest ?? null, problems);
  checkSetLimits(doc, problems);
  checkQuotedNumbers(doc, problems);
  checkSystemVerbs(doc, opts.manifest ?? null, problems);
  checkHit(doc, problems);
  checkTouch(doc, opts.manifest ?? null, problems);
  checkScene3d(doc, problems);
  checkFastPatch(doc, problems);
  checkPercent(doc, problems);
  checkScrollIds(doc, problems);
  checkCache(doc, problems);
  checkGrowAxis(doc, problems);
  checkMargin(doc, problems);
  checkZeroSize(doc, problems);
  checkStableText(doc, problems);
  checkGrid(doc, problems);
  checkStyleDup(doc, problems);
  checkFontRoles(doc, problems);
  checkBindings(doc, opts.state ?? null, problems, opts.textReads);
  const man = opts.manifest ?? null;
  checkGlobals(doc, man, problems);
  checkTickAlias(doc, problems);
  checkShared(doc, problems, opts.textReads);
  checkMotion(doc, man, problems, opts.still ?? false);
  if (man) {
    if (Array.isArray(man.features) && !man.features.includes("inline_values")) problems.push(err("capability", here("root"), "this panel does not announce `inline_values`", "it would show every value in braces as written", "Update the panel, or target one that announces `inline_values`"));
    checkCapability(doc, man, problems);
    checkBudget(doc, man, problems);
  }
  checkIcons(doc, man, opts.icons ?? null, problems);
  checkWhile(doc, problems, man);
  return problems;
}
