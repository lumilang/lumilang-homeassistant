/* Paint written on the node (the paint keys of a `style`), read as the node's own `style` before any check or the
 * panel sees the document: `liftPaint` moves them into the node's `style` (and a size-class patch's into
 * `style.when`), and the panel reads `style` alone. A node's own key beats its classes, and the `style` is the last
 * class, so the move changes no pixel. Snake_case input is read as its kebab-case word, with a note. `styleToNode` is the reverse, for `lumilangcheck --fix`.
 * A key that is a node property of some kind (width, gap, padding, from, to, tint ...) stays where it is: it is
 * already the node's own, and a kind that lacks it is refused as before. */
import { lumilangSchema, oldFormExceptions } from "#data";
import { nodeSegs, walkBodies, walkDoc } from "./lumilangwalk.js";

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

const STYLE_KEYS = Object.keys(lumilangSchema.$defs.style.properties);
const propsOf = (prefix) => Object.fromEntries(Object.keys(lumilangSchema.$defs).filter((d) => d.startsWith(prefix) && lumilangSchema.$defs[d].properties)
  .map((d) => [d.slice(prefix.length), new Set(Object.keys(lumilangSchema.$defs[d].properties))]));
/** The keys each kind takes itself: a node's, and a shape inside a `shapes` group's. */
const NODE_PROPS = propsOf("node_"), SHAPE_PROPS = propsOf("shape_");
const SOME_NODE = new Set([...Object.values(NODE_PROPS), ...Object.values(SHAPE_PROPS)].flatMap((s) => [...s]));

/** The style keys no kind takes as a property: paint, lifted on any node. */
const PAINT_KEYS = new Set(STYLE_KEYS.filter((k) => k !== "when" && k !== "while" && !SOME_NODE.has(k)));
/** Style keys that are a property of some kind but paint on an arc node, which has no such property. */
const ARC_PAINT = new Set(["from", "to"]);

/** A node's `kind`: its type and the table of the keys it takes itself. Null where it carries no `style`. */
const kindOf = (node, inShapes) => {
  const table = inShapes && node.type !== "shapes" ? SHAPE_PROPS : NODE_PROPS;
  const props = Object.hasOwn(table, node.type) ? table[node.type] : null;
  return props?.has("style") ? { type: node.type, props } : null;
};
const ownKey = (kind, key) => kind.props.has(key);
/** Whether `key` on a node of `kind` is paint to lift. */
const liftable = (kind, key) => PAINT_KEYS.has(key) || (kind.type === "arc" && ARC_PAINT.has(key) && !ownKey(kind, key));

