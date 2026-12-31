/* What the assistant drew (display-fleet HA-81): each render Home Assistant checked, with its error and warning counts,
 * opened in Try it (live values; a tap on a linked control acts as the person, R73) or shown on a panel (not kept). An entry with errors asks first.  @req HA-81 */
import { useEffect, useState } from "preact/hooks";
import type { AssistEntry, Board, Panel, TryNote, TryQuestion, TrySession, TryStatus } from "../api/types";
import { useApp, type Confirm } from "../context";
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

/** What a tap in Try it is about to do on the real home, as the server says (assist.py).  @req HA-174 */
export function askBody(q: TryQuestion, t: T): string {
  if (q.wide) {
    const where = [q.wide.all && t("assist.wide_all"), ...q.wide.where].filter(Boolean).join(", ");
    return [t("assist.ask_wide_body", { action: q.action }), where && t("assist.ask_wide_where", { where }),
      q.also?.length && t("assist.ask_also", { names: q.also.join(", ") })].filter(Boolean).join(" ");
  }
  return [q.opens ? t(`assist.real.${q.opens}`, { device: q.device }) : t("assist.ask_body", { device: q.device, action: q.action }),
    q.also?.length && t("assist.ask_also", { names: q.also.join(", ") })].filter(Boolean).join(" ");
}

/** The question of a tap that reaches what guards the home, on the page: true for yes. One question for an assistant's
 * version and for a design in the editor.  @req HA-174 */
export const askTap = (confirm: (q: Confirm) => Promise<boolean>, q: TryQuestion, t: T): Promise<boolean> =>
  confirm({ title: q.wide ? t("assist.ask_wide_title") : t("assist.ask_title", { device: q.device }), body: askBody(q, t), ok: t("assist.ask_ok"), cancel: t("common.cancel"), danger: true });

/** What an entry's Try it says (assist.py DocumentTry, R73/R74): its status for TryNotes, and a tap's outcome as a toast;
 * a tap on what opens the home asks here first and runs only on yes. */
export function useTryNotes(): [{ entry: string; status: TryStatus } | null, (id: string, note: TryNote, value: any, s: TrySession | null) => void] {
  const { t, toast, confirm } = useApp();
  const [status, setStatus] = useState<{ entry: string; status: TryStatus } | null>(null);
  const onNote = async (id: string, note: TryNote, value: any, s: TrySession | null) => {
    if (note === "status") return setStatus({ entry: id, status: value as TryStatus });
    if (note === "ran") return toast(t("assist.ran", { device: value.device, action: value.action }));
    if (note === "dead") return toast(t("assist.dead", { cause: value.why }));
    if (note === "ask" && s?.confirm && (await askTap(confirm, value, t))) {
      s.confirm(value.token).catch((e: Error) => toast(t("common.error", { reason: e.message })));
    }
  };
  return [status, onNote];
}

/** Beside the glass, always (R74): that the values are live and a tap acts, and every reason a part does not. */
/** @req HA-144 */
export function TryNotes({ status }: { status: TryStatus | null }) {
  const { t } = useApp();
  const dead = status?.controls.filter((c) => c.why) ?? [];
  const asks = status?.controls.filter((c) => c.asks && !c.why) ?? [];
  const samples = status?.unbound.some((u) => u.sample);
  return (
    <div class="cai-notes" aria-live="polite">
      <p class="muted cai-hint">{t(status && !status.controls.length ? "assist.live_note_show" : "assist.live_note")}</p>
      {!!status?.unbound.length && (
        <p class="cai-hint warn">{t(samples ? "assist.unbound_sample" : "assist.unbound", { keys: status.unbound.map((u) => u.key).join(", ") })}</p>
      )}
      {!!asks.length && <p class="muted cai-hint">{t("assist.asks", { devices: asks.map((c) => c.device ?? c.verb).join(", ") })}</p>}
      {!!dead.length && (
        <div class="cai-hint warn">
          <p>{t("assist.dead_list")}</p>
          <ul class="plain">{dead.map((c) => <li>{c.why}</li>)}</ul>
        </div>
      )}
    </div>
  );
}

function TryEntry({ entry, board, onClose }: { entry: AssistEntry; board: Board; onClose: () => void }) {
  const { t } = useApp();
  const px = naturalScale();
  const [status, onNote] = useTryNotes();
  return (
    <Dialog title={t("assist.try_title")} onClose={onClose} wide footer={<button class="btn text" onClick={onClose}>{t("link.close")}</button>}>
      <TryNotes status={status?.entry === entry.id ? status.status : null} />
      <Glass board={board} s={mmScale(board, px)} px={px} mode="try" light={isPaper(board) || entry.theme?.mode === "light"}>
        <PanelPreview key={entry.id} session={{ entry: entry.id }} board={board} onNote={(note, value, s) => onNote(entry.id, note, value, s)} />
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
