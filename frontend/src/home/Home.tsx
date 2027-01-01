import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { REMEMBERED } from "../route";
import { useSubscription } from "../util";
import type { Board, ConnectSource, Design, Fleet, Panel, FoundPanel, ScreenFile, ShareSource } from "../api/types";
import { useApp } from "../context";
import { thumbScale, useCardThumb } from "../editor/Glass";
import { isPaper } from "../editor/paper";
import { boardById, boardOfPanel, boardOfScreen, shownOn } from "../model/boards";
import type { CompilerInfo } from "../compile/index";
import { localCompile } from "../model/layout";
import { RenderedThumb, useDrawInfo } from "../setup/draw";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { Menu } from "../ui/Menu";
import { Setup } from "../setup/Setup";
import { AI } from "../setup/featured";
import { designOf, styleFor, type Choice, type Start } from "../setup/model";
import { aiKey } from "../editor/Editor";
import { BoardPicker } from "./BoardPicker";
import { contentsName, freeName } from "../model/names";
import { ScreenCard } from "./ScreenCards";
import { ShareSheet } from "../store/ShareSheet";
import { useSharing } from "../store/sharing";
import { AddToDashboard, designCard, fileCard, type DashCard } from "./AddToDashboard";
import { AddPanel } from "./AddPanel";
import { InstallDialog } from "./InstallDialog";
import { ChangeDesign, PanelRow, ShowFileOnPanels, ShowOnPanels, removable } from "./PanelRow";
import { AddDialog, OtherPanels, PanelsFoot, PendingRow, pairsAgain, pending, useRemovePanel } from "./Panels";
import { AccountCard } from "./AccountCard";
import { CopyLayoutDialog, ImportDialog, exportDesign } from "./DesignFiles";
import { ConnectSheet } from "./ConnectSheet";
import { useScreenEditor } from "./ScreenEdit";
import { HomeUpdates } from "../store/HomeUpdates";

/** What a design's layout depends on: its tiles, board, and the states of its entities (not the whole house). */
function drawKey(design: Design, hass: ReturnType<typeof useApp>["hass"]): string {
  const ids = design.pages.flatMap((p) => p.tiles.map((t) => t.entity ?? ""));
  return JSON.stringify([design.pages, design.board, ids.map((e) => { const s = hass.states[e]; return s ? [s.state, s.attributes] : null; })]);
}

/** A design's card: its first screen as the panel draws it (the renderer the integration ships). */
function Thumb({ design, board, info }: { design: Design; board: Board; info: CompilerInfo | null | undefined }) {
  const { hass, api } = useApp();
  const ref = useRef<HTMLDivElement>(null);
  const box = useCardThumb(ref);
  return (
    <div class="dthumb" ref={ref}>
      <RenderedThumb api={api} board={board} design={design} hass={hass} info={info} px={thumbScale(board, box)} label={design.name} light={lightGlass(design, board)} />
    </div>
  );
}

/** Whether a card's glass is light as the panel draws it, as the editor does: the Light look, or an e-paper board
 * (Home Assistant's own look is its server theme, dark by default on a panel: theme.py `frontend`). */
const lightGlass = (d: Design, board: ReturnType<typeof boardById>): boolean => d.theme === "ha_light" || isPaper(board);

