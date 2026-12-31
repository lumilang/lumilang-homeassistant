/* Typed wiring in the editor (display-fleet HA-5): what each tile kind's inputs take (wiring.py KIND_INPUTS, from
 * boards/list) and what each entity offers (wiring.py `offers`, from palette), so a tile is offered only an entity
 * that fits it, unless its binding is overridden by hand. */
import type { Size, Tile } from "../api/types";
import { D } from "../compile/data";
import { ALIASES } from "../compile/tiles";
import { isDrawing } from "./drawing";
import { waitsFor } from "./placeholder";
import { defaultKind, domainOf, tileSize, unmetInputs, type KindInput, type Offer } from "./tiles";

export type { KindInput, Offer };
export interface Wiring {
  inputs: Record<string, KindInput[]>;
  /** By entity id: the tile it gets, and the typed parts it offers. */
  items: Record<string, { kind: string; offers: Offer[] }>;
}
/** One binding of a tile as designs/compile checked it (wiring.py `check`). */
export interface Wired { index: number; page: number; binding: string; type: string; status: string; entity?: string; service?: string; message?: string }

/** The kind a tile is drawn as: its own, else its entity's domain's. */
export function kindOf(tile: Tile): string {
  const k = tile.tile ?? (tile.entity ? defaultKind(domainOf(tile.entity)) : "");
  return (ALIASES[k] as string | undefined) ?? k;
}

/** wiring.py `unmet` == []: `entityId` offers every input a `kind` tile of `size` draws, and is its domain's if the kind is one's. */
export function fits(w: Wiring, kind: string, size: Size, entityId: string, features?: string[]): boolean {
  const item = w.items[entityId];
  const inputs = w.inputs[kind];
  if (!inputs) return true; // a kind the integration did not describe: its compile checks it
  if (!item) return false; // an entity its palette leaves out (hidden, disabled, gone) or it offers nothing
  return !unmetInputs(inputs, size, domainOf(entityId), item.offers, features).length;
}

/** Whether `entityId` may take `tile`'s place: it fits the tile as it is, or the tile is wired by hand. */
export const mayReplace = (w: Wiring | null, tile: Tile, entityId: string) =>
  !!waitsFor(tile) || !isDrawing(tile) && (!w || !!tile.override || fits(w, kindOf(tile), tileSize(tile), entityId, tile.features)); // a drawing is never replaced, but a placeholder waits for it

/** The inputs a binding_mismatch finding names in words (`finding.what.<name>`); any other is "what this tile shows". */
const WHAT = ["setpoint", "brightness", "volume", "on", "play", "run", "option", "mode"];

/** A binding_mismatch finding (wiring.py `check_tile`) in words: what the entity doesn't offer, as the i18n key's
 * suffix, and whether the tile leaves it out when made smaller (the input is drawn at a size and larger only). */
export function mismatchOf(tile: Tile | undefined, binding?: string): { what: string; smaller: boolean } {
  const inputs = tile ? (D.wiring.INPUTS as Record<string, KindInput[]>)[kindOf(tile)] ?? [] : [];
  const inp = inputs.find((i) => i.name === binding);
  return { what: binding && WHAT.includes(binding) ? binding : "any", smaller: !!inp?.size && tileSize(tile!) !== "1x1" };
}
