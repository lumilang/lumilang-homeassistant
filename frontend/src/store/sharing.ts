/* Whether designs can be shared now, asked once when the page opens and not per design. Share is greyed until the service
 * is open; its press then opens the sheet, which says so in one sentence. An answer that did not come is asked for again
 * the next time something needs it. With no account linked nothing is asked before the press. @req HA-281 @req HA-163 */
import { useEffect, useState } from "preact/hooks";
import type { Api, Sharing } from "../api/types";
import { useApp } from "../context";

const asked = new WeakMap<Api, Promise<Sharing | null>>();

function ask(api: Api, pressed: boolean): Promise<Sharing | null> {
  const before = asked.get(api); // no await up to the set below: every card on a page asks in the same moment
  if (before) return pressed ? before.then((s) => s ?? ask(api, true)) : before;
  const now = (api.sharing?.(pressed) ?? Promise.resolve<Sharing>("unknown")).catch((): Sharing => "unknown");
  asked.set(api, now);
  void now.then((s) => { if ((s === "unknown" || s === null) && asked.get(api) === now) asked.delete(api); });
  return now;
}

/** `off`: the sentence that says why not, while Share is greyed; `known`: the answer is there. `pressed`: the person
 * pressed Share, which the sheet passes. */
export function useSharing(pressed = false): { known: boolean; off?: string } {
  const { api, t } = useApp();
  const [state, setState] = useState<Sharing | null>(null);
  useEffect(() => { let on = true; if (api.sharePublish) void ask(api, pressed).then((s) => on && setState(s)); return () => { on = false; }; }, [api, pressed]);
  return { known: state !== null, off: state === "closed" ? t("sharing.closed") : state === "unknown" ? t("sharing.unknown") : undefined };
}
