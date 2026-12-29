/* Safe fixes for forms writers keep producing, made on the document as written: a fix here must leave what the panel
 * draws as the author meant it, and each finding it touches then names its property and what to write. Browser-safe. */
import { applyOperations, pointerOfPath, propertyOf, segmentsOf, valueAtPointer as valueAt } from "./fixops.js";
import { scanExpr } from "./lumiexpr.js";
import { indexNames } from "./lumilangwalk.js";

const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const parentOf = (pointer) => pointer.slice(0, pointer.lastIndexOf("/"));
/* The property a pointer ends in, with the object that holds it when that is not the node: `height`, `binding.p`. */
const keyOf = (pointer) => {
  const segments = segmentsOf(pointer), key = propertyOf(pointer), outer = segments.at(-2);
  return outer && !/^\d+$/.test(outer) && !["root", "children", "each", "layers"].includes(outer) ? `${outer}.${key}` : key;
};
const braced = (value) => (typeof value === "string" && /^\{[^{}]*\}$/.test(value.trim()) ? value.trim().slice(1, -1) : null);
const GENERIC = /^(this matches none of the forms|a calculation cannot go here|this is empty|`[\w-]+` is not a property of|`text` is missing)/;
/* A pixel length, where a fraction can only be drawn as a whole pixel. */
const PIXEL_KEYS = new Set(["width", "height", "min-width", "max-width", "min-height", "max-height", "gap", "padding", "border-width", "border-radius", "stroke-width", "arc-width"]);
/* Whether `expression` reads any of `names` as a whole word. */
const readsAny = (expression, names) => scanExpr(expression).refs.some((reference) => !reference.call && names.has(reference.name.split(".")[0]));

/** `hidden` on a repeat, onto each of its children: or-ed with a child's own; null where that would change what it reads. */
function hiddenOntoChildren(repeat, pointer) {
  const hidden = repeat.hidden;
  if (!Array.isArray(repeat.children) || !repeat.children.every(isObject)) return null;
  if (hidden === false) return [{ op: "remove", path: pointer }];
  const inner = braced(hidden);
  /* Inside a copy, `i`, `total`, the repeat's name and its binding's names read that copy's own values. */
  const copyNames = new Set(["i", "total", ...indexNames(repeat), ...Object.keys(isObject(repeat.binding) ? repeat.binding : {})]);
  if (hidden !== true && (inner === null || readsAny(inner, copyNames))) return null;
  const base = parentOf(pointer), ops = [{ op: "remove", path: pointer }];
  for (const [index, child] of repeat.children.entries()) {
    const at = `${base}/children/${index}/hidden`;
    if (!("hidden" in child)) ops.push({ op: "add", path: at, value: hidden });
    else if (child.hidden === true || hidden === true) ops.push({ op: "replace", path: at, value: true });
    else if (child.hidden === false) ops.push({ op: "replace", path: at, value: hidden });
    else if (braced(child.hidden) !== null) ops.push({ op: "replace", path: at, value: `{(${inner})||(${braced(child.hidden)})}` });
    else return null;
  }
  return ops;
}

/** A choice whose every result is a percent text (`{on?'13%':'9%'}`) as the number it means, the unit inside: `{(on?13:9)*1%}`;
 * null for any other shape, so no number or comparison in it changes unit. */
