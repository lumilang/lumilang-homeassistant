import { useEffect, useRef, useState } from "preact/hooks";
import type { Design, Fleet, Panel, PanelLook, PanelWake } from "../api/types";
import { useApp } from "../context";
import type { Hass } from "../hass";
import type { Key } from "../i18n";
import { Card } from "../settings/Settings";
import { ShareSheet } from "../store/ShareSheet";
import { useSharing } from "../store/sharing";
import { boardById, onGlass } from "../model/boards";
import { Icon } from "../ui/Icon";
import { useSubscription } from "../util";
import { ChangeDesign, screenName, shownLine, statusLine, useIssueTitle } from "./PanelRow";
import { useScreenEditor } from "./ScreenEdit";

/** A panel's page (HA-158): what it shows, live, and every setting of it. Brightness, rotation and the rest are the
 * device page's own entities, and name and room the device registry's: one value, written from either place. */
export function PanelPage({ panelId }: { panelId: string }) {
  const { api, t, hass, navigate, boards } = useApp();
  const [sharing, setSharing] = useState(false), shareOff = useSharing().off;
  const [fleet, setFleet] = useState<Fleet | null>(null);
  const [designs, setDesigns] = useState<Design[]>([]);
  const [change, setChange] = useState(false);
  useSubscription(() => api.subscribeFleet(setFleet), null, [api]);
  useSubscription(() => api.subscribeDesigns(setDesigns), null, [api]);
  const editor = useScreenEditor(fleet?.panels ?? []);
  const why = useIssueTitle();
  if (!fleet) return <div class="pad muted" aria-busy="true">{t("common.loading")}</div>;
  const p = fleet.panels.find((x) => x.panel_id === panelId);
  if (!p) return (
    <div class="pad">
      <p>{t("page.gone")}</p>
      <button class="btn" onClick={() => navigate("")}>{t("home.back")}</button>
    </div>
  );
  const design = designs.find((d) => d.id === p.design_id);
  const shows = p.file ? screenName(p.file) : design?.name;
  const room = p.area_id ? hass.areas?.[p.area_id]?.name : undefined;
  const edit = p.file && editor.canEdit(p.file) ? () => editor.edit(p.file!) : design ? () => navigate(`/design/${encodeURIComponent(design.id)}`) : undefined;
  return (
    <div class="pad settings">
      {editor.sheet}
      <h2 class="ptitle">{p.name}</h2>
      <section class="card scard" aria-label={t("page.shows")}>
        <div class="row">
          <span class={`dot ${p.status}`} aria-hidden="true" />
          <span>{statusLine(p, t, hass.locale?.language ?? hass.language, why)}</span>
          <span aria-hidden="true">·</span>
          <span class="grow">{shownLine(t, shows, room)}</span>
        </div>
        <Live panel={p} />
        <div class="row wrap">
          <button class="btn" onClick={() => setChange(true)}>{t("panel.change")}</button>
          {edit && <button class="btn out" onClick={edit}>{t("screen.edit")}</button>}
          {editor.canAsk(p.file) && <button class="btn out" onClick={() => editor.ask(p.file!)}><Icon name="robot-outline" />{t("ask_ai.open")}</button>}
          {api.sharePublish && shows && <button class="btn out" title={shareOff} aria-disabled={!!shareOff || undefined} onClick={() => setSharing(true)}><Icon name="share-variant" />{t("sharing.share")}</button>}
          <a class="btn text" href={`?mirror=${encodeURIComponent(p.panel_id)}`}>{t("panel.mirror")}</a>
        </div>
      </section>
      <Controls panel={p} />
      <Wake panel={p} />
      <Look panel={p} />
      {p.device_id && <Place panel={p} />}
      {p.device_id && <p><a class="btn text" href={`/config/devices/device/${p.device_id}`} target="_top">{t("panels.device")}</a></p>}
      {change && <ChangeDesign panel={p} designs={designs} onClose={() => setChange(false)} />}
      {sharing && <ShareSheet source={{ kind: "panel", id: p.panel_id }} board={p.display?.w && p.display.h ? onGlass(boardById(boards, p.board), p.display) : boardById(boards, p.board)} onClose={() => setSharing(false)} />}
    </div>
  );
}

