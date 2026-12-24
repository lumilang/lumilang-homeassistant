/* The pseudo-locale en-XA (tests and perf/pseudo.mjs only, never shipped as a language): every message accented,
 * about 35 % longer and bracketed, so a raw key, an untranslated string or a clipped label shows on a screenshot. */
import { parse, type Node } from "./icu";

const ACCENT: Record<string, string> = Object.fromEntries(
  [..."abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"].map((c, i) => [c, [..."àƀçđéƒĝĥíĵķĺɱñóþǫŕšţúṽŵẋýžÀƁÇĐÉƑĜĤÍĴĶĹṀÑÓÞǪŔŠŢÚṼŴẊÝŽ"][i]]),
);
export const OPEN = "⟦", CLOSE = "⟧";

const quote = (s: string) => s.replace(/'/g, "''").replace(/[{}#]/g, (c) => `'${c}'`);

function text(s: string): string {
  const pad = Math.ceil(s.replace(/\s/g, "").length * 0.35);
  return [...s].map((c) => ACCENT[c] ?? c).join("") + (pad ? " " + "·".repeat(pad) : "");
}

function print(nodes: Node[]): string {
  return nodes.map((n) => {
    if (typeof n === "string") return quote(text(n));
    if ("hash" in n) return "#";
    if (!("kind" in n)) return `{${n.arg}}`;
    return `{${n.arg}, ${n.kind}, ${Object.entries(n.cases).map(([k, v]) => `${k} {${print(v)}}`).join(" ")}}`;
  }).join("");
}

export function pseudoMessage(message: string): string {
  return `${OPEN}${print(parse(message))}${CLOSE}`;
}

export function pseudo(table: Record<string, string>): Record<string, string> {
  return Object.fromEntries(Object.entries(table).map(([k, v]) => [k, pseudoMessage(v)]));
}
