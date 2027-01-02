import { FileThumb } from "./ScreenCards";
import { useEffect, useState } from "preact/hooks";
import { NoReport, type Design, type Panel, type ScreenFile, type Tile } from "../api/types";
import { useApp } from "../context";
import type { Key, T } from "../i18n";
import { PROPOSED } from "../setup/model";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { thumbScale } from "../editor/Glass";
import { devicesOf } from "../model/drawing";
import { boardById, boardOfPanel } from "../model/boards";
import { localCompile } from "../model/layout";
import { reachable } from "../model/panels";
import { RenderedThumb } from "../setup/draw";

/** "just now", "12 min ago", "at 14:02", or a date: when something was last heard. */
export function ago(iso: string, t: T, lang?: string, now = Date.now()): string {
  const d = new Date(iso);
  const min = Math.floor((now - d.getTime()) / 60000);
  if (min < 1) return t("time.now");
  if (min < 60) return t("time.min", { n: min });
  return t("time.at", { time: when(iso, lang, now) });
}

/** A time today, else a date. */
export function when(iso: string, lang?: string, now = Date.now()): string {
  const d = new Date(iso);
  return d.toDateString() === new Date(now).toDateString()
    ? d.toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString(lang, { day: "numeric", month: "short" });
}

/**
 * A panel's status in words. Offline says when the panel was last heard (its own last message), not when Home
 * Assistant last changed the state: after a restart that is HA's start, which it then says. Needs attention says why:
 * the open repair's title (`why`), else where to look.
 */
export function statusLine(p: Panel, t: T, lang?: string, why?: (a: NonNullable<Panel["attention"]>[number]) => string): string {
  if (p.status === "online") return t("panel.status.online");
  if (p.status === "attention") {
    const reasons = (p.attention ?? []).map((a) => why?.(a) ?? "").filter(Boolean);
    return reasons.length ? t("panel.status.attention_why", { why: reasons.join("; ") }) : t("panel.status.attention");
  }
  if (p.status === "unknown") return p.last_seen ? t("panel.status.quiet", { since: when(p.last_seen, lang) }) : t("panel.status.unknown");
  if (p.last_seen) return t("panel.status.offline", { since: when(p.last_seen, lang) });
  if (!p.since) return t("panel.status.offline_nosince");
  return t("panel.status.offline_start", { since: when(p.since, lang) });
}

/** A repair's own title, as Home Assistant's Repairs shows it in the person's language; "" until it has loaded. */
export function useIssueTitle(): (a: NonNullable<Panel["attention"]>[number]) => string {
  const { hass } = useApp();
  const lang = hass.locale?.language ?? hass.language;
  const [loc, setLoc] = useState<{ f: (key: string, vars?: Record<string, unknown>) => string } | null>(null);
  useEffect(() => {
    let on = true;
    hass.loadBackendTranslation?.("issues", "lumilang").then((f) => on && setLoc({ f })).catch(() => {});
    return () => { on = false; };
  }, [lang]);
  return (a) => (a.key && loc ? loc.f(`component.lumilang.issues.${a.key}.title`, a.placeholders ?? {}) : "") || "";
}

/** What a panel shows, in a few words: its design, the devices of its room, or that nothing is chosen yet (a panel with
 * neither shows a line asking for a room, never "its room"). */
export const shownLine = (t: T, design: string | undefined, room: string | undefined): string =>
  design ? t("panel.shows", { design }) : room ? t("panel.shows_room_named", { room }) : t("panel.shows_none");

/** One added panel: status, what it shows, and its actions (Home and the Panels page). `onCode`: it lost its login and
 * shows a code, so its row says that, and its live view would show nothing. */
