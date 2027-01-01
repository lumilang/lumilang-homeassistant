/* What the editor asks of a tile before it is compiled (tiles.py, whose tables data.json holds). */
import { D } from "./data";
import { get, type Json, type Obj } from "./py";

export const ALIASES: Obj = D.tiles.ALIASES;

/** An entity as tiles.py knows it, as far as these ask. */
export interface Entity { entity_id: string; name: string; attributes: Obj; device?: string | null }

/** tiles.py `Entity.own`: the part of an entity's name that is its own, after the device's name (HA-211). */
export const ownOf = (e: Entity): string | null => {
  if (!e.device || !e.name.startsWith(`${e.device} `)) return null;
  return e.name.slice(e.device.length + 1).trim() || null;
};
export const domainOf = (e: Entity) => e.entity_id.split(".")[0];

const numeric = (e: Entity) => ["sensor", "number", "input_number", "counter"].includes(domainOf(e)) || "unit_of_measurement" in e.attributes;

export type Part = { domains: string[] | null; size: string; needs: { color_modes?: string[]; unlisted?: boolean; numeric?: boolean }; unasked?: boolean };
export const PARTS: Record<string, Part> = D.tiles.OPTIONAL_PARTS;

/** tiles.py `part_offered`: whether a tile of `size` can draw `feature` (OPTIONAL_PARTS) for `entity`. */
export function partOffered(feature: string, entity: Entity, size: string): boolean {
  const part = PARTS[feature];
  if (part.domains && !part.domains.includes(domainOf(entity))) return false;
  if ((D.tiles.SIZES as string[]).indexOf(size) < (D.tiles.SIZES as string[]).indexOf(part.size)) return false;
  const modes: string[] | null = entity.attributes.supported_color_modes?.length ? entity.attributes.supported_color_modes : null;
  if (part.needs.color_modes && !(modes ? modes.some((m) => part.needs.color_modes!.includes(m)) : part.needs.unlisted ?? false)) return false;
  return !part.needs.numeric || numeric(entity);
}

const isNum = (x: Json) => typeof x === "number";

/** tiles.py `field_control`: the control a script field's selector asks for; null where none fits it. @req HA-25 */
export function fieldControl(field: Json): [string, Obj] | null {
  const sel = field && typeof field === "object" && !Array.isArray(field) ? field.selector : null;
  if (!sel || typeof sel !== "object" || Array.isArray(sel) || Object.keys(sel).length !== 1) return null;
  const [kind, raw] = Object.entries(sel as Obj)[0];
  const conf: Obj = raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
  if (kind === "number") {
    const lo = get(conf, "min", 0), hi = get(conf, "max", 100);
    const step = isNum(conf.step) && conf.step > 0 ? conf.step : 1; // HA's `step: any` too
    return isNum(lo) && isNum(hi) && hi > lo ? ["number", { lo, hi, step }] : null;
  }
  if (kind === "boolean") return ["boolean", {}];
  if (kind === "select") {
    const opts = ((conf.options || []) as Json[]).map((o) => (o && typeof o === "object" ? o : { value: o, label: o }) as Obj)
      .filter((o) => typeof o.value === "string").slice(0, D.tiles.MAX_OPTIONS);
    return opts.length ? ["select", { options: opts.map((o) => o.value), labels: opts.map((o) => String(o.label || o.value)) }] : null;
  }
  return null;
}