/** The panel's own picture, as the dashboard card that mirrors it draws it (lumilang.js, loaded by Home Assistant). */
function Live({ panel }: { panel: Panel }) {
  const { hass } = useApp();
  const host = useRef<HTMLDivElement>(null);
  const card = useRef<(HTMLElement & { hass?: Hass; setConfig?: (c: object) => void }) | null>(null);
  useEffect(() => {
    if (!customElements.get("lumilang-card")) return;
    const el = document.createElement("lumilang-card") as NonNullable<typeof card.current>;
    el.setConfig!({ mirror: panel.panel_id, fit: true });
    el.hass = hass;
    card.current = el;
    host.current!.append(el);
    return () => { el.remove(); card.current = null; };
  }, [panel.panel_id]);
  useEffect(() => { if (card.current) card.current.hass = hass; }, [hass]);
  return <div class="live" ref={host} />;
}

/** The device's own controls, by entity; "Change…" above is the screen's, so its select is left to automations. */
function Controls({ panel }: { panel: Panel }) {
  const { hass, t, toast } = useApp();
  const mine = Object.values(hass.entities ?? {}).filter((e) => e.platform === "lumilang" && e.device_id === panel.device_id && e.translation_key !== "screen_select" && hass.states[e.entity_id]);
  if (!panel.device_id || !mine.length) return null;
  const call = async (domain: string, service: string, data: Record<string, unknown>) => {
    try {
      await hass.callService!(domain, service, data);
    } catch (e: any) {
      toast(t("common.error", { reason: e?.message ?? String(e) }));
    }
  };
  const groups: [Key, string[]][] = [["page.screen", ["rotation", "rotation_method", "page"]], ["page.light", ["brightness", "led"]], ["page.energy", ["screen_power", "dim_after", "off_after", "wake_on_presence"]], ["page.device", ["identify", "restart", "firmware", "revert_ai", "relay", "wake_source"]]];
  return (
    <>
      {groups.map(([head, keys]) => {
        const rows = keys.flatMap((k) => mine.filter((e) => e.translation_key === k));
        if (!rows.length) return null;
        return (
          <Card title={t(head)}>
            {rows.map((e) => <Control id={e.entity_id} call={call} />)}
          </Card>
        );
      })}
    </>
  );
}

function Control({ id, call }: { id: string; call: (domain: string, service: string, data: Record<string, unknown>) => void }) {
  const { hass, t } = useApp();
  const state = hass.states[id], domain = id.split(".")[0], a = state.attributes ?? {};
  const entity = hass.entities?.[id] as { name?: string | null } | undefined;
  const device = hass.devices?.[(hass.entities?.[id] as any)?.device_id ?? ""];
  const full: string = a.friendly_name ?? id, prefix = `${device?.name_by_user || device?.name || ""} `;
  const label = entity?.name || (full.startsWith(prefix) ? full.slice(prefix.length) : full);
  const off = state.state === "unavailable";
  const data = { entity_id: id };
  if (domain === "number" && a.mode === "box") return (
    <label class="row"><span class="grow">{label}</span><input class="inp" type="number" min={a.min} max={a.max} step={a.step} value={off ? "" : Number(state.state)} disabled={off} aria-label={label} onChange={(e) => call("number", "set_value", { ...data, value: Number((e.currentTarget as HTMLInputElement).value) })} /><output>{a.unit_of_measurement ?? ""}</output></label>
  );
  if (domain === "number") return (
    <label class="row"><span class="grow">{label}</span><input type="range" min={a.min} max={a.max} step={a.step} value={Number(state.state)} disabled={off} aria-label={label} onChange={(e) => call("number", "set_value", { ...data, value: Number((e.currentTarget as HTMLInputElement).value) })} /><output>{off ? "-" : `${state.state}${a.unit_of_measurement ?? ""}`}</output></label>
  );
  if (domain === "select") return (
    <label class="row"><span class="grow">{label}</span><select class="inp" aria-label={label} disabled={off} value={state.state} onChange={(e) => call("select", "select_option", { ...data, option: (e.currentTarget as HTMLSelectElement).value })}>
      {(a.options ?? []).map((o: string) => <option value={o} selected={o === state.state}>{hass.formatEntityState?.(state, o) ?? o}</option>)}
    </select></label>
  );
  if (domain === "button") return <div class="row"><span class="grow">{label}</span><button class="btn out" disabled={off} onClick={() => call("button", "press", data)} aria-label={label}>{t("page.press")}</button></div>;
  if (domain === "light" || domain === "switch") return <label class="row"><span class="grow">{label}</span><input type="checkbox" disabled={off} checked={state.state === "on"} onChange={(e) => call(domain, (e.currentTarget as HTMLInputElement).checked ? "turn_on" : "turn_off", data)} /></label>;
  if (domain === "update") return (
    <div class="row"><span class="grow">{label}: {a.installed_version ?? "-"}{state.state === "on" ? ` → ${a.latest_version}` : ""}</span>
      {state.state === "on" && <button class="btn" onClick={() => call("update", "install", data)}>{t("page.update")}</button>}</div>
  );
  return null;
}

