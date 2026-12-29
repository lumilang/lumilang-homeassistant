/* A drawing in a design (`tile: lumilang`: an AI card's, or one written by hand): a tile like any other, with no entity
 * of its own.  @req HA-171 */
import type { Tile } from "../api/types";

export const isDrawing = (tile?: Tile): boolean => tile?.tile === "lumilang";

const ENTITY = /(?<![\w.])[a-z_]+\.[a-z0-9_]+(?![\w.(])/g;

/** The devices a drawing shows (its bindings') and controls (its actions'), of those Home Assistant has. */
export function devicesOf(tile: Tile, known: Record<string, unknown>): { entity: string; shows: boolean; controls: boolean }[] {
  const named = (part: unknown) => new Set((JSON.stringify(part ?? {}).match(ENTITY) ?? []).filter((e) => e in known));
  const shows = named(tile.bindings), controls = named(tile.actions);
  return [...new Set([...shows, ...controls])].map((entity) => ({ entity, shows: shows.has(entity), controls: controls.has(entity) }));
}
