import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import type { About, Account, Design, Fleet, FoundPanel, Panel } from "../api/types";
import { useApp } from "../context";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { useSubscription } from "../util";
import { InstallDialog } from "./InstallDialog";
import { useScreenEditor } from "./ScreenEdit";
import { ChangeDesign, PanelRow, ago, removable, when } from "./PanelRow";

/** Displays → Panels (docs/user-journeys.md §3): every panel the broker shows, added or not, and what to do about each. */
export function Panels({ focus }: { focus?: string }) {
  const { api, t, hass, toast, confirm, navigate } = useApp();
  const lang = hass.locale?.language ?? hass.language;
  const [fleet, setFleet] = useState<Fleet | null>(null);
  const [designs, setDesigns] = useState<Design[]>([]);
  const [adding, setAdding] = useState<FoundPanel | null>(null);
  const [change, setChange] = useState<Panel | null>(null);
  const [install, setInstall] = useState(false);
  const [about, setAbout] = useState<About | null>(null);
  const [account, setAccount] = useState<Account | null>(null);
  useEffect(() => { api.about().then(setAbout).catch(() => {}); }, [api]);
  useEffect(() => { api.account?.().then(setAccount).catch(() => {}); }, [api]);
  useSubscription(() => api.subscribeFleet(setFleet), null, [api]);
  useSubscription(() => api.subscribeDesigns(setDesigns), null, [api]);
  const editor = useScreenEditor(fleet?.panels ?? []);
  if (!fleet) return <div class="pad muted" aria-busy="true">{t("common.loading")}</div>;

  const waiting = pending(fleet.found);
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
  const remove = async (p: Panel) => {
    const body = [p.virtual ? t("panels.remove_body_virtual") : t("panels.remove_body"), !p.virtual && p.broker_restart_on_delete ? t("panels.remove_restart") : ""].filter(Boolean).join(" ");
    if (!(await confirm({ title: t("panels.remove_title", { name: p.name }), body, ok: t("panels.remove"), cancel: t("common.cancel"), danger: true }))) return;
    try {
      await api.removePanel(p.panel_id);
      toast(t("panels.removed", { name: p.name }));
    } catch (e: any) {
      toast(t("common.error", { reason: e?.message ?? String(e) }));
    }
  };
  const unlink = async () => {
    if (!(await confirm({ title: t("panels.unlink_title"), body: t("panels.unlink_body"), ok: t("panels.unlink"), cancel: t("common.cancel"), danger: true }))) return;
    try {
      await api.unlinkAccount?.();
      setAccount(null);
    } catch (e: any) {
      toast(t("common.error", { reason: e?.message ?? String(e) }));
    }
  };
  const nothing = fleet.panels.length === 0 && fleet.found.length === 0;

  return (
    <div class="pad">
      {editor.sheet}
      {nothing && (
        <div class="alert" style={{ marginBottom: 24, alignItems: "center" }}>
          <Icon name="information-outline" />
          <span class="grow">{t("panels.none")}</span>
          <button class="btn text" onClick={() => setInstall(true)}><Icon name="usb" />{t("home.install")}</button>
        </div>
      )}
      {(waiting.length > 0 || fleet.panels.length === 0) && (
        <>
          <h2 class="sect">{t("panels.waiting")}</h2>
          <div class="card plist" style={{ marginBottom: 32 }}>
            {waiting.length === 0 && <div class="empty-p">{t("panels.waiting_none")}</div>}
            {waiting.map((f) => <PendingRow f={f} onAdd={() => setAdding(f)} />)}
          </div>
        </>
      )}
      {fleet.panels.length > 0 && (
        <>
          <h2 class="sect">{t("panels.added")}</h2>
          <div class="card plist" style={{ marginBottom: 32 }}>
            {fleet.panels.map((p) => <PanelRow p={p} designs={designs} onChange={() => setChange(p)} onRemove={removable(p) ? () => remove(p) : undefined} onEdit={editor.canEdit(p.file) ? () => editor.edit(p.file!) : undefined} focus={p.panel_id === focus} />)}
          </div>
        </>
      )}
      {blocked.length > 0 && (
        <>
          <h2 class="sect">{t("panels.blocked")}</h2>
          <div class="card plist" style={{ marginBottom: 32 }}>
            {blocked.map((f) => <FoundRow f={f} />)}
          </div>
        </>
      )}
      {gone.length > 0 && (
        <>
          <div class="row" style={{ marginBottom: 12 }}>
            <h2 class="sect grow" style={{ margin: 0 }}>{t("panels.gone", { time: since })}</h2>
            <button class="btn text" onClick={() => forget(gone.map((f) => f.panel_id))}><Icon name="delete-outline" />{t("panels.forget_all", { n: gone.length })}</button>
          </div>
          <p class="fine" style={{ margin: "0 0 12px" }}>{t("panels.gone_fine")}</p>
          <div class="card plist" style={{ marginBottom: 32 }}>
            {gone.map((f) => (
              <FoundRow f={f}>
                <button class="btn text" onClick={() => forget([f.panel_id])} aria-label={t("panels.forget_name", { name: f.name || f.panel_id })}>{t("panels.forget")}</button>
              </FoundRow>
            ))}
          </div>
        </>
      )}
      <p class="fine row" style={{ gap: 8 }}>
        {since && <span>{t("panels.listening", { time: since })}</span>}
        {about && <span>{t("panels.about", { version: about.version })}{about.sha && ` · ${about.ref ?? ""} @ ${about.sha.slice(0, 7)}`}</span>}
        <button class="btn text" onClick={() => navigate("/diagnostics")}><Icon name="information-outline" />{t("panels.diagnostics")}</button>
      </p>
      {account && (
        <p class="fine row" style={{ gap: 8 }}>
          <Icon name="account" />
          <span>{account.state === "signed_out" ? t("panels.signed_out") : t("panels.signed_in", { name: account.name ?? "?" })}</span>
          <button class="btn text" onClick={unlink}>{t("panels.unlink")}</button>
        </p>
      )}
      {adding && <AddDialog f={adding} onClose={() => setAdding(null)} />}
      {change && <ChangeDesign panel={fleet.panels.find((p) => p.panel_id === change.panel_id) ?? change} designs={designs} onClose={() => setChange(null)} />}
      {install && <InstallDialog onClose={() => setInstall(false)} />}
    </div>
  );
}

