/** Which tiles this person's yes covers (HA-34): those of the design it was given on, and what they add by hand after it.
 * Anything else (another person's design, a store design, a file, an AI's answer, a change made elsewhere) asks again. */
import type { Hass } from "../hass";
import type { Design } from "../api/types";

/** What is tried: a design, or a version an assistant made (each is a drawing of its own, so each asks). */
export type Tried = Design | { entry: string };

const KEY = "df-try-known:", MOST = 4000;
const memory = new Map<string, string[]>(); // where the browser keeps nothing: this visit
export const forgetKnown = () => memory.clear(); // tests

function hash(s: string): string {
  let a = 0xdeadbeef, b = 0x41c6ce57;
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i);
    a = Math.imul(a ^ c, 2654435761);
    b = Math.imul(b ^ c, 1597334677);
  }
  return (a >>> 0).toString(36) + (b >>> 0).toString(36);
}
const sorted = (v: any): any =>
  Array.isArray(v) ? v.map(sorted) : v && typeof v === "object"
    ? Object.fromEntries(Object.keys(v).filter((k) => v[k] != null).sort().map((k) => [k, sorted(v[k])])) : v;

/** One per tile: everything it is but its place and size. A room's screen has no tiles of its own: the room. */
function marks(d: Tried): string[] {
  if ("entry" in d) return [`entry.${d.entry}`];
  const area = (d as { area?: unknown }).area;
  const own = d.pages.flatMap((p) => p.tiles.map(({ at: _at, size: _size, ...tile }) => tile));
  return [...own, ...(area ? [{ area }] : [])].map((x) => { const s = JSON.stringify(sorted(x)); return `${s.length}.${hash(s)}`; });
}
function read(hass: Hass): string[] {
  const id = hass.user?.id ?? "";
  if (id) try { const v = JSON.parse(localStorage.getItem(KEY + id) ?? "null"); if (Array.isArray(v)) return v; } catch { /* below */ }
  return memory.get(id) ?? [];
}

export function known(hass: Hass, d: Tried): boolean {
  const seen = new Set(read(hass));
  return marks(d).every((m) => seen.has(m));
}
export function vouch(hass: Hass, d: Tried) {
  const id = hass.user?.id ?? "", fresh = marks(d);
  const all = [...read(hass).filter((m) => !fresh.includes(m)), ...new Set(fresh)].slice(-MOST);
  memory.set(id, all);
  if (id) try { localStorage.setItem(KEY + id, JSON.stringify(all)); } catch { /* private mode: kept for this visit */ }
}