/** Every multi-word key the language defines, from the schema's properties: `background-color`, and its snake_case misspelling is read as it. */
const langKeys = () => {
  const found = new Set();
  (function collect(o) {
    if (Array.isArray(o)) o.forEach(collect);
    else if (isObj(o)) {
      if (isObj(o.properties)) for (const k of Object.keys(o.properties)) found.add(k);
      Object.values(o).forEach(collect);
    }
  })(lumilangSchema);
  return [...found].filter((k) => k.includes("-"));
};
const KEBAB = new Map(langKeys().map((k) => [k.replaceAll("-", "_"), k]));
/** The multi-word enum values the schema gives each key, followed through `$ref`, `oneOf`, `anyOf` and `items`: `{values: Map<key, Set<wire value>>, free: Set<key>}`. A key that also takes free text (a plain string, no enum, no pattern) is `free`: its values are never rewritten. */
function enumTable() {
  const values = new Map(), free = new Set();
  const collect = (node, seen = new Set()) => {
    const out = { enums: new Set(), free: false };
    (function walk(n) {
      if (!isObj(n)) return;
      if (n.$ref) { if (seen.has(n.$ref)) return; seen.add(n.$ref); walk(lumilangSchema.$defs[n.$ref.replace("#/$defs/", "")]); return; }
      for (const alt of [...(n.oneOf ?? []), ...(n.anyOf ?? [])]) walk(alt);
      if (isObj(n.items)) walk(n.items);
      if (Array.isArray(n.enum)) for (const v of n.enum) if (typeof v === "string") out.enums.add(v);
      else if (typeof n.const === "string") out.enums.add(n.const);
      if (n.type === "string" && !n.enum && !n.pattern && n.const === undefined && !n.format && !n.$ref) out.free = true;
    })(node);
    return out;
  };
  /* `owner`: the property whose schema holds this one; a key that is an enum under one owner and free text under another is kept for its owner only (`layers>dismiss`). */
  (function visit(o, owner) {
    if (Array.isArray(o)) o.forEach((x) => visit(x, owner));
    else if (isObj(o)) {
      if (isObj(o.properties)) for (const [k, sub] of Object.entries(o.properties)) {
        const { enums, free: isFree } = collect(sub);
        const under = [...enums].filter((v) => v.includes("-"));
        for (const name of [k, `${owner}>${k}`]) if (under.length) { const set = values.get(name) ?? new Set(); under.forEach((v) => set.add(v)); values.set(name, set); }
        if (isFree) free.add(k);
        visit(sub, k);
      }
      for (const [k, v] of Object.entries(o)) if (k !== "properties") visit(v, owner);
    }
  })(lumilangSchema, "");
  for (const k of free) values.delete(k);
  return { values, free };
}
const ENUMS = enumTable();
const lookup = (key, ctx) => {
  const k = typeof key === "string" ? key.replaceAll("_", "-") : key;
  return ENUMS.values.get(`${typeof ctx === "string" ? ctx.replaceAll("_", "-") : ctx}>${k}`) ?? ENUMS.values.get(k);
};
/** A snake_case enum value on `key` read as its kebab-case word; null where `key` takes no such value. */
const readValue = (key, v, ctx) => { const set = lookup(key, ctx); return typeof v === "string" && set && v.includes("_") && set.has(v.replaceAll("_", "-")) ? v.replaceAll("_", "-") : null; };
/** The multi-word enum values, by key, and the keys left alone because they also take free text: for the key table. */
export const enumValues = () => ({ values: Object.fromEntries([...ENUMS.values].map(([k, v]) => [k, [...v].sort()]).sort()), free: [...ENUMS.free].sort() });

/** Keys whose members are names the author chooses (classes, components, state keys, parameters ...): never renamed. */
const AUTHOR_MAPS = new Set(["classes", "components", "globals", "binding", "set", "ramps", "pushed", "params", "state", "store"]);
const BUILTIN = new Set(Object.keys(lumilangSchema.$defs).filter((d) => /^(node|shape)_/.test(d)).map((d) => d.replace(/^(node|shape)_/, "")));
/** The multi-word keys that place a component instance: language keys among its parameters. */
const PLACEMENT = new Set(["min_width", "min_height", "max_width", "max_height"]);
/** Whether `value` is an author's map, or a component instance. */
const authorMap = (parentKey) => AUTHOR_MAPS.has(parentKey);
const instanceOf = (value) => typeof value.type === "string" && !BUILTIN.has(value.type) && !Object.hasOwn(value, "root");
/** What `change` makes of member `k` of `value`: nothing in an author's map; in an instance, only its placement. */
const memberChange = (change, k, value, parentKey) => (authorMap(parentKey) || (instanceOf(value) && !PLACEMENT.has(k)) ? null : change.key(k));

const kebab = (k) => k.replace(/([a-z0-9])([A-Z])/g, "$1-$2").replace(/[_\s]+/g, "-").toLowerCase();

/** The paint key `key` on a node of `kind` is, spelt right or wrong: the key itself, its kebab-case word, or null when it is no paint. */
const paintWord = (kind, key) => (liftable(kind, key) ? key : !ownKey(kind, key) && !key.startsWith("_") && kebab(key) !== key && liftable(kind, kebab(key)) ? kebab(key) : null);

