/* Icons (SPEC 5, "An image"): a document's `icons` block and what its names cost the device's
 * `icon_store`. Pure: returns verdicts, lumilangcheck.js makes them findings. @req UI-85 */
import { roots, walk } from "./lumilangwalk.js";

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

/** The manifest's `icon_store` fields (SPEC 5); test_lumilang.py holds SPEC to this list. */
export const ICON_STORE_KEYS = ["bytes", "pinned_bytes", "max_icon", "format", "persistent"];
/** An A8 24x24 icon with its 12-byte header: what a provider name costs when no index says. */
export const ASSUMED_ICON_BYTES = 588;

export const isLink = (s) => /^https?:\/\//.test(s);
/** A `src` string that is neither a link nor a `sha256:` hash names an icon. */
export const isIconName = (s) => typeof s === "string" && !isLink(s) && !s.startsWith("sha256:");

const CF_A8 = 0x0e;
const NOT_LVGL = "`data` is not a panel image file in base64";

/** An LVGL binary image's header, base64: `{cf, w, h, bytes, key}` (`key` its content), or `{problem}`. */
export function iconHeader(data) {
  let bin;
  try { bin = atob(data); } catch { return { problem: NOT_LVGL }; }
  if (bin.length < 12 || bin.charCodeAt(0) !== 0x19) return { problem: NOT_LVGL };
  const u16 = (i) => bin.charCodeAt(i) | (bin.charCodeAt(i + 1) << 8);
  const h = { cf: bin.charCodeAt(1), w: u16(4), h: u16(6), stride: u16(8), bytes: bin.length, key: bin };
  if (h.cf === CF_A8 && bin.length !== 12 + h.stride * h.h) {
    return { problem: `the image header says ${12 + h.stride * h.h} B, but \`data\` holds ${bin.length} B` };
  }
  return h;
}

/** A provider index, a list of `{name, w, h, bytes?, cf?}`, by name; throws on a malformed one. */
export function iconIndex(list) {
  if (!Array.isArray(list)) throw new Error("an icon index is a JSON list of {name, w, h}");
  const out = new Map();
  for (const e of list) {
    if (!isObj(e) || typeof e.name !== "string" || !Number.isInteger(e.w) || !Number.isInteger(e.h)) {
      throw new Error(`an icon index entry needs a name and an integer w and h: ${JSON.stringify(e)}`);
    }
    out.set(e.name, { w: e.w, h: e.h, cf: e.cf ?? "A8", bytes: e.bytes ?? 12 + e.w * e.h });
  }
  return out;
}

/** An `image` node's icon names (`src` a string, or a pick's branches), and 1 when `src` is a binding. */
function sources(n) {
  const s = n.src;
  if (typeof s === "string") return { names: [s], bound: 0 };
  if (isObj(s) && ("then" in s || "else" in s)) return { names: [s.then, s.else].filter((x) => typeof x === "string"), bound: 0 };
  return { names: [], bound: isObj(s) && ("$" in s || "expr" in s) ? 1 : 0 };
}

/** One tree's provider names, and what makes their figure inexact. */
function treeSet(path, root, provided) {
  const t = { names: new Set(), bound: 0, each: false, scrolled: false };
  const scrolling = [];
  for (const [p, n, scope] of walk(root, path)) {
    if (n.scroll && n.scroll !== "none") scrolling.push(p);
    if (n.type !== "image") continue;
    const { names, bound } = sources(n);
    t.bound += bound;
    for (const name of names.filter((s) => isIconName(s) && provided(s))) {
      t.names.add(name);
      t.each ||= scope.inEach;
      t.scrolled ||= scrolling.some((s) => p === s || p.startsWith(`${s}/`));
    }
  }
  return t;
}

const merge = (a, b) => ({ names: new Set([...a.names, ...b.names]), bound: a.bound + b.bound, each: a.each || b.each, scrolled: a.scrolled || b.scrolled });
const size = (t, index) => [...t.names].reduce((sum, n) => sum + (index?.get(n)?.bytes ?? ASSUMED_ICON_BYTES), 0);
/** How a figure is inexact: `each` rows and bound names only add to it, scrolled-out icons only take from it. */
const why = (t) => (t.scrolled ? " (at most: scrolled-out icons count)"
  : t.each || t.bound ? " (at least: list rows and bound names are not counted)" : "");

/** The verdicts on a document's `icons` block: `[{severity, rule, what, why, fix, path?, property?}]`.
 * `man` may be null (figures, no verdict); `index` is `iconIndex()`'s Map or null. A name with no
 * `icons` block is the built-ins' (imageFormat in lumilangcheck.js), not this. */