function percentPick(inner) {
  const PERCENT = /^\s*'(\d+(?:\.\d+)?)%'\s*$/, results = [];
  let rest = inner;
  for (let match; (match = /^([^?:'"]+)\?\s*'(\d+(?:\.\d+)?)%'\s*:(.*)$/s.exec(rest)); rest = match[3]) results.push(`${match[1]}?${match[2]}:`);
  const last = PERCENT.exec(rest);
  return results.length && last ? `{(${results.join("")}${last[1]})*1%}` : null;
}

/** Each finding in `found` that one of these forms explains gets its words and, where the fix keeps the meaning, safe `fix_ops`. */
export function writtenFixes(written, found) {
  for (const finding of found) {
    /* The schema's "none of the forms" carries no code, so a parameter's refusal is still read as a kind refusal (UI-142); its words say it. */
    const code = finding.data?.code ?? (/^this matches none of the forms/.test(finding.message) ? "form" : undefined);
    /* Only the schema's own words are replaced: a finding another rule already explained (a component's parameter) keeps its own. */
    if (finding.rule !== "schema" || !code || finding.data?.standIn || !GENERIC.test(finding.message)) continue;
    const pointer = pointerOfPath(written, finding.path, finding.property ?? []);
    if (pointer === null) continue;
    const key = keyOf(pointer), value = valueAt(written, pointer), holder = valueAt(written, parentOf(pointer));
    /* `form` the code a log counts by: set here, after every rule that reads a general refusal as a kind refusal has run. */
    const say = (what, fix, ops, form = code) => Object.assign(finding, { message: `${what}: the document is refused`, fix, data: { ...finding.data, code: form }, ...(ops && applyOperations(written, ops) !== null ? { fix_ops: ops, fix_safe: true } : {}) });
    if (code === "empty" && isObject(value) && isObject(holder)) say(`\`${key}\` is empty`, `Removed: an empty \`${key}\` holds nothing`, [{ op: "remove", path: pointer }]);
    else if (code === "unknown-property" && finding.data.name === "anchor" && isObject(holder)) {
      say(`\`anchor\` is not a property of ${typeof holder.type === "string" ? `a ${holder.type}` : "this node"} outside a \`shapes\` group`, "Removed: `anchor` places a shape in a `shapes` group; here the layout places the node", [{ op: "remove", path: pointer }], "anchor-outside-shapes");
    } else if (code === "unknown-property" && finding.data.name === "hidden" && holder?.type === "repeat") {
      const ops = hiddenOntoChildren(holder, pointer);
      if (ops) say("`hidden` is not a property of a repeat", "Moved onto each of its children: a repeat hides by hiding its copies", ops, "hidden-on-repeat");
    } else if (code === "required" && finding.data.name === "text" && value?.type === "label") {
      say("this label has no `text`, so it draws nothing", "Given an empty `text`: write the words it shows, or remove it", [{ op: "add", path: `${pointer}/text`, value: "" }], "label-without-text");
    } else if (code === "form" && typeof value === "number" && !Number.isInteger(value) && value >= 0.5 && PIXEL_KEYS.has(key)) {
      say(`\`${key}\` is ${value}, and pixels are whole numbers`, `Write ${Math.round(value)} for pixels, or "${value}%" for a percent of the box`, [{ op: "replace", path: pointer, value: Math.round(value) }], "fractional-pixels");
    } else if (code === "form" && typeof value === "string" && /^\{[^{}]*\}%$/.test(value.trim())) {
      const sized = `{(${value.trim().slice(1, -2)})*1%}`;
      say(`\`${key}\` puts % after the braces`, `Write "${sized}": the unit goes inside the calculation`, [{ op: "replace", path: pointer, value: sized }], "percent-after-braces");
    } else if (code === "form") say(`\`${key}\` matches none of the forms it takes`, Array.isArray(value) ? "Write one value, not a list: a key in braces, \"{level}\", or a calculation" : finding.fix);
    else if (code === "bare-expr" && key === "class" && typeof value === "string") {
      say("`class` is one calculation where a list of names goes", `Write it in a list: "class": [${JSON.stringify(value)}]`, [{ op: "replace", path: pointer, value: [value] }], "class-not-list");
    } else if (code === "bare-expr" && braced(value) !== null && percentPick(braced(value))) {
      const picked = percentPick(braced(value));
      say(`\`${key}\` picks percent texts in a calculation`, `Write "${picked}": the calculation gives the number, the unit goes inside`, [{ op: "replace", path: pointer, value: picked }], "percent-pick");
    } else if (code === "bare-expr" && !/\/text$/.test(pointer)) say(`\`${key}\` cannot be calculated here`, finding.fix);
  }
  return found;
}
