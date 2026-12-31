/* LumiLang values as the panel reads them (display-fleet FMT-29, V5.1), the twin of values.py: text outside braces, an
 * expression inside. The emitters write a value through these: `read` a state key, `calc` an expression, `check` a
 * compare, `pick` between two names. `keysIn` is the reverse, the state keys a value string reads. */
import type { Json } from "./py";

const NAME = /^[A-Za-z_./][A-Za-z0-9_.]*$/;
const NAME_MAX = 63;
const WORD = /[A-Za-z_./][A-Za-z0-9_.]*/y;
const OWN = new Set(["i", "total", "g.uptime", "tick", "mm", "px", "deg"]); // an expression reads these itself: no state key

/** Expression text a `pick` branch is as it stands, not a name to quote. */
export class Expr {
  constructor(readonly text: string) {}
  toString(): string { return this.text; }
}

export const quote = (text: string): string => "'" + text.replace(/\\/g, "\\\\").replace(/'/g, "\\'").replace(/\{/g, "\\{") + "'";

function operand(x: Json): string {
  if (x instanceof Expr) return `(${x.text})`;
  if (typeof x === "boolean") return x ? "1" : "0";
  if (typeof x === "number") return String(x);
  return quote(String(x));
}

/** The decimals a `step` shows: the first of up to six that leaves it whole. */
function decimals(step: Json): number | null {
  if (typeof step !== "number" || !(step > 0) || !Number.isFinite(step)) return null;
  for (let n = 0; n < 7; n++) {
    const scaled = step * 10 ** n;
    if (Math.abs(scaled - Math.round(scaled)) <= 1e-9 * Math.max(scaled, 1)) return n;
  }
  return 6;
}

function keyOf(key: string): string {
  if (!NAME.test(key) || key.length > NAME_MAX || key === "i" || key === "total") throw new Error(`a value cannot read the key ${JSON.stringify(key)}`);
  return key;
}

function shown(text: string, step: Json, digits: Json): string {
  const n = decimals(step);
  if (n !== null) text = `fixed(${text}, ${n})`;
  if (Number.isInteger(digits) && digits > 0) text = `pad(${text}, ${digits})`;
  return text;
}

/** The value that reads a state key (`step` decimals as fixed, `digits` as pad). */
export const read = (key: string, step?: Json, digits?: Json): string => "{" + shown(keyOf(key), step, digits) + "}";

/** `read` of a number the panel itself changes, with the language's decimal mark.  @req HA-310 */
export function tenths(key: string, mark: string, step?: Json): string {
  const n = decimals(step);
  if (mark === "." || !n) return read(key, step);
  const ten = 10 ** n, size = `round(abs(${keyOf(key)}) * ${ten})`, part = `${size} % ${ten}`;
  return `{${key} < 0 ? '-' : ''}{floor(${size} / ${ten})}${mark}{${n > 1 ? `pad(${part}, ${n})` : part}}`;
}

/** The value that is an expression. */
export function calc(expression: string, step?: Json, digits?: Json): string {
  if (/[{}']/.test(expression)) throw new Error(`an expression holding a brace or a quote: ${JSON.stringify(expression)}`);
  return "{" + shown(expression, step, digits) + "}";
}

/** `left op right` as expression text; `left` a key or an expression. */
export const cmp = (left: string, op: string, right: Json): Expr => new Expr(`${NAME.test(left) ? left : `(${left})`} ${op} ${operand(right)}`);

/** The value that compares a key or an expression. */
export const check = (left: string, op: string, right: Json): string => "{" + cmp(NAME.test(left) ? keyOf(left) : left, op, right).text + "}";

/** The value that is `then` while `condition` (a key or expression text) holds, else `otherwise`: names, or `Expr`s. */
export function pick(condition: string | Expr, then: Json, otherwise: Json = ""): string {
  const cond = String(condition);
  return "{" + `${cond.includes("?") ? `(${cond})` : cond} ? ${operand(then)} : ${operand(otherwise)}` + "}";
}

/** One of `names` for the key's value `first`, `first` + 1, ...; none for any other: a class list holds 8 entries. */
export function chain(key: string, names: string[], first = 1): Expr {
  let out = "''";
  for (let n = first + names.length - 1; n >= first; n--) {
    out = `${cmp(key, "==", n).text} ? ${quote(names[n - first])} : ${out === "''" ? out : `(${out})`}`;
  }
  return new Expr(out);
}

/** The key a value that is just one read names (`"{icon}"`), else null: a `src` binds a key as `{"$": key}`. */
export function loneKey(value: Json): string | null {
  if (typeof value !== "string" || value[0] !== "{" || value.at(-1) !== "}") return null;
  const inner = value.slice(1, -1);
  return NAME.test(inner) && !OWN.has(inner) ? inner : null;
}

// --- the reverse: what a value string reads ----------------------------------------------------------------------

type Visit = (name: string, at: number) => void;

/** The index after the template starting at `at` (before its closing quote when `quoted`); each name it reads is visited. */
function scan(s: string, at: number, quoted: boolean, visit: Visit): number {
  while (at < s.length) {
    const c = s[at];
    if (c === "\\") at += 2;
    else if (quoted && c === "'") return at;
    else if (c === "{") at = expression(s, at + 1, visit) + 1;
    else at++;
  }
  return at;
}

function expression(s: string, at: number, visit: Visit): number {
  let parens = 0;
  while (at < s.length) {
    const c = s[at];
    if (c === "'") { at = scan(s, at + 1, true, visit) + 1; continue; }
    if (c === "(") parens++;
    else if (c === ")") parens--;
    else if (c === "}" && !parens) return at;
    else if (/[A-Za-z_./]/.test(c)) {
      WORD.lastIndex = at;
      const word = WORD.exec(s)![0];
      if (s[at + word.length] !== "(" && !OWN.has(word) && !word.startsWith("g.")) visit(word, at);
      at += word.length;
      continue;
    } else if (/[0-9]/.test(c)) {
      while (at < s.length && /[0-9.]/.test(s[at])) at++;
      continue;
    }
    at++;
  }
  return at;
}

/** The names a value string reads, in order (a leading `/` is a global's, kept); none for plain text. */
export function keysIn(value: string): string[] {
  const names: string[] = [];
  if (value.includes("{")) scan(value, 0, false, (name) => names.push(name));
  return names;
}

/** `value` with each key it reads renamed by `to` (a name `to` has no answer for stays). */
export function renameKeys(value: string, to: (key: string) => string | undefined): string {
  if (!value.includes("{")) return value;
  const spots: [number, string][] = [];
  scan(value, 0, false, (name, at) => spots.push([at, name]));
  let out = "", from = 0;
  for (const [at, name] of spots) {
    out += value.slice(from, at) + (to(name) ?? name);
    from = at + name.length;
  }
  return out + value.slice(from);
}

/** Every state key a document reads or writes: a value string's reads and a bare `$`'s name. */
export function docKeys(doc: Json): string[] {
  const out = new Set<string>();
  const walk = (v: Json) => {
    if (typeof v === "string") keysIn(v).forEach((k) => out.add(k));
    else if (Array.isArray(v)) v.forEach(walk);
    else if (v && typeof v === "object") {
      if (typeof v.$ === "string") out.add(v.$);
      Object.values(v).forEach(walk);
    }
  };
  walk(doc);
  return [...out];
}
