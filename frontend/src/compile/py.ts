/* Plain values read from JSON, and reading them as Python's dict does. */

export type Json = any;
export type Obj = Record<string, Json>;

/** `k in d` for a table read from JSON (never an inherited name like `constructor`). */
export const has = (d: object, k: string): boolean => Object.prototype.hasOwnProperty.call(d, k);
/** `d.get(k, fallback)`. */
export const get = (d: object, k: string, fallback?: Json): Json => (has(d, k) ? (d as Obj)[k] : fallback);