export function iconVerdicts(doc, man, index) {
  const out = [];
  if (!isObj(doc.icons)) return out;
  const say = (severity, rule, what, why, fix, extra = {}) => out.push({ severity, rule, what, why, fix, ...extra });
  const refused = "the document is refused";
  if (doc.icons.provider !== undefined && !/^https?:\/\/[^\s]+\/$/.test(doc.icons.provider)) {
    say("error", "image", "`provider` is not a web address ending in `/`", "the panel cannot fetch icons from it",
      "Write it as https://host/path/", { path: "icons", property: ["provider"] });
  }
  const pushed = new Map();
  const content = new Set();
  let pinned = 0;
  for (const [name, entry] of Object.entries(isObj(doc.icons.pushed) ? doc.icons.pushed : {})) {
    const at = { path: "icons", property: ["pushed", name] };
    const h = iconHeader(entry.data);
    if (h.problem) { say("error", "image", `icon '${name}': ${h.problem}`, "the panel cannot draw it", "Convert the icon again with the image tool", at); continue; }
    pushed.set(name, h);
    if (h.cf !== CF_A8) { say("error", "image", `the pushed icon '${name}' is format 0x${h.cf.toString(16)}, not A8 (alpha-only)`, refused, "Convert it to A8", at); continue; }
    if (!content.has(h.key)) pinned += h.bytes;
    content.add(h.key);
  }
  const store = man?.icon_store;
  const provided = (name) => Boolean(doc.icons.provider) && !pushed.has(name) && !Object.hasOwn(man?.images ?? {}, name);
  const trees = [...roots(doc)].map(([path, root]) => treeSet(path, root, provided));
  const pages = trees.slice(1).reduce((all, layer) => [...all, merge(trees[0], layer)], trees.slice(0, 1));
  const working = trees.reduce(merge, { names: new Set(), bound: 0, each: false, scrolled: false });
  const largest = pages.reduce((a, t) => (size(t, index) > size(a, index) ? t : a), pages[0] ?? working);
  const unbound = trees.reduce((s, t) => s + t.bound, 0);
  const icons = (n) => `${n} ${n === 1 ? "icon" : "icons"}`;
  const figures = `${pinned} B pinned (${content.size} pushed), largest page set ${size(largest, index)} B (${icons(largest.names.size)}), `
    + `working set ${size(working, index)} B (${icons(working.names.size)})`;
  if (!man) return [...out, { severity: "info", rule: "budget", what: `icons take ${figures}`, why: "no panel was named, so nothing was held to a limit", fix: "Pass the panel's manifest to check the icon store", path: "icons" }];
  if (!store) return [...out, { severity: "info", rule: "budget", what: "this panel has no icon store", why: "it ignores the `icons` block", fix: "Nothing to do on this panel", path: "icons" }];
  const lacks = ["bytes", "pinned_bytes"].filter((k) => !Number.isInteger(store[k]) || store[k] < 0);
  if (!(Number.isInteger(store.max_icon?.w) && Number.isInteger(store.max_icon?.h))) lacks.push("max_icon");
  if (lacks.length) return [...out, { severity: "error", rule: "capability", what: `the panel's manifest gives no valid icon store ${lacks.join(", ")}`, why: "icons cannot be held to its limits", fix: "Correct the manifest's icon_store" }];
  const { bytes, pinned_bytes: cap, max_icon: max } = store;
  const tooBig = (w, h) => w > max.w || h > max.h;
  const oversize = (name, w, h, at) => say("error", "capability", `icon '${name}' is ${w}x${h} px, past the panel's ${max.w}x${max.h} px`, refused, `Scale it to ${max.w}x${max.h} px or less`, at);
  for (const [name, h] of pushed) if (h.cf === CF_A8 && tooBig(h.w, h.h)) oversize(name, h.w, h.h, { path: "icons", property: ["pushed", name] });
  for (const name of working.names) {
    const e = index?.get(name);
    if (index && !e) say("error", "capability", `the icon provider has no '${name}'`, "the panel would show no picture", "Correct the name, or add the icon to the provider");
    else if (e && e.cf !== "A8") say("error", "capability", `icon '${name}' is ${e.cf}, not A8 (alpha-only)`, refused, "Serve it as A8");
    else if (e && tooBig(e.w, e.h)) oversize(name, e.w, e.h);
  }
  const at = { path: "icons" };
  if (pinned > cap) say("error", "budget", `${content.size} pushed icons take ${pinned} B, past the panel's ${cap} B for them`, refused, "Serve some from a provider instead of pushing them", at);
  if (size(largest, index) + pinned > bytes) {
    say(largest.scrolled ? "warning" : "error", "budget",
      `one page's icons take ${size(largest, index)} B${pinned ? ` and pushed ones ${pinned} B` : ""}${why(largest)}, past the panel's ${bytes} B icon store`,
      largest.scrolled ? "some icons are fetched again as the page scrolls" : refused, "Use fewer or smaller icons on that page", at);
  } else if (size(working, index) + pinned > bytes) {
    say("warning", "budget", `all pages' icons take ${size(working, index)} B${pinned ? ` and pushed ones ${pinned} B` : ""}${why(working)}, past the panel's ${bytes} B icon store`,
      "icons are fetched again on each page change", "Share icons between pages, or use fewer", at);
  } else say("info", "budget", `icons take ${figures}${why(working)}`, `that fits the panel's ${bytes} B icon store`, "Nothing to do", at);
  if (unbound) say("info", "budget", `${unbound} icon ${unbound === 1 ? "source reads" : "sources read"} state`, "their size is unknown and not counted", "Nothing to do; check them on the panel", at);
  return out;
}
