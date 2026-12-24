/* What the assistant drew (display-fleet HA-81): each render Home Assistant checked, with its error and warning counts,
 * opened in Try it (nothing runs) or shown on a panel (not kept). An entry with errors asks first.  @req HA-81 */
import { useEffect, useState } from "preact/hooks";
import type { AssistEntry, Board, Panel } from "../api/types";
import { useApp } from "../context";
import { formatTime } from "../hass";
import type { T } from "../i18n";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { Claim } from "./Claim";
import { Glass } from "./Glass";
import { isPaper, mmScale, naturalScale, paperLook } from "./paper";
import { PanelPreview } from "./PanelPreview";

/** "3 warnings", "1 error" (and the touch findings, which never gate the picture). */
export function countsText(e: Pick<AssistEntry, "errors" | "warnings" | "touch_errors">, t: T): string {
  const parts = [e.errors && t("assist.errors", { n: e.errors }), e.warnings && t("assist.warnings", { n: e.warnings }), e.touch_errors && t("assist.touch", { n: e.touch_errors })].filter(Boolean) as string[];
  return parts.length ? parts.join(" · ") : t("assist.clean");
}

/** An entry's first picture (the cloud's render); an entry with none (the start a link uploaded, a version caught up
 * after it was missed) says so, as its picture is drawn live on the glass. */
export function Picture({ entry }: { entry: Pick<AssistEntry, "id" | "pictures"> }) {
  const { api, t } = useApp();
  const [png, setPng] = useState<string | null>(null);
  const none = entry.pictures === 0;
  useEffect(() => { if (!none) api.assistGet?.(entry.id).then((e) => setPng(e.renderings[0]?.png ?? null)).catch(() => {}); }, [entry.id, none]);
  if (none) return <span class="assist-pic none" title={t("cai.no_picture_tip")}><Icon name="tablet-dashboard" /><span>{t("cai.no_picture")}</span></span>;
  return png ? <img class="assist-pic" alt="" src={`data:image/png;base64,${png}`} /> : <span class="assist-pic" />;
}

function TryEntry({ entry, board, onClose }: { entry: AssistEntry; board: Board; onClose: () => void }) {
  const { t } = useApp();
  const px = naturalScale();
  return (
    <Dialog title={t("assist.try_title")} onClose={onClose} wide footer={<button class="btn text" onClick={onClose}>{t("link.close")}</button>}>
      <p class="muted" style={{ marginTop: 0 }}>{t("assist.try_note")}</p>
      <Glass board={board} s={mmScale(board, px)} px={px} mode="try" light={isPaper(board) || entry.theme?.mode === "light"}>
        <PanelPreview key={entry.id} session={{ entry: entry.id }} board={board} />
        {isPaper(board) && paperLook() && <><div class="paper" aria-hidden="true" /><div class="ink" aria-hidden="true" /></>}
      </Glass>
    </Dialog>
  );
}