/** The presence sensors that keep the screen lit (HA-131); nothing on a panel whose firmware cannot be told to. */
function Wake({ panel }: { panel: Panel }) {
  const { api, t, hass, toast } = useApp();
  const [wake, setWake] = useState<PanelWake | null>(null);
  useEffect(() => { api.panelWake?.(panel.panel_id).then(setWake).catch(() => {}); }, [panel.panel_id]);
  if (!wake?.supported) return null;
  const name = (id: string) => hass.states[id]?.attributes?.friendly_name ?? id;
  const seeing = Object.keys(hass.states).filter((id) => id.startsWith("binary_sensor.") && ["motion", "occupancy", "presence"].includes(hass.states[id].attributes?.device_class));
  const all = [...new Set([...seeing, ...wake.sensors])].sort((a, b) => name(a).localeCompare(name(b)));
  const toggle = (id: string) => setWake({ ...wake, sensors: wake.sensors.includes(id) ? wake.sensors.filter((x) => x !== id) : [...wake.sensors, id] });
  const save = async (e: Event) => {
    e.preventDefault();
    try {
      await api.setPanelWake!(panel.panel_id, wake.sensors, wake.delay);
      toast(t("settings.saved"));
    } catch (e: any) {
      toast(t("common.error", { reason: e?.message ?? String(e) }));
    }
  };
  return (
    <Card title={t("page.wake")} help={t("page.wake.help")}>
      <form onSubmit={save}>
        {!all.length && <p class="fine">{t("page.wake.none")}</p>}
        {all.map((id) => <label class="row" key={id}><input type="checkbox" checked={wake.sensors.includes(id)} onChange={() => toggle(id)} />{name(id)}</label>)}
        <div class="fld"><label>{t("page.wake.delay")}<input type="number" required min={0} max={60} step={0.5} value={wake.delay} aria-label={t("page.wake.delay")} onInput={(e) => setWake({ ...wake, delay: Number((e.currentTarget as HTMLInputElement).value) })} /></label></div>
        <button class="btn" type="submit">{t("settings.save")}</button>
      </form>
    </Card>
  );
}