/** The panels the broker shows that wait to be added (or are being added): Home and this page list the same ones. */
export const pending = (found: FoundPanel[]) => found.filter((f) => (f.state === "waiting" || f.state === "connecting") && f.heard);

/** A pending panel's row with its Add button (or "connecting"), as Home and this page show it. */
export function PendingRow({ f, onAdd }: { f: FoundPanel; onAdd: () => void }) {
  const { t } = useApp();
  return (
    <FoundRow f={f}>
      {f.state === "connecting" ? <span class="muted" aria-busy="true">{t("panels.connecting")}</span> : <button class="btn" onClick={onAdd} aria-label={t("panels.add_name", { name: f.name || f.panel_id })}>{t("panels.add")}</button>}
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
        {f.code && <span class="row">{t("panels.shows_code")}</span>}
        {f.reason && <span class="row">{t(`panels.reason.${f.reason}`)}</span>}
      </span>
      <span class="pacts">{children}</span>
    </div>
  );
}

export function AddDialog({ f, onClose }: { f: FoundPanel; onClose: () => void }) {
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
      await api.addPanel({ panel_id: f.panel_id, name: name.trim() || null, area_id: area, ...(f.code ? { code: digits } : {}), ...(f.both ? { connection } : {}) });
      toast(t("panels.added_toast", { name: name.trim() || label }));
      onClose();
    } catch (e: any) {
      setErr(e?.message ?? String(e));
      adding.current = false;
      setBusy(false);
    }
  };
  return (
    <Dialog title={t("panels.add_title", { name: label })} onClose={onClose} footer={<>
      <button class="btn text" onClick={onClose}>{t("common.cancel")}</button>
      <button class="btn" disabled={busy || !ready} onClick={add}>{t("panels.add")}</button>
    </>}>
      {f.code && (
        <div class="fld">
          <label for="df-a-code">{t("panels.code")}</label>
          <input id="df-a-code" value={code} inputMode="numeric" autocomplete="one-time-code" maxLength={7} autoFocus aria-describedby="df-a-code-hint" style={{ fontSize: 24, letterSpacing: "0.2em", height: 52 }} onInput={(e) => setCode((e.target as HTMLInputElement).value)} onKeyDown={(e) => e.key === "Enter" && add()} />
          <span id="df-a-code-hint" class="fine">{t("panels.code_hint")}</span>
        </div>
      )}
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
      {err && <div class="alert err" role="alert" style={{ marginTop: 12 }}><Icon name="alert-circle-outline" />{t("panels.add_failed", { reason: err })}</div>}
    </Dialog>
  );
}