/** The Designs page. `toPanels`: opened as /panels (a repair's link, a bookmark), so it starts at the Panels section. */
export function Home({ toPanels, onAtPanels, onUpdates }: { toPanels?: boolean; onAtPanels?: () => void; onUpdates?: (count: number) => void } = {}) {
  const { api, t, navigate, toast, hass, boards } = useApp();
  const info = useDrawInfo(api);
  const [designs, setDesigns] = useState<Design[] | null>(null);
  const [panels, setPanels] = useState<Panel[]>([]);
  // What the broker shows that is not added: waiting ones are listed with the added ones, the rest below them.
  const [fleet, setFleet] = useState<Fleet | null>(null);
  const waiting = pending(fleet?.found ?? [], panels);
  const again = (p: Panel) => pairsAgain(fleet?.found ?? [], p.panel_id);
  const panelsHead = useRef<HTMLDivElement>(null);
  const remove = useRemovePanel();
  const [adding, setAdding] = useState<FoundPanel | null>(null);
  // Pinned store screens with a newer version: a row each with its chip, and a count on the Store button (HA-76).
  const [error, setError] = useState<string | null>(null);
  // The setup (HA-48): the board picker, then its own steps; what the board step answered, kept for Back.
  const [picker, setPicker] = useState<Partial<Start> | null>(null);
  const [setup, setSetup] = useState<Start | null>(null);
  const [install, setInstall] = useState(false);
  const [guide, setGuide] = useState(false);
  const [sharing, setSharing] = useState<ShareSource | null>(null);
  const [change, setChange] = useState<Panel | null>(null);
  const [del, setDel] = useState<Design | null>(null);
  const [onDash, setOnDash] = useState<DashCard | null>(null);
  const [importing, setImporting] = useState(false);
  const [connecting, setConnecting] = useState<ConnectSource | null | undefined>(undefined);
  const [copyInto, setCopyInto] = useState<Design | null>(null);
  // Screens kept from an assistant, installed or written by hand: listed with the displays, so a save has a place to land.
  const [files, setFiles] = useState<ScreenFile[]>([]);
  const [showFile, setShowFile] = useState<string | null>(null);
  const [showOn, setShowOn] = useState<Design | null>(null);
  const [revision, setRevision] = useState(0); // a saved screen's card is drawn again

  const editor = useScreenEditor(panels, () => { setRevision((n) => n + 1); loadFiles(); });
  const loadFiles = () => api.listScreens?.().then(setFiles).catch(() => {});
  useEffect(() => void loadFiles(), [api]);
  const load = () => { loadFiles(); return api.listDesigns().then(setDesigns).catch((e) => setError(e?.message ?? String(e))); };
  useSubscription(() => api.subscribeDesigns(setDesigns), load, [api]);
  // The first open makes the first display (HA-55); the list shows once that is answered, so the empty state never
  // flashes before it. A release without `seed` lists as it is.
  const [seeded, setSeeded] = useState(!api.seed);
  // The first display starts in HA's look as this page shows it (light or dark), as a new one from the setup does.
  useEffect(() => { api.seed?.(styleFor(hass)).catch(() => null).finally(() => setSeeded(true)); }, [api]);
  useSubscription(() => api.subscribeFleet((f) => {
    setPanels(f.panels);
    setFleet(f);
  }), () => api.listPanels().then(setPanels).catch(() => {}), [api]);
  const fail = (e: any) => toast(t("common.error", { reason: e?.message ?? String(e) }));
  let remembered: string | null = null;
  try { remembered = localStorage.getItem(REMEMBERED); } catch { /* storage blocked */ }

  /** A new design for `p`, from what it shows now: its devices step at once, in the panel's colours. The board step first
   * where its glass is not known, or an earlier release does not say what it shows. */
  const startFrom = async (p: Panel) => {
    setChange(null);
    const from = (await api.panelLook?.(p.panel_id).catch(() => null))?.shows;
    const start = { panel_id: p.panel_id, area_id: p.area_id ?? null };
    if (!from || !p.display?.w || !p.display.h) return setPicker(start);
    const name = freeName((p.area_id && hass.areas?.[p.area_id]?.name) || p.name, designs!.map((d) => d.name));
    setSetup({ ...start, name, board: boardOfPanel(p, boards), from, panel_name: p.name });
  };

  /** The design as the setup chose it: created, then saved with its choices, and opened. */
  const finish = async (c: Choice) => {
    const named = setup?.auto ? contentsName(t, c.picked) : "";
    const d = await api.createDesign({ name: named ? freeName(named, designs!.map((x) => x.name)) : c.name, board: c.board, area_id: c.area_id });
    // The name as stored (a taken one numbered, HA-56): the save after it must not ask for the asked one again.
    const chosen = designOf({ ...c, name: d.name }, d, hass, boardById(boards, c.board));
    // Created already: a save that fails opens it as created, and says so, rather than offer to create it twice.
    if (JSON.stringify(chosen) !== JSON.stringify(d)) await api.updateDesign(d.id, d.rev, chosen).catch(fail);
    // The panel picked in the first step shows it now, as ticking "Show on panels" would.
    if (c.panel_id) await api.assign(d.id, [c.panel_id]).catch(fail);
    if (c.start === AI) try { sessionStorage.setItem(aiKey(d.id), "1"); } catch { /* storage blocked: the editor's AI button still opens it */ }
    navigate(`/design/${d.id}`);
  };

  // Once the designs and the panels are on the page, so the section is where it will stay.
  const ready = !!designs && seeded && !!fleet;
  useEffect(() => {
    if (!toPanels || !ready) return;
    panelsHead.current?.scrollIntoView?.();
    onAtPanels?.();
  }, [toPanels, ready]);

  if (error) {
    return (
      <div class="pad">
        <div class="alert err" role="alert"><Icon name="alert-circle-outline" /><span class="grow">{t("common.error", { reason: error })}</span>
          <button class="btn text" onClick={() => { setError(null); load(); }}>{t("common.retry")}</button></div>
      </div>
    );
  }
  if (!designs || !seeded) return <div class="pad muted" aria-busy="true">{t("common.loading")}</div>;

  const firstRun = designs.length === 0 && files.length === 0 && panels.length === 0 && waiting.length === 0;
  return (
    <div class="pad">
      {api.kind === "mock" && <div class="alert" style={{ marginBottom: 16 }}><Icon name="information-outline" />{t("home.mock")}</div>}
      {remembered && (
        <div class="alert" style={{ marginBottom: 16, alignItems: "center" }}>
          <Icon name="tablet-dashboard" />
          <span class="grow">{t("home.remembered", { name: panels.find((p) => p.panel_id === remembered)?.name ?? remembered })}</span>
          <a class="btn text" href={`?panel=${encodeURIComponent(remembered)}`}>{t("home.remembered_open")}</a>
        </div>
      )}
      {/* One row of actions, the account's note beside them where there is room (HA-163, HA-167). The store is in the
          page's header, beside Settings. */}
      <div class="topwrap">
        <div class="topbar">
          <AccountCard />
          <div class="topacts">
            {api.linkStatus && <button class="btn out" onClick={() => navigate("/ai")} title={t("cai.card")}><Icon name="robot-outline" />{t("cai.page")}</button>}
            {!firstRun && api.importDesign && <button class="btn out" onClick={() => setImporting(true)}><Icon name="upload" />{t("design.import")}</button>}
            {!firstRun && api.connectCheck && <button class="btn out" onClick={() => setConnecting(null)}><Icon name="link-variant" />{t("connect.paste_open")}</button>}
            {!firstRun && <button class="btn" onClick={() => setPicker({})}><Icon name="plus" />{t("home.new")}</button>}
          </div>
        </div>
      </div>
      {firstRun ? (
        <div class="card hero">
          <div>
            <h2>{t("home.empty.title")}</h2>
            <p>{t("home.empty.body")}</p>
            <div class="acts">
              <button class="btn big" onClick={() => setPicker({})}><Icon name="view-grid-plus" />{t("home.empty.design")}</button>
              <button class="btn out big" onClick={() => setGuide(true)}><Icon name="usb" />{t("home.empty.have")}</button>
            </div>
          </div>
          <HeroArt />
        </div>
      ) : (
        <>
          <h2 class="sect">{t("home.displays")}</h2>
          <HomeUpdates panels={panels} onCount={onUpdates} />
          <div class="grid-d">
            {designs.map((d) => (
              <DesignCard design={d} info={info} panels={panels} onInstall={() => setInstall(true)} onShowOn={panels.length ? () => setShowOn(d) : undefined} onDelete={() => setDel(d)}
                onDashboard={api.kind === "mock" ? undefined : () => setOnDash(designCard(d))}
                onDuplicate={() => api.duplicateDesign(d.id).catch(fail)}
                onShare={api.sharePublish ? () => setSharing({ kind: "design", id: d.id }) : undefined}
                onExport={api.exportDesign ? () => exportDesign(api, d, t, toast) : undefined}
                onCopyLayout={api.copyLayout ? () => setCopyInto(d) : undefined} />
            ))}
            {files.map((f) => (
              <ScreenCard key={`${f.file} ${revision}`} screen={f} onShare={api.sharePublish ? () => setSharing({ kind: "file", id: f.file }) : undefined} panels={panels} info={info}
                onEdit={editor.canEdit(f.file, files) ? () => editor.edit(f.file) : undefined}
                onAsk={editor.canAsk(f.file, files) ? () => editor.ask(f.file) : undefined}
                onDashboard={api.kind === "mock" ? undefined : () => setOnDash(fileCard(f))}
                onShowOn={panels.length && api.assignScreen ? () => setShowFile(f.file) : undefined}
                onConnect={api.connectCheck && f.origin !== "store" ? () => setConnecting({ file: f.file, ...(panels.find((p) => p.file === f.file) ? { panel_id: panels.find((p) => p.file === f.file)!.panel_id } : {}) }) : undefined} />
            ))}
          </div>
        </>
      )}
      {/* Panels: the added ones and those waiting, then what can't be added or is gone; the first run shows the hero
          instead of an empty list. */}
      {!firstRun && (
        <>
          <div class="row sect-head" ref={panelsHead}>
            <h2 class="sect grow" style={{ margin: 0 }}>{t("home.panels")}</h2>
            <a class="btn text" href="?device">{t("home.this_browser")}</a>
            <button class="btn" onClick={() => setGuide(true)}><Icon name="plus" />{t("guide.open")}</button>
          </div>
          <div class="card plist">
            {panels.length + waiting.length === 0 && <div class="empty-p">{t(fleet?.found.length ? "home.no_panels" : "panels.none")}</div>}
            {waiting.map((f) => <PendingRow f={f} onAdd={() => setAdding(f)} />)}
            {panels.map((p) => <PanelRow p={p} designs={designs} onChange={() => setChange(p)} onCode={again(p) ? () => setAdding(again(p)!) : undefined} onRemove={removable(p) ? () => remove(p) : undefined} onEdit={editor.canEdit(p.file, files) ? () => editor.edit(p.file!) : undefined} onConnect={api.connectCheck ? () => setConnecting({ panel_id: p.panel_id }) : undefined} />)}
          </div>
        </>
      )}
      {fleet && <OtherPanels fleet={fleet} />}
      <PanelsFoot since={fleet?.listening_since} />
      {picker && <BoardPicker initial={Object.keys(picker).length ? picker : undefined} panels={panels} designs={designs} taken={designs.map((d) => d.name)} onClose={() => setPicker(null)} onNext={(s) => { setPicker(null); setSetup(s); }} />}
      {setup && <Setup start={setup} onClose={() => setSetup(null)} onBack={(s) => { setSetup(null); const p = s.from && panels.find((x) => x.panel_id === s.panel_id); if (p) setChange(p); else setPicker(s); }} onDone={finish} />}
      {install && <InstallDialog onClose={() => setInstall(false)} />}
      {sharing && <ShareSheet source={sharing} board={sharing.kind === "file" ? boardOfScreen(boards, panels, files.find((f) => f.file === sharing.id)) : undefined} onClose={() => setSharing(null)} />}
      {guide && <AddPanel fleet={fleet} onDesign={designs.length ? setChange : undefined} onClose={() => setGuide(false)} />}
      {adding && <AddDialog f={adding} onClose={() => setAdding(null)} />}
      {importing && <ImportDialog onClose={() => setImporting(false)} onScreen={(document) => { setImporting(false); setConnecting({ document }); }} onDone={(d) => { setImporting(false); toast(t("design.imported", { name: d.name }), { label: t("design.open"), run: () => navigate(`/design/${d.id}`) }); }} />}
      {connecting !== undefined && <ConnectSheet source={connecting} board={connecting?.file ? boardOfScreen(boards, panels, files.find((f) => f.file === connecting.file)) : undefined} panels={panels} onClose={() => setConnecting(undefined)} onDone={load} />}
      {editor.sheet}
      {copyInto && <CopyLayoutDialog design={copyInto} designs={designs} onClose={() => setCopyInto(null)} />}
      {showOn && <ShowOnPanels design={showOn} panels={panels} onClose={() => setShowOn(null)} />}
      {showFile && <ShowFileOnPanels file={showFile} panels={panels} onPanels={setPanels} onClose={() => setShowFile(null)} />}
      {change && <ChangeDesign panel={panels.find((p) => p.panel_id === change.panel_id) ?? change} designs={designs} onClose={() => setChange(null)}
        onPick={() => void startFrom(change)}
        onConnect={api.connectCheck ? (file) => { setChange(null); setConnecting({ file, panel_id: change.panel_id }); } : undefined} />}
      {onDash && <AddToDashboard it={onDash} onClose={() => setOnDash(null)} />}
      {del && (
        <Dialog title={t("design.delete_title", { name: del.name })} onClose={() => setDel(null)} footer={<>
          <button class="btn text" onClick={() => setDel(null)}>{t("common.cancel")}</button>
          <button class="btn" style={{ background: "var(--error-color)" }} onClick={async () => { const d = del; setDel(null); try { await api.deleteDesign(d.id); } catch (e) { fail(e); } load(); }}>{t("design.delete")}</button>
        </>}>
          <p style={{ margin: 0 }}>{t("design.delete_body")}</p>
        </Dialog>
      )}
    </div>
  );
}

