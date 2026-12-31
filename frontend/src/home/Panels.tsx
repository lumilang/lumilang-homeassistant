import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import type { About, Fleet, FoundPanel, Panel } from "../api/types";
import { useApp } from "../context";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { ago, when } from "./PanelRow";

/** Removing an added panel, asked first: its row under Designs → Panels offers it (`removable`). */
export function useRemovePanel() {
  const { api, t, toast, confirm } = useApp();
  return async (p: Panel) => {
    const body = [p.virtual ? t("panels.remove_body_virtual") : t("panels.remove_body"), !p.virtual && p.broker_restart_on_delete ? t("panels.remove_restart") : ""].filter(Boolean).join(" ");
    if (!(await confirm({ title: t("panels.remove_title", { name: p.name }), body, ok: t("panels.remove"), cancel: t("common.cancel"), danger: true }))) return;
    try {
      await api.removePanel(p.panel_id);
      toast(t("panels.removed", { name: p.name }));
    } catch (e: any) {
      toast(t("common.error", { reason: e?.message ?? String(e) }));
    }
  };
}

/** What the broker shows that is neither added nor waiting: panels that can't be added, with why, and panels not heard
 * since Home Assistant started, to forget. Under Designs → Panels. */
export function OtherPanels({ fleet }: { fleet: Fleet }) {
  const { api, t, hass, toast, confirm } = useApp();
  const lang = hass.locale?.language ?? hass.language;
  const blocked = fleet.found.filter((f) => f.state === "blocked" && f.heard);
  const gone = fleet.found.filter((f) => !f.heard);
  const since = fleet.listening_since ? when(fleet.listening_since, lang) : "";
  const forget = async (ids: string[]) => {
    if (ids.length > 1 && !(await confirm({ title: t("panels.forget_title", { n: ids.length }), body: t("panels.forget_body"), ok: t("panels.forget"), cancel: t("common.cancel"), danger: true }))) return;
    try {
      const done = await api.forgetPanels(ids);
      toast(t("panels.forgotten", { n: done.length }));
    } catch (e: any) {
      toast(t("common.error", { reason: e?.message ?? String(e) }));
    }
  };
  return (
    <>
      {blocked.length > 0 && (
        <>
          <h2 class="sect">{t("panels.blocked")}</h2>
          <div class="card plist">
            {blocked.map((f) => <FoundRow f={f} />)}
          </div>
        </>
      )}
      {gone.length > 0 && (
        <>
          <div class="row sect-head">
            <h2 class="sect grow" style={{ margin: 0 }}>{t("panels.gone", { time: since })}</h2>
            <button class="btn text" onClick={() => forget(gone.map((f) => f.panel_id))}><Icon name="delete-outline" />{t("panels.forget_all", { n: gone.length })}</button>
          </div>
          <p class="fine" style={{ margin: "0 0 12px" }}>{t("panels.gone_fine")}</p>
          <div class="card plist">
            {gone.map((f) => (
              <FoundRow f={f}>
                <button class="btn text" onClick={() => forget([f.panel_id])} aria-label={t("panels.forget_name", { name: f.name || f.panel_id })}>{t("panels.forget")}</button>
              </FoundRow>
            ))}
          </div>
        </>
      )}
    </>
  );
}

/** The foot of Designs: since when Home Assistant listens, the version that runs, and Diagnostics. */
export function PanelsFoot({ since }: { since?: string | null }) {
  const { api, t, hass, navigate } = useApp();
  const lang = hass.locale?.language ?? hass.language;
  const [about, setAbout] = useState<About | null>(null);
  useEffect(() => { api.about().then(setAbout).catch(() => {}); }, [api]);
  return (
    <p class="fine row foot">
      {since && <span>{t("panels.listening", { time: when(since, lang) })}</span>}
      {about && <span>{t("panels.about", { version: about.version })}{about.sha && ` · ${about.ref ?? ""} @ ${about.sha.slice(0, 7)}`}</span>}
      <button class="btn text" onClick={() => navigate("/diagnostics")}><Icon name="information-outline" />{t("panels.diagnostics")}</button>
    </p>
  );
}