/** `doc` with every key `change` renames, wherever the language has keys: not the members of an author's map, nor the keys of a component's instance. `clash` lists `[from, to]` where both are written. */
function mapKeys(value, change, clash, parentKey = null, ptr = "", sink = null, ctx = null) {
  if (typeof value === "string") {
    const to = change.value(parentKey, value, ctx);
    if (to !== null) sink?.push({ from: value, to, ptr, value: true });
    return to ?? value;
  }
  if (Array.isArray(value)) return value.map((v, i) => mapKeys(v, change, clash, parentKey, `${ptr}/${i}`, sink, ctx));
  if (!isObj(value)) return value;
  const named = authorMap(parentKey) || instanceOf(value);
  const out = {};
  for (const [k, v] of Object.entries(value)) {
    const to = memberChange(change, k, value, parentKey);
    if (to !== null && Object.hasOwn(value, to)) { clash.push([k, to]); out[k] = mapKeys(v, change, clash, to ?? k, `${ptr}/${k}`, sink, parentKey); continue; }
    if (to !== null) sink?.push({ from: k, to, ptr: `${ptr}/${to}` });
    out[to ?? k] = mapKeys(v, change, clash, named ? null : to ?? k, `${ptr}/${to ?? k}`, sink, parentKey);
  }
  return out;
}
/** The one pass: `key` and `value` return the kebab-case spelling, or null to leave it. */
const SNAKE = { key: (k) => KEBAB.get(k) ?? null, value: readValue };
/** The keys that got a new name and are still read under the old one. */
const RENAMED = new Map(Object.entries(oldFormExceptions.renamed));
export const isOldName = (key) => RENAMED.has(key);
const SPELL = { key: (k) => RENAMED.get(k) ?? SNAKE.key(k), value: readValue };
/** Whether `doc` writes a key `change` would rename. */
function anyKey(value, change, parentKey = null, ctx = null) {
  if (typeof value === "string") return change.value(parentKey, value, ctx) !== null;
  if (Array.isArray(value)) return value.some((v) => anyKey(v, change, parentKey, ctx));
  if (!isObj(value)) return false;
  const named = authorMap(parentKey) || instanceOf(value);
  return Object.entries(value).some(([k, v]) => memberChange(change, k, value, parentKey) !== null || anyKey(v, change, named ? null : k, parentKey));
}

/** Each node that may carry paint, `[path, node, kind]`: not a component instance, a repeat or a decal. */
function* paintNodes(doc) {
  for (const [path, node, scope] of (function* () { yield* walkDoc(doc); yield* walkBodies(doc); })()) {
    const kind = kindOf(node, scope.inShapes);
    if (kind) yield [path, node, kind];
  }
}

/** Replace a node's members, in the order of `entries`. */
function rebuild(node, entries) {
  for (const k of Object.keys(node)) delete node[k];
  for (const [k, v] of entries) node[k] = v;
}

/** A node whose own `style`, or that `style`'s `when`, is not an object: left for the schema to refuse. */
const badStyle = (node) => Object.hasOwn(node, "style") && (!isObj(node.style) || (Object.hasOwn(node.style, "when") && !isObj(node.style.when)));

function liftNode(path, node, kind, lifted, problems) {
  const fresh = !isObj(node.style), style = fresh ? {} : { ...node.style };
  // A paint key the node says on its base or in a patch beats the style's patches, which the lift would put level with it.
  const inStyle = new Set(Object.keys(style)), inStylePatches = new Set(Object.values(style.when ?? {}).flatMap((p) => (isObj(p) ? Object.keys(p) : [])));
  const slot = ["style", style], entries = [];
  let placed = false, changed = false;
  const place = () => { if (!placed) { placed = true; entries.push(slot); } };
  // What becomes of key `k` of the node or of its patch for `size`: lifted into `into`, dropped with a finding, or kept.
  const sort = (k, into, where, size) => {
    const word = paintWord(kind, k);
    if (word === null) return "keep";
    const refuse = (rule, what, why, fix, to) => { problems.push({ rule, path, property: [...where, k], what, why, fix, ...(to ? { to } : {}) }); changed = true; return "drop"; };
    if (word !== k) return refuse("paint-spelling", `\`${k}\` is not spelt as a LumiLang key`, "paint keys are kebab-case and the document is refused", `Write \`${word}\``, word);
    if (Object.hasOwn(into, k) || inStylePatches.has(k) || (size === null && inStyle.has(k))) {
      return refuse("paint-twice", `\`${k}\` is written on the node and in its \`style\``, "the node's own value would beat the style's, so one of them is dead", `Keep \`${k}\` in one place, on the node`);
    }
    lifted.push({ path, pointer: pointerOf(path), key: k, size, fresh });
    changed = true;
    return "lift";
  };
  for (const [k, v] of Object.entries(node)) {
    if (k === "style") place();
    else if (k === "when" && isObj(v)) {
      const left = {};
      for (const [size, patch] of Object.entries(v)) {
        if (!isObj(patch)) { left[size] = patch; continue; }
        const into = isObj(style.when?.[size]) ? { ...style.when[size] } : {}, rest = {};
        for (const [pk, pv] of Object.entries(patch)) {
          const verdict = sort(pk, into, ["when", size], size);
          if (verdict === "lift") { into[pk] = pv; place(); } else if (verdict === "keep") rest[pk] = pv;
        }
        if (Object.keys(into).length) style.when = { ...(style.when || {}), [size]: into };
        if (Object.keys(rest).length) left[size] = rest;
      }
      if (Object.keys(left).length) entries.push([k, left]);
    } else {
      const verdict = sort(k, style, [], null);
      if (verdict === "lift") { style[k] = v; place(); } else if (verdict === "keep") entries.push([k, v]);
    }
  }
  if (changed) rebuild(node, entries);
}

