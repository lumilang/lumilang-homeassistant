/* The assistant's work is seen as it lands (HA-80): a version drawn while the list of displays is open opens the page
 * that shows it; anywhere else in Displays a note offers it, so nothing the person is doing is taken away. */
import { useEffect, useRef } from "preact/hooks";
import type { Api, AssistEntry } from "../api/types";

/** A version this fresh when Displays opens is offered too: the person asked their assistant, then came to look. */
export const FRESH_MS = 10 * 60_000;

/** The newest version of `entries` the assistant drew that `seen` lacks; with no `seen` yet, one that is fresh. */
export function arrived(entries: AssistEntry[], seen: Set<string> | null, now = Date.now()): { entry: AssistEntry; live: boolean } | null {
  const top = entries[0];
  if (!top || top.edited || top.source) return null;
  if (seen) return seen.has(top.id) ? null : { entry: top, live: true };
  return now - Date.parse(top.time) < FRESH_MS ? { entry: top, live: false } : null;
}

export function useArrivals(api: Api, on: (entry: AssistEntry, live: boolean) => void): void {
  const call = useRef(on);
  call.current = on;
  useEffect(() => {
    if (!api.subscribeAssist) return;
    let alive = true, stop: (() => void) | null = null, seen: Set<string> | null = null;
    api.subscribeAssist((entries) => {
      if (!alive) return;
      const news = arrived(entries, seen);
      seen = new Set(entries.map((e) => e.id));
      if (news) call.current(news.entry, news.live);
    }).then((u) => (alive ? (stop = u) : u()), () => {}); // no administrator, or an older integration: nothing to watch
    return () => { alive = false; stop?.(); };
  }, [api]);
}