function DesignCard({ design: d, info, panels, onInstall, onShowOn, onDashboard, onDelete, onDuplicate, onExport, onShare, onCopyLayout }: {
  design: Design; info: CompilerInfo | null | undefined; panels: Panel[]; onInstall: () => void; onShowOn?: () => void; onDashboard?: () => void; onDelete: () => void; onDuplicate: () => void; onExport?: () => void; onShare?: () => void; onCopyLayout?: () => void;
}) {
  const { t, hass, boards, navigate } = useApp();
  const { off: shareOff } = useSharing();
  // What each panel shows now, from the live panel list: the design's own list lags after a panel is moved off it.
  const mine = panels.filter((p) => p.design_id === d.id);
  const b = shownOn(boardById(boards, d.board), panels, d.id); // as the editor draws it
  const key = drawKey(d, hass);
  // A panel on another board shows the design reflowed: say so when that splits it into pages.
  const adapted = useMemo(() => mine
    .filter((p) => p.board && p.board !== d.board && boards.some((x) => x.id === p.board))
    .map((p) => ({ board: boardById(boards, p.board), n: localCompile(d, boardById(boards, p.board), hass).pages }))
    .find((x) => x.n > 1), [key, mine.map((p) => p.board).join(), boards]);
  return (
    <div class="card dcard">
      <button class="open" onClick={() => navigate(`/design/${d.id}`)} aria-label={t("design.open_name", { name: d.name })}>
        <Thumb design={d} board={b} info={info} />
        <div class="dmeta">
          <b>{d.name}</b>
          <span class="muted">{b.name}</span>
          <span class={`chip ${mine.length ? "ok" : ""}`} style={{ justifySelf: "start" }}>
            {mine.length ? t("design.card.on", { panels: mine.map((p) => p.name).join(", ") }) : t("design.card.none")}
          </span>
          {adapted && <span class="fine">{t("design.card.adapted", { board: adapted.board.name, n: adapted.n })}</span>}
          {!!d.broken && <span class="chip warn" style={{ justifySelf: "start" }}>{t("design.card.broken", { n: d.broken })}</span>}
          {!d.pages.some((p) => p.tiles.length) && <span class="fine dempty">{t("design.card.empty")}</span>}
        </div>
      </button>
      <Menu class="more" label={t("design.menu", { name: d.name })} items={[
        { label: t("design.open"), icon: "pencil", run: () => navigate(`/design/${d.id}`) },
        ...(onShowOn ? [{ label: t("design.show_on"), icon: "tablet-dashboard", run: onShowOn }] : []),
        ...(onDashboard ? [{ label: t("dash.menu"), icon: "view-dashboard", run: onDashboard }] : []),
        ...(onShare ? [{ label: t("sharing.share"), icon: "share-variant", off: shareOff, run: onShare }] : []),
        { label: t("home.install"), icon: "usb", run: onInstall },
        { label: t("design.duplicate"), icon: "content-copy", run: onDuplicate },
        ...(onCopyLayout ? [{ label: t("design.copy_layout"), icon: "content-paste", run: onCopyLayout }] : []),
        ...(onExport ? [{ label: t("design.export"), icon: "download", run: onExport }] : []),
        { label: t("design.delete"), icon: "delete-outline", danger: true, run: onDelete },
      ]} />
    </div>
  );
}

