/* What a wish needs and the assistant may not see (draft_missing.py finds it, the AI is never told): the person ticks what
 * to expose and has it drawn again, or takes the design with its placeholders.  @req HA-292 */
import { useEffect, useState } from "preact/hooks";
import type { Hass } from "../hass";
import { useApp } from "../context";
import { Dialog } from "../ui/Dialog";
import { EntityIcon, Icon } from "../ui/Icon";

export interface Match { entity: string; name: string; device: string | null; guards: boolean; /** Tells where somebody is. */ where?: boolean; tick: boolean }
export interface Found { matches: Match[]; absent: { kind: string; device: string | null; disabled: boolean }[] }

/** Home Assistant's own command: it takes it from an administrator only. */
export const expose = (hass: Hass, ids: string[]) =>
  hass.callWS({ type: "homeassistant/expose_entity", assistants: ["conversation"], entity_ids: ids, should_expose: true });

/** `onDone`: the entities to expose, or null to go on without. */
export function MissingSheet({ found, drawn, said, onDone }: { found: Found; /** There is a design, with placeholders. */ drawn: boolean; /** What went wrong after the last press. */ said?: string | null; onDone: (ids: string[] | null) => void }) {
  const { t, hass } = useApp();
  const [ticked, setTicked] = useState(() => found.matches.filter((m) => m.tick).map((m) => m.entity));
  /* Any other device of the home, found by its name: none is left out.  @req HA-293 */
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<{ matches: Match[]; more: number } | "failed" | null>(null);
  const [added, setAdded] = useState<Match[]>([]);
  useEffect(() => {
    const search = query.trim();
    setHits(null);
    if (!search) return;
    let live = true;
    const wait = setTimeout(() => {
      hass.callWS<{ matches: Match[]; more: number }>({ type: "lumilang/draft/missing", wish: "", search }).then((r) => live && setHits(r), () => live && setHits("failed"));
    }, 250);
    return () => { live = false; clearTimeout(wait); };
  }, [query]);
  const list = [...found.matches, ...added];
  const some = list.length > 0;
  const others = hits && hits !== "failed" ? hits.matches.filter((m) => !list.some((x) => x.entity === m.entity)) : [];
  const row = (m: Match, onChange: (on: boolean) => void) => (
    <label class="chk" key={m.entity}>
      <input type="checkbox" checked={ticked.includes(m.entity)} onChange={(e) => onChange((e.target as HTMLInputElement).checked)} />
      <EntityIcon hass={hass} entityId={m.entity} />
      <span>{m.name}{(m.guards || m.where || (m.device && !m.name.startsWith(m.device))) && <small>{m.guards ? t("missing.guards") : m.where ? t("missing.where") : m.device}</small>}</span>
    </label>
  );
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
          {list.map((m) => row(m, (on) => setTicked((was) => (on ? [...was, m.entity] : was.filter((x) => x !== m.entity)))))}
        </div>
      )}
      <input class="inp" type="search" style={{ margin: "12px 0" }} aria-label={t("missing.search")} placeholder={t("missing.search")} value={query} maxLength={100} onInput={(e) => setQuery((e.target as HTMLInputElement).value)} />
      {others.length > 0 && (
        <div role="group" aria-label={t("missing.found")} style={{ maxHeight: "240px", overflowY: "auto" }}>
          {others.map((m) => row(m, () => { setAdded((was) => [...was, m]); setTicked((was) => [...was, m.entity]); }))}
        </div>
      )}
      {hits && <p class="fine" role="status">{hits === "failed" ? t("missing.search_failed") : hits.more ? t("missing.more", { n: hits.more }) : !hits.matches.length ? t("missing.nothing") : ""}</p>}
      {some && <p class="fine">{t("missing.also")}</p>}
    </Dialog>
  );
}