/** The panels that wait to be added (or are being added): listed with the added ones. An added one that waits for its
 * code says so on its own row; one without a row (its entry is disabled or did not load) is listed here. */
export const pending = (found: FoundPanel[], panels: Panel[]) => found.filter((f) => (f.state === "waiting" || f.state === "connecting") && f.heard && !(f.again && panels.some((p) => p.panel_id === f.panel_id)));

/** The code form of an added panel that lost its login and shows a code: its own row offers it. */
export const pairsAgain = (found: FoundPanel[], panel_id: string) => found.find((f) => f.again && f.panel_id === panel_id);

/** A pending panel's row with its Add button (or "connecting"), as Displays shows it. */
export function PendingRow({ f, onAdd }: { f: FoundPanel; onAdd: () => void }) {
  const { t } = useApp();
  return (
    <FoundRow f={f}>
      {f.state === "connecting" ? <span class="muted" aria-busy="true">{t("panels.connecting")}</span> : <button class="btn" onClick={onAdd} aria-label={t(f.again ? "panels.again_name" : "panels.add_name", { name: f.name || f.panel_id })}>{t(f.again ? "panels.again_code" : "panels.add")}</button>}
    </FoundRow>
  );
}

function FoundRow({ f, children }: { f: FoundPanel; children?: ComponentChildren }) {
  const { t, hass } = useApp();
  const lang = hass.locale?.language ?? hass.language;
  const facts = [
    f.board,
    f.fw && t("panels.fw", { fw: f.fw }),
    f.broker && t("panels.on_broker", { broker: f.broker }),
    f.last_seen ? t("panels.heard", { when: ago(f.last_seen, t, lang) }) : t("panels.never_heard"),
  ].filter(Boolean);
  return (
    <div class="prow2">
      <span class="pico"><Icon name={f.state === "blocked" ? "alert-circle-outline" : "tablet-dashboard"} /></span>
      <span class="pmeta">
        <b>{f.name || f.panel_id}{f.ignored && <span class="chip" style={{ marginLeft: 8 }}>{t("panels.ignored")}</span>}</b>
        <span class="row">{facts.join(" · ")}</span>
        {f.code && <span class="row">{t(f.again ? "panels.again" : "panels.shows_code")}</span>}
        {f.reason && <span class="row">{t(`panels.reason.${f.reason}`)}</span>}
      </span>
      <span class="pacts">{children}</span>
    </div>
  );
}

/** An id made of a panel's key names it to nobody. */
const KEY_ID = /^[0-9a-f]{32}$/;

/** The code form of a waiting panel. "Add a panel" (AddPanel.tsx) shows it as a step: Back in place of Cancel, `onDone`
 * in place of the toast. */
