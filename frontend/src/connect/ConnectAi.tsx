/* "Connect your own AI (MCP server)" (HA-80, HA-81, HA-105): the Displays app's own page for designing with an
 * assistant over MCP. Until the assistant has drawn anything: the MCP server address, which is the same in every
 * installation, above three steps (sign in and connect; add the address to the assistant; what to ask) beside the
 * panel's renderer playing a game, over a line that says where the connection is. The first picture Home Assistant checks replaces the game; from then on the
 * page is split: every version the assistant drew on the left, newest first, and the selected one live on the glass on
 * the right. */
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { AssistEntry, Board, LinkStatus, Panel } from "../api/types";
import { useApp } from "../context";
import { screenName } from "../home/PanelRow";
import { formatTime } from "../hass";
import { Claim } from "../editor/Claim";
import { ShareSheet } from "../store/ShareSheet";
import { useSharing } from "../store/sharing";
import { DocEditor } from "./DocEditor";
import { countsText, Picture, TryNotes, useShowOnPanel } from "../editor/AssistHistory";
import { TryBar, TrySay, useTryControl } from "../editor/tryControl";
import { Glass } from "../editor/Glass";
import { AiHandoffPick } from "../editor/AiHandoff";
import { LinkPanel, McpAddress, type Choice, type MadeLink } from "../editor/LinkSheet";
import { Examples, Lead, Setup } from "./GettingStarted";
import { PanelPreview, type LocalSession } from "../editor/PanelPreview";
import { isPaper, mmScale, naturalScale, paperLook } from "../editor/paper";
import { boardById, customBoard, customId, productBoards, recommended, type Glass as GlassSize } from "../model/boards";
import { Icon } from "../ui/Icon";
import { Menu, type MenuItem } from "../ui/Menu";
import { scarfHareSession } from "./scarfHare";

/** How often an older integration's list (no `subscribeAssist`) and the link's connection are asked again. */
const POLL_MS = 4000;

/** A size the cloud drew that is no catalogue board, as it names it ("1024x600@170", "-round", "-i1"; no dpi: 160). */
const SIZE = /^([1-9]\d{0,4})x([1-9]\d{0,4})(?:@([1-9]\d{0,3}))?(-round)?(?:-(rgb565|i1|l8))?$/;
export function sizeGlass(named: string): GlassSize | null {
  const m = SIZE.exec(named);
  if (!m) return null;
  return { w: +m[1], h: +m[2], dpi: m[3] ? +m[3] : 160, ...(m[4] ? { shape: "round" as const } : {}), ...(m[5] && m[5] !== "rgb565" ? { color: m[5] } : {}) };
}

/** The board an entry was drawn for: the catalogue id the cloud names it by (`nm-epd-420`), the first board of its
 * size where it sent `WxH`, any other size as a glass of its own (the user's screen is always right); else the one the
 * page waits on. */
export function boardOf(entry: Pick<AssistEntry, "board"> | null, boards: Board[], fallback: Board): Board {
  const named = entry?.board;
  if (!named) return fallback;
  // Home Assistant names the glass it was drawn on, density included ("1280x720@294"): a catalogue board with that glass
  // keeps its name, any other is drawn as a glass of its own at exactly that size and density (R73).
  const found = boards.find((b) => b.id === named) ?? boards.find((b) => `${b.w}x${b.h}` === named)
    ?? boards.find((b) => b.touch !== false && (b.color ?? "rgb565") === "rgb565" && `${b.w}x${b.h}@${b.dpi}${b.shape === "round" ? "-round" : ""}` === named);
  if (found) return found;
  const g = sizeGlass(named);
  return g ? customBoard(customId(g), g) : fallback;
}

/** Where the connection is: nothing connected, something connected that has not been used, or an assistant using it. */
export type Phase = "start" | "connect" | "connected";
export const phaseOf = (s: LinkStatus | null, now = Date.now() / 1000): Phase => {
  const open = (s?.assistants ?? []).filter((a) => a.expires_at === null || a.expires_at > now);
  return !open.length ? "start" : open.some((a) => a.first_seen) ? "connected" : "connect";
};

