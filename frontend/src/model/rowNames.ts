/* What a list row calls an entity: its own name where the whole one is long or its device has other rows, the device's
 * name beside the state. The same rule as a tile's on a page (compile/spec.ts `ownNames`, HA-211), for a list. */
import { ownOf } from "../compile/tiles";
import type { Hass } from "../hass";

/** The letters a list row's name holds on one line (about 190 px of 14 px text): a longer name would end in an ellipsis. */
export const ROW_LETTERS = 26;

export interface NameParts {
  /** The device the entity belongs to, and its name as a person sees it (name_by_user, else name). */
  deviceId: string | null;
  device: string | null;
  /** What Home Assistant's friendly name says after the device's name; null where it has no such part. */
  own: string | null;
}

/** `full` (the friendly name) split into the device's name and the entity's own. */
export function nameParts(hass: Pick<Hass, "entities" | "devices">, entityId: string, full: string): NameParts {
  const deviceId = hass.entities?.[entityId]?.device_id ?? null, d = deviceId ? hass.devices?.[deviceId] : undefined;
  const device = d ? d.name_by_user || d.name || null : null;
  return { deviceId: d ? deviceId : null, device, own: ownOf({ entity_id: entityId, name: full, attributes: {}, device }) };
}

interface Row extends NameParts {
  entityId: string;
  name: string;
}

/** Each row's title and, where the title is the entity's own name, the device's name to show beside the state. A row
 * shows its own name when the whole one is longer than a line or another row is of the same device; two rows that
 * would read alike keep their full names, and so do the other rows of their devices. Give it every row of the list, not
 * the ones a search leaves: a row's name must not change while the search narrows. */
export function rowTitles(rows: Row[], letters = ROW_LETTERS): Map<string, { title: string; device: string | null }> {
  const sized = new Map<string, number>();
  for (const r of rows) if (r.deviceId) sized.set(r.deviceId, (sized.get(r.deviceId) ?? 0) + 1);
  let chosen = rows.filter((r) => r.own && (r.name.length > letters || (sized.get(r.deviceId!) ?? 0) > 1));
  const shown = (r: Row) => (chosen.includes(r) ? r.own! : r.name).toLowerCase();
  for (;;) { // two that read alike keep their full names (a full name is never the other's own: it ends the loop)
    const alike = chosen.filter((r) => rows.some((o) => o !== r && shown(o) === shown(r)));
    if (!alike.length) break;
    const apart = new Set(alike.map((r) => r.deviceId));
    chosen = chosen.filter((r) => !apart.has(r.deviceId));
  }
  return new Map(rows.map((r) => [r.entityId, chosen.includes(r) ? { title: r.own!, device: r.device } : { title: r.name, device: null }]));
}