export function AddDialog({ f, onClose, onBack, onDone, note }: { f: FoundPanel; onClose: () => void; onBack?: () => void; onDone?: (name: string) => void; note?: ComponentChildren }) {
  const { t, api, hass, toast } = useApp();
  const areas = Object.values(hass.areas ?? {}).sort((a, b) => a.name.localeCompare(b.name));
  const [name, setName] = useState(f.name ?? "");
  const [area, setArea] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [connection, setConnection] = useState<"https" | "http">("https");
  const digits = code.replace(/\s/g, "");
  const ready = !f.code || /^[0-9]{6}$/.test(digits);
  const [busy, setBusy] = useState(false);
  const adding = useRef(false); // at once, where `busy` waits for the next draw: a second Enter sends nothing
  const [err, setErr] = useState<string | null>(null);
  const label = f.name || f.panel_id;
  const add = async () => {
    if (adding.current || !ready) return;
    adding.current = true;
    setBusy(true);
    setErr(null);
    try {
      await api.addPanel({ panel_id: f.panel_id, ...(f.again ? {} : { name: name.trim() || null, area_id: area }), ...(f.code ? { code: digits } : {}), ...(f.both ? { connection } : {}) });
      if (onDone) return onDone(name.trim() || label);
      toast(f.again ? t("panels.again_toast", { name: label }) : t("panels.added_toast", { name: name.trim() || label }));
      onClose();
    } catch (e: any) {
      setErr(e?.message ?? String(e));
      adding.current = false;
      setBusy(false);
    }
  };
  return (
    <Dialog title={f.name || !KEY_ID.test(f.panel_id) ? t(f.again ? "panels.again_title" : "panels.add_title", { name: label }) : t("guide.open")} onClose={onClose} footer={<>
      <button class="btn text" onClick={onBack ?? onClose}>{t(onBack ? "guide.back" : "common.cancel")}</button>
    <Dialog title={t(f.again ? "panels.again_title" : "panels.add_title", { name: label })} onClose={onClose} footer={<>
      <button class="btn text" onClick={onClose}>{t("common.cancel")}</button>
      <button class="btn" disabled={busy || !ready} onClick={add}>{t(f.again ? "panels.again_pair" : "panels.add")}</button>
    </>}>
      {f.code && (
        <div class="fld">
          <label for="df-a-code">{t("panels.code")}</label>
          <input id="df-a-code" value={code} inputMode="numeric" autocomplete="one-time-code" maxLength={7} autoFocus aria-describedby="df-a-code-hint" style={{ fontSize: 24, letterSpacing: "0.2em", height: 52 }} onInput={(e) => setCode((e.target as HTMLInputElement).value)} onKeyDown={(e) => e.key === "Enter" && add()} />
          <span id="df-a-code-hint" class="fine">{t("panels.code_hint")}</span>
        </div>
      )}
      {note && <p class="fine" style={{ margin: "0 0 12px" }}>{note}</p>}
      {f.both && (
        <div class="fld">
          <label for="df-a-connection">{t("panels.connection")}</label>
          <select id="df-a-connection" value={connection} aria-describedby="df-a-connection-hint" onChange={(e) => setConnection((e.target as HTMLSelectElement).value as "https" | "http")}>
            <option value="https">{t("panels.connection_https")}</option>
            <option value="http">{t("panels.connection_http")}</option>
          </select>
          <span id="df-a-connection-hint" class="fine">{t("panels.connection_hint")}</span>
        </div>
      )}
      {f.again ? <p class="fine" style={{ margin: "4px 0 0" }}>{t(f.disabled ? "panels.again_disabled" : "panels.again_fine")}</p> : <>
        <div class="row" style={{ gap: 16, flexWrap: "wrap" }}>
          <div class="fld grow" style={{ minWidth: 180 }}>
            <label for="df-a-name">{t("panels.name")}</label>
            <input id="df-a-name" value={name} placeholder={area && hass.areas?.[area] ? t("panels.default_name", { room: hass.areas[area].name }) : f.panel_id} onInput={(e) => setName((e.target as HTMLInputElement).value)} onKeyDown={(e) => e.key === "Enter" && add()} />
          </div>
          <div class="fld grow" style={{ minWidth: 180 }}>
            <label for="df-a-room">{t("panels.room")}</label>
            <select id="df-a-room" value={area ?? ""} onChange={(e) => setArea((e.target as HTMLSelectElement).value || null)}>
              <option value="">{t("board.room_none")}</option>
              {areas.map((a) => <option value={a.area_id}>{a.name}</option>)}
            </select>
          </div>
        </div>
        <p class="fine" style={{ margin: "4px 0 0" }}>{t("panels.name_hint")} {area && hass.areas?.[area] ? t("panels.add_fine_named", { room: hass.areas[area].name }) : t("panels.add_fine")}</p>
      </>}
      {err && <div class="alert err" role="alert" style={{ marginTop: 12 }}><Icon name="alert-circle-outline" />{f.again ? err : t("panels.add_failed", { reason: err })}</div>}
    </Dialog>
  );
}
