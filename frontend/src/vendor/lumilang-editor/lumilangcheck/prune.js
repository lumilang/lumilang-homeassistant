/* What a document sends of an inlined library component: the parts no use of it in the document can show are left out,
 * and then the params nothing reads any more. A part is a node in a shapes group (or in a repeat there) whose `hidden`
 * is true, or a repeat whose count is 0, for every instance's literal params and, inside a repeat, for every index. The
 * panel draws the same picture from fewer nodes: a part it never shows still costs its parse. A library holds parts for
 * every way it is used (a scale's numbers, its end ticks), a document uses some of them. @req FMT-5 */
import { compileValue, evalValue } from "./fvalue.js";

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const isRef = (v) => isObj(v) && typeof v.param === "string" && Object.keys(v).length === 1;
/** Keys that can show a node a literal `hidden` hides, or that something else may name. */
const LIVE = ["when", "while", "id", "on", "drag", "press"];

/** Whether a compiled value reads the index or the count (`i`, `total`). */
function readsIndex(n) {
  if (!n || typeof n !== "object") return false;
  if (n.t === "i" || n.t === "total") return true;
  return Object.values(n).some((v) => (Array.isArray(v) ? v.some(readsIndex) : typeof v === "object" && readsIndex(v)));
}

/** The number `v` is for the params `env` (and the index `at`: {as, k, total}), or undefined where it reads anything else. */
function numberOf(v, env, at) {
  if (typeof v === "number") return v;
  if (typeof v === "boolean") return v ? 1 : 0;
  if (isRef(v)) return typeof env[v.param] === "number" ? env[v.param] : undefined;
  if (typeof v !== "string" || !v.includes("{")) return undefined;
  const c = compileValue(v);
  if (c.kind !== "ok" || c.tick || c.units.length || c.unitKeys.length) return undefined;
  if (!c.names.every((x) => (at && x === at.as) || typeof env[x] === "number")) return undefined;
  if (!at && readsIndex(c.ast)) return undefined;
  const r = evalValue(c, { lookup: (x) => (at && x === at.as ? at.k : env[x]), i: at?.k, total: at?.total });
  return r.text || r.nil || r.missing || Number.isNaN(r.num) ? undefined : r.num;
}

/** The params `n`, an instance of `def`, fixes as numbers: literal defaults and literals it writes, then each default
 * that reads only those; a param it writes as anything else (a state binding, a reading expression) is unknown. */
export function knownParams(def, n) {
  const env = {};
  const params = isObj(def.params) ? def.params : {};
  for (const [k, v] of Object.entries(params)) if (typeof v === "number" || typeof v === "boolean") env[k] = +v;
  for (const [k, v] of Object.entries(n)) {
    if (!Object.hasOwn(params, k)) continue;
    const x = numberOf(v, {}, null);
    if (x === undefined) delete env[k]; else env[k] = x;
  }
  for (let moved = true, round = 0; moved && round < 16; round++) {
    moved = false;
    for (const [k, v] of Object.entries(params)) {
      if (Object.hasOwn(env, k) || Object.hasOwn(n, k)) continue;
      const x = numberOf(v, env, null);
      if (x !== undefined) { env[k] = x; moved = true; }
    }
  }
  return env;
}

/** Whether the part `node` is never shown for the params `env` at the index `at`. */
function dead(node, env, at) {
  if (!isObj(node) || LIVE.some((k) => Object.hasOwn(node, k))) return false;
  if (node.type === "repeat") {
    const n = numberOf(node.count, env, at);
    if (n === undefined || n > 255) return false;
    if (n < 1) return true;
    const kids = Array.isArray(node.children) ? node.children : [];
    const count = Math.trunc(n);
    return kids.every((c) => Array.from({ length: count }, (_, k) => k).every((k) => dead(c, env, { as: node.as, k, total: count })));
  }
  if (!Object.hasOwn(node, "hidden")) return false;
  const h = numberOf(node.hidden, env, at);
  return h !== undefined && h !== 0;
}

/** `node`'s children inside a shapes group with the parts dead for every `envs` entry dropped (in place); `at` is the
 * enclosing repeat's index set for each entry: a list of {as, k, total} or null outside a repeat. */
function prunePart(node, envs, inShapes, ats) {
  if (!isObj(node)) return 0;
  let dropped = 0;
  if (Array.isArray(node.children)) {
    const shapes = inShapes || node.type === "shapes";
    if (shapes) {
      const keep = node.children.filter((c) => !envs.every((e, j) => (ats[j] ?? [null]).every((at) => dead(c, e, at))));
      dropped += node.children.length - keep.length;
      node.children = keep;
    }
    for (const c of node.children) {
      if (shapes && isObj(c) && c.type === "repeat") {
        const inner = envs.map((e, j) => {
          const sets = [];
          for (const at of ats[j] ?? [null]) {
            const n = numberOf(c.count, e, at);
            if (n === undefined || n > 255) return null;
            for (let k = 0; k < Math.trunc(n); k++) sets.push({ as: c.as, k, total: Math.trunc(n) });
          }
          return sets;
        });
        if (inner.every((s) => s !== null)) dropped += prunePart(c, envs, true, inner);
        else for (const g of c.children ?? []) dropped += prunePart(g, envs, true, envs.map(() => null));
      } else dropped += prunePart(c, envs, shapes, shapes ? ats : envs.map(() => null));
    }
  }
  return dropped;
}