/** The model and look screens are compiled for. */
function Look({ panel }: { panel: Panel }) {
  const { api, t, hass, toast } = useApp();
  const [look, setLook] = useState<PanelLook | null>(null);
  const [loc, setLoc] = useState<((key: string) => string) | null>(null);
  useEffect(() => { api.panelLook?.(panel.panel_id).then(setLook).catch(() => {}); }, [panel.panel_id]);
  useEffect(() => { hass.loadBackendTranslation?.("selector", "lumilang").then((f) => setLoc(() => f)).catch(() => {}); }, [hass.language]);
  if (!look) return null;
  const word = (selector: string, value: string) => loc?.(`component.lumilang.selector.${selector}.options.${value}`) || value;
  const set = (more: Partial<PanelLook>) => setLook({ ...look, ...more });
  const save = async (e: Event) => {
    e.preventDefault();
    try {
      await api.setPanelLook!(panel.panel_id, { model: look.model, theme: look.theme, look: look.look, seed: look.seed, optimise: look.optimise, ...(look.model === "custom" ? { glass: look.glass } : {}) });
      toast(t("settings.saved"));
    } catch (e: any) {
      toast(t("common.error", { reason: e?.message ?? String(e) }));
    }
  };
  const pick = (label: Key, value: string, options: [string, string][], change: (v: string) => void) => (
    <div class="fld"><label>{t(label)}<select aria-label={t(label)} value={value} onChange={(e) => change((e.currentTarget as HTMLSelectElement).value)}>
      {options.map(([v, name]) => <option value={v} selected={v === value}>{name}</option>)}
    </select></label></div>
  );
  const number = (label: Key, field: "w" | "h" | "dpi" | "nodes", min: number, max: number) => (
    <div class="fld"><label>{t(label)}<input type="number" required min={min} max={max} value={look.glass[field]} aria-label={t(label)} onInput={(e) => set({ glass: { ...look.glass, [field]: Number((e.currentTarget as HTMLInputElement).value) } })} /></label></div>
  );
  return (
    <Card title={t("page.look")} help={t("page.look.help", { w: look.glass.w, h: look.glass.h, dpi: look.glass.dpi })}>
      <form onSubmit={save}>
        {pick("page.model", look.model, look.models.map((m) => [m, word("board", m)]), (model) => set({ model }))}
        {look.model === "custom" && (
          <>
            {number("page.width", "w", 64, 4096)}
            {number("page.height", "h", 64, 4096)}
            {number("page.dpi", "dpi", 50, 600)}
            {pick("page.shape", look.glass.shape, look.shapes.map((s) => [s, word("shape", s)]), (shape) => set({ glass: { ...look.glass, shape } }))}
            {number("page.nodes", "nodes", 20, 1000)}
          </>
        )}
        {pick("page.theme", look.theme, look.themes.map((x) => [x.value, x.label ?? word("theme", x.value)]), (theme) => set({ theme }))}
        {pick("page.style", look.look, look.looks.map((x) => [x, word("look", x)]), (v) => set({ look: v }))}
        {look.theme === "seed" && <div class="fld"><label>{t("page.seed")}<input type="color" aria-label={t("page.seed")} value={look.seed ?? undefined} onInput={(e) => set({ seed: (e.currentTarget as HTMLInputElement).value })} /></label></div>}
        <label class="row"><input type="checkbox" checked={look.optimise} onChange={() => set({ optimise: !look.optimise })} />{t("page.optimise")}</label>
        <button class="btn" type="submit">{t("settings.save")}</button>
      </form>
    </Card>
  );
}

/** Name and room, as the device registry holds them. */
function Place({ panel }: { panel: Panel }) {
  const { hass, t, toast } = useApp();
  const device = hass.devices?.[panel.device_id!];
  const areas = Object.values(hass.areas ?? {}).sort((a, b) => a.name.localeCompare(b.name));
  const save = async (e: Event) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget as HTMLFormElement);
    try {
      await hass.callWS({ type: "config/device_registry/update", device_id: panel.device_id, name_by_user: (form.get("name") as string).trim() || null, area_id: (form.get("room") as string) || null });
      toast(t("settings.saved"));
    } catch (e: any) {
      toast(t("common.error", { reason: e?.message ?? String(e) }));
    }
  };
  return (
    <Card title={t("page.place")}>
      <form onSubmit={save}>
        <div class="fld"><label>{t("page.name")}<input name="name" aria-label={t("page.name")} key={device?.name_by_user ?? device?.name} defaultValue={device?.name_by_user ?? device?.name ?? panel.name} /></label></div>
        <div class="fld"><label>{t("page.room")}<select name="room" aria-label={t("page.room")}>
          <option value="">{t("page.no_room")}</option>
          {areas.map((a) => <option value={a.area_id} selected={a.area_id === (device?.area_id ?? panel.area_id)}>{a.name}</option>)}
        </select></label></div>
        <button class="btn" type="submit">{t("settings.save")}</button>
      </form>
    </Card>
  );
}