export function PanelRow({ p, designs, onChange, onCode, onRemove, onConnect, onEdit }: { p: Panel; designs: Design[]; onChange: () => void; onCode?: () => void; onRemove?: () => void; onConnect?: () => void; onEdit?: () => void }) {
  const { t, hass, api, toast, navigate } = useApp();
  const lang = hass.locale?.language ?? hass.language;
  const [keeping, setKeeping] = useState(false);
  const keep = async () => {
    setKeeping(true);
    try {
      await api.keepScreen!(p.panel_id, p.unconfirmed!);
    } catch (e: any) {
      toast(t("common.error", { reason: e?.message ?? String(e) }));
    }
    setKeeping(false);
  };
  const design = p.file ? screenName(p.file) : designs.find((d) => d.id === p.design_id)?.name;
  const why = useIssueTitle();
  const room = p.area_id ? hass.areas?.[p.area_id]?.name : undefined;
  return (
    <div class="prow2">
      <span class="pico"><Icon name="tablet-dashboard" /></span>
      <span class="pmeta">
        <button class="plink" onClick={() => navigate(`/panels/${encodeURIComponent(p.panel_id)}`)}><b>{p.name}</b></button>
        <span class="row">
          <span class={`dot ${p.status}`} aria-hidden="true" />
          {onCode ? <span role="status">{t("panels.again")}</span> : <>
            <span>{statusLine(p, t, lang, why)}</span>
            <span aria-hidden="true">·</span>
            <span>{shownLine(t, design, room)}</span>
          </>}
        </span>
        {p.unconfirmed && <span class="row warn" role="status">{t("panel.unconfirmed")}</span>}
        {!!p.connect?.waiting && <span class="row warn" role="status">{t("connect.waiting", { n: p.connect.waiting })}</span>}
        {!!p.connect?.idle && <span class="row warn" role="status">{t("connect.idle", { n: p.connect.idle })}</span>}
      </span>
      <span class="pacts">
        {onCode && <button class="btn" onClick={onCode} aria-label={t("panels.again_name", { name: p.name })}>{t("panels.again_code")}</button>}
        {p.status === "attention" && <a class="btn text" href="/config/repairs" target="_top">{t("panel.repairs")}</a>}
        {p.unconfirmed && api.keepScreen && <button class="btn" disabled={keeping} onClick={keep}>{t("panel.keep_screen")}</button>}
        {onConnect && p.connect && <button class={`btn ${p.connect.waiting || p.connect.idle ? "" : "text"}`} onClick={onConnect}>{t("connect.open")}</button>}
        {onEdit && <button class="btn text" onClick={onEdit}>{t("screen.edit")}</button>}
        <button class="btn text" onClick={onChange}>{t("panel.change")}</button>
        {!onCode && <a class="btn text" href={`?mirror=${encodeURIComponent(p.panel_id)}`}>{t("panel.mirror")}</a>}
        {p.device_id && <a class="btn text" href={`/config/devices/device/${p.device_id}`} target="_top">{t("panels.device")}</a>}
        {onRemove && <button class="btn danger" onClick={onRemove} aria-label={t("panels.remove_name", { name: p.name })}>{t("panels.remove")}</button>}
      </span>
    </div>
  );
}

/** A screen file's name as a person reads it: without its folder's endings. */
export const screenName = (file: string) => file.replace(/\.(lumi\.json|lumi\.xml|yaml)$/, "");

const FROM = { assistant: "panel.pick_kept", store: "panel.pick_store", file: "panel.pick_file" } as const;

/** A panel may be removed while it isn't online; a browser's (virtual) panel always may (seen.py `removal_refusal`). */
export const removable = (p: Panel) => Boolean(p.virtual) || p.status !== "online";

/** What a design holds, in words: its first few tiles by name (an entity's own name, a widget's kind; of a drawing, what it
 * reads) and, where it has several, its `pages` on the panel. */
export function contents(d: Design, t: T, hass: { states: Record<string, { attributes?: { friendly_name?: string } }> }, pages = d.pages.length): string {
  const tiles = d.pages.flatMap((p) => p.tiles);
  if (!tiles.length) return t("panel.pick_empty");
  const widget = (k?: string) => k && (PROPOSED as readonly string[]).includes(k);
  const called = (id: string) => hass.states[id]?.attributes?.friendly_name ?? id;
  const read = (x: Tile) => devicesOf(x, hass.states).map((v) => called(v.entity)).join(", ");
  const name = (x: Tile) => x.name || (x.entity ? called(x.entity) : x.tile === "lumilang" && read(x) ? read(x) : widget(x.tile) ? t(`setup.tile.${x.tile}` as Key) : x.tile === "lumilang" ? t("drawing.name") : x.tile ?? "?");
  const shown = tiles.slice(0, 3).map(name).join(", ");
  const more = tiles.length - 3;
  return t(pages > 1 ? "panel.pick_holds_pages" : "panel.pick_holds", { list: more > 0 ? t("panel.pick_more", { list: shown, n: more }) : shown, pages });
}

/**
 * Which design a panel shows: its room's devices, one of the designs (each with its picture on this panel's glass and
 * what it holds), a screen file (one kept from an assistant), or (`onPick`) devices the user picks for it in a new one.
 * The dialog waits for the panel's own report and stays open with the reason where the panel did not take it.
 */
