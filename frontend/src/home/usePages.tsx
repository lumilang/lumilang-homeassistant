/* The pages of a design that is drawn but not run, turned with the keys beside it.  @req HA-60 */
import type { ComponentChildren } from "preact";
import { useMemo, useState } from "preact/hooks";
import type { Json } from "../compile/py";
import { Pager, pagerRoom } from "../ui/Pager";
import { pageNames, pagesOf, tagged } from "./connectPlaces";

/** `state`: the design's own with the page turned to. `keys`: puts the keys beside the picture; a design of one page has
 * none. `beside`: the width they take. A page that an edit took away gives way to the last one there is. */
export function usePages(document: unknown, state: Record<string, unknown> | undefined) {
  const [picked, setPicked] = useState<number | null>(null);
  const found = useMemo(() => {
    if (!document) return null;
    const { uses } = tagged(document as Json), pages = pagesOf(uses);
    return pages && { ...pages, names: pageNames(uses, document as Json, pages) };
  }, [document]);
  if (!found) return { state, beside: 0, keys: (shot: ComponentChildren) => shot };
  const own = found.at.indexOf(Number(state?.[found.key] ?? found.at[0]));
  const at = Math.min(picked ?? Math.max(own, 0), found.at.length - 1);
  return {
    state: picked === null ? state : { ...state, [found.key]: found.at[at] },
    beside: pagerRoom(true, true).w,
    keys: (shot: ComponentChildren) => <Pager at={at} count={found.at.length} names={found.at.map((id) => found.names.get(id))} onTurn={(step) => setPicked(at + step)} small>{shot}</Pager>,
  };
}
