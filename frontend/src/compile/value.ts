/* LumiLang values as the panel reads them (display-fleet FMT-29, V5.1), the twin of values.py: text outside braces, an
 * expression inside. The emitters write a value through these: `read` a state key, `check` a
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

function keyOf(key: string): string {
  if (!NAME.test(key) || key.length > NAME_MAX || key === "i" || key === "total") throw new Error(`a value cannot read the key ${JSON.stringify(key)}`);
  return key;
}

/** The value that reads a state key. */
export const read = (key: string): string => "{" + keyOf(key) + "}";

/** `left op right` as expression text; `left` a key or an expression. */
export const cmp = (left: string, op: string, right: Json): Expr => new Expr(`${NAME.test(left) ? left : `(${left})`} ${op} ${operand(right)}`);

/** The value that compares a key or an expression. */
export const check = (left: string, op: string, right: Json): string => "{" + cmp(NAME.test(left) ? keyOf(left) : left, op, right).text + "}";

/** The value that is `then` while `condition` (a key or expression text) holds, else `otherwise`: names, or `Expr`s. */
export function pick(condition: string | Expr, then: Json, otherwise: Json = ""): string {
  const cond = String(condition);
  return "{" + `${cond.includes("?") ? `(${cond})` : cond} ? ${operand(then)} : ${operand(otherwise)}` + "}";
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