/** The entries as they change, and how many older ones the history's caps dropped: pushed where the integration can,
 * else asked every POLL_MS; a failure is said, not swallowed. */
function useEntries(): [AssistEntry[] | null, string | null, number] {
  const { api } = useApp();
  const [entries, setEntries] = useState<AssistEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dropped, setDropped] = useState(0);
  useEffect(() => {
    let on = true, stop: (() => void) | null = null, id = 0;
    const got = (e: AssistEntry[], gone = 0) => { if (on) { setEntries(e); setDropped(gone); setError(null); } };
    const fail = (e: unknown) => { if (on) setError(e instanceof Error ? e.message : String(e)); };
    if (api.subscribeAssist) api.subscribeAssist(got).then((u) => (on ? (stop = u) : u()), fail);
    else if (api.assistList) {
      const ask = () => api.assistList!().then((e) => got(e), fail);
      ask();
      id = setInterval(ask, POLL_MS) as unknown as number;
    } else setEntries([]);
    return () => { on = false; stop?.(); clearInterval(id); };
  }, [api]);
  return [entries, error, dropped];
}

/** The connection's status, read again every POLL_MS while `watch`: the page learns that the assistant connected. */
function useLinkStatus(watch: boolean): [LinkStatus | null, (s: LinkStatus) => void] {
  const { api } = useApp();
  const [status, setStatus] = useState<LinkStatus | null>(null);
  useEffect(() => {
    if (!api.linkStatus) return;
    let on = true;
    const ask = () => api.linkStatus!().then((s) => on && setStatus(s), () => {});
    ask();
    const id = watch ? setInterval(ask, POLL_MS) : 0;
    return () => { on = false; clearInterval(id); };
  }, [api, watch]);
  return [status, setStatus];
}

/** What the glass keeps clear of the window's bottom: the note under it and the top edge of what follows. */
const BELOW = 96;

/** The room the glass's column has, as it changes: its width, and the height from its top to the window's bottom. */
function useRoom(): [(el: HTMLElement | null) => void, { w: number; h: number }] {
  const [room, setRoom] = useState({ w: 0, h: 0 });
  const ro = useRef<ResizeObserver | null>(null);
  const off = useRef<() => void>(() => {});
  // One callback for the page's life: a new one each render would observe again on every render.
  const ref = useRef((el: HTMLElement | null) => {
    ro.current?.disconnect();
    off.current();
    if (!el || typeof ResizeObserver === "undefined") return;
    const measure = () => {
      const h = Math.max(200, innerHeight - el.getBoundingClientRect().top - BELOW);
      setRoom((r) => (r.w === el.clientWidth && r.h === h ? r : { w: el.clientWidth, h }));
    };
    ro.current = new ResizeObserver(measure);
    ro.current.observe(el);
    addEventListener("resize", measure);
    off.current = () => removeEventListener("resize", measure);
  }).current;
  useEffect(() => () => { ro.current?.disconnect(); off.current(); }, []);
  return [ref, room];
}

/** CSS px per panel pixel for the glass and its 3 mm bezel in `room` x `height` CSS px. Where it fits larger than its
 * natural size it grows by whole device pixels per panel pixel (crisp: the canvas is drawn pixelated, PanelPreview's
 * evenPixels); where it does not, it shrinks to fit, an e-paper glass by whole device pixels while one per panel pixel
 * still fits (a glass wider than the room would push the page sideways). */