/** `doc` with every paint key a node (or its size-class patch) writes moved into its `style`: `{doc, lifted, problems}`.
 * `lifted`: `{path, key, size, fresh}` per key, `fresh` when the node had no `style` of its own; `problems`: `{rule,
 * path, property, what, why, fix}`, a key spelt wrongly or said both on the node and in its style. A document with
 * no such key comes back as itself. `renames`: each snake_case word read as its kebab-case one, and each old name as the new one, `{from, to, ptr, value}`. */
export function liftPaint(doc) {
  const lifted = [], problems = [], renames = [];
  const has = (n, kind) => !badStyle(n) && (Object.keys(n).some((k) => paintWord(kind, k) !== null)
    || (isObj(n.when) && Object.values(n.when).some((p) => isObj(p) && Object.keys(p).some((k) => paintWord(kind, k) !== null))));
  const spelt = anyKey(doc, SPELL);
  if (!spelt && ![...paintNodes(doc)].some(([, n, kind]) => has(n, kind))) return { doc, lifted, problems, renames };
  const clash = [];
  const out = spelt ? mapKeys(doc, SPELL, clash, null, "", renames) : structuredClone(doc);
  for (const [from, to] of clash) problems.push({ rule: "key-twice", path: "root", property: [from], what: `\`${from}\` and \`${to}\` are both written`, why: "they are one key, and one of them is dead", fix: `Keep \`${to}\` and remove \`${from}\`` });
  for (const [path, node, kind] of paintNodes(out)) {
    if (has(node, kind)) liftNode(path, node, kind, lifted, problems);
  }
  return { doc: out, lifted, problems, renames };
}

/** A node path as a JSON pointer: `root/0` is `root/children/0`. */
const pointerOf = (path) => nodeSegs(path).join("/");

/** A path or `where` string on the lifted document, as the node wrote it: `<node>/style/<key>` is `<node>/<key>`. */
function unliftPath(s, lifted) {
  if (typeof s !== "string") return s;
  for (const { path, pointer, key, size } of lifted) {
    for (const base of [path, pointer]) {
      const from = size === null ? `${base}/style/${key}` : `${base}/style/when/${size}/${key}`;
      const to = size === null ? `${base}/${key}` : `${base}/when/${size}/${key}`;
      if (s === from || s.startsWith(`${from}/`)) return to + s.slice(from.length);
    }
  }
  return s;
}

/** A finding on the lifted document, placed where the node wrote the key. */
export function unlift(f, lifted) {
  if (!lifted.length) return f;
  const out = { ...f };
  if (Array.isArray(f.property)) {
    for (const { path, pointer, key, size } of lifted) {
      if (f.path !== path && f.path !== pointer) continue;
      const at = size === null ? ["style", key] : ["style", "when", size, key];
      if (at.every((s, i) => f.property[i] === s)) { out.property = [...(size === null ? [key] : ["when", size, key]), ...f.property.slice(at.length)]; break; }
    }
  }
  out.path = unliftPath(f.path, lifted);
  out.where = unliftPath(f.where, lifted);
  const kindKey = f.rule === "kind-key" && f.severity === "warning" ? /^this style sets `([\w-]+)`, which no (.+?) naming it reads/.exec(f.message) : null;
  const read = kindKey && lifted.find((l) => l.size === null && l.key === kindKey[1] && (f.path === l.path || f.path === l.pointer));
  if (read) {   // a key the author wrote on the node: refused where it lives, as a node's own key is
    out.severity = "error";
    out.property = [read.key];
    out.where = read.path;
    out.message = `${/^[aeiou]/.test(kindKey[2]) ? "an" : "a"} ${kindKey[2]} never reads \`${read.key}\`: it changes nothing on the panel, so the document is refused`;
  }
  // A fix on the document as lifted addresses `style`, not the key the author wrote.
  const moves = (path) => typeof path === "string" && lifted.some((l) => path.startsWith(`/${l.pointer}/style`) || path === `/${l.pointer}/${l.key}`);
  if (out.fix_ops?.some((op) => moves(op.path) || moves(op.from))) { delete out.fix_ops; delete out.fix_safe; }
  const whole = lifted.find((l) => l.fresh && (f.path === l.path || f.path === l.pointer) && Array.isArray(f.property) && f.property.length === 1 && f.property[0] === "style");
  if (whole && !read) {
    delete out.property;
    out.where = whole.path;
    out.message = out.message.replace(/^this style /, "this node ");
  }
  return out;
}

