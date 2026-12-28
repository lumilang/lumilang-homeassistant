/* `while` entries and `on` motions, one definition for the checker, the formatter, the
 * library merge and the language server: what a condition is, what a look names, and when
 * two entries on one condition are one. @req UI-66 */
import { lexExpr } from "./lumiexpr.js";
import { motionData } from "#data";

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

/** The keys that make up an entry's condition. */
export const CONDITION_KEYS = ["state", "$", "expr", "eq", "ne", "gt", "lt", "ge", "le"];
/** An entry's own timing, over its properties'. */
export const TIMING_KEYS = ["duration", "timing-function", "repeat", "alternate"];
/** What a look may move: motion.json while.props. */
export const LOOK_PROPS = motionData.while.props;
/** The keys an `on` action takes besides its motion. */
export const ACTION_KEYS = ["emit", "nav", "set"];
/** The keys a watched `on.change` names its value by. */
export const WATCH_KEYS = ["$", "expr", "direction"];

/** An expression as its tokens: spacing is no part of what it says. */
export const exprKey = (src) => lexExpr(src).filter((t) => t.type !== "space").map((t) => src.slice(t.at, t.end)).join(" ");

/** An entry's condition as one string - two entries with the same one are one layer - or null. */
export function whileCondition(en) {
  if (!isObj(en)) return null;
  const which = ["state", "$", "expr"].filter((k) => k in en);
  if (which.length !== 1) return null;
  const cmp = ["eq", "ne", "gt", "lt", "ge", "le"].filter((k) => k in en).map((k) => ` ${k} ${JSON.stringify(en[k])}`).join("");
  const v = which[0] === "expr" && typeof en.expr === "string" ? exprKey(en.expr) : JSON.stringify(en[which[0]]);
  return `${which[0]} ${v}${cmp}`;
}

/** The look properties an entry or an action names, each as `{to, ...its own timing}`. */
export function* lookProps(obj) {
  for (const k of LOOK_PROPS) {
    if (isObj(obj) && k in obj) yield [k, isObj(obj[k]) ? obj[k] : { to: obj[k] }];
  }
}

/** The look property names an entry sets. */
export const looksOf = (en) => (isObj(en) ? LOOK_PROPS.filter((k) => k in en) : []);

/** Whether an entry plays passes (a count or -1) rather than holding. */
export const repeats = (en) => Number.isInteger(en?.repeat);

/** `b` folded into `a`, both on one condition, each property keeping the timing its entry gave
 * it: the leaving entry's own becomes the property's. Null where that cannot be written - two
 * repeating entries whose passes differ, a held and a repeating one, or a default timing a
 * property cannot name. */
export function mergeEntries(a, b) {
  if (repeats(a) || repeats(b)) {
    if (!(repeats(a) && repeats(b)) || !TIMING_KEYS.every((k) => a[k] === b[k])) return null;
    return { ...a, ...b };
  }
  const out = Object.fromEntries(CONDITION_KEYS.filter((k) => k in a).map((k) => [k, a[k]]));
  for (const k of looksOf(a).filter((x) => !(x in b))) {
    const own = isObj(a[k]) ? { ...a[k] } : { to: a[k] };
    for (const x of ["duration", "timing-function"]) {
      if (a[x] === b[x] || x in own) continue;
      if (!(x in a)) return null;
      own[x] = a[x];
    }
    out[k] = Object.keys(own).length === 1 ? own.to : own;
  }
  for (const k of looksOf(b)) out[k] = b[k];
  for (const k of TIMING_KEYS) if (k in b) out[k] = b[k];
  return out;
}

/** Where entry `j` of `list` folds into an earlier one on its condition: that index, or -1. An
 * entry between them naming one of their properties keeps them apart - the layering would change. */
export function collapsesInto(list, j) {
  const c = whileCondition(list[j]);
  if (c === null) return -1;
  const i = list.findIndex((x, k) => k < j && whileCondition(x) === c);
  if (i < 0) return -1;
  const names = new Set([...looksOf(list[i]), ...looksOf(list[j])]);
  if (list.slice(i + 1, j).some((x) => looksOf(x).some((k) => names.has(k)))) return -1;
  return mergeEntries(list[i], list[j]) ? i : -1;
}

/** A `while` list with each condition written once, where folding keeps the same looks. @req UI-66 */
export function collapseWhile(list) {
  const out = [];
  for (const en of list) {
    const next = [...out, en];
    const i = collapsesInto(next, next.length - 1);
    if (i >= 0) out[i] = mergeEntries(out[i], en);
    else out.push(en);
  }
  return out;
}

/** A library override's `while` on the base's: an entry on a condition the base has refines that
 * entry where it can keep each one's timing with its properties, and else follows it. */
export function mergeWhile(base, over) {
  const out = base.map((en) => ({ ...en }));
  for (const en of over) {
    const i = out.findIndex((b) => whileCondition(b) === whileCondition(en));
    const m = i >= 0 ? mergeEntries(out[i], en) : null;
    if (m) out[i] = m;
    else out.push(en);
  }
  return out;
}
