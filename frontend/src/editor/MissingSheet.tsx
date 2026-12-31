/* What a wish needs and the assistant may not see (draft_missing.py finds it, the AI is never told): the person ticks what
 * to expose and has it drawn again, or takes the design with its placeholders.  @req HA-292 */
import { useState } from "preact/hooks";
import type { Hass } from "../hass";
import { useApp } from "../context";
import { Dialog } from "../ui/Dialog";
import { EntityIcon, Icon } from "../ui/Icon";

export interface Match { entity: string; name: string; device: string | null; guards: boolean; tick: boolean }
export interface Found { matches: Match[]; absent: { kind: string; device: string | null; disabled: boolean }[] }

/** Home Assistant's own command: it takes it from an administrator only. */
export const expose = (hass: Hass, ids: string[]) =>
  hass.callWS({ type: "homeassistant/expose_entity", assistants: ["conversation"], entity_ids: ids, should_expose: true });

/** `onDone`: the entities to expose, or null to go on without. */
export function MissingSheet({ found, drawn, said, onDone }: { found: Found; /** There is a design, with placeholders. */ drawn: boolean; /** What went wrong after the last press. */ said?: string | null; onDone: (ids: string[] | null) => void }) {
  const { t, hass } = useApp();
  const [ticked, setTicked] = useState(() => found.matches.filter((m) => m.tick).map((m) => m.entity));
  const some = found.matches.length > 0;
  return (
    <Dialog title={t("missing.title")} onClose={() => onDone(null)} footer={<>
      <button class={some ? "btn text" : "btn"} onClick={() => onDone(null)}>{t(drawn ? "missing.keep" : "ai.later")}</button>
      {some && <button class="btn" disabled={!ticked.length} onClick={() => onDone(ticked)}>{t("missing.expose")}</button>}
    </>}>
      <p class="muted" style={{ marginTop: 0 }}>{t(drawn ? "missing.drawn" : "missing.none")}</p>
      {said && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{said}</span></div>}
      {found.absent.map((a) => (
        <p>{a.device ? t("missing.absent", { device: a.device, kind: a.kind }) : t("missing.absent_all", { kind: a.kind })}{a.disabled && ` ${t("missing.disabled")}`}</p>
      ))}
      {some && (
        <div role="group" aria-label={t("missing.list")}>
          <p>{t("missing.list")}</p>
          {found.matches.map((m) => (
            <label class="chk">
              <input type="checkbox" checked={ticked.includes(m.entity)} onChange={(e) => { const on = (e.target as HTMLInputElement).checked; setTicked((was) => (on ? [...was, m.entity] : was.filter((x) => x !== m.entity))); }} />
              <EntityIcon hass={hass} entityId={m.entity} />
              <span>{m.name}{(m.guards || (m.device && !m.name.startsWith(m.device))) && <small>{m.guards ? t("missing.guards") : m.device}</small>}</span>
            </label>
          ))}
          <p class="fine">{t("missing.also")}</p>
        </div>
      )}
    </Dialog>
  );
}