/** `onConnect`: open a screen file's Connect sheet (HA-145), also for one that no panel shows now. */
export function ChangeDesign({ panel, designs, onClose, onPick, onConnect }: { panel: Panel; designs: Design[]; onClose: () => void; onPick?: () => void; onConnect?: (file: string) => void }) {
  const { t, api, toast, hass, boards } = useApp();
  const title = t("panel.pick_title", { panel: panel.name });
  const [files, setFiles] = useState<ScreenFile[]>([]);
  const [pages, setPages] = useState<Record<string, number>>({}); // as Home Assistant lays each out on this panel
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [room, setRoom] = useState(panel.area_id ?? "");
  useEffect(() => { api.listScreens?.().then(setFiles).catch(() => {}); }, []);
  const areas = Object.values(hass.areas ?? {}).sort((a, b) => a.name.localeCompare(b.name));
  const roomName = panel.area_id ? hass.areas?.[panel.area_id]?.name : undefined;
  // The glass it draws on, else its board: a browser panel's stored size, a turned or overridden one.
  const board = boardById(boards, panel.display?.w && panel.display.h ? boardOfPanel(panel, boards) : panel.board);
  // Only a panel that is on can answer: one that is off gets the screen when it is back, without a wait that ends in "not confirmed".
  const wait = panel.status === "online";
  // A browser panel that is open nowhere has nobody to look at it: the dialog says so, offers to open it and stays.
  const closed = !!panel.virtual && !reachable(panel);
  const show = async (id: string, put: () => Promise<unknown>) => {
    if (busy !== null) return;
    setBusy(id);
    setErr(null);
    try {
      await put();
      if (closed) setBusy(null);
      else onClose();
    } catch (e: any) {
      if (e instanceof NoReport) {
        toast(t("panel.pick_no_report", { panel: panel.name }));
        onClose();
      } else {
        setErr(e?.message ?? String(e));
        setBusy(null);
      }
    }
  };
  /** The room's devices; a panel without a room gets the one picked here first, on its device in Home Assistant. */
  const showRoom = () => show("", async () => {
    if (!panel.area_id && room && panel.device_id) await hass.callWS({ type: "config/device_registry/update", device_id: panel.device_id, area_id: room });
    return api.unassign([panel.panel_id], wait);
  });
  const design = panel.file ? null : panel.design_id ?? "";
  const mark = (on: boolean, id: string) => <Icon name={busy === id ? "clock-outline" : on ? "check-circle" : "tablet-dashboard"} />;
  return (
    <Dialog title={title} onClose={onClose}>
      <p class="muted" style={{ marginTop: 0 }}>{t("panel.pick_body", { panel: panel.name })}</p>
      {closed && (
        <div class="alert warn" role="status" style={{ marginBottom: 12, alignItems: "center" }}>
          <Icon name="alert-circle-outline" />
          <span class="grow">{t("panel.pick_closed", { panel: panel.name })}</span>
          <a class="btn text" href={`?panel=${encodeURIComponent(panel.panel_id)}`} target="_blank" rel="noreferrer">{t("panel.open")}</a>
        </div>
      )}
      {err && <div class="alert err" role="alert" style={{ marginBottom: 12 }}><Icon name="alert-circle-outline" /><span class="grow">{t("panel.pick_failed", { panel: panel.name, reason: err })}</span></div>}
      <div class="findings" role="listbox" aria-label={title} aria-busy={busy !== null}>
        {roomName || !panel.device_id ? (
          <button class="finding" role="option" aria-selected={design === ""} onClick={showRoom}>
            {mark(design === "", "")}
            <span><span>{roomName ? t("panel.pick_room_named", { room: roomName }) : t("panel.pick_room")}</span>
              <small class="fine" style={{ display: "block" }}>{t("panel.pick_room_hint")}</small></span>
          </button>
        ) : (
          <div class="finding" role="option" aria-selected={design === ""}>
            {mark(design === "", "")}
            <span class="grow">
              <span>{t("panel.pick_room")}</span>
              <small class="fine" style={{ display: "block" }}>{t("panel.pick_room_none", { panel: panel.name })}</small>
              <span class="row" style={{ gap: 8, marginTop: 6 }}>
                <select aria-label={t("panels.room")} value={room} onChange={(e) => setRoom((e.target as HTMLSelectElement).value)}>
                  <option value="">{t("board.room_none")}</option>
                  {areas.map((a) => <option value={a.area_id}>{a.name}</option>)}
                </select>
                <button class="btn" disabled={!room || busy !== null} onClick={showRoom}>{t("panel.pick_room_show")}</button>
              </span>
            </span>
          </div>
        )}
        {designs.map((d) => (
          <button class="finding" role="option" aria-selected={design === d.id} onClick={() => show(d.id, () => api.assign(d.id, [panel.panel_id], wait))}>
            {mark(design === d.id, d.id)}
            <span class="grow"><span>{d.name}</span><small class="fine" style={{ display: "block" }}>{contents(d, t, hass, pages[d.id] ?? (board && localCompile(d, board, hass).pages))}</small></span>
            {board && <span class="pthumb" aria-hidden="true"><RenderedThumb api={api} board={board} design={d} hass={hass} px={thumbScale(board, 96)} onPages={(n) => setPages((p) => (p[d.id] === n ? p : { ...p, [d.id]: n }))} /></span>}
          </button>
        ))}
        {files.map(({ file, origin, code }) => {
          const row = (
            <button class="finding" role="option" aria-selected={panel.file === file} onClick={() => show(`file:${file}`, () => api.assignScreen!(file, [panel.panel_id], wait))}>
              {mark(panel.file === file, `file:${file}`)}
              <span class="grow"><span>{screenName(file)}</span><small class="fine" style={{ display: "block" }}>{t(FROM[origin])}</small>{code && <small class="fine" style={{ display: "block" }}>{t("screen.has_code")}</small>}</span>
              {board && <span class="pthumb" aria-hidden="true"><FileThumb file={file} board={board} size={96} /></span>}
            </button>
          );
          // A store design is mapped again on its own sheet (Re-map devices); any other file can be connected here.
          return onConnect && origin !== "store" ? (
            <div class="row" style={{ gap: 8 }}>{row}
              <button class="btn text" aria-label={t("connect.open_file", { name: screenName(file) })} disabled={busy !== null} onClick={() => onConnect(file)}>{t("connect.open")}</button>
            </div>
          ) : row;
        })}
        {onPick && (
          <button class="finding" role="option" aria-selected={false} onClick={onPick}>
            <Icon name="plus" />
            <span><span>{t("panel.pick_devices")}</span><small class="fine" style={{ display: "block" }}>{roomName ? t("panel.pick_devices_hint_named", { room: roomName }) : t("panel.pick_devices_hint")}</small></span>
          </button>
        )}
      </div>
    </Dialog>
  );
}

