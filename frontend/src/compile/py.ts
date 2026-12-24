/* What the Python compiler's output leans on from Python itself, so the port's output is the same text. */

export type Json = any;
export type Obj = Record<string, Json>;

/** `k in d` for a table read from JSON (never an inherited name like `constructor`). */
export const has = (d: object, k: string): boolean => Object.prototype.hasOwnProperty.call(d, k);
/** `d.get(k, fallback)`. */
export const get = (d: object, k: string, fallback?: Json): Json => (has(d, k) ? (d as Obj)[k] : fallback);

/** Python's `round(x)`: half to even. */
export function round(x: number): number {
  const r = Math.round(x);
  return Math.abs(x % 1) === 0.5 && r % 2 !== 0 ? r - 1 : r;
}

/** Python's `json.dumps(v, ensure_ascii=False)` of a flat mapping: `", "` and `": "` between items. */
export function dumps(v: Json): string {
  if (v && typeof v === "object" && !Array.isArray(v)) {
    return `{${Object.entries(v).map(([k, x]) => `${JSON.stringify(k)}: ${dumps(x)}`).join(", ")}}`;
  }
  if (Array.isArray(v)) return `[${v.map(dumps).join(", ")}]`;
  return JSON.stringify(v);
}

/** Python's `repr()` of a str: single quotes unless it holds one and no double quote. */
export function repr(s: string): string {
  const q = s.includes("'") && !s.includes('"') ? '"' : "'";
  let out = "";
  for (const ch of s) {
    const c = ch.codePointAt(0)!;
    if (ch === "\\") out += "\\\\";
    else if (ch === q) out += "\\" + q;
    else if (ch === "\n") out += "\\n";
    else if (ch === "\r") out += "\\r";
    else if (ch === "\t") out += "\\t";
    else if (c < 0x20 || c === 0x7f) out += "\\x" + c.toString(16).padStart(2, "0");
    else out += ch;
  }
  return q + out + q;
}

/** `str.format(**kw)` for the `{name}` fields a glass text has. */
export const format = (s: string, kw: Record<string, Json>): string => s.replace(/\{(\w+)\}/g, (m, k) => (has(kw, k) ? String(kw[k]) : m));

/** `str.capitalize()`. */
export const capitalize = (s: string): string => (s ? s[0].toUpperCase() + s.slice(1).toLowerCase() : s);
