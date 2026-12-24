/* bindings.py `async_values` in the browser: each binding's value from hass.states. An entity binding is exact; a
 * template is the tile builder's own reading of it (tiles.ts `evaluate`), shown until HA's own values arrive. */
import { D } from "./data";
import { get, type Json, type Obj } from "./py";
import type { Evaluate } from "./tiles";

type States = Record<string, { state: string; attributes: Obj } | undefined>;
const TRUTHY = new Set(["on", "true", "open", "opening", "home", "playing", "unlocked", "active", "heat", "cool", "heat_cool", "auto"]);

/** bindings.py `_num`. */
function num(v: Json): number | null {
  if (typeof v === "boolean") return v ? 1 : 0;
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  // float(): digits (with Python's `_`), a point, an exponent; inf and nan parse but are not finite, so none.
  if (typeof v !== "string" || !/^\s*[-+]?(\d+(_?\d)*\.?(\d+(_?\d)*)?|\.\d+(_?\d)*)(e[-+]?\d+)?\s*$/i.test(v)) return null;
  const f = parseFloat(v.replace(/_/g, ""));
  return Number.isFinite(f) ? f : null;
}

/** bindings.py `convert`: a raw state or attribute as the value the binding asks for. */
export function convert(b: Obj, raw: Json): Json {
  const dflt = get(b, "default", null);
  const map = b.map;  // a map may name unavailable and unknown
  if (map != null && raw != null && Object.prototype.hasOwnProperty.call(map, String(raw))) return map[String(raw)];
  if (raw == null || raw === "unavailable" || raw === "unknown") return dflt;
  const as = b.as ?? "auto";
  if (as === "bool") return typeof raw === "boolean" ? raw : TRUTHY.has(String(raw).toLowerCase()) || ![null, 0].includes(num(raw));
  if (as === "number") { const n = num(raw); return n === null ? dflt : n; }
  if (as === "string") return typeof raw === "string" ? raw : JSON.stringify(raw);
  if (typeof raw === "string") { const n = num(raw); return n === null ? raw : n; }
  return raw;
}

/** The value of each binding: `known` (HA's own, by the binding) first, else from hass.states. */
export function valuesOf(bindings: Obj, evaluate: Record<string, Evaluate>, states: States, known?: (binding: Obj) => Json | undefined, now = new Date()): Obj {
  const out: Obj = {};
  for (const [k, b] of Object.entries(bindings)) {
    const had = known?.(b);
    if (had !== undefined) { out[k] = had; continue; }
    if (b.entity_id) {
      const st = states[b.entity_id];
      out[k] = st ? convert(b, b.attribute ? st.attributes?.[b.attribute] : st.state) : get(b, "default", null);
    } else if (b.forecast || b.history || D.tiles.SOURCE_KEYS.some((s: string) => b[s])) {
      out[k] = get(b, "default", null); // forecast.py, history.py and sources.py read HA: their arrays arrive with HA's values
    } else if (b.template != null && evaluate[k]) {
      let v: Json;
      try { v = evaluate[k](states, now); } catch { v = null; }
      out[k] = v == null ? get(b, "default", null) : convert(b, v);
    }
  }
  return out;
}
