/* Where a dragged tile would land, worked out while it is dragged (display-fleet HA-61). */
import type { LaidPage } from "../api/types";

/** Where a drop lands, for the words under the pointer: the screen the dragged tile ends on, and whether a tile of the
 * aimed screen was pushed on to the next because that screen is full. */
export interface Landing { page: number; full: "self" | "push" | null }

/** `before` is the aimed screen as drawn, `after` the screens the drop would make, `index` the dragged tile's place in them. */
export function landingOf(before: LaidPage, after: LaidPage[], index: number, from: number | undefined): Landing | null {
  const on = after.find((l) => l.tiles.some((t) => t.index === index));
  if (!on) return null;
  if (on.page !== before.page) return { page: on.page, full: "self" };
  const here = from != null && before.tiles.some((t) => t.index === from);
  // One that comes onto the screen makes it one longer; if it isn't, another tile gave its place up.
  return { page: on.page, full: !here && on.tiles.length < before.tiles.length + 1 ? "push" : null };
}