/** The empty state's picture: a panel on a wall, drawn from the theme's colours. */
function HeroArt() {
  return (
    <svg width="220" height="150" viewBox="0 0 220 150" aria-hidden="true" style={{ maxWidth: "100%" }}>
      <rect x="0" y="0" width="220" height="150" rx="16" fill="var(--df-canvas)" />
      <rect x="45" y="28" width="130" height="94" rx="8" fill="color-mix(in srgb, black 88%, var(--primary-text-color))" />
      <rect x="52" y="35" width="116" height="80" rx="3" fill="color-mix(in srgb, black 93%, white)" />
      {[[58, 50], [111, 50], [58, 83], [111, 83]].map(([x, y], i) => (
        <g>
          <rect x={x} y={y} width="51" height="27" rx="3" fill="color-mix(in srgb, black 86%, white)" />
          <circle cx={x + 9} cy={y + 13.5} r="6" fill={i === 0 ? "var(--df-tone-light)" : i === 2 ? "var(--df-tone-heat)" : "color-mix(in srgb, black 78%, white)"} />
          <rect x={x + 19} y={y + 9} width="24" height="3" rx="1.5" fill="color-mix(in srgb, white 80%, black)" />
          <rect x={x + 19} y={y + 15} width="16" height="3" rx="1.5" fill="color-mix(in srgb, white 45%, black)" />
        </g>
      ))}
      <rect x="58" y="40" width="30" height="4" rx="2" fill="color-mix(in srgb, white 80%, black)" />
    </svg>
  );
}
