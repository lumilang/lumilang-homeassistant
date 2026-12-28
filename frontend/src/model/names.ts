import type { T } from "../i18n";
import { sectionOf } from "./layout";

/** What a new display left unnamed, with no room, is called after: the kinds of thing put on it, in the order added
 * ("Lights and climate"); "" with nothing picked.  @req HA-57 */
export function contentsName(t: T, picked: readonly string[]): string {
  const kinds = [...new Set(picked.map((id) => (id.startsWith("tile:") ? id.slice(5) : sectionOf(id))))]
    .filter((k) => k !== "other")
    .map((k) => t(`names.kind.${k}` as Parameters<T>[0]));
  const [a, b, ...more] = kinds;
  if (!a) return "";
  if (!b) return t("names.of_one", { a });
  return t(more.length ? "names.of_more" : "names.of_two", { a, b });
}

/* A display's name is never refused for being taken (display-fleet HA-56): designs.py `free_name`, mirrored so the
 * name a person sees before a save is the one HA stores. */

export const MAX_NAME = 60;
/** The names of a panel's built-in screens (designs.py `RESERVED`). */
const RESERVED = ["room", "configured"];

const fold = (s: string) => s.trim().toLocaleLowerCase();

/** Whether `name` is taken by one of `taken` (other displays' names, screen files') or a built-in screen. */
export const isTaken = (name: string, taken: Iterable<string>): boolean => {
  const n = fold(name);
  if (RESERVED.includes(n)) return true;
  for (const x of taken) if (fold(x) === n) return true;
  return false;
};

/** `base` if it is free, else the first free "base 2", "base 3"… within MAX_NAME. @req HA-56 */
export function freeName(base: string, taken: Iterable<string>): string {
  const all = [...taken];
  const b = base.trim();
  let name = b.slice(0, MAX_NAME);
  for (let n = 2; isTaken(name, all); n++) {
    const suffix = ` ${n}`;
    name = `${b.slice(0, MAX_NAME - suffix.length).trimEnd()}${suffix}`;
  }
  return name;
}