export function fitScale(board: Pick<Board, "w" | "h" | "mm" | "dpi" | "kind" | "color">, room: number, height = Infinity, dpr = globalThis.devicePixelRatio || 1): number {
  const natural = naturalScale(dpr);
  if (!room) return natural;
  const [mmW, mmH] = [board.mm?.[0] ?? (board.w / board.dpi) * 25.4, board.mm?.[1] ?? (board.h / board.dpi) * 25.4];
  const fit = Math.min(room / (board.w * (1 + 6 / mmW)), height / (board.h * (1 + 6 / mmH)));
  const whole = Math.floor(fit * dpr + 1e-9);
  return (fit >= natural || isPaper(board)) && whole >= 1 ? whole / dpr : fit;
}

function usePanels(): Panel[] {
  const { api } = useApp();
  const [panels, setPanels] = useState<Panel[]>([]);
  useEffect(() => {
    let stop: (() => void) | null = null, on = true;
    api.subscribePanels(setPanels).then((u) => (on ? (stop = u) : u())).catch(() => {});
    return () => { on = false; stop?.(); };
  }, [api]);
  return panels;
}

type HomeScreen = { kind: "design" | "file"; id: string; name: string };

/** A version that does not say which design it was made from is never put with one by guess: the person says it, the
 * designs its assistant had opened first. */
function Belongs({ entry, own }: { entry: AssistEntry; own: HomeScreen[] }) {
  const { api, t, toast } = useApp();
  const [busy, setBusy] = useState(false);
  const key = (s: { kind: string; id: string }) => `${s.kind}:${s.id}`;
  const read = [...(entry.read ?? [])].reverse().map(key);
  const at = (s: HomeScreen) => { const i = read.indexOf(key(s)); return i < 0 ? read.length : i; };
  const rows = [...own].sort((a, b) => at(a) - at(b));
  const pick = async (value: string) => {
    const to = rows.find((s) => key(s) === value);
    if (!to) return;
    setBusy(true);
    try { await api.assistAssign!(entry.id, to.kind, to.id); toast(t("cai.belongs_done", { name: to.name })); } catch (e: any) { toast(e.message); setBusy(false); }
  };
  return (
    <label class="row wrap cai-belongs">{t("cai.belongs")}
      <select disabled={busy} value="" onChange={(e) => void pick((e.target as HTMLSelectElement).value)}>
        <option value="">{t("cai.belongs_new")}</option>
        {rows.map((s) => <option value={key(s)}>{s.name}{rows.some((o) => o !== s && o.name === s.name) ? ` (${s.id})` : ""}</option>)}
      </select>
    </label>
  );
}

