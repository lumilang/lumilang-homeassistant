/* Component libraries (FMT-5): a document's `use` resolved against the libraries
 * held into one document with no `use`, each library a scope of its own:
 * `ha.tile` names an export, `import` names one bare, a library's own `use` is
 * invisible to its importer. Pure, so lumilang-lsp's browser worker shares it;
 * libload.js reads a disk. @req FMT-5 */
import { lumilangSchema, libSchema } from "#data";
import { isParamRef } from "./lumilangexpand.js";
import { classResults, compileValue } from "./fvalue.js";
import { dropNotes, ownClasses } from "./lumilangwalk.js";
import { liftPaint } from "./paintonnode.js";
import { lowerKinds } from "./lower.js";
import { mergeWhile } from "./looks.js";
import { pruneComponents } from "./prune.js";
import { specialise } from "./specialise.js";

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const has = (o, k) => isObj(o) && Object.hasOwn(o, k);
const CORE = new Set(lumilangSchema.$defs.node.properties.type.enum);
const NAME = { component: new RegExp(lumilangSchema.$defs.component_name.pattern), class: new RegExp(lumilangSchema.$defs.name.pattern) };
const ALIAS = new RegExp(libSchema.$defs.lib_alias.pattern);
const SPEC = /^([a-z][a-z0-9_]*)@(\d+)(?:\.(\d+)\.(\d+))?(?:#([0-9a-f]{64}))?$/;
const HEX = /^#[0-9a-fA-F]{6}$/;
const KIND = { component: "components", class: "classes" };
const NODE_KEYS = new Set(["root", "children", "each"]);
/** A built library's own keys, in the order its artefact writes them. */
export const LIB_KEYS = ["lumilang", "lib", "version", "needs", "use", "export", "classes", "looks", "meta", "components"];

/* A finding worded to lumilang-tools' MESSAGES.md: `message` "<what>: <why>", `fix` one action. */
const err = (rule, path, what, why, fix, where = path) => ({ severity: "error", rule, where, path, message: `${what}: ${why}`, fix });
const UNUSABLE = "the document cannot be checked or sent";

const STORE = /^store:([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})@([1-9]\d{0,8})#([0-9a-f]{64})$/;

/** `store:<item id>@<version number>#<sha256>`, a store version pinned by number and content (FMT-13): `{item, seq,
 * sha}`, or null. The sha256 is the version's `content_sha256`, so the pin is the store's own address of the bytes. */
export function parseStoreRef(s) {
  const m = typeof s === "string" ? STORE.exec(s) : null;
  return m && { item: m[1], seq: Number(m[2]), sha: m[3] };
}
const storeSpec = (st) => `store:${st.item}@${st.seq}#${st.sha256}`;

/** A store version's document as the library a `use` resolves: a library artefact as it is, or a screen's
 * `components` and `classes`, with its `root` as the component `screen`; stamped `store` with the pin and the
 * licence and attribution it was published under (CLD-19). null when it holds nothing to use. @req FMT-13 */
export function storeLib(doc, ref, meta = {}) {
  if (!isObj(doc)) return null;
  const store = { item: ref.item, seq: ref.seq, sha256: ref.sha, license: meta.license ?? null,
    attribution: Array.isArray(meta.attribution) ? meta.attribution : [], kind: meta.kind ?? null };
  if (typeof doc.lib === "string" && isObj(doc.components)) return { ...doc, store };
  const components = { ...(isObj(doc.components) ? doc.components : {}) };
  if (isObj(doc.root) && !("screen" in components)) components.screen = { root: doc.root };
  if (!Object.keys(components).length) return null;
  const lib = { lumilang: doc.lumilang, lib: `store_${ref.item.replace(/-/g, "").slice(0, 12)}`, version: `${ref.seq}.0.0`,
    ...(isObj(doc.use) ? { use: doc.use } : {}), export: Object.keys(components).sort(),
    ...(isObj(doc.classes) ? { classes: doc.classes } : {}), ...(typeof meta.license === "string" ? { meta: { license: meta.license } } : {}) };
  return { ...assemble(lib, components), store };
}

/** `<lib>@<major>`, `<lib>@<x.y.z>`, either `#<sha256>`: `{name, major, version, sha}`, or null. */
export function parseSpec(s) {
  const m = typeof s === "string" ? SPEC.exec(s) : null;
  return m && { name: m[1], major: Number(m[2]), version: m[3] === undefined ? null : `${m[2]}.${m[3]}.${m[4]}`, sha: m[5] ?? null };
}

const semver = (v) => String(v).split(".").map(Number);
function newer(a, b) {
  const [x, y] = [semver(a), semver(b)];
  const i = x.findIndex((n, k) => n !== y[k]);
  return i >= 0 && x[i] > y[i];
}

/** A library directory's parts as one artefact: library.json's keys, then its components by name. */
export function assemble(library, components) {
  const out = {};
  for (const k of LIB_KEYS) if (k !== "components" && has(library, k)) out[k] = library[k];
  out.components = Object.fromEntries(Object.keys(components).sort().map((n) => [n, components[n]]));
  return out;
}

/** The artefact's bytes, which its sha256 is taken over. */
export const canonical = (lib) => `${JSON.stringify(Object.fromEntries(LIB_KEYS.filter((k) => has(lib, k)).map((k) => [k, dropNotes(lib[k])])), null, 2)}\n`;

const exported = (lib, name) => Array.isArray(lib.export) && lib.export.includes(name);
const label = (lib) => `${lib.lib}@${lib.version}`;

/** The libraries held, `lib` in place of any of its name and version. */
export const withLib = (libs, lib) => [...libs.filter((l) => label(l) !== label(lib)), lib];

/* Colour keys in a look or patch, a `while` entry's included, set to a hex literal. */
function* hexKeys(patch, at) {
  const entries = Array.isArray(patch) ? patch.map((v, i) => [i, v]) : Object.entries(isObj(patch) ? patch : {});
  for (const [k, v] of entries) {
    if (typeof v === "string" && HEX.test(v)) yield [`${at}/${k}`, k, v];
    else if (isObj(v) || Array.isArray(v)) yield* hexKeys(v, `${at}/${k}`);
  }
}

/* `over` on top of `base`: its `while` entries refine the base's on the same condition, each keeping its own timing. */
function merged(base, over) {
  if (!isObj(over)) return base;
  const out = { ...base, ...over };
  if (Array.isArray(base.while) && Array.isArray(over.while)) out.while = mergeWhile(base.while, over.while);
  return out;
}

/* Each param a class position reads, `{"param": p}` in a class list or a condition's branch. */
function paramsIn(ref, out) {
  if (typeof ref === "string" && ref.includes("{")) {   // a value string: the keys its result is read from
    const c = compileValue(ref);
    if (c.kind === "ok") for (const n of classResults(c.ast).names) out.add(n.name);
  } else if (isParamRef(ref)) out.add(ref.param);
  else if (Array.isArray(ref)) ref.forEach((r) => paramsIn(r, out));
  else if (isObj(ref)) for (const k of ["then", "else"]) paramsIn(ref[k], out);
}

/* `sc` seen from inside component `def`: its own `classes` are its own, whatever the scope calls the same name. */
const within = (sc, def) => (isObj(def?.classes) ? { ...sc, own: new Set(Object.keys(ownClasses(def))) } : sc);

/* Resolution of one document or library: scopes, what they reach, and the names those take inlined. */
class Resolver {
  constructor(libs) {
    this.libs = libs;
    this.problems = [];
    this.uses = [];
    this.items = new Map();
    this.memo = new WeakMap();
    this.looked = new Set();
    this.setters = [];
  }

  pickStore(spec, lumilang) {
    const ref = parseStoreRef(spec);
    if (!ref) return { rule: "lib-version", what: `'${spec}' is not a store reference`, fix: "Write it as store:<item id>@<version number>#<sha256>, the version and its sha256 both pinned" };
    const held = this.libs.filter((l) => l.store?.item === ref.item && l.store.seq === ref.seq);
    if (!held.length) return { rule: "lib-missing", what: `the store item ${ref.item} version ${ref.seq} has not been fetched`, fix: "Fetch it with `lumilanglib fetch`, or pass the cache with --lib" };
    const lib = held.find((l) => l.store.sha256 === ref.sha);
    if (!lib) return { rule: "lib-version", what: `the store item ${ref.item} version ${ref.seq} is not the bytes this document pinned`, fix: "Pin the sha256 the store answers, after reading what changed" };
    if (lib.lumilang !== lumilang) return { rule: "lib-version", what: `${label(lib)} is written for lumilang ${lib.lumilang}, and this document is lumilang ${lumilang}`, fix: "Use a version written for this lumilang" };
    return { lib };
  }

  pick(spec, lumilang) {
    if (typeof spec === "string" && spec.startsWith("store:")) return this.pickStore(spec, lumilang);
    const s = parseSpec(spec);
    if (!s) return { rule: "lib-version", what: `'${spec}' is not a library version`, fix: "Write it as name@1 or name@1.2.3" };
    const named = this.libs.filter((l) => l.lib === s.name);
    if (!named.length) return { rule: "lib-missing", what: `the library '${s.name}' is not available`, fix: `Pass the folder holding '${s.name}' with --lib` };
    const fits = named.filter((l) => (s.version ? l.version === s.version : semver(l.version)[0] === s.major));
    const best = fits.reduce((a, l) => (!a || newer(l.version, a.version) ? l : a), null);
    if (!best) return { rule: "lib-version", what: `${s.name} ${s.version ?? `${s.major}.x`} is not available, only ${named.map((l) => l.version).join(", ")}`, fix: "Use an available version, or pass its folder with --lib" };
    if (s.sha && best.sha256 !== s.sha) return { rule: "lib-version", what: `${label(best)} has changed since this document pinned it`, fix: "Pin the new hash, or restore the pinned version" };
    if (best.lumilang !== lumilang) return { rule: "lib-version", what: `${label(best)} is written for lumilang ${best.lumilang}, and this document is lumilang ${lumilang}`, fix: "Use a version written for this lumilang" };
    return { lib: best };
  }

  /* A scope: `owner` the use whose library it is (null: the document), its own names, its uses and imports. */
  scope(owner, locals, useMap, lumilang, at, trail) {
    const sc = { owner, locals, uses: new Map(), imports: new Map() };
    for (const [alias, entry] of Object.entries(isObj(useMap) ? useMap : {})) {
      const use = this.open(alias, entry, lumilang, `${at}/${alias}`, owner, trail);
      if (use) sc.uses.set(alias, use);
    }
    this.importInto(sc, at);
    return sc;
  }

  open(alias, entry, lumilang, at, parent, trail) {
    const o = typeof entry === "string" ? { lib: entry } : entry;
    const path = parent?.at ?? at;
    const refuse = (rule, what, fix) => { this.problems.push(err(rule, path, what, UNUSABLE, fix, at)); return null; };
    if (!ALIAS.test(alias)) return refuse("lib-scope", `'${alias}' is not a valid alias`, "Use a short lower-case name, such as ha");
    if (!isObj(o) || typeof o.lib !== "string") return refuse("lib-version", `the \`use\` entry '${alias}' names no library`, "Write it as \"name@1\", or {lib, look, import, classes}");
    const got = this.pick(o.lib, lumilang);
    if (got.rule) return refuse(got.rule, got.what, got.fix);
    const lib = got.lib;
    if (trail.includes(lib.lib)) return refuse("lib-missing", `libraries use each other in a loop: ${[...trail, lib.lib].join(" > ")}`, "Break the loop in the libraries' `use`");
    const use = { alias, path: [...(parent?.path ?? []), alias], at: path, lib, index: this.uses.length, look: o.look ?? null,
      patches: isObj(o.classes) ? o.classes : {}, import: Array.isArray(o.import) ? o.import : [] };
    this.uses.push(use);
    this.checkUse(use, at);
    const locals = { component: new Set(Object.keys(lib.components ?? {})), class: new Set(Object.keys(lib.classes ?? {})) };
    use.scope = this.scope(use, locals, lib.use, lib.lumilang, `${at} -> ${label(lib)} use`, [...trail, lib.lib]);
    return use;
  }

  checkUse(use, at) {
    const { lib } = use;
    const refuse = (rule, what, why, fix, where = at) => this.problems.push(err(rule, use.at, what, why, fix, where));
    if (use.look !== null && !has(lib.looks, use.look)) refuse("lib-scope", `${label(lib)} has no look '${use.look}'`, UNUSABLE, "Use one of the library's looks");
    for (const n of use.import) if (!exported(lib, n)) refuse("lib-scope", `${label(lib)} does not offer '${n}'`, UNUSABLE, "Import only what the library exports");
    for (const [n, patch] of Object.entries(use.patches)) {
      if (!has(lib.classes, n) || !exported(lib, n)) refuse("lib-scope", `${label(lib)} offers no class '${n}' to change`, UNUSABLE, "Change only a class the library exports");
      for (const [p, k, v] of hexKeys(patch, `classes/${n}`)) refuse("lib-colour", `this change sets \`${k}\` to ${v}`, "a fixed colour ignores the panel's theme", "Use a theme colour name", `${at}/${p}`);
    }
    if (this.looked.has(label(lib))) return;
    this.looked.add(label(lib));
    for (const n of lib.export ?? []) if (!has(lib.classes, n) && !has(lib.components, n)) refuse("lib-scope", `${label(lib)} exports '${n}' and does not define it`, UNUSABLE, "Fix the library: define it or drop the export");
    for (const [look, patches] of Object.entries(isObj(lib.looks) ? lib.looks : {})) {
      for (const [n, patch] of Object.entries(isObj(patches) ? patches : {})) {
        if (!has(lib.classes, n)) refuse("lib-scope", `${label(lib)}'s look '${look}' changes '${n}', which it does not define`, UNUSABLE, "Fix the library's look");
        for (const [p, k, v] of hexKeys(patch, `looks/${look}/${n}`)) refuse("lib-colour", `${label(lib)}'s look sets \`${k}\` to ${v}`, "a fixed colour ignores the panel's theme", "Use a theme colour name in the library", `${at}:${p}`);
      }
    }
  }

  importInto(sc, at) {
    for (const use of sc.uses.values()) {
      for (const n of use.import) {
        const clash = sc.imports.has(n) ? `'${n}' is imported from ${sc.imports.get(n).alias} too`
          : sc.locals.component.has(n) || sc.locals.class.has(n) ? `'${n}' is imported and also defined here` : null;
        const where = `${at}/${use.alias}`;
        if (clash) this.problems.push(err("lib-clash", sc.owner ? sc.owner.at : where, clash, "an import never replaces a name", "Drop one import, or rename the local one", where));
        else sc.imports.set(n, use);
      }
    }
    for (const n of sc.owner ? [] : sc.locals.class) {
      const dot = n.indexOf(".");
      if (dot > 0 && sc.uses.has(n.slice(0, dot))) this.problems.push(err("lib-clash", `classes/${n}`, `the class '${n}' looks like a ${n.slice(0, dot)} library name`, "it would be read as the library's", "Name it without the alias and the dot"));
    }
  }

  /* What `name` refers to in `sc`: `{use, name}` a library's, `{local}` the document's own, `{problem}`, or null (core, or lumilangcheck's to judge). */
  lookup(sc, kind, name) {
    if (kind === "class" && sc.own?.has(name)) return null;
    if (kind === "component" && CORE.has(name)) return null;
    const dot = name.indexOf(".");
    const use = dot > 0 ? sc.uses.get(name.slice(0, dot)) : null;
    if (use) {
      const bare = name.slice(dot + 1);
      if (!has(use.lib[KIND[kind]], bare)) return { problem: `${label(use.lib)} has no ${kind} '${bare}'`, fix: "Correct the name" };
      if (!exported(use.lib, bare)) return { problem: `'${bare}' is internal to ${label(use.lib)}`, fix: "Use one the library exports" };
      return { use, name: bare };
    }
    if (dot > 0 && kind === "component") return { problem: `'${name}' names the alias '${name.slice(0, dot)}', which \`use\` lacks`, fix: `Add '${name.slice(0, dot)}' to \`use\`` };
    if (sc.locals[kind].has(name)) return sc.owner ? { use: sc.owner, name } : { local: true };
    const imp = sc.imports.get(name);
    if (imp && has(imp.lib[KIND[kind]], name)) return { use: imp, name };
    if (sc.owner) return { problem: `${label(sc.owner.lib)} uses the ${kind} '${name}', which it cannot see`, fix: "Fix the library: import or define it" };
    return null;
  }

  /* The item `name` reaches, registered and its body queued; `set` renames the reference once names are known. */
  reach(sc, kind, name, set, at) {
    const got = this.lookup(sc, kind, name);
    if (got?.problem) {
      const where = sc.owner ? `${label(sc.owner.lib)} ${at}` : at;
      this.problems.push(err("lib-scope", sc.owner ? sc.owner.at : at, got.problem, UNUSABLE, got.fix, where));
      return null;
    }
    if (!got?.use) return got?.local && kind === "component" ? { def: this.doc.components[name], sc } : null;
    const key = `${got.use.path.join("/")}|${kind}|${got.name}`;
    let item = this.items.get(key);
    if (!item) {
      item = { use: got.use, kind, name: got.name, order: Object.keys(got.use.lib[KIND[kind]]).indexOf(got.name) };
      this.items.set(key, item);
      if (kind === "component") this.inline(item);
      else item.body = structuredClone(got.use.lib.classes[got.name]);
    }
    if (set) this.setters.push([item, set]);
    return kind === "component" ? { def: got.use.lib.components[got.name], sc: got.use.scope } : null;
  }

  inline(item) {
    const src = item.use.lib.components[item.name];
    item.body = Object.fromEntries(Object.entries(src).filter(([k]) => k !== "example").map(([k, v]) => [k, structuredClone(v)]));
    const sc = within(item.use.scope, src);
    this.defaults(item.body, src, sc, `components/${item.name}`);
    this.tree(item.body.root, sc, `components/${item.name}/root`);
  }

  /* A class-typed param's default names a class in the definition's own scope. */
  defaults(body, src, sc, at) {
    for (const p of this.classParams(src, sc)) if (has(body.params, p)) this.classRef(body.params, p, sc, `${at}/params/${p}`);
  }

  /* The params of `def` that reach a class position, directly or through a nested instance's. */
  classParams(def, sc) {
    if (this.memo.has(def)) return this.memo.get(def);
    const out = new Set();
    this.memo.set(def, out);
    const walk = (v) => {
      if (Array.isArray(v)) return v.forEach(walk);
      if (!isObj(v)) return;
      if ("class" in v) paramsIn(v.class, out);
      const inner = typeof v.type === "string" ? this.target(sc, v.type) : null;
      if (inner) for (const q of this.classParams(inner.def, inner.sc)) if (q in v) paramsIn(v[q], out);
      Object.values(v).forEach(walk);
    };
    walk(def?.root);
    return out;
  }

  target(sc, name) {
    const got = this.lookup(sc, "component", name);
    if (got?.use) return { def: got.use.lib.components[got.name], sc: got.use.scope };
    return got?.local ? { def: this.doc.components[name], sc } : null;
  }

  /* A class value string names the classes of its quoted results (`{on ? 'lit' : ''}`), each by the library's rules; the string is not a name. */
  classString(holder, key, sc, at) {
    const source = holder[key], c = compileValue(source);
    if (c.kind !== "ok") return;
    const { literals } = classResults(c.ast), now = literals.map((l) => l.text);
    const write = () => {
      let out = source;
      for (const k of [...literals.keys()].sort((a, b) => literals[b].at - literals[a].at)) out = out.slice(0, literals[k].at) + now[k] + out.slice(literals[k].end);
      holder[key] = out;
    };
    literals.forEach((l, k) => this.reach(sc, "class", l.text, (n) => { now[k] = n; write(); }, at));
  }

  classRef(holder, key, sc, at) {
    const ref = holder[key];
    if (typeof ref === "string" && ref.includes("{")) this.classString(holder, key, sc, at);
    else if (typeof ref === "string") this.reach(sc, "class", ref, (n) => { holder[key] = n; }, at);
    else if (Array.isArray(ref)) ref.forEach((_, i) => this.classRef(ref, i, sc, `${at}/${i}`));
    else if (isObj(ref) && !isParamRef(ref)) for (const k of ["then", "else"]) if (k in ref) this.classRef(ref, k, sc, `${at}/${k}`);
  }

  tree(v, sc, at, node = true) {
    if (Array.isArray(v)) { v.forEach((x, i) => this.tree(x, sc, `${at}/${i}`, node)); return; }
    if (!isObj(v)) return;
    if ("class" in v) this.classRef(v, "class", sc, `${at}/class`);
    const inst = node && typeof v.type === "string" && !CORE.has(v.type)
      ? this.reach(sc, "component", v.type, (n) => { v.type = n; }, `${at}/type`) : null;
    const typed = inst?.def ? this.classParams(inst.def, inst.sc) : new Set();
    for (const [k, x] of Object.entries(v)) {
      if (typed.has(k)) this.classRef(v, k, sc, `${at}/${k}`);
      else if (k !== "class") this.tree(x, sc, `${at}/${k}`, NODE_KEYS.has(k));
    }
  }

  /* Each item's name inlined: its own unless another item or the document's takes it, then its alias path's. */
  name(reserved) {
    const items = [...this.items.values()].sort((a, b) => a.use.index - b.use.index || a.order - b.order);
    for (const kind of ["component", "class"]) {
      const mine = items.filter((it) => it.kind === kind);
      const count = new Map();
      for (const it of mine) count.set(it.name, (count.get(it.name) ?? 0) + 1);
      const taken = new Set(reserved[kind]);
      for (const it of mine) {
        it.inlined = count.get(it.name) === 1 && !reserved[kind].has(it.name) ? it.name : [...it.use.path, it.name].join("_");
        if (!NAME[kind].test(it.inlined) || taken.has(it.inlined)) {
          this.problems.push(err("lib-clash", it.use.at, `${it.use.path.join(".")}.${it.name} has no free name to be written in as`, `'${it.inlined}' is taken or too long`, "Rename the document's own item, or shorten the alias"));
        }
        taken.add(it.inlined);
      }
    }
    for (const [it, set] of this.setters) set(it.inlined);
    return items;
  }
}

function patchedClass(it) {
  const { lib, look, patches } = it.use;
  const looked = look !== null && has(lib.looks, look) ? merged(it.body, lib.looks[look][it.name]) : it.body;
  return merged(looked, patches[it.name]);
}

/* The output's `classes` and `components`: the document's own, then what it reaches, where `use` stood if it had none. */
function assembleDoc(doc, items) {
  const add = { classes: {}, components: {} };
  for (const it of items) add[KIND[it.kind]][it.inlined] = it.kind === "class" ? patchedClass(it) : it.body;
  const out = {};
  for (const [k, v] of Object.entries(doc)) {
    if (k === "use") {
      for (const key of ["components", "classes"]) if (!(key in doc) && Object.keys(add[key]).length) out[key] = add[key];
    } else out[k] = k in add && isObj(v) ? { ...v, ...add[k] } : v;
  }
  return out;
}

/* Each class a plain `class` names -> the objects naming it; one a condition picks lists null. */
function classUses(trees, own = new Set()) {
  const uses = new Map();
  const add = (name, holder) => own.has(name) || uses.set(name, [...(uses.get(name) ?? []), holder]);
  const walk = (v) => {
    if (Array.isArray(v)) return v.forEach(walk);
    if (!isObj(v)) return;
    for (const r of "class" in v ? (Array.isArray(v.class) ? v.class : [v.class]) : []) {
      if (typeof r === "string") add(r, v);
      else if (isObj(r)) for (const k of ["then", "else"]) if (typeof r[k] === "string") add(r[k], null);
    }
    Object.values(v).forEach(walk);
  };
  walk(trees);
  return uses;
}

/* UI-52 on what was inlined: a library class one node names as its only class becomes that node's `style`. */
function styleSingles(out, inlined) {
  const uses = classUses([out.root, out.layers]);
  for (const c of Object.values(out.components ?? {})) {
    for (const [name, holders] of classUses(c?.root, new Set(Object.keys(ownClasses(c))))) uses.set(name, [...(uses.get(name) ?? []), ...holders]);
  }
  for (const name of inlined) {
    const [node, ...more] = uses.get(name) ?? [];
    if (!node || more.length || node.class !== name) continue;
    delete node.class;
    node.style = merged(out.classes[name], node.style ?? {});
    delete out.classes[name];
  }
}

/** `doc` with its `use` inlined as lumilangcheck reads it, before specialise(): `{doc, lock, problems, origin,
 * attribution}`. `libs`: the built libraries held, each with its `sha256`. `lock` pins each alias path to
 * "<version> <sha256>"; `origin` maps an inlined name, by `components`/`classes`,
 * to `{name, at, lib}`: its qualified name, the `use` entry and the library. */
export function inlineLibraries(notes, held = []) {
  const libs = held.map(dropNotes);
  const doc = lowerKinds(dropNotes(notes), libs).doc;   /* a `scale`, `ticks` or `needle` is the std library's instance (lower.js) */
  const origin = { components: new Map(), classes: new Map() };
  if (!isObj(doc) || !("use" in doc)) return { doc, lock: {}, problems: [], origin, attribution: [] };
  const r = new Resolver(libs);
  if (!isObj(doc.use)) return { doc, lock: {}, problems: [err("lib-version", "use", "`use` is not an object", UNUSABLE, "Write it as {\"ha\": \"ha@1\"}")], origin };
  const out = structuredClone(doc);
  r.doc = out;
  const locals = { component: new Set(Object.keys(isObj(out.components) ? out.components : {})), class: new Set(Object.keys(isObj(out.classes) ? out.classes : {})) };
  const sc = r.scope(null, locals, out.use, out.lumilang, "use", []);
  for (const k of ["root", "layers"]) if (k in out) r.tree(out[k], sc, k, k === "root");
  for (const [n, def] of Object.entries(isObj(out.components) ? out.components : {})) {
    if (!isObj(def)) continue;
    const inner = within(sc, def);
    r.defaults(def, def, inner, `components/${n}`);
    r.tree(def.root, inner, `components/${n}/root`);
  }
  const items = r.name(locals);
  const lock = Object.fromEntries(r.uses.map((u) => [u.path.join("/"), u.lib.store ? storeSpec(u.lib.store) : `${u.lib.version} ${u.lib.sha256}`]));
  for (const it of items) origin[KIND[it.kind]].set(it.inlined, { name: `${it.use.path.join(".")}.${it.name}`, at: it.use.at, lib: label(it.use.lib) });
  const written = assembleDoc(out, items);
  styleSingles(written, items.filter((it) => it.kind === "class").map((it) => it.inlined));
  const attribution = r.uses.filter((u) => u.lib.store).map((u) => ({ ref: storeSpec(u.lib.store), license: u.lib.store.license, attribution: u.lib.store.attribution }));
  /* A library written with paint on its nodes is read as the document is: the resolved document is the panel's format. */
  const lift = liftPaint(written);
  const painted = lift.problems.map(({ rule, path, what, why, fix }) => err(rule, path, what, why, fix));
  /* An inlined component is sent as its uses need it: the parts none of them can show left out (prune.js). */
  pruneComponents(lift.doc, origin.components.keys());
  return { doc: lift.doc, lock, problems: [...r.problems, ...painted], origin, attribution };
}

/** What a panel is sent of `doc`: inlineLibraries() and then, unless it refused, specialise(). */
export function resolve(notes, held = []) {
  const inlined = inlineLibraries(notes, held);
  return inlined.problems.some((finding) => finding.severity === "error") ? inlined : { ...inlined, doc: specialise(inlined.doc) };
}

/** A library's own scope checked whole, every component and look, not only what a document reaches. */
export function scopeProblems(lib, libs = []) {
  const r = new Resolver(withLib(libs, lib));
  r.doc = { components: {} };
  const use = r.open("lib", `${lib.lib}@${lib.version}`, lib.lumilang, `lib:${lib.lib}`, null, []);
  for (const [n, def] of Object.entries(use ? lib.components ?? {} : {})) {
    if (!isObj(def)) continue;
    const inner = within(use.scope, def);
    r.defaults(structuredClone(def), def, inner, `components/${n}`);
    r.tree(structuredClone(def.root), inner, `components/${n}/root`);
  }
  const seen = new Set();
  return r.problems.filter((f) => !seen.has(f.where + f.message) && seen.add(f.where + f.message));
}

/** What a document written in `doc`'s scope sees of its libraries: each component and
 * class name as it is written (`ha.tile`, or bare when imported) -> `{lib, name, qualified, def}`. */
export function visible(doc, libs = []) {
  const out = { components: new Map(), classes: new Map() };
  if (!isObj(doc) || !isObj(doc.use)) return out;
  const r = new Resolver(libs);
  const none = { component: new Set(), class: new Set() };
  const sc = r.scope(null, none, doc.use, doc.lumilang, "use", []);
  for (const [alias, use] of sc.uses) {
    for (const n of use.lib.export ?? []) {
      for (const kind of ["component", "class"]) {
        if (!has(use.lib[KIND[kind]], n)) continue;
        const seen = { lib: use.lib, name: n, qualified: `${alias}.${n}`, def: use.lib[KIND[kind]][n] };
        out[KIND[kind]].set(`${alias}.${n}`, seen);
        if (sc.imports.get(n) === use) out[KIND[kind]].set(n, seen);
      }
    }
  }
  return out;
}