/** A finding on the document as read (snake_case words as kebab-case), said with the key the author wrote. */
export function unrename(f, renames) {
  if (!renames.length) return f;
  const out = { ...f };
  const segment = (to) => new RegExp(`/${to}(?=/|$)`);
  for (const { from, to, value } of renames) {
    if (value) continue;
    if (Array.isArray(out.property)) out.property = out.property.map((seg) => (seg === to ? from : seg));
    for (const field of ["path", "where"]) if (typeof out[field] === "string") out[field] = out[field].replace(segment(to), `/${from}`);
    for (const field of ["message", "fix"]) if (typeof out[field] === "string") out[field] = out[field].replaceAll(`\`${to}\``, `\`${from}\``);
  }
  const touches = (p) => typeof p === "string" && renames.some(({ ptr }) => p === ptr || p.startsWith(`${ptr}/`));
  if (out.fix_ops?.some((op) => touches(op.path) || touches(op.from))) { delete out.fix_ops; delete out.fix_safe; }
  return out;
}

/** The language keys and enum values `doc` writes in snake case (a key in a `style` has its own note): how many places, how many in all, and the first node that writes one (the root when only a class does). */
export function snakeCount(doc) {
  let nodes = 0, first = null;
  const own = (o) => (isObj(o) ? countKeys({ ...o, style: undefined, when: undefined }, SNAKE) : 0);
  for (const [path, node] of paintNodes(doc)) {
    const n = own(node) + (isObj(node.when) ? Object.values(node.when).reduce((a, p) => a + own(p), 0) : 0);
    if (!n) continue;
    nodes++;
    first ??= path;
  }
  const total = countKeys(doc, SNAKE);
  const inStyle = [...paintNodes(doc)].reduce((a, [, n]) => a + (isObj(n.style) ? countKeys(n.style, SNAKE) : 0), 0);
  const keys = total - inStyle;
  return { nodes: nodes || (keys > 0 ? 1 : 0), keys, first: first ?? (keys > 0 ? "root" : null) };
}

/** The nodes of `doc` that write a `style` object: how many, how many keys they hold, and the first one's path. */
export function styleCount(doc) {
  let nodes = 0, keys = 0, first = null;
  for (const [path, node] of paintNodes(doc)) {
    if (!isObj(node.style)) continue;
    nodes++;
    keys += Object.keys(node.style).length;
    first ??= path;
  }
  return { nodes, keys, first };
}

const WHILE_MAX = lumilangSchema.$defs.while.maxItems;