/** Every name a value tree reads: its expressions' keys and its `{"param"}` references. */
function namesIn(v, out = new Set()) {
  if (Array.isArray(v)) { v.forEach((x) => namesIn(x, out)); return out; }
  if (isRef(v)) { out.add(v.param); return out; }
  if (isObj(v)) {
    for (const [k, x] of Object.entries(v)) {
      if (k === "expr" && typeof x === "string") namesIn(`{${x}}`, out);
      else namesIn(x, out);
    }
    return out;
  }
  if (typeof v === "string" && v.includes("{")) {
    const c = compileValue(v);
    if (c.kind === "ok") for (const n of c.keys) out.add(n);
    else out.add("\0refused");
  }
  return out;
}

/** The params of `def` an instance `n` can read: what its parts that can show read, what decides each part that cannot
 * (its `hidden` or its count), what its classes read, and what the defaults of those read. A sender folding params into
 * `n` needs these only. */
export function liveParams(def, n) {
  const env = knownParams(def, n), read = new Set();
  const walk = (node, at) => {
    if (Array.isArray(node)) { node.forEach((x) => walk(x, at)); return; }
    if (!isObj(node)) { namesIn(node, read); return; }
    if (dead(node, env, at)) { namesIn(node.type === "repeat" ? node.count : node.hidden, read); return; }
    for (const [k, v] of Object.entries(node)) {
      if (k !== "children") namesIn(v, read);
      else if (node.type === "repeat") walk(v, null);
      else walk(v, at);
    }
  };
  walk(def.root, null);
  namesIn(def.classes, read);
  const params = isObj(def.params) ? def.params : {};
  for (let grow = true; grow;) {
    grow = false;
    for (const k of [...read]) if (Object.hasOwn(params, k)) for (const x of namesIn(params[k])) if (!read.has(x)) { read.add(x); grow = true; }
  }
  return read;
}

/** Each node of the trees `roots` whose type is a name in `types`, by type. */
function instancesOf(roots, types) {
  const out = new Map([...types].map((t) => [t, []]));
  const walk = (v) => {
    if (Array.isArray(v)) { v.forEach(walk); return; }
    if (!isObj(v)) return;
    if (typeof v.type === "string" && out.has(v.type)) out.get(v.type).push(v);
    Object.values(v).forEach(walk);
  };
  walk(roots);
  return out;
}

/** `doc` (a resolved document, changed in place) with the components named in `names` sent as its uses need them: the
 * parts none of their instances can show dropped, then each param nothing reads, from the definition and from its
 * instances. A component an instance of which passes a param that is not literal keeps every part that param decides.
 * Returns the count of parts and params dropped. */
export function pruneComponents(doc, names) {
  const comps = isObj(doc.components) ? doc.components : null;
  if (!comps) return 0;
  const mine = [...names].filter((n) => isObj(comps[n]) && isObj(comps[n].root));
  let dropped = 0;
  for (let round = 0, more = true; more && round < 4; round++) {
    more = false;
    const uses = instancesOf([doc.root, doc.layers, Object.values(comps).map((c) => (isObj(c) ? c.root : null))], mine);
    for (const name of mine) {
      const def = comps[name], inst = uses.get(name);
      if (!inst.length) continue;
      const envs = inst.map((n) => knownParams(def, n));
      const parts = prunePart(def.root, envs, false, envs.map(() => null));
      /* params are dropped only after a part went: a definition whose every part can show is sent as it is */
      if (!parts || !isObj(def.params)) { dropped += parts; more ||= parts > 0; continue; }
      /* the params read: by the kept tree and its classes, then by the defaults of params read */
      const read = namesIn([def.root, def.classes]);
      if (read.has("\0refused")) { dropped += parts; more ||= parts > 0; continue; }
      for (let grow = true; grow;) {
        grow = false;
        for (const k of [...read]) if (Object.hasOwn(def.params, k)) for (const x of namesIn(def.params[k])) if (!read.has(x)) { read.add(x); grow = true; }
      }
      const unread = Object.keys(def.params).filter((k) => !read.has(k));
      for (const k of unread) {
        delete def.params[k];
        for (const n of inst) delete n[k];
      }
      dropped += parts + unread.length;
      more ||= parts + unread.length > 0;
    }
  }
  return dropped;
}