/** Which panels show a screen file, from its card on Home. */
export function ShowFileOnPanels({ file, panels, onPanels, onClose }: { file: string; panels: Panel[]; onPanels: (p: Panel[]) => void; onClose: () => void }) {
  const { t, api, toast, hass } = useApp();
  const lang = hass.locale?.language ?? hass.language;
  const title = t("design.show_on_title", { name: screenName(file) });
  return (
    <Dialog title={title} onClose={onClose} footer={<button class="btn" onClick={onClose}>{t("common.close")}</button>}>
      <div class="findings" role="listbox" aria-label={title} aria-multiselectable="true">
        {panels.map((p) => (
          <button class="finding" role="option" aria-selected={p.file === file} onClick={async () => {
            try {
              if (p.file === file) await api.unassign([p.panel_id]);
              else onPanels(await api.assignScreen!(file, [p.panel_id]));
              onPanels(await api.listPanels());
            } catch (e: any) {
              toast(t("common.error", { reason: e?.message ?? String(e) }));
            }
          }}>
            <Icon name={p.file === file ? "check-circle" : "tablet-dashboard"} />
            <span><span>{p.name}</span><small class="fine" style={{ display: "block" }}>{statusLine(p, t, lang)}</small></span>
          </button>
        ))}
      </div>
    </Dialog>
  );
}

/** Which panels show a design, from its card on Home: tap a panel to put the design on it, or take it off again. */
export function ShowOnPanels({ design, panels, onClose }: { design: Design; panels: Panel[]; onClose: () => void }) {
  const { t, api, toast, hass } = useApp();
  const lang = hass.locale?.language ?? hass.language;
  const title = t("design.show_on_title", { name: design.name });
  return (
    <Dialog title={title} onClose={onClose} footer={<button class="btn" onClick={onClose}>{t("common.close")}</button>}>
      <div class="findings" role="listbox" aria-label={title} aria-multiselectable="true">
        {panels.map((p) => {
          const on = p.design_id === design.id;
          return (
            <button class="finding" role="option" aria-selected={on} onClick={async () => {
              try {
                if (on) await api.unassign([p.panel_id]);
                else await api.assign(design.id, [p.panel_id]);
              } catch (e: any) {
                toast(t("common.error", { reason: e?.message ?? String(e) }));
              }
            }}>
              <Icon name={on ? "check-circle" : "tablet-dashboard"} />
              <span><span>{p.name}</span><small class="fine" style={{ display: "block" }}>{statusLine(p, t, lang)}</small></span>
            </button>
          );
        })}
      </div>
    </Dialog>
  );
}
