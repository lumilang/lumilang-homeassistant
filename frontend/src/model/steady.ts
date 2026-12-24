/* A drop target that does not flip-flop (display-fleet HA-61): the pointer jitters a few pixels across a cell or tile
 * boundary and the raw hit test answers a different place each time. A new place is taken only once the pointer is a
 * margin away from where it last was inside the current one, so what is shown is a place the person chose. */

/** How far past the boundary a pointer must go to change place: a quarter of the smaller cell side, 8 px at least. */
export const holdMargin = (cell: { w: number; h: number } | undefined) => Math.max(8, cell ? Math.min(cell.w, cell.h) / 4 : 0);

export class Steady<T> {
  private cur: T | null = null;
  private key: string | null = null;
  private x = 0;
  private y = 0;

  constructor(private keyOf: (t: T | null) => string) {}

  /** The place held for the raw answer `t` at pointer (x, y). */
  feed(t: T | null, x: number, y: number, margin: number): T | null {
    const k = this.keyOf(t);
    if (this.key === null || k === this.key || Math.hypot(x - this.x, y - this.y) >= margin) {
      [this.cur, this.key, this.x, this.y] = [t, k, x, y];
    }
    return this.cur;
  }

  /** Forgets the place: the screen under the pointer changed, so the old one means nothing there. */
  reset(): void {
    this.key = null;
  }
}