/** Show an entry on a real panel, as a preview (not kept): an entry with errors asks first, a panel in use asks to take it. */
export function useShowOnPanel(panels: Panel[]) {
  const { api, t, toast, confirm } = useApp();
  const [panel, setPanel] = useState("");
  const [showing, setShowing] = useState<{ entry: string; stop: () => void } | null>(null);
  const real = panels.filter((p) => !p.virtual);
  useEffect(() => () => showing?.stop(), [showing]);
  const sure = async (e: AssistEntry, what: string) =>
    !e.errors || (await confirm({ title: t("assist.has_errors", { n: e.errors }), body: t("assist.has_errors_body", { what }), ok: t("assist.go_on"), cancel: t("common.cancel"), danger: true }));
  const show = async (e: AssistEntry) => {
    const target = panel || real[0]?.panel_id;
    if (!target || !(await sure(e, t("assist.show")))) return;
    showing?.stop();
    const onEvent = (ev: any) => { if (ev.ended) setShowing(null); else if (ev.error) toast(t("common.error", { reason: ev.error })); };
    const start = (force: boolean) => api.assistPreview!({ entry_id: e.id, panel_id: target, confirm_errors: true, force }, onEvent);
    try {
      setShowing({ entry: e.id, stop: (await start(false)).stop });
    } catch (err: any) {
      if (err.code !== "in_use") return toast(err.message);
      const name = real.find((p) => p.panel_id === target)?.name ?? target;
      const [kind, secs] = String(err.message).split(":");
      if (await confirm({ title: t("preview.in_use.title", { panel: name }), body: t(`preview.in_use.${kind === "alert" ? "alert" : "tap"}`, { panel: name, s: secs ?? "" }), ok: t("preview.in_use.ok"), cancel: t("common.cancel") })) setShowing({ entry: e.id, stop: (await start(true)).stop });
    }
  };
  /** The panel picker, where there is more than one panel to pick. */
  const picker = real.length > 1 && (
    <select aria-label={t("assist.panel")} value={panel || real[0].panel_id} onChange={(ev) => setPanel((ev.target as HTMLSelectElement).value)}>
      {real.map((p) => <option value={p.panel_id}>{p.name}</option>)}
    </select>
  );
  return { real, show, showing, sure, picker, panel, setPanel };
}

export function AssistHistory({ board, panels, onClose }: { board: Board; panels: Panel[]; onClose: () => void }) {
  const { api, t, toast, confirm, hass } = useApp();
  const [entries, setEntries] = useState<AssistEntry[] | null>(null);
  const [trying, setTrying] = useState<AssistEntry | null>(null);
  const [keeping, setKeeping] = useState<string | null>(null);
  const { real, show, showing, sure, panel, setPanel } = useShowOnPanel(panels);
  const load = () => api.assistList?.().then(setEntries).catch((e) => toast(e.message));
  useEffect(() => void load(), []);
  const remove = async (e: AssistEntry) => {
    if (!(await confirm({ title: t("assist.delete_title"), body: t("assist.delete_body"), ok: t("assist.delete"), cancel: t("common.cancel"), danger: true }))) return;
    try { await api.assistDelete!(e.id); load(); } catch (err: any) { toast(err.message); }
  };
  const tryIt = async (e: AssistEntry) => { if (await sure(e, t("assist.try"))) setTrying(e); };
  return (
    <Dialog title={t("assist.title")} onClose={onClose} wide footer={<button class="btn text" onClick={onClose}>{t("link.close")}</button>}>
      {entries && !entries.length && <p class="muted">{t("assist.none")}</p>}
      {real.length > 1 && (
        <div class="fld">
          <label for="df-assist-panel">{t("assist.panel")}</label>
          <select id="df-assist-panel" value={panel || real[0].panel_id} onChange={(e) => setPanel((e.target as HTMLSelectElement).value)}>
            {real.map((p) => <option value={p.panel_id}>{p.name}</option>)}
          </select>
        </div>
      )}
      <ul class="plain assist-list">
        {(entries ?? []).map((e) => (
          <li>
            <Picture entry={e} />
            <div class="grow">
              <div>{formatTime(hass, e.time, { date: true })}{e.caught_up ? ` · ${t("assist.caught_up")}` : ""}</div>
              <span class={`chip ${e.errors ? "err" : e.warnings ? "warn" : "ok"}`}>{countsText(e, t)}</span>
            </div>
            <button class="btn text" onClick={() => tryIt(e)}>{t("assist.try")}</button>
            <button class="btn text" disabled={!real.length} onClick={() => show(e)}>{showing?.entry === e.id ? t("assist.showing") : t("assist.show")}</button>
            {api.claimReview && <button class="btn text" onClick={() => setKeeping(e.id)}>{t("assist.keep")}</button>}
            <button class="btn text" onClick={() => remove(e)}>{t("assist.delete")}</button>
          </li>
        ))}
      </ul>
      {keeping && <Claim source={{ entry_id: keeping }} onClose={() => setKeeping(null)} />}
      {trying && <TryEntry entry={trying} board={board} onClose={() => setTrying(null)} />}
    </Dialog>
  );
}