export function ConnectAi() {
  const { t, boards, toast, confirm, api, hass } = useApp();
  const [entries, error, dropped] = useEntries();
  const waiting = !!entries && !entries.length;
  const [status, setStatus] = useLinkStatus(waiting);
  const panels = usePanels();
  const onPanel = useShowOnPanel(panels);
  const [sel, setSel] = useState<string | null>(null);
  const [keeping, setKeeping] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [sharing, setSharing] = useState<string | null>(null), shareOff = useSharing().off;
  // Following the newest: a new picture is shown as it lands, until the person picks an older one.
  const [follow, setFollow] = useState(true);
  const [fresh, setFresh] = useState<string | null>(null);
  const seen = useRef<Set<string> | null>(null);
  const list = useRef<HTMLUListElement>(null);
  const waitBoard = boardById(boards, recommended(productBoards(boards)));
  useEffect(() => {
    if (!entries) return;
    const top = entries[0]?.id ?? null;
    // A render landed (an id never seen before on top, not a delete that left an older one there).
    if (seen.current && top && !seen.current.has(top)) {
      setFresh(top);
      // Followed, its number and picture say it, and a note would cover what stands under them.
      if (!follow || !seen.current.size) toast(t(seen.current.size ? "cai.arrived" : "cai.first"));
      if (follow) setSel(top); // the page alone: a panel changes only when the person presses for it (HA-81)
    }
    seen.current = new Set(entries.map((e) => e.id));
    if (!sel || !entries.some((e) => e.id === sel)) setSel(top);
  }, [entries]);
  // The prompt names a screen this home has, so that it can be pasted as it is.
  const [mine, setMine] = useState<{ id: string; name: string } | null>(null);
  const [own, setOwn] = useState<HomeScreen[]>([]);
  const [hasDesign, setHasDesign] = useState(false);
  useEffect(() => {
    let on = true;
    Promise.all([api.listDesigns?.().catch(() => []), api.listScreens?.().catch(() => [])]).then(([designs, files]) => {
      const first = designs?.[0] ?? (files?.[0] && { id: files[0].file, name: screenName(files[0].file) });
      if (on && first) setMine({ id: first.id, name: first.name });
      if (on) setHasDesign(!!designs?.length);
      if (on) setOwn([...(designs ?? []).map((d) => ({ kind: "design" as const, id: d.id, name: d.name })), ...(files ?? []).filter((f) => /\.lumi\.(json|xml)$/.test(f.file)).map((f) => ({ kind: "file" as const, id: f.file, name: screenName(f.file) }))]);
    });
    return () => { on = false; };
  }, [api]);
  const asked = entries?.find((e) => e.save_request) ?? null;
  const game = useMemo<LocalSession>(() => ({ name: "scarf-hare", start: scarfHareSession({ tap: t("cai.game.tap"), score: (n) => t("cai.game.score", { n }) }) }), [t]);
  const [measured, room] = useRoom();
  const stage = useRef<HTMLElement | null>(null);
  const emu = useRef((el: HTMLElement | null) => { stage.current = el; measured(el); }).current;
  const shown = entries?.find((e) => e.id === sel)?.id ?? "";
  const tried = useTryControl(stage, !!shown, { entry: shown });
  // The assistant just connected lives here, not in the card: the page turns from the steps to the versions when the
  // first picture lands, and a trial link's address with its Copy stays in view through that.
  const [made, setMade] = useState<MadeLink | null>(null);
  const [choice, setChoice] = useState<Choice>(undefined);
  // The Connection card opens where nothing is connected, and then is the person's to open and close: connecting
  // never folds it away (it used to follow the phase, so Connect hid the address it showed).
  const [connOpen, setConnOpen] = useState<boolean | null>(null);
  useEffect(() => { if (status && connOpen === null) setConnOpen(phaseOf(status) === "start"); }, [status]);
  useEffect(() => { if (made) setConnOpen(true); }, [made]);

  if (error && !entries) {
    return <div class="pad"><div class="alert err" role="alert"><Icon name="alert-circle-outline" /><span class="grow">{t("common.error", { reason: error })}</span></div></div>;
  }
  if (!entries) return <div class="pad muted" aria-busy="true">{t("common.loading")}</div>;

  const phase = phaseOf(status);
  const entry = entries.find((e) => e.id === sel) ?? null;
  const board = boardOf(entry, boards, waitBoard);
  // A board's glass as it draws: e-paper on paper (light, under the paper look unless the viewer turned it off), any
  // other in the renderer's own colours.
  const glass = (session: LocalSession | { entry: string }, b: Board, px = fitScale(b, room.w, room.h)) => (
    <Glass board={b} s={mmScale(b, px)} px={px} mode="try" light={isPaper(b) || entry?.theme?.mode === "light"}>
      <PanelPreview key={"start" in session ? session.name : session.entry} session={"entry" in session ? tried.session(session, b, 0) : session} board={b} onWouldRun={tried.onWouldRun} onNote={tried.onNote} />
      {isPaper(b) && paperLook() && <><div class="paper" aria-hidden="true" /><div class="ink" aria-hidden="true" /></>}
    </Glass>
  );

  // The path: sign in, connect, wait, connected. What to do next, in every state, is the lead above and the steps and requests below.
  const path = (
    <LinkPanel designId={null} howTo={false} path onStatus={setStatus} made={made} onMade={setMade} choice={choice} onChoice={setChoice} />
  );

  if (waiting) {
    return (
      <div class="pad cai">
        {/* One lead: the card where the home has a design (it says where the AI is and what to paste), else the line. */}
        {hasDesign ? <AiHandoffPick alone onStatus={setStatus} /> : <Lead phase={phase} versions={0} />}
        {status && !hasDesign /* the card has it */ && <div class="card cai-address"><McpAddress address={status.address} /></div>}
        <div class="cai-wait">
          <section class="cai-steps">
            {/* Plain words first (HA-167): how to connect, and what the assistant can then do. */}
            <h2 class="cai-h">{t("cai.how")}</h2>
            <ol class="cai-how">{(["account", "address", "ask"] as const).map((k) => <li>{t(`cai.how.${k}`)}</li>)}</ol>
            <h2 class="cai-h">{t("cai.can")}</h2>
            <ul class="cai-how">{(["design", "home", "show", "keep"] as const).map((k) => <li>{t(`cai.can.${k}`)}</li>)}</ul>
            <Setup address={status?.address ?? null} />
            {hasDesign ? null : path /* the card at the head has the same path */}
            <Examples board={waitBoard.name} mine={hasDesign ? null : mine /* the card has the request to edit a design */} />
          </section>
          <section class="cai-emu" ref={emu} aria-label={t("cai.emulator")}>
            {glass(game, waitBoard)}
            <p class={`cai-status ${phase}`} role="status"><span class="cai-dot" />{t(phase === "start" ? "cai.phase.start" : `cai.status.${phase}`)}</p>
            <p class="muted cai-hint">{t("cai.play")}</p>
          </section>
        </div>
      </div>
    );
  }

  const n = entries.length;
  const index = Math.max(0, entry ? entries.indexOf(entry) : 0);
  const pick = (id: string) => { setSel(id); setFollow(id === entries[0]?.id); };
  const move = (by: number) => {
    const next = entries[Math.min(n - 1, Math.max(0, index + by))];
    if (!next) return;
    pick(next.id);
    list.current?.querySelector<HTMLElement>(`[data-id="${next.id}"]`)?.focus();
  };
  const remove = async (e: AssistEntry) => {
    if (!(await confirm({ title: t("assist.delete_title"), body: t("assist.delete_body"), ok: t("assist.delete"), cancel: t("common.cancel"), danger: true }))) return;
    try { await api.assistDelete!(e.id); } catch (err: any) { toast(err.message); }
  };
  const showable = !!api.assistPreview && onPanel.real.length > 0;
  // What is rare or final sits in the menu: the visible actions are the two a person comes for, so no row ends in one lone button.
  const more: MenuItem[] = [
    ...(api.assistSave && entry ? [{ label: t("cai.edit"), icon: "pencil", run: () => setEditing(entry.id) }] : []),
    ...(entry ? [{ label: t("assist.delete"), icon: "delete-outline", danger: true, run: () => void remove(entry) }] : []),
  ];
  return (
    <div class="pad cai">
      {hasDesign && <AiHandoffPick alone={false} onStatus={setStatus} />}
      {asked && (
        <div class="alert cai-asked" role="alert">
          <Icon name="content-save-outline" />
          <span class="grow">{t("cai.asked", { n: n - entries.indexOf(asked), name: asked.save_request!.name ?? "?" })}</span>
          <button class="btn" onClick={() => { pick(asked.id); setKeeping(asked.id); }}>{t("cai.asked_review")}</button>
          {api.assistSaveDismiss && <button class="btn text" onClick={() => api.assistSaveDismiss!(asked.id).catch((e) => toast(e.message))}>{t("cai.asked_no")}</button>}
        </div>
      )}
      {!hasDesign && <Lead phase={phase} versions={n} />}
      <div class="cai-split">
        <aside class="card cai-versions" aria-label={t("cai.versions")}>
          <div class="cai-vhead"><h2 class="sect">{t("cai.versions")}</h2><span class="chip">{n}</span></div>
          <ul class="plain" ref={list} aria-describedby="df-cai-keys"
            onKeyDown={(ev) => { if (ev.key === "ArrowDown" || ev.key === "ArrowUp") { ev.preventDefault(); move(ev.key === "ArrowDown" ? 1 : -1); } }}>
            {entries.map((e, i) => (
              <>
                {i > 0 && e.link !== entries[i - 1].link && <li class="cai-sep" role="separator">{t("cai.earlier")}</li>}
                <li>
                  <button data-id={e.id} class={`cai-ver${e.id === sel ? " on" : ""}${e.id === fresh ? " fresh" : ""}`} aria-current={e.id === sel ? "true" : undefined}
                    tabIndex={e.id === sel ? 0 : -1} onClick={() => pick(e.id)}>
                    <Picture entry={e} />
                    <span class="grow">
                      <span class="cai-vname">{t("cai.version", { n: n - i })}{i === 0 && <span class="chip info">{t("cai.newest")}</span>}</span>
                      <span class="muted cai-time">{formatTime(hass, e.time)}</span>
                      {e.edited && <span class="muted cai-time">{editedFrom(e, entries, t)}</span>}
                      {/* Only a version with something to fix carries a chip: a green "No findings" on each was noise. */}
                      {(e.errors > 0 || e.warnings > 0 || (e.touch_errors ?? 0) > 0) && <span class={`chip ${e.errors ? "err" : "warn"}`}>{countsText(e, t)}</span>}
                    </span>
                  </button>
                </li>
              </>
            ))}
          </ul>
          {dropped > 0 && <p class="muted cai-dropped" role="note">{t("cai.dropped", { n: String(dropped) })}</p>}
          <p id="df-cai-keys" class="muted cai-keys">{t("cai.keys")}</p>
        </aside>
        <section class="cai-emu" ref={emu} aria-label={t("cai.emulator")}>
          {entry && (
            <>
              <div class="cai-bar">
                <h2 class="grow" role="status">{t("cai.version", { n: n - index })}<span class="muted"> · {formatTime(hass, entry.time)}</span></h2>
                {!follow && <button class="btn text" onClick={() => pick(entries[0].id)}><Icon name="arrow-up" />{t("cai.to_newest")}</button>}
                {more.length > 0 && <Menu class="more" label={t("cai.more")} items={more} />}
              </div>
              {api.assistAssign && !entry.screen && !entry.edited && !entry.source && own.length > 0 && <Belongs key={entry.id} entry={entry} own={own} />}
              {(showable || api.claimReview || api.sharePublish) && (
                <div class="cai-acts">
                  {showable && (
                    <>
                      {onPanel.picker}
                      <button class="btn out" onClick={() => onPanel.show(entry)}><Icon name="tablet-dashboard" />{onPanel.showing?.entry === entry.id ? t("assist.showing") : t("assist.show")}</button>
                    </>
                  )}
                  {api.claimReview && <button class="btn" onClick={() => setKeeping(entry.id)}><Icon name="content-save-outline" />{t("assist.keep")}</button>}
                  {api.sharePublish && <button class="btn out" title={shareOff} aria-disabled={!!shareOff || undefined} onClick={() => setSharing(entry.id)}><Icon name="share-variant" />{t("sharing.share")}</button>}
                </div>
              )}
              <TrySay control={tried} />
              <div class={`cai-glass${entry.id === fresh ? " fresh" : ""}`} key={entry.id}>{glass({ entry: entry.id }, board)}</div>
              <TryBar control={tried} more="" />
              {api.assistPreview && (() => {
                // A panel draws the screen on its own glass: where that differs from the one the assistant drew for, say so (R73).
                const target = onPanel.real.find((p) => p.panel_id === (onPanel.panel || onPanel.real[0]?.panel_id));
                const d = target?.display;
                if (!d?.w || !d.h || (d.w === board.w && d.h === board.h && (d.dpi ?? board.dpi) === board.dpi && (d.shape === "round") === (board.shape === "round"))) return null;
                const args = { panel: target!.name, panel_size: `${d.w} × ${d.h}`, drawn: `${board.w} × ${board.h}`, drawn_dpi: String(board.dpi) };
                return <p class="muted cai-hint" role="note">{d.dpi ? t("cai.panel_glass", { ...args, dpi: String(d.dpi) }) : t("cai.panel_glass_nodpi", args)}</p>;
              })()}
              <TryNotes status={tried.status} />
              {onPanel.showing?.entry === entry.id && <p class="muted cai-hint" role="note">{t("assist.preview_note")}</p>}
              {api.assistPreview && (() => {
                const target = onPanel.real.find((p) => p.panel_id === (onPanel.panel || onPanel.real[0]?.panel_id));
                return target && target.status === "offline" ? <p class="muted cai-hint" role="note">{t("assist.panel_offline", { panel: target.name })}</p> : null;
              })()}
            </>
          )}
          <div class="cai-below">
            {entry && (
              <section class="card cai-found" aria-labelledby="df-cai-found">
                <h3 id="df-cai-found">{t("cai.findings")}<span class={`chip ${entry.errors ? "err" : entry.warnings ? "warn" : "ok"}`}>{countsText(entry, t)}</span></h3>
                {entry.findings.length > 0 ? (
                  <ul class="plain cai-findings">
                    {entry.findings.map((f) => (
                      <li><span class={`chip ${f.severity === "error" ? "err" : f.severity === "warning" ? "warn" : ""}`}>{f.severity}</span><span>{f.message}</span></li>
                    ))}
                  </ul>
                ) : <p class="muted">{t("cai.no_findings")}</p>}
                {!entry.pictures && <p class="muted">{t("cai.no_picture_tip")}</p>}
              </section>
            )}
            <details class="card cai-conn cai-more">
              <summary><Icon name="robot-outline" /><span class="grow">{t("cai.more_summary")}</span></summary>
              <Setup address={status?.address ?? null} />
              <Examples board={board.name} mine={hasDesign ? null : mine} />
            </details>
            {!hasDesign /* else the card at the head has it, under More options */ && <details class="card cai-conn" open={connOpen ?? phase === "start"} onToggle={(e) => setConnOpen((e.currentTarget as HTMLDetailsElement).open)}>
              <summary>
                <Icon name="link-variant" /><span class="grow">{t("cai.connection")}</span>
                <span class={`chip ${phase === "connected" ? "ok" : ""}`}>{phase === "connected" ? t("cai.live") : phase === "connect" ? t("cai.status.connect") : t("cai.none_connected")}</span>
              </summary>
              {status && <McpAddress address={status.address} />}
              {path}
            </details>}
          </div>
        </section>
      </div>
      {keeping && <Claim source={{ entry_id: keeping }} onClose={() => setKeeping(null)} />}
      {editing && <DocEditor entryId={editing} onClose={() => setEditing(null)} onSaved={(id) => { setEditing(null); setSel(id); setFollow(false); toast(t("cai.edit.saved"), api.claimReview ? { label: t("assist.keep"), run: () => setKeeping(id) } : undefined); }} />}
      {sharing && <ShareSheet source={{ kind: "assist", id: sharing }} board={boardOf(entries.find((e) => e.id === sharing) ?? null, boards, waitBoard)} onClose={() => setSharing(null)} />}
    </div>
  );
}

/** "Edited from version n": the version whose document this one was saved from, numbered as the list numbers it. */
function editedFrom(e: AssistEntry, entries: AssistEntry[], t: ReturnType<typeof useApp>["t"]): string {
  const at = entries.findIndex((x) => x.version === e.base_version);
  return at >= 0 ? t("cai.edit.edited_from", { n: entries.length - at }) : t("cai.edit.edited");
}
