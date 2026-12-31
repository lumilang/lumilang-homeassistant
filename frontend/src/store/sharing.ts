/* Whether designs can be shared now, asked once when the page opens and not per design. Share is greyed until the service
 * is open; its press then opens the sheet, which says so in one sentence. An answer that did not come is asked for again
 * the next time something needs it. @req HA-281 */
import { useEffect, useState } from "preact/hooks";
import type { Api, Sharing } from "../api/types";
import { useApp } from "../context";

const asked = new WeakMap<Api, Promise<Sharing>>();

function ask(api: Api): Promise<Sharing> {
  const before = asked.get(api);
  if (before) return before;
  const now = (api.sharing?.() ?? Promise.resolve<Sharing>("unknown")).catch((): Sharing => "unknown");
  asked.set(api, now);
  void now.then((s) => { if (s === "unknown") asked.delete(api); });
  return now;
}

/** `off`: the sentence that says why not, while Share is greyed; `known`: the answer is there. */
export function useSharing(): { known: boolean; off?: string } {
  const { api, t } = useApp();
  const [state, setState] = useState<Sharing | null>(null);
  useEffect(() => { let on = true; if (api.sharePublish) void ask(api).then((s) => on && setState(s)); return () => { on = false; }; }, [api]);
  return { known: state !== null, off: state === "closed" ? t("sharing.closed") : state === "unknown" ? t("sharing.unknown") : undefined };
}