function migrateNode(path, node, kind, layout, report) {
  const style = node.style;
  const up = [], upWhen = {}, rest = {}, restWhen = {};
  const nodeHas = (k) => Object.hasOwn(node, k);
  const patchedBy = (k) => isObj(node.when) && Object.values(node.when).some((p) => isObj(p) && Object.hasOwn(p, k));
  // An own-property key moves as a unit: its value and every size class's, when the node says it nowhere.
  const verdict = (k) => (!layout ? "keep" : nodeHas(k) ? "drop" : patchedBy(k) ? "keep" : "move");
  // A key that stays in the residual `style` (or its patch for `size`), and is listed.
  const keep = (k, v, size) => {
    (size === null ? rest : (restWhen[size] ??= {}))[k] = v;
    report.kept.push({ path, key: k, size });
  };
  const send = (k, v, size) => {
    const into = size === null ? up : (upWhen[size] ??= []);
    into.push([k, v]);
    report.moved++;
  };
  const route = (k, v, size) => {
    const patch = size === null ? node : node.when?.[size];
    if (liftable(kind, k)) {
      // The node's own value, or its patch of that size, beats the style's patch: the copy is dead. A patch for another size would meet it level, not below.
      if (size !== null && nodeHas(k) || isObj(patch) && Object.hasOwn(patch, k)) report.dropped++;
      else if (size !== null && patchedBy(k)) keep(k, v, size);
      else send(k, v, size);
    } else if (ownKey(kind, k) && k !== "when" && k !== "while") {
      const what = verdict(k);
      if (what === "move") send(k, v, size);
      else if (what === "drop") report.dropped++;
      else keep(k, v, size);
    } else keep(k, v, size);
  };
  let whileKept = null;
  for (const [k, v] of Object.entries(style)) {
    if (k === "when" && isObj(v)) {
      for (const [size, patch] of Object.entries(v)) {
        if (isObj(patch)) for (const [pk, pv] of Object.entries(patch)) route(pk, pv, size);
        else { restWhen[size] = patch; report.kept.push({ path, key: "when", size }); }
      }
    } else if (k === "while" && Array.isArray(v)) {
      const mine = !Object.hasOwn(node, "while") ? 0 : Array.isArray(node.while) ? node.while.length : Infinity;
      if (layout && mine + v.length <= WHILE_MAX) { whileKept = v; report.moved++; } else keep(k, v, null);
    } else route(k, v, null);
  }
  const left = { ...rest };
  if (Object.keys(restWhen).length) left.when = restWhen;
  const entries = [];
  const sendWhen = () => {
    const merged = { ...(isObj(node.when) ? node.when : {}) };
    for (const [size, list] of Object.entries(upWhen)) merged[size] = { ...(isObj(merged[size]) ? merged[size] : {}), ...Object.fromEntries(list) };
    return merged;
  };
  let whenPlaced = false;
  for (const [k, v] of Object.entries(node)) {
    if (k === "style") {
      entries.push(...up);
      if (Object.keys(upWhen).length && !Object.hasOwn(node, "when")) { entries.push(["when", sendWhen()]); whenPlaced = true; }
      if (whileKept && !Object.hasOwn(node, "while")) entries.push(["while", whileKept]);
      if (Object.keys(left).length) entries.push(["style", left]);
    } else if (k === "when" && Object.keys(upWhen).length && !whenPlaced) entries.push([k, sendWhen()]);
    else if (k === "while" && whileKept) entries.push([k, [...whileKept, ...v]]);
    else entries.push([k, v]);
  }
  rebuild(node, entries);
}

/** `doc` with each node's `style` written on the node: `{doc, moved, dropped, kept}`. Paint moves as it is; an own-property key
 * (width, gap, text-align ...) moves too when the node says it nowhere, and is dropped as dead when the node says it itself
 * (the node's beats its style); every style key it leaves on the node is written in kebab-case. What cannot move without changing a pixel stays in a `style`, listed in `kept`
 * (`{path, key, size}`). `layout: false` moves paint only. */
export function styleToNode(doc, { layout = true } = {}) {
  const clash = [];
  const read = anyKey(doc, SPELL) ? mapKeys(doc, SPELL, clash) : doc;   // one spelling to work in
  const out = structuredClone(read), report = { moved: 0, dropped: 0, spelled: 0, kept: [] };
  if (clash.length) { report.kept.push(...clash.map(([from]) => ({ path: "root", key: from, size: null }))); return { doc: structuredClone(doc), ...report }; }
  for (const [path, node, kind] of paintNodes(out)) if (isObj(node.style)) migrateNode(path, node, kind, layout, report);
  report.spelled = countKeys(doc, SPELL);
  return { doc: out, ...report };
}

/** How many keys `change` would rename in `value` (author maps and component instances left alone). */
function countKeys(value, change, parentKey = null, ctx = null) {
  if (typeof value === "string") return change.value(parentKey, value, ctx) !== null ? 1 : 0;
  if (Array.isArray(value)) return value.reduce((a, v) => a + countKeys(v, change, parentKey, ctx), 0);
  if (!isObj(value)) return 0;
  const named = authorMap(parentKey) || instanceOf(value);
  return Object.entries(value).reduce((a, [k, v]) => a + (memberChange(change, k, value, parentKey) !== null ? 1 : 0) + countKeys(v, change, named ? null : k, parentKey), 0);
}
