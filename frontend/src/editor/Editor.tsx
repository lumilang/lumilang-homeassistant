import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "preact/hooks";
import { HistoryDialog } from "./HistoryDialog";
import type { Board, Compiled, CompilerInfo, CustomTheme, Design, Finding, LaidPage, Page, Panel, Screen, Size, Tile } from "../api/types";
import { leave, useApp } from "../context";
import { friendlyName } from "../hass";
import { InstallDialog } from "../home/InstallDialog";
import { ShareSheet } from "../store/ShareSheet";
import { useSharing } from "../store/sharing";
import type { Key } from "../i18n";
import { tileKind } from "../setup/model";
import { boardById, FALLBACK_BOARDS, otherSizes, shownOn, viewedOn } from "../model/boards";
import * as ops from "../model/design";
import { freeName, isTaken } from "../model/names";
import { designPageOf, flatIndex, fromFlat, gridFor, headerOf, localCompile, movedUp, pagesOf, placesFreely, roomOf, seated } from "../model/layout";
import { interim } from "./interim";
import { D } from "../compile/data";
import { make } from "../model/kinds";
import { resizeFate, type ResizeFate } from "../model/resize";
import { domainOf, kindFor, newTile, sizeSpan, sizedAs, sizesOf, tileSize } from "../model/tiles";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { Menu } from "../ui/Menu";
import { MenuButton } from "../ui/MenuButton";
import { useSubscription } from "../util";
import { AiSheet, headerForDevice, openIds, opensSaid, withDraft, placedOn, besides, roomOn } from "./AiSheet";
import { nameless, offerKey } from "./InlineName";
import { AI_LINE, AiLine } from "./AiLine";
import { ChangeWithAi, SavedScreens } from "./SavedScreens";
import { DraftNote } from "./DraftNote";
import { changedPage, madeOf, withScreenPage } from "../model/screens";
import { AssistHistory } from "./AssistHistory";
import { AiHandoff } from "./AiHandoff";
import { Canvas, type CanvasApi, type DropTarget } from "./Canvas";
import { CompareSheet } from "./CompareSheet";
import { SizeDialog } from "./SizeDialog";
import { beginDrag } from "./drag";
import { Inspector, actKind } from "./Inspector";
import { Palette } from "./Palette";
import { usePictures } from "./usePictures";
import { pictureGate } from "../../../custom_components/lumilang/frontend/picture_links.js";
import { missingWords, pictureWords, unnamed, type PictureState } from "./pictures";
import type { MarkSpec } from "./marks";
import { isDrawing } from "../model/drawing";
import { waitsFor } from "../model/placeholder";
import { mayReplace, mismatchOf, type Wiring } from "../model/wiring";
import { dropInCell, landingOf, type Cell, type Landing } from "../model/drop";
import { holdMargin, Steady } from "../model/steady";
import { useLivePreview } from "./LivePreview";
import type { PageTurn, PreviewControl } from "./PanelPreview";
import { Picker } from "./Picker";
import { ThemeStudio } from "./ThemeStudio";
import { vouchEdit } from "./tryControl";
import { idOf, lookOf, paired } from "../theme/custom";

type SaveState = { s: "idle" } | { s: "saving" } | { s: "saved" } | { s: "error"; reason: string };
/** The editor's own width below which the glass would get less than about 320 px beside the two side columns (280 + 320 px, and its own padding): the tabs layout instead. */
export const TABS_BELOW = 1010;

/** A drag: what is dragged, the pointer, where it would land, and the tile drawn whole under the pointer (HA-61): a
 * picture of it cut from the glass (a palette row's: its size, with its name), `ox`/`oy` where the pointer holds it. */
/** `k`: how much the picture was scaled down (fitGhost); aiming uses the tile's glass size, `w/k` × `h/k`. */
type Ghost = { url?: string; w: number; h: number; ox: number; oy: number; k?: number };
type Drag = { entity?: string; from?: number; x: number; y: number; target: DropTarget | null; ghost?: Ghost | null; landing?: Landing | null };
type Spot = ops.Place & { cell?: Cell; past?: number }; // `past`: the page's tile that gives up its chosen cell for it
type Pick = { anchor: DOMRect; at?: Spot; replace?: number; domainFirst?: string };

const TYPING = (el: Element | null) => !!el && (["INPUT", "SELECT", "TEXTAREA"].includes(el.tagName) || (el as HTMLElement).isContentEditable);
/** A tile's tag while an edit is replayed to follow it (never saved: only the replay's copy carries it). */
const FOLLOW = "__df_follow";
/** A size from a span in columns and rows (only 1×1, 2×1 and 2×2 exist). */
const sizeFrom = (cols: number, rows: number): Size => (rows >= 2 ? "2x2" : cols >= 2 ? "2x1" : "1x1");
/** State that handlers read back before the next render: the value and a ref that follows every set at once. */
function useLive<T>(init: T): [T, (v: T) => void, { current: T }] {
  const [v, setV] = useState(init);
  const ref = useRef(v);
  const set = useCallback((x: T) => { ref.current = x; setV(x); }, []);
  return [v, set, ref];
}
/** How long a dragged tile is held at the glass's edge before the page turns under it (HA-60). */
const EDGE_MS = 500;
/** Where unsaved changes are kept in this browser as they are made, per design, so a reload, a closed tab or HA's
 * sidebar loses none of them (lumilang-ha issue 247): `{rev, at, content}`, the version they were made on and when. */
export const stashKey = (id: string) => `lumilang.unsaved.${id}`;
/** A draft as kept: what it was made on and when (ms), and the edited content. */
export interface Draft { rev: number; at: number; content: ops.Content; /** Devices it can open the home with that nobody has allowed yet. */ asks?: string[] }
/** The draft kept for a design, if any and readable; storage that is blocked or a bad entry is none. */
export function readDraft(id: string): Draft | null {
  try {
    const s = JSON.parse(localStorage.getItem(stashKey(id)) ?? "null");
    return s && typeof s.rev === "number" && s.content ? { rev: s.rev, at: typeof s.at === "number" ? s.at : 0, content: s.content, ...(Array.isArray(s.asks) ? { asks: s.asks } : {}) } : null;
  } catch { return null; }
}
export function writeDraft(id: string, d: Draft | null): void {
  try {
    if (d) localStorage.setItem(stashKey(id), JSON.stringify(d));
    else localStorage.removeItem(stashKey(id));
  } catch { /* storage blocked or full: the beforeunload warning still asks */ }
}
/** A display made by the setup's "Create your own with AI" opens with the AI sheet (HA-58). */
export const aiKey = (id: string) => `lumilang.ai.${id}`;
/** Where the warnings already shown for a design are kept, so one is raised once (HA-13). */
export const seenKey = (id: string) => `lumilang.seen.${id}`;
const FINDING: Record<string, Key> = {
  compile: "finding.compile", hold_pending: "finding.hold_pending", while_pending: "finding.while_pending",
  verify_unavailable: "finding.verify_unavailable",
  dead_control: "finding.dead_control", dead_display: "finding.dead_display", // HA-12
  // HA-11: a binding HA checked and found broken, in words.
  binding_mismatch: "finding.binding_mismatch", binding_missing: "finding.binding_missing",
  binding_unavailable: "finding.binding_unavailable", binding_override: "finding.binding_override",
  camera_limit: "finding.camera_limit", // HA-170
  drawing_scroll: "finding.drawing_scroll", drawing_cut: "finding.drawing_cut",
};

/** The largest drag picture, CSS px: a tile on a big glass still leaves the screen and its note in view. */
const GHOST_MAX: [number, number] = [280, 160];

/** The compiled pages Try it's glass has, by their numbers in the whole design: a page with no tiles is left out there (HA-60). */
const triedPages = (c: Compiled, d: Design): number[] => {
  const out = new Set(ops.dropEmptyPages(d).removed);
  return d.pages.flatMap((_, i) => (out.has(i) ? [] : pagesOf(c, d, i).map((laid) => laid.page)));
};

export function Editor({ designId, onMenu }: { designId: string; onMenu?: () => void }) {
  const app = useApp();
  const { api, t, hass, boards, navigate, toast, narrow: windowNarrow } = app;
  const [design, setDesignState] = useState<Design | null>(null);
  // The latest design, for handlers that run after an await or from a toast: never a render's stale copy.
  const cur = useRef<Design | null>(null);
  const setD = (d: Design) => { cur.current = d; setDesignState(d); guardLeave(); };
  const [saved, setSaved] = useState("");
  const savedRef = useRef("");
  const markSaved = (d: Design) => { savedRef.current = ops.serialize(d); setSaved(savedRef.current); guardLeave(); };
  // Every way out asks first (App's navigate, main.tsx's Back/links): set with the edit itself, not after its render,
  // so a field that commits as it loses focus to the back button is asked about too.
  const gone = useRef(false); // unmounted: a save that resolves later must not set a guard for a design no longer open
  const guardLeave = () => {
    if (gone.current) return;
    const d = cur.current;
    leave.guard = d && ops.serialize(d) !== savedRef.current
      ? () => app.confirm({ title: t("leave.title"), body: t("leave.body", { name: d.name }), ok: t("leave.leave"), cancel: t("leave.keep"), danger: true })
      : null;
  };
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const hist = useRef(new ops.History(100));
  const [, bump] = useState(0);
  const [page, setPage, pageRef] = useLive(0);
  const [sub, setSub, subRef] = useLive(0);
  const [sel, setSel] = useState<number | null>(null);
  const [focusIdx, setFocusIdx] = useState<number | null>(null);
  /** The tile picked up by keyboard (Enter): its places are shown while arrows walk it through them. */
  const [keyMove, setKeyMove] = useState<number | null>(null);
  const [mode, setModeState, modeRef] = useLive<"edit" | "try">("edit");
  /** The glass the preview is on when the user picked one; else the design's look decides. */
  const [glass, setGlass, glassRef] = useLive<"light" | "dark" | null>(null);
  const [oneToOne, setOneToOne] = useState(false);
  const [pageAsked, setPageAsked] = useState(0);  // counts the presses on the page's name: its settings come into view
  const [mtab, setMtab] = useState<"devices" | "screen" | "tile">("screen");
  const [remote, setRemote, remoteRef] = useLive<{ key: string; c: Compiled } | null>(null);
  // The new page after the last (HA-3), drawn by the renderer as an empty page of the design is: never saved.
  const [trail, setTrail] = useState<{ key: string; screen: Screen; laid: LaidPage } | null>(null);
  const shownLaid = useRef<LaidPage | null>(null);
  // The latest compile that had a screen: what Edit layout's renderer shows until the next one compiles.
  // (By board: the last screen for another board was for the old glass.)
  // `d`: the design it is of; `key`: that one's, where the browser made it.
  const [lastGood, setGood] = useState<{ board: string; c: Compiled; d: Design; key?: string } | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [replacing, setReplacing] = useState<number | null>(null);
  // A resize drag: `size` the tile would take.
  const [sizing, setSizing, sizingRef] = useLive<{ index: number; size: Size } | null>(null);
  // What each size does to the screen shown, compiled once per size however long the grip is held; `key`: that screen (fateKey).
  const fates = useRef({ key: "", of: new Map<Size, ResizeFate>() });
  const picturesRef = useRef<(s: Screen) => Screen>((s) => s); // a screen with the camera links it has now (HA-170)
  const [pick, setPick] = useState<Pick | null>(null);
  const [clockGone, setClockGone] = useState(false);
  const [showFindings, setShowFindings] = useState(false);
  const [save, setSave] = useState<SaveState>({ s: "idle" });
  const [conflict, setConflict] = useState<Design | null>(null);
  const [restore, setRestore] = useState<(Draft & { older: boolean }) | null>(null);
  const restoreRef = useRef<Draft | null>(null);
  restoreRef.current = restore;
  const [history, setHistory] = useState(false);
  const [sharing, setSharing] = useState(false), shareOff = useSharing().off;
  // A drawn screen added as a page (HA-174), and "Change with AI" on a drawing: its answer is in the design as a draft, as
  // long as nothing else was changed, with Keep and Undo.
  const [screensOpen, setScreensOpen] = useState(false);
  const [changing, setChanging] = useState<{ draft: string; page: number; i: number } | null>(null);
  const [changeDrafted, setChangeDrafted] = useState<string | null>(null);
  /** What the assistant's look told of itself (a look that did not happen, the keys it changed), shown with the draft's Keep and Undo. */
  const [draftedTold, setDraftedTold] = useState("");
  const [draftedLimit, setDraftedLimit] = useState<string>();
  const [panels, setPanels] = useState<Panel[]>([]);
  const [compare, setCompare] = useState(false);
  const [sizing_, setSizeOpen] = useState(false);
  const [install, setInstall] = useState(false);
  // The person's own themes (themes/subscribe), and Themes open over the editor.
  const [themes, setThemes, themesRef] = useLive<CustomTheme[]>([]);
  const [studio, setStudio] = useState(false);
  const [own, setOwn] = useState(false); // the sheet that hands the design to the person's own AI (HA-176)
  // What the AI line last answered, as the design reads once it is in: the line asks to keep or undo while it still does.
  const [drafted, setDrafted] = useState<string | null>(null);
  /* What an AI brought into this design that opens, unlocks or disarms: nothing of the design goes to a panel or is saved
   * until the person allows it once. It is read off the design as it is, so a tile taken out asks no more.  @req HA-294 */
  const [asks, setAsks, asksRef] = useLive<string[]>([]);
  const heldNow = () => (cur.current ? openIds(cur.current.pages, hass.states).filter((id) => asksRef.current.includes(id)) : []);
  const askFor = (before: Design, pages: Page[]) => {
    const had = openIds(before.pages, hass.states);
    setAsks([...new Set([...asksRef.current, ...openIds(pages, hass.states).filter((id) => !had.includes(id))])]);
  };
  const beforeDraft = useRef({ page: 0, pages: 1 });  // where the person was, and how many pages there were, before a draft was added
  const [assist, setAssist] = useState(false);
  const [ai, setAi] = useState(() => { try { const on = sessionStorage.getItem(aiKey(designId)) === "1"; sessionStorage.removeItem(aiKey(designId)); return on; } catch { return false; } });
  // The edge of the glass a drag is held at (HA-60): after a moment there, the page turns under the tile.
  const [edgeLit, setEdgeLit] = useState<-1 | 0 | 1>(0);
  const tryTurn = useRef<((step: 1 | -1) => boolean) | null>(null);
  const turnRef = useRef<(step: 1 | -1) => boolean>(() => false);
  /** The place a tile dropped on a page key takes: after the last tile of the page shown there. */
  const besideRef = useRef<(step: 1 | -1) => { page: number; sub: number } | null>(() => null);
  const [live, setLive] = useState("");
  const canvasApi = useRef<CanvasApi | null>(null);
  const [pictureFaults, setPictureFaults] = useState<PictureState[]>([]); // the glass says a picture did not load (HA-170)
  const [heldPictures, setHeldPictures] = useState<string[]>([]); // links into the home, which wait for a press
  const [gate] = useState(() => pictureGate(setHeldPictures));
  gate.of(designId);
  const preview = useRef<PreviewControl | null>(null);
  const setPreview = useCallback((c: PreviewControl | null) => (preview.current = c), []);
  // The compile last asked for, and the newest answer shown: an answer to an older request is not drawn.
  const asked = useRef({ key: "", seq: 0, shown: 0, made: 0 });
  const compilerInfo = useRef<CompilerInfo | null>(null); // the tile library in use and the scripts a tile can run (designs/compiler)
  const root = useRef<HTMLDivElement>(null);
  // The layout follows the room the editor really has, not the window's: Home Assistant's sidebar takes 256 px of it. Three columns need the
  // glass's column to be wide enough (TABS_BELOW, less the two side columns); below that the phone's layout, with its tabs, is used.
  const [hostW, setHostW] = useState(() => (typeof innerWidth === "number" ? innerWidth : 1280));
  useLayoutEffect(() => {
    const el = ((root.current?.getRootNode() as ShadowRoot | undefined)?.host as HTMLElement | undefined) ?? root.current?.parentElement;
    if (!el || typeof ResizeObserver === "undefined") return;
    const measure = () => { const w = el.getBoundingClientRect().width; if (w > 0) setHostW(w); };
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    measure();
    return () => ro.disconnect();
  }, [design === null]); // the editor's own element is there once the design is
  const narrow = windowNarrow || hostW < TABS_BELOW;
  const focusTile = useRef(false);

  useEffect(() => {
    let gone = false;
    api.getDesign(designId).then((d) => {
      if (gone) return;
      setD(d);
      markSaved(d);
      const s = readDraft(d.id);
      // A draft made on an older version is offered too, saying so: the save since stays in the history.
      if (s && ops.serialize(ops.withContent(d, s.content)) !== ops.serialize(d)) setRestore({ ...s, older: s.rev !== d.rev });
      else if (s) writeDraft(d.id, null);
    }).catch((e) => !gone && setLoadErr(e?.message ?? String(e)));
    return () => { gone = true; };
  }, [designId]);
  useSubscription(() => api.subscribePanels(setPanels), null, [api]);
  // The other displays' names: a rename to one of them says, as it is typed, the name it will be saved as (HA-56).
  const [others, setOthers] = useState<string[]>([]);
  useSubscription(() => api.subscribeDesigns((all) => setOthers(all.filter((d) => d.id !== designId).map((d) => d.name))), null, [api, designId]);
  const [typed, setTyped] = useState<string | null>(null);
  useSubscription(() => api.subscribeThemes(setThemes), null, [api]);
  useEffect(() => {
    let gone = false;
    api.compiler?.().then((info) => {
      if (!gone) compilerInfo.current = info;
    }).catch(() => { /* an integration without it: no library to compare, no scripts to offer */ });
    return () => { gone = true; };
  }, [api]);
  // What tiles take and entities offer (HA-5): asked again as a picker opens, so a new entity is known.
  const [wiring, setWiring, wiringRef] = useLive<Wiring | null>(null);
  const askWiring = useCallback(() => { api.wiring?.().then(setWiring).catch(() => { /* none: nothing is narrowed */ }); }, [api]);
  useEffect(askWiring, [askWiring]);

  const dirty = !!design && ops.serialize(design) !== saved;
  // An edit taken back by another leaves the bar where it is: gone, the click meant for Save would land on what is behind.
  const editedOver = useRef<string>();
  if (dirty) editedOver.current = saved;
  const undone = !dirty && !!saved && editedOver.current === saved;
  /** "Differs: 1 tile removed, display settings." for the offer to restore. */
  const draftSummary = (d: Design, draft: ops.Content) => {
    const x = ops.draftDiff(ops.content(d), draft);
    const parts = [
      x.added && t("editor.diff_added", { n: x.added }), x.removed && t("editor.diff_removed", { n: x.removed }),
      x.changed && t("editor.diff_changed", { n: x.changed }), x.moved && t("editor.diff_moved"), x.settings && t("editor.diff_settings"),
    ].filter(Boolean);
    return t("editor.diff", { what: parts.join(", ") });
  };
  // The tab's close asks too; leaving the page without asking (HA's sidebar) keeps the changes for the next open.
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ""; };
    if (dirty) window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  // Kept as it is made (half a second after the last edit), not only on the way out: a reload or a crash has none.
  // While a kept draft is still offered nothing is written, so it is never overwritten before it is answered.
  const endName = useRef<(() => void) | null>(null); // the name being typed on the glass is kept before anything else changes the design, or the editor goes (HA-213)
  const keepDraft = () => {
    const d = cur.current;
    if (!d || restoreRef.current) return;
    writeDraft(d.id, ops.serialize(d) !== savedRef.current ? { rev: d.rev, at: Date.now(), content: ops.content(d), ...(asksRef.current.length ? { asks: asksRef.current } : {}) } : null);
  };
  useEffect(() => {
    if (!design) return;
    const timer = setTimeout(keepDraft, 500);
    return () => clearTimeout(timer);
  }, [design, saved, restore, asks]);
  useEffect(() => {
    window.addEventListener("pagehide", keepDraft);
    return () => { window.removeEventListener("pagehide", keepDraft); endName.current?.(); gone.current = true; leave.guard = null; keepDraft(); };
  }, []);

  const [viewPicked, setViewPicked] = useState<string>(); // the panel it is looked at on, once picked
  /** The board it was designed for, as a panel of that size announces it; or the panel it is looked at on. */
  const boardOf = (d: Design) => { const b = boardById(boards, d.board); return shownOn(b, panels, d.id, viewedOn(b, panels, d.id, viewPicked)); };
  // One object while its inputs hold: shownOn makes a new one, and the glass and the local compile key on it.
  const board = useMemo(() => (design ? boardOf(design) : boardById(boards, undefined)), [design?.board, design?.id, boards, panels, viewPicked]);
  const made = design && boardById(boards, design.board), elsewhereOn = made ? otherSizes(made, panels, design.id) : [];
  const viewOn = made ? viewedOn(made, panels, design.id, viewPicked) : "";
  /** One press from the size it was designed for to a panel of another size that shows it: the view alone, never the design. */
  const viewAs = made && elsewhereOn.length > 0 && (
    <div class="seg view" role="group" aria-label={t("size.view")}>
      {[{ panel_id: "", name: made.name }, ...elsewhereOn].map((x) => (
        <button aria-pressed={viewOn === x.panel_id} title={x.name} onClick={() => { setViewPicked(x.panel_id); setSub(0); }}><span>{x.name}</span></button>))}
    </div>
  );
  // A custom theme's saved version is part of what is drawn: a save of the theme draws the glass again.
  const keyOf = (d: Design) => {
    const own = idOf(d.theme);
    const x = own ? themesRef.current.find((y) => y.id === own) : undefined;
    return JSON.stringify([d.pages, d.board, boardOf(d).id, boardOf(d).caps, d.theme, d.look, d.layout, x && [x.rev, x.pin, x.key]]);
  };
  // The editor's own layout at once; the integration's compile (the authority) replaces it when it answers.
  const key = design ? keyOf(design) : "";
  const local = useMemo(() => (design ? localCompile(design, board, hass) : null), [key, board, hass.states]);
  // A look the glass toggle wears light or dark: Home Assistant's (which follows its mode), or a custom theme with a light
  // and a dark variant. Light and Dark are one mode each: the glass is what the Theme select says, never the other.
  const haLookOf = (d: Design) => (d.theme ?? "ha") === "ha" || paired(themesRef.current.find((x) => x.id === idOf(d.theme)));
  const haLook = !design || haLookOf(design);
  // Edit layout draws on the panel's renderer, sent the compiled screen of the page shown, with the bound values as
  // they are now; an empty design page has no screen of its own (-1): the editor draws its hint.
  const shownOf = (c: Compiled, d: Design, pg: number, sb: number) => { const all = pagesOf(c, d, pg); return all[Math.min(sb, all.length - 1)]; };

  /**
   * Compiles the latest design for the page shown and, on the renderer, draws the answer as soon as it comes: called
   * by an edit's handler (before the editor renders again) and after any render that changed what is shown; the
   * same request twice is sent once. @req HA-1
   */
  const compileOpts = (d: Design, pg: number) => {
    const caps = boardOf(d).caps;
    return { ...(pg >= 0 ? { page: pg, preview: true, glass: (haLookOf(d) && glassRef.current) || undefined } : {}), ...(caps?.length ? { caps } : {}) };
  };
  const requestTrail = (d: Design) => {
    const k = keyOf(d);
    if (trailRef.current?.key === k) return;
    const withNew = ops.addPage(d, ""), b = boardOf(d);
    const at = pagesOf(localCompile(withNew, b, hass), withNew, withNew.pages.length - 1)[0]?.page ?? 0;
    asked.current.key = ""; // the page shown before is asked for again when it is turned back to
    const seq = ++asked.current.seq;
    api.compile(withNew, b.id, compileOpts(withNew, at)).then((c) => {
      const laid = c.layout?.find((l) => l.page === c.screen?.page);
      if (seq !== asked.current.seq || !c.screen || !laid) return; // the editor's own cell, as before
      setTrail(trailRef.current = { key: k, screen: c.screen, laid });
      preview.current?.show(c.screen, laid);
    }).catch(() => { /* the editor's own cell */ });
  };
  const base = useRef<{ board: string; c: Compiled; d: Design } | null>(null); // Home Assistant's last screen, whose frame the browser's own take
  const meanwhile = (from: { d: Design; c: Compiled }, d: Design, b: Board, c: Compiled, pg: number) => {
    const at = c.layout.find((l) => l.page === pg);
    return from.c.screen && at ? interim(from.c.screen, from.d, d, at, c.pages, gridFor(b, at, headerOf(d)), b.touch, (x) => x.name || (x.entity ? friendlyName(hass, x.entity) : t("drawing.name")), (x, tid, icon) => {
      const st = hass.states[x.entity ?? ""], own = D.kinds.icons;
      if (!st) return null;
      const size = tileSize(x, st), alone = size === "2x2" && d.pages.some((p) => p.tiles.length === 1 && p.tiles[0] === x);
      return make(x, tid, size, x.tile ?? kindFor(st), hass, icon ?? `mdi:${own[`${st.attributes.device_class}.`] ?? own[domainOf(st.entity_id)] ?? "information-outline"}`, x.name || friendlyName(hass, st.entity_id), compilerInfo.current?.texts ?? {}, alone);
    }) : null;
  };
  const trailRef = useRef<{ key: string; screen: Screen; laid: LaidPage } | null>(null);
  const request = () => {
    const d = cur.current;
    if (!d || api.kind === "mock") return;
    if (boards === FALLBACK_BOARDS && d.board && boardById(boards, d.board).id !== d.board) return; // its screen comes with Home Assistant's list: e-paper is not drawn as a colour screen first
    if (pageRef.current >= d.pages.length) return requestTrail(d);
    const b = boardOf(d);
    const k = keyOf(d);
    // The page's placement: from an answer to this design, else the editor's own layout.
    const r = remoteRef.current;
    const mine = r?.key === k && r.c.layout?.length ? r.c : localCompile(d, b, hass);
    const want = shownOf(mine, d, pageRef.current, subRef.current).page;
    const opts = compileOpts(d, want);
    const rk = JSON.stringify([k, opts]);
    if (rk === asked.current.key) return;
    const seq = ++asked.current.seq;
    asked.current.key = rk;
    // The edit itself is on the glass at once; the answer replaces it.
    const g = base.current, alike = (x: Design) => JSON.stringify([x.id, x.board, x.theme, x.look]);
    const screen = g?.c.screen && g.board === d.board && (g.d !== d || g.c.screen.page !== want) && alike(g.d) === alike(d) ? meanwhile(g, d, b, mine, want) : null;
    if (screen) {
      asked.current.made = seq;
      setGood({ board: d.board, c: { ...mine, screen }, d, key: k });
      if (!sizingRef.current) preview.current?.show(picturesRef.current(screen), mine.layout.find((l) => l.page === want)!);
    }
    // On the glass of the panel showing it (shownOn), as that panel compiles it; the design keeps its own board.
    api.compile(d, b.id, opts).then((c) => {
      if (seq < asked.current.shown) return;
      asked.current.shown = seq;
      setRemote({ key: k, c });
      if (!c.screen || !c.layout?.length) return;
      base.current = { board: d.board, c, d };
      if (seq < asked.current.made) return; // a later edit or page is on the glass already: this one would take it back
      setGood({ board: d.board, c, d });
      const laid = c.layout.find((l) => l.page === c.screen!.page);
      // While a grip is held the glass shows the size it is at; this screen is drawn again once it is let go.
      if (want >= 0 && laid && !sizingRef.current) preview.current?.show(picturesRef.current(c.screen), laid);
    }).catch(() => { if (asked.current.key === rk) asked.current.key = ""; });
  };
  // What an edit's handler didn't ask for (a page or glass picked): asked here, before the
  // browser paints.
  useLayoutEffect(request);
  // A compile that failed has no layout: keep drawing ours, with its findings, so the problem can be fixed.
  const answer = remote?.key === key ? remote.c : null;
  const compiled: Compiled | null = !local ? null : answer?.layout?.length ? answer : answer ? { ...local, findings: [...answer.findings, ...local.findings] } : local;
  const want = design && compiled ? shownOf(compiled, design, page, sub).page : 0;
  // An empty page has no screen of its own: no renderer, the editor's hint.
  const trailing = !!design && page >= design.pages.length && trail?.key === key;
  const blank = want < 0 && !trailing;
  // The renderer drew the page but named no tile boxes: no hit targets, said under the canvas. Its own state is on the glass.
  const [noTiles, setNoTiles] = useState(false);
  const compiledRef = useRef(compiled);
  compiledRef.current = compiled;
  // The page the glass shows is the panel's: a page it turned to (an edge swipe, a step, a dot) is where the editor goes,
  // and Try it's session goes on from there; only a page the editor turns to itself starts the session there (no echo: PR 132).
  const tried = design && compiled ? triedPages(compiled, design) : [];
  const [tryPage, setTryPage] = useState(0);
  const followed = useRef<number | null>(null);
  useLayoutEffect(() => {
    const glass = followed.current === want;
    followed.current = null;
    if (!glass) setTryPage(Math.max(0, tried.indexOf(want)));
  }, [want, mode]);
  const followGlass = useCallback((turned: PageTurn) => {
    // Edit layout: a step on the glass (its edge swipe) is the editor's turn, which goes on to the new page, never round.
    if (modeRef.current === "edit" && (turned.verb === "page.next" || turned.verb === "page.prev")) { turnRef.current(turned.verb === "page.next" ? 1 : -1); return; }
    const turn = turned;
    const d = cur.current, c = compiledRef.current;
    if (!d || !c || c.pages < 2) return;
    const on = modeRef.current === "try" ? triedPages(c, d) : Array.from({ length: c.pages }, (_, k) => k), n = on.length;
    const at = Math.max(0, on.indexOf(shownOf(c, d, pageRef.current, subRef.current).page));
    const to = on[turn.verb === "page.next" ? (at + 1) % n : turn.verb === "page.prev" ? (at - 1 + n) % n
      : turn.value !== undefined ? Math.max(0, Math.min(n - 1, Math.floor(turn.value))) : at] ?? null;
    const where = to === null || to === on[at] ? null : designPageOf(c, d, to);
    if (!where) return;
    followed.current = modeRef.current === "try" ? to : null; // no session goes on in Edit layout
    setPage(where.page);
    setSub(where.sub);
    setSel(null);
  }, []);

  // A warning is raised once, as it first appears or when it changes, then stays a quiet count; never a modal. @req HA-13
  const [fresh, setFresh] = useState<Finding[]>([]);
  // A drawing's readings are templates by design: that they are not checked is no news to the person (HA-171).
  const tilesNow = design?.pages.flatMap((p) => p.tiles) ?? [];
  const checked = (compiled?.findings ?? []).filter((f) => !(f.code === "binding_override" && f.index != null && isDrawing(tilesNow[f.index])));
  // HA-170: the camera pictures of the screen shown, as links for this browser. Until an edit's own screen is compiled it is
  // the last one: asked for anew at every edit, a picture would go from the glass for a moment.
  const lastPictured = answer ? answer.screen : (lastGood && lastGood.board === design?.board ? lastGood.c : compiled)?.screen;
  // While a grip is held it is the design at that size: a camera moving in from another screen has its picture too, and
  // letting go asks for nothing new.
  const heldAt = sizing ? fates.current.of.get(sizing.size) : undefined, previewed = heldAt?.compiled.screen && !heldAt.away.includes(sizing!.index) ? heldAt : null;
  const pictured = previewed ? previewed.compiled.screen : lastPictured;
  const { overlay: withPictures, missing: noPicture } = usePictures(api, previewed?.design ?? design, board.id, pictured?.page ?? page, (pictured as { bindings?: Record<string, unknown> } | null | undefined)?.bindings);
  picturesRef.current = withPictures;
  // Each camera without a picture, by name and why. One the list already calls unavailable or missing is not said twice.
  const pageStart = (design?.pages ?? []).slice(0, page).reduce((n, p) => n + p.tiles.length, 0), pageEnd = pageStart + (design?.pages[page]?.tiles.length ?? 0);
  const here = (i: number | null | undefined) => i != null && i >= pageStart && i < pageEnd;
  const offline = new Set(checked.filter((f) => f.index != null && (f.code === "binding_unavailable" || f.code === "missing_entity") && String(tilesNow[f.index]?.entity ?? "").startsWith("camera.")).map((f) => f.index!));
  // The tile a camera is on: the one its key names while that is still this camera's, else the drawing that holds it.
  const holds = (x: Tile | undefined, camera: string) => !!x && (x.entity === camera || (isDrawing(x) && JSON.stringify(x).includes(JSON.stringify(camera))));
  const missing: (Finding & { who?: string })[] = noPicture.flatMap((m) => {
    if (!m.camera) return [{ severity: "warning" as const, code: "camera_no_picture", message: pictureWords({ slot: -1, state: "failed", code: "refused", reason: m.reason }, t) }];
    const named = m.index != null && holds(tilesNow[m.index], m.camera) ? m.index : tilesNow.findIndex((x) => holds(x, m.camera!));
    if (named >= 0 && offline.has(named)) return [];
    const tile = tilesNow[named], who = (tile?.entity === m.camera && tile.name) || friendlyName(hass, m.camera);
    return [{ severity: "warning" as const, code: "camera_no_picture", ...(tile ? { index: named } : {}), who, message: missingWords(m.reason, t, who) }];
  });
  const onGlass = missing.filter((f) => f.index == null || here(f.index));
  const unexplained: Finding[] = unnamed(pictureFaults, onGlass.length + [...offline].filter(here).length).map((f) => ({ severity: "warning", code: "camera_no_picture", message: pictureWords(f, t) }));
  const pictureFindings = [...missing, ...unexplained];
  // The note over the glass is short: one camera with its reason, several by name; the list has every reason, and while it is open there is no note.
  const pictureNote = [onGlass.length > 1 && onGlass.every((f) => f.who) ? t("picture.none", { names: [...new Set(onGlass.map((f) => f.who))].join(", ") }) : onGlass.map((f) => f.message).join(" "),
    ...new Set(unexplained.map((f) => f.message))].filter(Boolean).join(" ");
  const allFindings = [...checked, ...pictureFindings];
  const warned = allFindings.filter((f) => f.severity !== "info");
  const warnKey = (f: Finding) => {
    const flat = design?.pages.flatMap((p) => p.tiles) ?? [];
    return [f.code, (f.index != null && flat[f.index]?.entity) || (f.index ?? f.name), (f as { binding?: string }).binding ?? ""].join("|");
  };
  const warnedNow = JSON.stringify(warned.map((f) => [warnKey(f), f.message]));
  useEffect(() => {
    if (!design) return;
    let seen: Record<string, string> = {};
    try { seen = JSON.parse(localStorage.getItem(seenKey(design.id)) ?? "{}") ?? {}; } catch { /* storage blocked or bad */ }
    const news = warned.filter((f) => seen[warnKey(f)] !== f.message);
    try { localStorage.setItem(seenKey(design.id), JSON.stringify(Object.fromEntries(warned.map((f) => [warnKey(f), f.message])))); } catch { /* storage blocked */ }
    if (news.length) setFresh(news);
  }, [design?.id, warnedNow]);
  // An AI's draft waits for Keep or Undo first: the note would lie over them on a phone.
  const undecided = design ? [drafted, changeDrafted].some((d) => d && d === ops.serialize(design)) : false;
  // Only what is still so: undoing the draft takes its warnings with it.
  const news = fresh.filter((f) => warned.some((w) => warnKey(w) === warnKey(f) && w.message === f.message));
  const noteShown = mode === "edit" && news.length > 0 && !undecided;
  useEffect(() => { if (!noteShown) return; const id = setTimeout(() => setFresh([]), 8000); return () => clearTimeout(id); }, [fresh, noteShown]);

  // Undo, redo and save from anywhere in the editor that isn't a text field (the latest handlers, via `keys`).
  const keys = useRef<{ undo: () => void; redo: () => void; save: () => void }>({ undo() {}, redo() {}, save() {} });
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      // Also with nothing focused (a click on a bare part of the page puts focus on the body): the editor is the page.
      const loose = e.target === document.body || e.target === document.documentElement;
      if (!(e.ctrlKey || e.metaKey) || !root.current?.isConnected || !(loose || e.composedPath().includes(root.current))) return;
      if (TYPING((root.current.getRootNode() as ShadowRoot)?.activeElement ?? null)) return;
      const z = e.key.toLowerCase() === "z", y = e.key.toLowerCase() === "y";
      if (z && !e.shiftKey) { e.preventDefault(); keys.current.undo(); }
      else if ((z && e.shiftKey) || y) { e.preventDefault(); keys.current.redo(); }
      else if (e.key.toLowerCase() === "s") { e.preventDefault(); keys.current.save(); }
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, []);
  // Keep keyboard focus on the tile being moved or walked to.
  useEffect(() => {
    if (!focusTile.current || focusIdx == null) return;
    focusTile.current = false;
    (root.current?.querySelector(`.tile[data-index="${focusIdx}"]`) as HTMLElement | null)?.focus();
  });

  const say = (m: string) => { setLive(""); setTimeout(() => setLive(m), 20); };

  if (loadErr) {
    return (
      <>
        <div class="top">
          <button class="icb" aria-label={t("editor.back")} title={t("editor.back")} onClick={() => navigate("")}><Icon name="arrow-left" /></button>
          <h1>{t("editor.back")}</h1>
        </div>
        <div class="pad"><div class="alert err" role="alert"><Icon name="alert-circle-outline" />{t("common.error", { reason: loadErr })}</div></div>
      </>
    );
  }
  const held = design ? opensSaid(heldNow(), hass.states, t) : "";
  const onPanel = useLivePreview(design, page, panels, (design && haLookOf(design) && glass) || undefined, held && t("save.held"));
  if (!design || !compiled) return <div class="pad muted" aria-busy="true">{t("common.loading")}</div>;

  const flat = design.pages.flatMap((p) => p.tiles);
  const firstIndex = flatIndex(design, page, 0);
  const subs = pagesOf(compiled, design, page);
  const shownSub = Math.min(sub, subs.length - 1);
  const laid = subs[shownSub] ?? { page: 0, tiles: [] };
  // Every screen the glass turns through (HA-60), then the editor-only new page after the last (HA-3).
  const screens = [...design.pages.flatMap((_, i) => pagesOf(compiled, design, i).map((__, k) => ({ page: i, sub: k }))), { page: design.pages.length, sub: 0 }];
  const atScreen = Math.max(0, screens.findIndex((x) => x.page === Math.min(page, design.pages.length) && x.sub === (page >= design.pages.length ? 0 : shownSub)));
  /** The number of design page `at` among all the panel turns through, as its dots count them: one number everywhere. */
  const pageTitle = (i: number) => design.pages[i]?.title || t("editor.page_n", { n: pageNo(i) });
  const pageNo = (at: number): number => screens.findIndex((x) => x.page === Math.min(at, design.pages.length) && x.sub === 0) + 1;
  /** Where the glass is, in the fewest words. */
  const whereOf = (at: number, k: number): string => {
    if (at >= design.pages.length) return t("editor.page_new");
    const title = pageTitle(at), of = screens.length - 1;
    return of > 1 ? t("editor.where.pages", { n: pageNo(at) + k, of, page: title }) : title;
  };
  /** Turns the glass one screen on or back, never round; false where there is none that way. */
  const turn = (step: 1 | -1): boolean => {
    const to = screens[atScreen + step];
    if (!to) return false;
    if (to.page !== pageRef.current) setSel(null); // another page: its tiles are others; a screen on keeps the selection
    setPage(to.page);
    setSub(to.sub);
    say(whereOf(to.page, to.sub));
    return true;
  };
  turnRef.current = turn;
  besideRef.current = (step) => screens[atScreen + step] ?? null;
  /** Shows design page `at` from its start: the page a selected key opens (HA-60). No edit. */
  const goTo = (at: number) => {
    setSel(null);
    setPage(at);
    setSub(0);
    say(whereOf(at, 0));
    root.current?.querySelector<HTMLElement>("section.center")?.focus({ preventScroll: true }); // the key that led here is gone
  };
  /** A new empty page after the last, shown at once, so a user sees where its tiles will go. */
  const addPageHere = () => {
    const at = design.pages.length;
    edit((d) => ops.addPage(d, t("editor.page_n", { n: pageNo(at) })), t("editor.page_added", { n: pageNo(at) }));
    setSel(null);
    setPage(at);
    setSub(0);
  };
  shownLaid.current = laid;
  const g = gridFor(board, laid, headerOf(design));
  // A "+" or a drop gives the tile that cell (HA-50), which only the page's first screen has; elsewhere it says the order.
  const inCells = (l: LaidPage) => placesFreely(l, board) && !design.pages[page]?.form && subRef.current === 0;
  const findings = new Map<number, Finding>();
  const sev = { error: 3, warning: 2, info: 1 } as const;
  for (const f of [...checked, ...missing]) if (f.index != null && (!findings.has(f.index) || sev[f.severity] > sev[findings.get(f.index)!.severity])) findings.set(f.index, f);
  const errors = allFindings.filter((f) => f.severity === "error");
  const issues = warned;
  const nameOf = (tile?: Tile) => tile?.name || (tile?.entity ? friendlyName(hass, tile.entity) : isDrawing(tile) ? t("drawing.name") : tile?.tile ?? "");
  const humanFinding = (f: Finding): string => {
    const tile = f.index != null ? flat[f.index] : undefined;
    if (f.code === "missing_entity") return t("finding.missing_entity", { entity: tile?.entity ?? f.message });
    if (f.code === "by_hand") return f.name ? t("finding.by_hand", { name: f.name }) : t("finding.by_hand_around");
    if (f.code === "binding_mismatch") { // what it doesn't offer, in words; the check's message is the inspector's wiring detail
      const m = mismatchOf(tile, f.binding);
      return t(m.smaller ? "finding.binding_mismatch" : "finding.binding_mismatch_any", { name: nameOf(tile), what: t(`finding.what.${m.what}` as Key) });
    }
    if (f.code === "binding_missing") { // what it uses, in HA's ids; the check's message is the inspector's wiring detail
      const what = f.attribute && f.entity ? "attribute" : f.entity ? "entity" : f.service ? "action" : null;
      const key = (what ? `finding.binding_missing_${what}` : "finding.binding_missing") as Key;
      return t(key, { name: nameOf(tile), entity: f.entity ?? "", attribute: f.attribute ?? "", service: f.service ?? "" });
    }
    if (FINDING[f.code]) return t(FINDING[f.code], { name: nameOf(tile), detail: f.message });
    return f.message; // a check this release doesn't know: the integration's own words
  };
  // An undo, a page turned or another glass while the grip is held is another screen.
  const fateKey = (screenPage: number) => JSON.stringify([keyOf(cur.current!), screenPage, glassRef.current]);
  const fateOf = (index: number, size: Size, screen: LaidPage): ResizeFate | null => {
    const at = fromFlat(design, index);
    if (!at || !good) return null;
    const fk = fateKey(screen.page);
    if (fates.current.key !== fk) fates.current = { key: fk, of: new Map() };
    if (size === tileSize(flat[index], hass.states[flat[index].entity ?? ""])) return { design, compiled: good, laid: screen, shifted: [], away: [] };
    const all = fates.current.of, had = all.get(size);
    if (had) return had;
    const f = resizeFate(design, board, hass, at, index, size, screen);
    const early = meanwhile({ d: design, c: good }, f.design, board, f.compiled, screen.page); // until the integration's own comes
    if (early) f.compiled = { ...f.compiled, screen: early };
    all.set(size, f);
    queueMicrotask(() => bump((n) => n + 1)); // its cameras' links are asked for by the next render (usePictures, above)
    // The integration's own is drawn as it comes.
    if (api.kind !== "mock") {
      api.compile(f.design, board.id, compileOpts(f.design, screen.page)).then((c) => {
        const laid = c.layout?.find((l) => l.page === c.screen?.page);
        if (all !== fates.current.of || !c.screen || !laid || c.screen.page !== screen.page) return;
        all.set(size, { ...f, ...resizeFate(design, board, hass, at, index, size, screen, () => c) });
        bump((n) => n + 1);
      }).catch(() => { /* the screen as it is, with the words */ });
    }
    return f;
  };
  const good = lastGood?.board === design.board ? { ...lastGood.c, key: lastGood.key } : null;
  const still = good?.screen ? { screen: good.screen, laid: good.layout.find((l) => l.page === good.screen!.page) ?? { page: good.screen.page, tiles: [] } } : null;
  // A resize drag: the glass shows the design as the size would leave it, compiled as the edit on release compiles it, so
  // letting go changes nothing on it. A tile that leaves the screen stays in view until then, on the screen as it is.
  const fate = sizing && still ? fateOf(sizing.index, sizing.size, still.laid) : null;
  const leaves = !!fate && fate.away.includes(sizing!.index);
  const shown = trailing && trail ? { screen: trail.screen, laid: trail.laid }
    : fate?.compiled.screen && !leaves ? { screen: fate.compiled.screen, laid: fate.laid } : still;
  const drawn = shown && { ...shown, screen: withPictures(shown.screen), old: !answer && !trailing && !fate && good?.key !== key };
  const moved = movedUp(fate?.compiled.screen && !leaves ? fate.compiled : compiled);
  // The words for a resize: what it does to the other tiles, or why the glass refuses the size.
  const sizingMark = ((): MarkSpec["sizing"] => {
    if (!sizing || !fate) return null;
    const size = sizing.size.replace("x", "×");
    const away = fate.away.filter((i) => i !== sizing.index).length;
    const tag = leaves ? t("editor.size.itself", { size }) : away ? t("editor.size.away", { size, n: away }) : fate.shifted.length ? t("editor.size.moves", { size, n: fate.shifted.length }) : size;
    return { index: sizing.index, tag, leaves };
  })();

  /** One undo step: `fn` of the latest design. */
  /**
   * The screen an edit leaves in view (HA-2): the one holding `index` of `next` when given (a tile moved: the selection),
   * else
   * the one holding the tile that was top-left of the screen shown, followed through the edit (or, removed, the tile
   * that takes its place). @req HA-2
   */
  const keepInView = (prev: Design, fn: (d: Design) => Design, next: Design, index?: number | null) => {
    if (pageRef.current >= prev.pages.length) return; // the trailing new page: a pick there says where to go
    let at = index;
    if (at == null) {
      // The screen shown now (a ref: an undo toast runs this long after its render).
      const top = [...(shownLaid.current?.tiles ?? [])].sort((a, b) => a.row - b.row || a.col - b.col)[0];
      if (!top) return;
      // Follow the tile: tag every tile, replay the edit, find the tag.
      let k = 0;
      const tagged = { ...prev, pages: prev.pages.map((p) => ({ ...p, tiles: p.tiles.map((x) => ({ ...x, [FOLLOW]: k++ })) })) };
      let n = 0;
      for (const p of fn(tagged).pages) for (const x of p.tiles) { if ((x as Record<string, unknown>)[FOLLOW] === top.index) at = n; n++; }
      if (at == null) {
        // It went: the tile that takes its place on the same page, else (the page empty) that page's first screen.
        const pg = fromFlat(prev, top.index)?.page ?? pageRef.current;
        const len = next.pages[pg]?.tiles.length ?? 0;
        if (!len) { setPage(Math.min(pg, next.pages.length - 1)); setSub(0); return; }
        at = flatIndex(next, pg, Math.min(top.index - flatIndex(prev, pg, 0), len - 1));
      }
    }
    if (at != null && at >= 0) show(next, at);
  };
  /** Turns the glass to the screen of `next` the tile `at` is on. */
  const show = (next: Design, at: number) => {
    const place = fromFlat(next, at);
    if (!place) return;
    const b = boardOf(next);
    const subs = pagesOf(localCompile(next, b, hass), next, place.page);
    setPage(place.page);
    setSub(Math.max(0, subs.findIndex((lp) => lp.tiles.some((t) => t.index === at))));
  };
  /** `own` false: the content is not from this person's hand (an AI's answer, a saved or restored screen): their yes to
   * control devices in Try it does not cover it (HA-34). */
  const edit = (fn: (d: Design) => Design, announce?: string, show?: (next: Design) => number, own = true) => {
    endName.current?.();
    const prev = cur.current!;
    const next = fn(prev);
    if (ops.serialize(next) === ops.serialize(prev)) return;
    hist.current.push(prev);
    keepInView(prev, fn, next, show?.(next));
    // Before this handler's own state changes queue the editor's render: the compile goes out first, once the handler
    // has also moved to the page it lands on.
    queueMicrotask(request);
    if (own) vouchEdit(hass, prev, next);
    setD(next);
    setSave({ s: "idle" });
    if (announce) say(announce);
  };
  const step = (c: ops.Content | null) => {
    if (!c) return;
    queueMicrotask(request);
    setD(ops.withContent(cur.current!, c));
    setOffer(null); // the places may be others now
    // An undone page takes its tab with it: stay on a page that is there (the trailing new page at most).
    if (pageRef.current > c.pages.length) { setPage(c.pages.length); setSub(0); }
    // The settings stay those of the tile they were of, wherever it stands now, and the glass shows it.
    if (sel != null && flat[sel]) {
      const all = c.pages.flatMap((p) => p.tiles), same = (x: Tile, ...but: (keyof Tile)[]) => JSON.stringify({ ...x, ...Object.fromEntries(but.map((k) => [k, undefined])) });
      const is = (x: Tile | undefined, but: (keyof Tile)[]) => !!x && same(x, ...but) === same(flat[sel], ...but), look: (keyof Tile)[] = ["at", "size", "name", "icon"];
      // Its own place first: a design may have the same device twice.
      const to = is(all[sel], look) ? sel : [[], ["at"] as (keyof Tile)[], look].map((but) => all.findIndex((x) => is(x, but))).find((i) => i >= 0);
      setSel(to ?? null);
      if (to != null) show(ops.withContent(cur.current!, c), to);
    }
    bump((n) => n + 1);
  };
  const undo = () => { editedOver.current = undefined; endName.current?.(); step(hist.current.undo(cur.current!)); };
  const redo = () => { editedOver.current = undefined; endName.current?.(); step(hist.current.redo(cur.current!)); };
  const selPlace = sel != null ? fromFlat(design, sel) : null;
  const [renameNow, setRenameNow] = useState<{ index: number; n: number } | null>(null); // the phone's Rename key (HA-213)
  // The tile just added, by what it is and not where it is: its name is offered for a change (HA-213). The offer is the
  // selected tile's alone: it ends when another tile is selected, also one of the same device, and with an undo; a move
  // of the added tile keeps it (`from`: where the tile now at `index` was).
  const [offer, setOffer] = useState<string | null>(null);
  const offered = offer != null && sel != null && offerKey(flat[sel] ?? {}) === offer ? sel : null;
  useEffect(() => { if (offered == null) setOffer(null); }, [offered == null]);
  const select = (index: number | null, focus = false, from = index) => {
    if (from !== sel) setOffer(null);
    setSel(index);
    if (!focus) setKeyMove(null); // only the keyboard picks a tile up
    if (index != null) setFocusIdx(index);
    focusTile.current = focus;
  };

  /** `d` with the trailing new page (HA-3) made real when `pg` is it: a drop or a pick there starts a page. */
  const withPage = (d: Design, pg: number) => (pg >= d.pages.length ? ops.addPage(d, t("editor.page_n", { n: pageNo(d.pages.length) })) : d);
  const addAt = (entityId: string, at: Spot) => {
    const kind = tileKind(entityId); // a widget (`tile:clock`) has no entity
    const tile = { ...(kind ? { tile: kind } : newTile(entityId, hass.states[entityId])), ...(at.cell ? { at: at.cell } : {}) };
    const label = kind ? t(`setup.tile.${kind}` as Key) : friendlyName(hass, entityId);
    const d = cur.current!;
    const i = Math.min(at.i, d.pages[at.page]?.tiles.length ?? 0);
    // On the page shown the view stays (HA-2); dropped on another page's tab or the trailing new page, it follows the tile.
    edit((x) => ops.addTile(withPage(x, at.page), at.page, i, tile), t("editor.added", { name: label }),
      // Where the tabs are used the person looks at the result at once, so the glass turns to the screen the new tile is on.
      at.page !== pageRef.current || narrow ? (next) => flatIndex(next, at.page, 0) + i : undefined);
    select(flatIndex(d, at.page, 0) + i);
    setOffer(offerKey(tile));
    if (narrow) setMtab("screen");
  };
  const append = (entityId: string) => addAt(entityId, { page, i: cur.current!.pages[page]?.tiles.length ?? 0 });
  const removeAt = (index: number) => {
    const at = fromFlat(cur.current!, index);
    if (!at) return;
    const tile = flat[index];
    const name = nameOf(tile);
    edit((d) => ops.removeTile(d, at), t("editor.removed", { name }));
    // The last clock gone while the header shows the time: the inspector says where that time comes from (HA-143).
    setClockGone(tile.tile === "clock" && !flat.some((x, k) => k !== index && x.tile === "clock"));
    setSel(null);
    setKeyMove(null);
    // Undo this removal, whatever came after: put the tile back where it was (or at the end of what's left).
    toast(t("editor.removed", { name }), {
      label: t("editor.undo_toast"),
      run: () => (setOffer(null), edit((d) => {
        const pg = Math.min(at.page, d.pages.length - 1);
        return ops.addTile(d, pg, pg === at.page ? at.i : d.pages[pg].tiles.length, tile);
      }, t("editor.added", { name }), undefined, false)),
    });
  };
  const moveTo = (index: number, to: Spot) => {
    endName.current?.(); // before the design is read: what is worked out from it holds the name
    const d = cur.current!;
    const from = fromFlat(d, index);
    if (!from) return;
    if (to.cell && from.page === to.page) {
      // Placed in a free cell of its own page: its order stays, its cell is the one given (HA-50).
      const [col, row] = to.cell;
      edit((x) => ops.placeTile(x, from, to.cell), t("editor.placed", { name: nameOf(flat[index]), col: col + 1, row: row + 1 }));
      select(index, true);
      return;
    }
    if (from.page === to.page && (to.i === from.i || to.i === from.i + 1)) return;
    // The last page's only tile onto the trailing new page would leave an empty page behind, and move nothing.
    if (to.page >= d.pages.length && from.page === d.pages.length - 1 && d.pages[from.page].tiles.length === 1) return;
    if (from.page !== to.page && !to.cell) { // as if it was dropped on that page
      const r = dropDesign(d, { from: index }, { page: to.page, i: to.i }), at = r && fromFlat(r.design, r.index);
      if (!r || !at) return;
      edit(() => r.design, t("editor.moved", { name: nameOf(flat[index]), n: at.i + 1 }), () => r.index);
      select(r.index, true, index);
      setKeyMove((k) => (k == null ? null : r.index));
      return;
    }
    const held = withPage(d, to.page), moved = ops.moveTile(to.past == null ? held : ops.placeTile(held, { page: to.page, i: to.past }, undefined), from, to);
    const i = from.page === to.page && from.i < to.i ? to.i - 1 : Math.min(to.i, moved.pages[to.page].tiles.length - 1);
    // Onto a cell it keeps that cell; anywhere else it takes the first free one.
    const next = ops.placeTile(moved, { page: to.page, i }, to.cell);
    edit(() => next, t("editor.moved", { name: nameOf(flat[index]), n: i + 1 }), () => flatIndex(next, to.page, i));
    select(flatIndex(next, to.page, i), true, index);
    setKeyMove((k) => (k == null ? null : flatIndex(next, to.page, i)));
  };
  /** Moves a tile `step` places in its page's order; in a document, on until it is shown elsewhere: a wide tile stays where it was
   * while smaller ones fill the line before it. */
  const stepBy = (index: number, step: number) => {
    const d = cur.current!, at = fromFlat(d, index)!, last = d.pages[at.page].tiles.length - 1;
    const order = (x: Design) => { const all = x.pages.flatMap((p) => p.tiles); return JSON.stringify(localCompile(x, board, hass).layout.map((l) => l.tiles.map((k) => all[k.index]))); };
    const was = order(d), to = (k: number) => ({ page: at.page, i: k > at.i ? k + 1 : k });
    for (let k = Math.max(0, Math.min(last, at.i + step)); k >= 0 && k <= last && k !== at.i; k += Math.sign(step)) {
      if (order(ops.moveTile(d, at, to(k))) !== was) return moveTo(index, to(k));
    }
    // A cell chosen before holds it, or the one it passes, where it is: that is given up.
    const own = ops.placeTile(d, at, undefined), seat = (x: Design) => localCompile(x, board, hass).layout.flatMap((l) => l.tiles).findIndex((k) => k.index === index);
    if ((seat(own) - seat(d)) * step > 0) {
      edit(() => own, t("editor.moved", { name: nameOf(flat[index]), n: seat(own) + 1 }));
      return select(index, true);
    }
    for (let k = at.i + step; k >= 0 && k <= last; k += Math.sign(step)) {
      const loose = ops.placeTile(ops.placeTile(d, at, undefined), { page: at.page, i: k }, undefined);
      if (order(ops.moveTile(loose, at, to(k))) !== order(loose)) return moveTo(index, { ...to(k), past: k });
    }
  };
  const resize = (index: number, size: Size) => {
    const at = fromFlat(cur.current!, index);
    if (!at || tileSize(flat[index], hass.states[flat[index].entity ?? ""]) === size) return;
    edit((d) => ops.updateTile(d, at, sizedAs(flat[index], size, hass.states[flat[index].entity ?? ""])), t("editor.resized", { name: nameOf(flat[index]), size: size.replace("x", "×") }));
  };

  /**
   * The design a drop at `target` makes, and where the dropped tile is in it, or null where it moves nothing: in a cell
   * the tiles there make room (dropInCell); elsewhere it takes that place in the page's order. The same answer is drawn while the tile is dragged and made on release (HA-61).
   */
  const dropDesign = (d: Design, what: { entity?: string; from?: number }, target: DropTarget): { design: Design; index: number } | null => {
    const c = localCompile(d, board, hass), from = what.from ?? -1, moving = fromFlat(d, from), before = screensOf(c, d, target.page);
    if (target.sub && before.length > 1 && !before[target.sub]?.tiles.some((x) => x.index === from)) return inParts(d, c, what, target, target.page);
    const r = dropOn(d, what, target, shownLaid.current);
    // No other screen goes, or takes tiles of the one after it, because this tile left.
    const alone = c.layout.some((l) => l.tiles.length === 1 && l.tiles[0].index === from);
    if (!r || !moving || alone || localCompile(r.design, board, hass).layout.length >= c.layout.length) return r;
    return inParts(d, c, what, target, screensOf(c, d, moving.page).length > 1 ? moving.page : target.page);
  };
  const screensOf = (c: Compiled, d: Design, page: number) => (page < d.pages.length ? pagesOf(c, d, page) : []);
  /** The same drop with design page `page` in as many pages as it takes screens, so that each of them stays. */
  const inParts = (d: Design, c: Compiled, what: { entity?: string; from?: number }, target: DropTarget, page: number) => {
    const on = screensOf(c, d, page), own = on.map((l) => l.tiles.map((x) => x.page_index)), { design: parts, at } = ops.partPage(d, page, own);
    const here = target.page === page, sub = here ? Math.min(target.sub ?? 0, on.length - 1) : 0;
    const to = { ...target, sub: 0, page: here ? page + sub : target.page > page ? target.page + on.length - 1 : target.page, i: here ? own[sub].filter((i) => i < target.i).length : target.i };
    const laidThere = to.page < parts.pages.length ? pagesOf(localCompile(parts, board, hass), parts, to.page)[0] : null;
    return dropOn(parts, what.from != null ? { from: at(what.from) } : what, to, laidThere);
  };
  const dropOn = (d: Design, what: { entity?: string; from?: number }, target: DropTarget, base: LaidPage | null): { design: Design; index: number } | null => {
    const tile = what.entity ? newTile(what.entity, hass.states[what.entity]) : null;
    const moving = what.from != null ? fromFlat(d, what.from) : null;
    if (!tile && !moving) return null;
    const withTarget = withPage(d, target.page);
    if (target.cell && base && inCells(base)) {
      const from = moving && d.pages[moving.page].tiles[moving.i], held = from && seated(base).tiles.find((x) => x.index === what.from);
      const span: [number, number] = held && isDrawing(from) ? [held.span, held.rows] : sizeSpan(tile ? tile.size ?? "1x1" : tileSize(from!, hass.states[from!.entity ?? ""])); // a drawing's cells are its own
      return dropInCell(withTarget, base, tile ? { tile } : { from: what.from! }, target.page, target.cell.split(",").map(Number) as Cell, span);
    }
    if (tile) {
      const i = Math.min(target.i, withTarget.pages[target.page].tiles.length);
      const next = ops.addTile(withTarget, target.page, i, tile);
      return { design: next, index: flatIndex(next, target.page, i) };
    }
    const from = moving!;
    if (from.page === target.page && (target.i === from.i || target.i === from.i + 1)) return null;
    // The last page's only tile onto the new page after it would leave an empty page behind, and move nothing.
    if (target.page >= d.pages.length && from.page === d.pages.length - 1 && d.pages[from.page].tiles.length === 1) return null;
    const moved = ops.moveTile(withTarget, from, { page: target.page, i: target.i });
    const i = from.page === target.page && from.i < target.i ? target.i - 1 : Math.min(target.i, moved.pages[target.page].tiles.length - 1);
    const next = ops.placeTile(moved, { page: target.page, i }, undefined);
    return { design: next, index: flatIndex(next, target.page, i) };
  };
  /** Where `r` (a drop not made yet) would put the tile, worked out by the editor's own layout; nothing is drawn (HA-61). */
  const landing = (r: { design: Design; index: number } | null, from: number | undefined): Landing | null => {
    const before = shownLaid.current;
    return r && before ? landingOf(before, localCompile(r.design, board, hass).layout, r.index, from) : null;
  };
  /** A ghost no bigger than GHOST_MAX: where one tile fills a page (bedside, one at a time) it would cover the screen. */
  const fitGhost = (g: Ghost): Ghost => {
    const k = Math.min(1, GHOST_MAX[0] / g.w, GHOST_MAX[1] / g.h);
    return k === 1 ? g : { ...g, w: g.w * k, h: g.h * k, ox: g.ox * k, oy: g.oy * k, k };
  };
  /** The dragged tile whole (HA-61): cut from the glass where the renderer drew it, or a palette row's at its size. */
  const ghostOf = (e: PointerEvent, what: { entity?: string; from?: number }): Ghost | null => {
    const sr = root.current?.getRootNode() as ShadowRoot | Document | undefined;
    const cell = canvasApi.current?.cellPx();
    if (what.from != null) {
      const hit = sr?.querySelector(`.glass .tile.hit[data-index="${what.from}"]`) as HTMLElement | null;
      const cv = sr?.querySelector(".glass canvas.render") as HTMLCanvasElement | null;
      if (hit) {
        const hr = hit.getBoundingClientRect();
        let url: string | undefined;
        try {
          if (cv) {
            const cr = cv.getBoundingClientRect(), k = cv.width / (cr.width || 1);
            const out = document.createElement("canvas");
            [out.width, out.height] = [Math.max(1, Math.round(hr.width * k)), Math.max(1, Math.round(hr.height * k))];
            out.getContext("2d")?.drawImage(cv, (hr.left - cr.left) * k, (hr.top - cr.top) * k, hr.width * k, hr.height * k, 0, 0, out.width, out.height);
            url = out.toDataURL();
          }
        } catch { /* no picture: its name */ }
        return fitGhost({ url, w: hr.width, h: hr.height, ox: e.clientX - hr.left, oy: e.clientY - hr.top });
      }
    }
    if (!cell) return null;
    const size = what.entity ? newTile(what.entity, hass.states[what.entity]).size ?? "1x1" : "1x1";
    const [cols, rows] = sizeSpan(size);
    const w = cols * cell.w + (cols - 1) * cell.gap, h = rows * cell.h + (rows - 1) * cell.gap;
    return fitGhost({ w, h, ox: Math.min(w / 2, cell.w / 2), oy: Math.min(h / 2, cell.h / 2) });
  };

  // Drags: from the palette (entity) or a tile (from); onto the glass (a place, a cell, or a tile to replace).
  const startDrag = (e: PointerEvent, what: { entity?: string; from?: number }) => {
    let hold: { over: number; timer: number } | null = null;
    let armed: number | null = null; // the tile a held palette row will replace
    // Held at the glass's left or right edge for EDGE_MS, the page turns under the tile, and again while it stays.
    let edgeAt: { side: -1 | 1; timer: number } | null = null;
    // Where the pointer was as the glass turned under a page key: there a drop is meant for the page that came.
    let turnedAt: [number, number] | null = null, now: [number, number] = [0, 0];
    const atEdge = (side: -1 | 0 | 1) => {
      if ((edgeAt?.side ?? 0) === side) return;
      if (edgeAt) clearTimeout(edgeAt.timer);
      setEdgeLit(side);
      const every = () => {
        const onKey = !!canvasApi.current?.key(...now) || !!turnedAt;
        if (!turnRef.current(side as 1 | -1)) return setEdgeLit(0);
        turnedAt = onKey ? now : null;
        // Another screen: what is aimed at is its own, once the renderer has drawn it (the targets thaw until then).
        aimed = "";
        steady.reset();
        setDrag((d) => (d ? { ...d, target: null, landing: null } : d));
        edgeAt = { side: side as -1 | 1, timer: window.setTimeout(every, EDGE_MS + 200) };
      };
      edgeAt = side ? { side, timer: window.setTimeout(every, EDGE_MS) } : null;
    };
    let ghost: Ghost | null = null;
    // The place last worked out (`aimed`) and what the note says of it.
    let aimed = "", note: Landing | null = null;
    // Aimed by the dragged tile's first cell, not the pointer: it lands where it is drawn.
    const aim = (x: number, y: number): [number, number] => {
      const c = canvasApi.current?.cellPx();
      // The middle of its first cell, or of itself where it is smaller than a cell (a bedside key).
      const k = ghost?.k ?? 1;
      return ghost && c ? [x - ghost.ox / k + Math.min(ghost.w / k, c.w) / 2, y - ghost.oy / k + Math.min(ghost.h / k, c.h) / 2] : [x, y];
    };
    const steady = new Steady<DropTarget>((t) => JSON.stringify(t && [t.page, t.sub, t.i, t.cell, t.over]));
    /** A tile over a page key goes to the end of the page the key turns to (P053). */
    const beside = (x: number, y: number): DropTarget | null => {
      if (turnedAt && Math.hypot(x - turnedAt[0], y - turnedAt[1]) > 30) turnedAt = null;
      const step = turnedAt ? 0 : canvasApi.current?.key(x, y) ?? 0;
      const to = turnedAt ? { page: pageRef.current, sub: subRef.current } : step ? besideRef.current(step) : null;
      return to && { ...to, i: cur.current!.pages[to.page]?.tiles.length ?? 0 };
    };
    const held = (x: number, y: number) => {
      now = [x, y];
      const next = beside(x, y);
      if (next) { steady.reset(); return next; }
      const [ax, ay] = aim(x, y);
      const on = canvasApi.current?.hit(ax, ay) ?? null;
      return steady.feed(on && { ...on, sub: on.page === pageRef.current ? subRef.current : 0 }, ax, ay, holdMargin(canvasApi.current?.cellPx()));
    };
    beginDrag(e, {
      onStart: (x, y) => { setKeyMove(null); ghost = ghostOf(e, what); setDrag({ ...what, x, y, target: null, ghost }); },
      onMove: (x, y) => {
        atEdge(canvasApi.current?.edge(x, y) ?? 0);
        const target = held(x, y);
        // Holding a palette row over a tile for 600 ms turns the drop into "Replace".
        const under = target?.over != null ? flat[target.over] : undefined;
        const over = what.entity && under && mayReplace(wiringRef.current, under, what.entity) ? target!.over! : null;
        if (over !== hold?.over) {
          if (hold) clearTimeout(hold.timer);
          armed = null;
          setReplacing(null);
          hold = over == null ? null : { over, timer: window.setTimeout(() => { armed = over; setReplacing(over); }, 600) };
        }
        // Where it would land is worked out when the place changes, not on every move; the glass stays as it is (HA-61).
        const key = JSON.stringify(target && [target.page, target.sub, target.i, target.cell]);
        if (key !== aimed) {
          aimed = key;
          note = target && over == null ? landing(dropDesign(cur.current!, what, target), what.from) : null;
          if (note && canvasApi.current?.key(x, y)) note = { ...note, full: null }; // that page is meant, not one too many
        }
        setDrag({ ...what, x, y, target, ghost, landing: note });
      },
      onEnd: (x, y, cancelled) => {
        if (hold) clearTimeout(hold.timer);
        atEdge(0);
        const target = cancelled ? null : held(x, y);
        setDrag(null);
        setReplacing(null);
        if (armed != null && what.entity && target?.over === armed) {
          const at = fromFlat(cur.current!, armed)!;
          edit((d) => ops.replaceEntity(d, at, what.entity!), t("editor.added", { name: friendlyName(hass, what.entity!) }));
          select(armed);
          return;
        }
        endName.current?.(); // a long press leaves the name field open: its name is in the design the drop is worked out from
        const r = target ? dropDesign(cur.current!, what, target) : null;
        if (!r) return;
        const name = what.entity ? friendlyName(hass, what.entity) : nameOf(flat[what.from!]);
        edit(() => r.design, what.entity ? t("editor.added", { name }) : t("editor.moved", { name, n: r.index + 1 }), () => r.index);
        // The glass goes to the screen the tile landed on, the page the note named.
        const c = localCompile(r.design, board, hass), on = c.layout.find((l) => l.tiles.some((x) => x.index === r.index));
        const where = on ? designPageOf(c, r.design, on.page) : null;
        if (where) { setPage(where.page); setSub(where.sub); }
        select(r.index, true, what.from ?? r.index);
        if (what.entity) setOffer(offerKey({ entity: what.entity }));
        if (what.entity && narrow) setMtab("screen");
      },
    });
  };

  // Resize by the corner handle: snaps between 1×1, 2×1 and 2×2 as the pointer crosses half a cell.
  const startResize = (index: number, e: PointerEvent, s: number) => {
    const st = hass.states[flat[index].entity ?? ""], start = tileSize(flat[index], st), fits = sizesOf(flat[index], st);
    const [c0, r0] = sizeSpan(start);
    const x0 = e.clientX, y0 = e.clientY, own = g;
    const onPage = [pageRef.current, subRef.current];
    let last = start;
    beginDrag(e, {
      immediate: true,
      onStart: () => {
        fates.current = { key: "", of: new Map() };
        setSizing({ index, size: start });
      },
      onMove: (x, y) => {
        const cols = Math.max(1, Math.min(2, c0 + Math.round((x - x0) / ((own.columnMm + own.gapMm) * s))));
        const rows = Math.max(1, Math.min(2, r0 + Math.round((y - y0) / ((own.rowMm + own.gapRowMm) * s))));
        const next = sizeFrom(cols, rows);
        last = fits.includes(next) ? next : "1x1";
        if (sizingRef.current?.size !== last) setSizing({ index, size: last });
      },
      onEnd: (_x, _y, cancelled) => {
        const f = last !== start && pageRef.current === onPage[0] && subRef.current === onPage[1] ? fates.current.of.get(last) : undefined;
        const seen = f && fates.current.key === fateKey(f.laid.page);
        setSizing(null);
        if (cancelled) return;
        // What the glass shows is the edited design's screen: it stays while the edit's own compile is on its way.
        if (seen && f.compiled.screen && !f.away.includes(index)) setGood({ board: design.board, c: f.compiled, d: f.design, key: keyOf(f.design) });
        resize(index, last);
      },
    });
  };

  // The canvas is one Tab stop (a roving tabindex): arrows walk the tiles; Enter or Space picks one up; then arrows
  // move it, Shift+arrows resize, Page Up/Down send it to the previous/next page, Delete removes, Escape puts it down.
  const onTileKey = (index: number, e: KeyboardEvent) => {
    const at = fromFlat(design, index);
    if (!at) return;
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -g.columns, ArrowDown: g.columns }[e.key];
    if (sel !== index) {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(index, true); setKeyMove(index); }
      else if (step) {
        e.preventDefault();
        const order = laid.tiles.map((lt) => lt.index);
        const k = order.indexOf(index);
        const to = order[Math.max(0, Math.min(order.length - 1, k + Math.sign(step) * (Math.abs(step) === 1 ? 1 : g.columns)))];
        if (to != null) { setFocusIdx(to); focusTile.current = true; }
      }
      return;
    }
    const size = tileSize(flat[index], hass.states[flat[index].entity ?? ""]);
    const [w, h] = sizeSpan(size);
    if (e.shiftKey && e.key.startsWith("Arrow")) {
      e.preventDefault();
      if (isDrawing(flat[index])) return; // its size is chosen in the inspector (HA-171)
      const next = e.key === "ArrowRight" ? sizeFrom(2, h) : e.key === "ArrowLeft" ? sizeFrom(1, 1) : e.key === "ArrowDown" ? sizeFrom(2, 2) : sizeFrom(w, 1);
      if (sizesOf(flat[index], hass.states[flat[index].entity ?? ""]).includes(next)) resize(index, next);
      return;
    }
    if (step && inCells(laid)) {
      // The tile steps to the nearest cell the key points to that it fits, or trades with a tile its size
      // there; where none is, it steps in the page's order, and takes the first free cell.
      const held = seated(laid).tiles, lt = held.find((x) => x.index === index);
      const [dx, dy] = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key]!;
      if (lt) {
        const cells = (x: { col: number; row: number; span: number; rows: number }, c = x.col, r = x.row) => Array.from({ length: x.span * x.rows }, (_, k) => `${c + (k % x.span)},${r + Math.floor(k / x.span)}`);
        const taken = new Set(held.filter((x) => x.index !== index).flatMap((x) => cells(x)));
        // The cells it can step to, nearest first: the next in the key's direction, then on along the reading order.
        const here = lt.row * g.columns + lt.col, back = dx < 0 || dy < 0;
        const all = Array.from({ length: g.columns * g.rows }, (_, k) => k).filter((k) => (back ? k < here : k > here));
        const near = (k: number) => (dy ? (k % g.columns === lt.col ? 0 : g.columns * g.rows) : 0) + Math.abs(k - here);
        for (const k of all.sort((p, q) => near(p) - near(q))) {
          const col = k % g.columns, row = Math.floor(k / g.columns);
          if (col + lt.span > g.columns || row + lt.rows > g.rows) continue;
          if (cells(lt, col, row).every((c) => !taken.has(c))) {
            e.preventDefault();
            moveTo(index, { page: at.page, i: at.i, cell: [col, row] });
            return;
          }
          const other = held.find((x) => x.index !== index && x.col === col && x.row === row && x.span === lt.span && x.rows === lt.rows);
          const there = other && fromFlat(design, other.index);
          if (there) {
            e.preventDefault();
            edit((d) => ops.placeTile(ops.placeTile(d, at, [col, row]), there, [lt.col, lt.row]), t("editor.placed", { name: nameOf(flat[index]), col: col + 1, row: row + 1 }));
            select(index, true);
            return;
          }
        }
      }
    }
    if (step) {
      e.preventDefault();
      stepBy(index, step);
      return;
    }
    if (e.key === "PageDown" || e.key === "PageUp") {
      e.preventDefault();
      const pg = at.page + (e.key === "PageDown" ? 1 : -1);
      // Onto the new page after the last too (HA-3): moveTo makes it real.
      if (pg >= 0 && pg <= design.pages.length) moveTo(index, { page: pg, i: design.pages[pg]?.tiles.length ?? 0 });
      return;
    }
    if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); removeAt(index); setFocusIdx(null); }
    if (e.key === "Enter") { e.preventDefault(); if (narrow) setMtab("tile"); (root.current?.querySelector("#df-t-name") as HTMLElement | null)?.focus(); }
    if (e.key === "Escape") { e.preventDefault(); select(null); setKeyMove(null); setFocusIdx(index); focusTile.current = true; }
  };

  const doSave = async (base?: number) => {
    endName.current?.();
    if (heldNow().length) { toast(t("save.held")); return; }
    const sent = cur.current!;
    setSave({ s: "saving" });
    try {
      const r = await api.updateDesign(sent.id, base ?? sent.rev, sent);
      const now = cur.current!;
      // Edits made while it saved stay unsaved: take the server's fields, keep the newer content.
      vouchEdit(hass, sent, r.design); // the server adds to a tile what it is bound to
      if (ops.serialize(now) === ops.serialize(sent)) setD(r.design);
      else setD({ ...now, rev: r.design.rev, panels: r.design.panels, updated: r.design.updated });
      markSaved(r.design);
      if (r.renamed) toast(t("editor.renamed", { name: sent.name, saved: r.design.name }));
      onPanel.saved(r.design.id);
      if (ops.serialize(cur.current!) === ops.serialize(r.design)) writeDraft(sent.id, null);
      setSave({ s: "saved" });
      setTimeout(() => setSave((s) => (s.s === "saved" ? { s: "idle" } : s)), 2000);
    } catch (e: any) {
      if (e?.code === "conflict") {
        setSave({ s: "idle" });
        api.getDesign(sent.id).then(setConflict).catch((err) => setSave({ s: "error", reason: err?.message ?? String(err) }));
      } else setSave({ s: "error", reason: e?.message ?? String(e) });
    }
  };
  const keepMine = () => { const server = conflict!; setConflict(null); setD({ ...cur.current!, rev: server.rev, panels: server.panels }); doSave(server.rev); };
  const takeTheirs = () => { const server = conflict!; setConflict(null); hist.current.push(cur.current!); setD(server); markSaved(server); };
  const discard = () => { endName.current?.(); const d = cur.current!; hist.current.push(d); setD(ops.withContent(d, JSON.parse(saved))); setSave({ s: "idle" }); editedOver.current = undefined; };
  /** The search over all devices for the tile at `i`: another device, or the one its placeholder waits for. */
  const choose = (i: number, anchor: DOMRect) => {
    askWiring();
    setPick({ anchor, replace: i, domainFirst: flat[i].entity ? domainOf(flat[i].entity!) : waitsFor(flat[i]) ?? undefined });
  };
  const setPanelsFor = async (ids: string[]) => {
    const d = cur.current!;
    const add = ids.filter((x) => !d.panels.includes(x)), drop = d.panels.filter((x) => !ids.includes(x));
    try {
      if (add.length) { await api.assign(d.id, add); }
      if (drop.length) await api.unassign(drop);
      setD({ ...cur.current!, panels: ids });
      // A panel shows one display: ticking it here takes it from the one it showed, which the user is told.
      const taken = panels.filter((pn) => add.includes(pn.panel_id) && pn.design_id && pn.design_id !== d.id);
      if (taken.length) toast(t("inspector.moved", { name: taken.map((pn) => pn.name).join(", ") }));
    } catch (e: any) {
      toast(t("common.error", { reason: e?.message ?? String(e) }));
    }
  };
  keys.current = { undo, redo, save: () => dirty && doSave() };
  // Handing the design to the person's own AI: the card opens as a sheet on demand and never stands over or under the glass.
  const showOwnAi = () => setOwn(true);
  const panelNames = panels.filter((p) => design.panels.includes(p.panel_id)).map((p) => p.name);
  // A save deploys whatever its warnings (HA-13): the button counts them, and its tooltip lists them.
  const saveLabel = panelNames.length === 1 ? t("save.updates_one", { panel: panelNames[0] }) : panelNames.length > 1 ? t("save.updates_n", { n: panelNames.length }) : t("save.save");
  const selTile = sel != null ? flat[sel] : undefined;
  // The page the selected tile opens on the panel: in Edit layout a tap on it selects it, so the editor offers the way there.
  const opensPage = !selTile ? undefined : selTile.tile === "page" ? selTile.page ?? 1 : actKind(selTile.tap, false).page;
  const opens = opensPage !== undefined && opensPage >= 1 && opensPage <= design.pages.length && opensPage - 1 !== page ? opensPage - 1 : null;
  const ghostTile = drag?.entity ? { name: friendlyName(hass, drag.entity), size: newTile(drag.entity, hass.states[drag.entity]).size! } : drag?.from != null ? { name: nameOf(flat[drag.from]), size: tileSize(flat[drag.from]) } : null;
  const focused = focusIdx != null && laid.tiles.some((lt) => lt.index === focusIdx) ? focusIdx : laid.tiles[0]?.index ?? null;
  // Where the glass is among every screen (HA-60): no tabs; a line under the glass says it, the glass's dots show it.
  const where = whereOf(page, shownSub);

  /** Try it: the display as a panel shows it, so a page with nothing on it is not shown there; the design keeps it (HA-60, HA-240). */
  const startTry = () => {
    // From a page left out there: the one before it, else the next.
    const { pages } = cur.current!, kept = pages.map((x, i) => (x.tiles.length ? i : -1)).filter((i) => i >= 0), at = pageRef.current;
    if (!pages[at]?.tiles.length) { setPage(kept.filter((i) => i < at).pop() ?? kept[0] ?? 0); setSub(0); }
    setModeState("try");
    setSel(null);
  };
  /** Try it's page keys: the glass turns by its own swipe; a panel without touch has none, and starts at the page instead. */
  const tryStep = (step: 1 | -1) => {
    if (tryTurn.current?.(step)) return;
    const to = tried[tried.indexOf(want) + step], at = to !== undefined && compiled ? designPageOf(compiled, design, to) : null;
    if (at) { setPage(at.page); setSub(at.sub); }
  };
  const skipped = useMemo(() => (design ? ops.dropEmptyPages(design) : null), [design]);
  /* What is still to be answered or chosen: while there is any, nothing says "no issues".  @req HA-294 */
  const waiting = design.pages.flatMap((p) => p.tiles).flatMap((x, index) => { const kind = waitsFor(x); return kind ? [{ kind, index, name: x.name }] : []; });
  const said = [issues.length && t("editor.checks.n", { n: issues.length }), held && t("editor.checks.ask"), waiting.length && t("editor.checks.choose", { n: waiting.length })].filter(Boolean).join(" · ") || t("editor.checks.ok");
  const fine = !issues.length && !held && !waiting.length;
  const checks = (
    <button class={`checks ${errors.length ? "err" : fine ? "ok" : "bad"}`} onClick={() => setShowFindings(!showFindings)} aria-expanded={showFindings}
      aria-label={said} title={said}>
      <Icon name={fine ? "check-circle" : "alert-circle-outline"} />
      <span class="lbl">{said}</span>
    </button>
  );
  // The glass the preview is on: the one picked, else the look's (an HA look sent light, or `ha_light`).
  const light = glass && haLook ? glass === "light" : design.theme === "ha_light" || (!blank && (good?.screen?.theme as { mode?: string } | null)?.mode === "light");
  const glassLabel = light ? t("editor.glass_to_dark") : t("editor.glass_to_light");

  return (
    <div ref={root} style={{ display: "contents" }} data-tabs={narrow ? "1" : undefined}>
      <div class="top">
        <MenuButton onMenu={onMenu} />
        <button class="icb" aria-label={t("editor.back")} title={t("editor.back")} onClick={() => navigate("")}><Icon name="arrow-left" /></button>
        <span class="nm-wrap">
          <input class="nm-in" aria-label={t("editor.rename")} title={t("editor.rename")} value={typed ?? design.name} aria-describedby="df-rename-hint"
            onInput={(e) => setTyped((e.target as HTMLInputElement).value)} onBlur={() => setTyped(null)}
            onChange={(e) => {
              const v = (e.target as HTMLInputElement).value.trim();
              const name = v ? freeName(v, others) : design.name;
              (e.target as HTMLInputElement).value = name;
              setTyped(null);
              if (name !== design.name) edit((d) => ops.patchDesign(d, { name }));
            }}
            onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); else if (e.key === "Escape") { setTyped(null); (e.target as HTMLInputElement).blur(); } }} />
          {typed?.trim() && isTaken(typed, others) && <span id="df-rename-hint" class="nm-hint" role="status">{t("names.will_be", { name: freeName(typed, others) })}</span>}
        </span>
        {/* The glass's size and type, in words and one press from changing them. */}
        <button class="btn text tb size-btn hide-narrow" title={t("size.title")} aria-label={t("size.button", { w: board.w, h: board.h })} onClick={() => setSizeOpen(true)}>
          <Icon name="tablet-dashboard" /><span>{board.w} × {board.h}</span>
        </button>
        {!narrow && viewAs}
        <span class="grow" />
        {/* Undo, Redo, AI and Share stay in view at every width; the rest is one ⋮ away, so the bar never runs off the screen.
            The board and the layout are the Screen inspector's (with the theme), not the bar's. */}
        <button class="icb" aria-label={t("editor.undo")} title={t("editor.undo_key")} disabled={!hist.current.canUndo} onClick={undo}><Icon name="undo" /></button>
        <button class="icb redo" aria-label={t("editor.redo")} title={t("editor.redo_key")} disabled={!hist.current.canRedo} onClick={redo}><Icon name="redo" /></button>
        <button class="btn text tb" aria-label={t("ai.title")} title={t("ai.title")} onClick={() => setAi(true)}><Icon name="creation" /><span>{t("ai.title")}</span></button>
        {api.sharePublish && <button class="btn text tb" aria-label={t("sharing.share")} title={shareOff ?? t("sharing.share")} aria-disabled={!!shareOff || undefined} onClick={() => setSharing(true)}><Icon name="share-variant" /><span>{t("sharing.share")}</span></button>}
        <Menu label={t("editor.more")} items={[
          { label: t("editor.compare"), icon: "compare", run: () => setCompare(true) },
          ...(haLook ? [{ label: glassLabel, icon: light ? "weather-night" : "white-balance-sunny", run: () => setGlass(light ? "dark" : "light") }] : []),
          { label: t("screens.title"), icon: "creation", run: () => setScreensOpen(true) },
          ...(api.history ? [{ label: t("history.open"), icon: "history", run: () => setHistory(true) }] : []),
          { label: t("theme.title"), icon: "palette", run: () => setStudio(true) },
          ...(api.linkStatus ? [{ label: t("handoff.title"), icon: "account", run: () => showOwnAi() }] : []),
          { label: t("home.install"), icon: "usb", run: () => setInstall(true) },
        ]} />
      </div>
      {design.library && compilerInfo.current?.library && design.library.sha256 !== compilerInfo.current.library.sha256 && (
        <div class="alert" role="status" style={{ margin: "8px 12px 0", alignItems: "center" }}>
          <Icon name="information-outline" />
          <span class="grow">{t("editor.library_old", { old: design.library.version, now: compilerInfo.current.library.version })}</span>
          <button class="btn text" onClick={() => edit((d) => ({ ...d, library: null }))}>{t("editor.library_use", { now: compilerInfo.current!.library!.version })}</button>
        </div>
      )}
      {restore && (
        <div class="alert" role="status" style={{ margin: "8px 12px 0", alignItems: "center" }}>
          <Icon name="information-outline" />
          <span class="grow">{t(restore.older ? "editor.draft_older" : "editor.draft", { time: restore.at ? new Date(restore.at).toLocaleString() : "?" })}{" "}{draftSummary(design, restore.content)}</span>
          <button class="btn text" onClick={() => { setRestore(null); writeDraft(design.id, null); }}>{t("save.discard")}</button>
          <button class="btn" onClick={() => { const c = restore.content; setRestore(null); setAsks([...new Set([...asks, ...(restore.asks ?? [])])]); edit((d) => ops.withContent(d, c), undefined, undefined, false); }}>{t("editor.restore_do")}</button>
        </div>
      )}
      <div class="ed" data-m={mtab}>
        <aside class="pane pal" aria-label={t("editor.tab.devices")}>
          <Palette areaFirst={design.area_id} placed={ops.placements(design)} pageNo={(id, at) => (compiled.layout.find((l) => l.tiles.some((x) => x.entity === id))?.page ?? pageNo(at) - 1) + 1} onAdd={append} onDragStart={(entity, e) => startDrag(e, { entity })} dragging={drag?.entity} />
        </aside>
        <section class={`center${dirty || undone || save.s !== "idle" ? "" : " clean"}`} aria-label={t("editor.tab.screen")} data-screen={want} data-page={page} data-sub={shownSub} data-pages={design.pages.length} data-screens={screens.length - 1} data-tiles={laid.tiles.map((lt) => lt.index).join(",")} tabIndex={-1}
          onKeyDown={(e) => {
            // Page Up and Page Down turn the glass (HA-60); on a tile picked up they move the tile (onTileKey).
            if (e.defaultPrevented || (e.target as HTMLElement).closest?.("input, select, textarea") || (e.key !== "PageDown" && e.key !== "PageUp")) return;
            e.preventDefault();
            turn(e.key === "PageDown" ? 1 : -1);
          }}>
          <AiLine unseen={mode !== "edit"} name={design.name} board={board} filled={design.pages.some((p) => p.tiles.length)} placed={placedOn(design.pages, page)} free={() => roomOn(design, page, board, hass)} opens={held} drafted={drafted !== null && drafted === ops.serialize(design)}
              onDraft={(pages, wish) => {
                const fn = (d: Design): Design => ({ ...d, ...(headerForDevice(d, pages, hass) ?? { pages: besides(d, pages, page, board, hass, wish) ?? withDraft(d.pages, pages, false) }) });
                endName.current?.();
                const now = cur.current ?? design; // the design as it is when the answer arrives, not as it was at Send
                const next = fn(now), added = now.pages.some((p) => p.tiles.length), beside = added && (next.pages[page]?.tiles.length ?? 0) > (now.pages[page]?.tiles.length ?? 0), more = next.pages.length > now.pages.length;
                beforeDraft.current = { page, pages: now.pages.length };
                edit(fn, t(beside ? (more ? "ai.beside_more" : "ai.beside") : added ? "ai.added" : "ai.drafted"), undefined, false);
                setDrafted(ops.serialize(next)); askFor(now, pages);
                if (!beside) { setPage(added ? now.pages.length : 0); setSub(0); }
                setSel(null);
              }}
              onKeep={() => { setDrafted(null); setAsks([]); }}
              onUndo={() => { setDrafted(null); undo(); setPage(Math.max(0, Math.min(beforeDraft.current.page, beforeDraft.current.pages - 1))); setSub(0); setSel(null); }}
              onOwn={api.linkStatus ? showOwnAi : undefined}>
            {(ai) => (<>
          {changeDrafted && ops.serialize(cur.current!) === changeDrafted && (
            <DraftNote said={draftedTold} limit={draftedLimit} keep={t("change.keep")} undo={t("editor.undo")} onKeep={() => setChangeDrafted(null)} onUndo={() => { setChangeDrafted(null); undo(); }} />
          )}
          <Canvas
            design={design}
            board={board}
            laid={laid}
            pages={compiled?.pages ?? 1}
            page={page}
            firstIndex={firstIndex}
            tryPage={tryPage}
            onPictures={setPictureFaults}
            pictures={gate.fetch}
            held={heldPictures}
            onLoadPictures={gate.load}
            onLeavePictures={gate.leave}
            pictureNote={showFindings ? "" : pictureNote}
            tryDesign={skipped && skipped.removed.length ? skipped.design : undefined}
            skipped={skipped?.removed.length ?? 0}
            onPage={followGlass}
            pager={mode === "edit"
              ? { at: atScreen, count: screens.length - 1, label: where, why: t("editor.where.why"), onTurn: (step) => void turn(step), add: { label: t("editor.add_page"), onPress: addPageHere },
                  open: page < design.pages.length ? { label: t("editor.page_settings"), onPress: () => { setSel(null); setMtab("tile"); setPageAsked((n) => n + 1); } } : undefined }
              : { at: Math.max(0, tried.indexOf(want)), count: tried.length, label: where, onTurn: tryStep }}
            tryTurn={tryTurn}
            pageLabel={(n) => { const at = compiled && designPageOf(compiled, design, n); return at ? whereOf(at.page, at.sub) : t("editor.page_n", { n: n + 1 }); }}
            mode={mode}
            light={light}
            oneToOne={oneToOne}
            selected={sel}
            focused={focused}
            findings={findings}
            moved={moved}
            drop={drag?.target ?? null}
            slots={drag ? { from: drag.from } : keyMove != null && sel === keyMove ? { from: keyMove } : null}
            replacing={replacing}
            lifted={drag?.from ?? null}
            sizing={sizingMark}
            blank={blank}
            drawn={drawn}
            canvasRef={(a) => (canvasApi.current = a)}
            previewRef={setPreview}
            onSelect={(i) => { select(i); setKeyMove(null); if (i != null && waitsFor(flat[i])) choose(i, new DOMRect(innerWidth / 2 - 150, 120, 300, 0)); }}
            onTileDown={(i, e) => startDrag(e, { from: i })}
            onHandleDown={startResize}
            onRemove={removeAt}
            onName={(i, name, of) => {
              const now = cur.current!, at = fromFlat(now, i);
              if (!at || offerKey(now.pages[at.page].tiles[at.i]) !== of) return; // the design changed under the field: never another tile's name
              setOffer(null);
              edit((d) => ops.updateTile(d, at, { name }));
            }}
            onPageTitle={(title, at) => edit((d) => (d.pages[at] ? ops.renamePage(d, at, title) : d))}
            endName={endName}
            pageTitle={design.pages[page]?.title ?? ""}
            offered={offered}
            renameNow={renameNow}
            onTileKey={onTileKey}
            onCell={(at, anchor, cell) => setPick({ anchor, at: { page, i: at, cell: inCells(laid) ? cell : undefined } })}
            onMore={(anchor) => setPick({ anchor, at: { page, i: design.pages[page]?.tiles.length ?? 0 } })}
            // Where the tabs are used, the key to edit the picked tile stands in the strip's place for the add keys: nothing is added to the layout when a tile is picked (HA-240).
            aside={ai.aside ?? (narrow && mode === "edit" && selTile && sel != null && laid.tiles.some((lt) => lt.index === sel) ? <span class="selkeys">
              {!nameless(selTile) && <button class="btn out editkey" aria-label={t("editor.rename_tile", { name: nameOf(selTile) })} onClick={() => setRenameNow((r) => ({ index: sel, n: (r?.n ?? 0) + 1 }))}><Icon name="pencil" /><span>{t("editor.rename_offer")}</span></button>}
              {opens != null && <button class="btn out editkey" onClick={() => goTo(opens)}><span>{t("editor.go_page", { n: pageNo(opens) })}</span></button>}
              <button class="btn out editkey" aria-label={t("editor.edit_tile", { name: nameOf(selTile) })} onClick={() => setMtab("tile")}><span>{t("editor.edit_short")}</span></button>
            </span> : null)}
            onAi={() => { if (narrow) setMtab("screen"); (root.current?.querySelector(`#${AI_LINE}`) as HTMLElement | null)?.focus(); }}
            aiFirst={!design.pages.some((p) => p.tiles.length)}
            onNoTiles={setNoTiles}
            pan={mode === "edit" ? { prev: atScreen > 0, next: atScreen < screens.length - 1, turn } : null}
            edgeLit={edgeLit}
          />
              {ai.line}
            </>)}
          </AiLine>
          {/* A new warning comes and goes by itself: it lies over what is under the glass, and the glass never moves for it. */}
          {noteShown && (
            <div class="freshslot">
              <div class="alert warn fresh" role="status">
                <Icon name="alert-circle-outline" />
                <span class="grow">{t("editor.new_warnings", { n: news.length, text: humanFinding(news[0]) })}</span>
                <button class="btn text" onClick={() => { setShowFindings(true); setFresh([]); }}>{t("editor.show_issues")}</button>
                <button class="icb" aria-label={t("common.close")} title={t("common.close")} onClick={() => setFresh([])}><Icon name="close" /></button>
              </div>
            </div>
          )}
          <div class="under">
            <div class="seg" role="group" aria-label={t("editor.mode")}>
              <button aria-pressed={mode === "edit"} onClick={() => setModeState("edit")}><Icon name="pencil" />{t("editor.mode.edit")}</button>
              <button aria-pressed={mode === "try"} onClick={startTry}><Icon name="gesture-tap" />{t("editor.mode.try")}</button>
            </div>
            {!narrow && mode === "edit" && opens != null && <button class="btn out" onClick={() => goTo(opens)}>{t("editor.go_page", { n: pageNo(opens) })}</button>}
            {onPanel.ui}
            {checks}
            <label class="chk hide-narrow" title={t("editor.one_to_one_hint")} style={{ padding: 0, alignItems: "center" }}>
              <input type="checkbox" checked={oneToOne} onChange={(e) => setOneToOne((e.target as HTMLInputElement).checked)} />
              <span class="lbl">{t("editor.one_to_one")}</span>
            </label>
          </div>
          {!blank && noTiles && <div class="alert err" role="alert" style={{ margin: "0 12px 10px" }}><Icon name="alert-circle-outline" />{t("preview.no_tiles")}</div>}
          {showFindings && (
            <div class="findings" style={{ padding: "0 16px 12px", maxWidth: 640, margin: "0 auto", width: "100%" }}>
              {allFindings.map((f) => (
                <button class={`finding ${f.severity}`} onClick={() => { if (f.index != null) { const at = fromFlat(design, f.index); if (at) { setPage(at.page); setSub(0); select(f.index); } } else if (f.page != null && f.page < design.pages.length) { setPage(f.page); setSub(0); } }}>
                  <Icon name={f.severity === "info" ? "information-outline" : "alert-circle-outline"} />
                  <span>{humanFinding(f)}</span>
                </button>
              ))}
              {held && <button class="finding" onClick={() => setShowFindings(false)}><Icon name="alert-circle-outline" /><span>{held} {t("save.held")}</span></button>}
              {waiting.map((w) => (
                <button class="finding" onClick={(e) => { const box = (e.currentTarget as HTMLElement).getBoundingClientRect(), at = fromFlat(design, w.index); if (at) { setPage(at.page); setSub(0); } select(w.index); choose(w.index, box); }}>
                  <Icon name="alert-circle-outline" /><span>{[w.name, t("missing.pick", { kind: w.kind })].filter(Boolean).join(": ")}</span>
                </button>
              ))}
              {!allFindings.length && fine && <span class="muted">{t("editor.checks.ok")}</span>}
            </div>
          )}
        </section>
        <aside class="pane insp" aria-label={t("editor.tab.tile")}>
          <Inspector
            design={design}
            board={board}
            compiled={compiled}
            pageNo={pageNo}
            shown={{ n: atScreen + 1, of: screens.length - 1 }}
            panels={panels}
            viewAs={viewAs && <>{viewAs}<p class="fine">{t("size.one_design", { name: board.name })}</p></>}
            selected={selTile && sel != null ? { index: sel, tile: selTile, finding: findings.get(sel) ? { ...findings.get(sel)!, message: humanFinding(findings.get(sel)!) } : undefined } : null}
            onTile={(patch) => selPlace && edit((d) => ops.updateTile(d, selPlace, patch))}
            onChangeAi={madeOf(selTile) && selPlace ? () => setChanging({ draft: madeOf(selTile)!, page: selPlace.page, i: selPlace.i }) : undefined}
            onChangeEntity={(anchor) => sel != null && choose(sel, anchor)}
            wired={sel != null ? (compiled.wiring ?? []).filter((w) => w.index === sel) : []}
            onRemove={() => sel != null && removeAt(sel)}
            onMove={sel == null ? undefined : (step) => stepBy(sel, step)}
            onMovePage={sel == null ? undefined : (to) => moveTo(sel, { page: to, i: design.pages[to]?.tiles.length ?? 0 })}
            onDesign={(patch) => edit((d) => ops.patchDesign(d, patch))}
            clockGone={clockGone && sel == null && !flat.some((x) => x.tile === "clock")}
            onSize={() => setSizeOpen(true)}
            page={page}
            onPageTitle={(title) => { if (title !== (design.pages[page]?.title ?? "")) edit((d) => ops.renamePage(d, page, title)); }}
            onPageForm={(laid.rows ?? 0) > roomOf(board).rows ? undefined : (form) => edit((d) => ops.formPage(d, page, form))} // groups keep their headings
            pageAsked={pageAsked}
            onPageDelete={() => { const pg = page; edit((d) => ops.deletePage(d, pg), t("editor.page_deleted", { title: pageTitle(pg) })); setPage(Math.max(0, pg - 1)); setSub(0); setSel(null); toast(t("editor.page_deleted", { title: pageTitle(pg) }), { label: t("editor.undo"), run: () => keys.current.undo() }); }}
            onPanels={setPanelsFor}
            scripts={compilerInfo.current?.scripts}
            themes={themes}
            onThemes={() => setStudio(true)}
          />
        </aside>
      </div>
      <nav class="mtabs" role="tablist">
        {(["devices", "screen", "tile"] as const).map((m) => (
          <button role="tab" aria-selected={mtab === m} onClick={() => setMtab(m)}>
            <Icon name={m === "devices" ? "view-grid-plus" : m === "screen" ? "tablet-dashboard" : "pencil"} />
            {t(`editor.tab.${m}`)}
          </button>
        ))}
      </nav>
      {(dirty || undone || save.s !== "idle") && (
        <div class="savebar" role="region" aria-label={t("save.unsaved")}>
          <span class={`msg${save.s === "error" ? " err" : ""}`} role="status">
            {save.s === "saving" ? t("save.saving") : save.s === "saved" ? t("save.saved") : save.s === "error" ? t("save.failed", { reason: save.reason }) : held ? t("save.held") : t(dirty ? "save.unsaved" : "save.none")}
          </span>
          {dirty && <button class="btn text" onClick={discard} disabled={save.s === "saving"}>{t("save.discard")}</button>}
          {(dirty || undone) && (
            <button class="btn" onClick={() => doSave()} disabled={!dirty || save.s === "saving" || !!held}
              title={held ? t("save.held") : issues.length ? t("save.warnings", { n: issues.length, list: issues.map(humanFinding).join("\n") }) : saveLabel}>
              <span class="lbl">{save.s === "saving" ? t("save.saving") : saveLabel}</span>
              {issues.length > 0 && save.s !== "saving" && <span class="wcount" aria-hidden="true"><Icon name="alert-circle-outline" />{issues.length}</span>}
            </button>
          )}
        </div>
      )}
      {history && (
        <HistoryDialog design={design} dirty={dirty} onClose={() => setHistory(false)} onRestored={(r, rev) => {
          setHistory(false);
          hist.current.push(cur.current!); // the editor's Undo takes back what was on screen, unsaved edits too
          setD(r.design);
          markSaved(r.design);
          writeDraft(r.design.id, null);
          onPanel.saved(r.design.id);
          toast(t("history.restored", { rev, now: r.design.rev }));
        }} />
      )}
      {conflict && (
        <Dialog title={t("conflict.title")} onClose={() => setConflict(null)} footer={<>
          <button class="btn text" onClick={takeTheirs}>{t("conflict.theirs")}</button>
          <button class="btn" onClick={keepMine}>{t("conflict.mine")}</button>
        </>}>
          <p style={{ margin: 0 }}>{t("conflict.body", { name: design.name })}</p>
        </Dialog>
      )}
      {drag && ghostTile && (drag.ghost ? (
        // Whole, at its size on the glass, under the pointer where it was picked up, and never off the page (HA-61).
        <div class={`ghost-tile${drag.ghost.url ? "" : " named"}`} aria-hidden="true" style={{
          width: drag.ghost.w, height: drag.ghost.h,
          left: Math.max(0, Math.min(window.innerWidth - drag.ghost.w, drag.x - drag.ghost.ox)),
          top: Math.max(0, Math.min(window.innerHeight - drag.ghost.h, drag.y - drag.ghost.oy)),
        }}>
          {drag.ghost.url ? <img src={drag.ghost.url} alt="" /> : <><Icon name="drag" /><span>{ghostTile.name}</span><span class="gsz">{ghostTile.size.replace("x", "×")}</span></>}
        </div>
      ) : (
        <div class="ghost" style={{ left: drag.x, top: drag.y }} aria-hidden="true">
          <Icon name="drag" />
          {ghostTile.name}
          <span class="gsz">{ghostTile.size.replace("x", "×")}</span>
        </div>
      ))}
      {drag?.landing && (
        <div class={`drop-note${drag.landing.full ? " full" : ""}`} role="status" style={{
          left: drag.x,
          top: Math.min(window.innerHeight - 44, drag.y + (drag.ghost ? drag.ghost.h - drag.ghost.oy : 0) + 14),
        }}>
          {drag.landing.full === "self" ? t("editor.drop_full", { n: drag.landing.page + 1 })
            : drag.landing.full === "push" ? t("editor.drop_push", { n: drag.landing.page + 2 })
            : t("editor.drop_on", { n: drag.landing.page + 1 })}
        </div>
      )}
      {pick && (
        <Picker
          anchor={pick.anchor}
          domainFirst={pick.domainFirst}
          query={pick.replace != null && waitsFor(flat[pick.replace]) ? flat[pick.replace].name : undefined}
          fits={pick.replace != null && flat[pick.replace] ? (e) => mayReplace(wiring, flat[pick.replace!], e) : undefined}
          onClose={() => setPick(null)}
          widgets={pick.replace == null}
          move={pick.at?.cell && sel != null && fromFlat(design, sel)?.page === pick.at.page ? {
            label: t("editor.move_here", { name: nameOf(flat[sel]) }),
            run: () => { moveTo(sel, pick.at!); setPick(null); },
          } : undefined}
          onPick={(entityId) => {
            if (pick.replace != null) {
              if (tileKind(entityId)) return; // a widget never replaces a device tile's entity
              const at = fromFlat(cur.current!, pick.replace)!;
              edit((d) => (waitsFor(flat[pick.replace!]) ? ops.fillPlaceholder(d, at, newTile(entityId, hass.states[entityId])) : ops.replaceEntity(d, at, entityId)), t("editor.added", { name: friendlyName(hass, entityId) }));
            } else if (pick.at) addAt(entityId, pick.at);
            setPick(null);
          }}
        />
      )}
      {sizing_ && <SizeDialog value={design.board} drawn={elsewhereOn[0] ? shownOn(made!, panels, design.id, elsewhereOn[0].panel_id) : board} shownOn={panels.filter((p) => p.design_id === design.id).map((p) => p.name)}
        onClose={() => setSizeOpen(false)}
        onUse={(b) => { edit((d) => ops.patchDesign(d, { board: b })); setSub(0); setSizeOpen(false); }}
        onCopy={async (b) => {
          setSizeOpen(false);
          if (heldNow().length) { toast(t("save.held")); return; }
          try {
            const made = await api.createDesign({ name: freeName(design.name, [design.name, ...others]), board: b, area_id: design.area_id });
            await api.updateDesign(made.id, made.rev, { ...design, id: made.id, rev: made.rev, name: made.name, board: b, panels: [] });
            navigate(`/design/${made.id}`);
          } catch (e: any) { toast(t("common.error", { reason: e?.message ?? String(e) })); }
        }} />}
      {compare && <CompareSheet design={design} page={page} onClose={() => setCompare(false)} onUse={(b) => { edit((d) => ops.patchDesign(d, { board: b })); setSub(0); setCompare(false); }} />}
      {studio && (
        <ThemeStudio design={design} board={board} page={want} themes={themes} panels={panels} openId={idOf(design.theme)} onClose={() => setStudio(false)}
          onUse={(id, name) => { edit((d) => ops.patchDesign(d, { theme: lookOf(id) })); toast(t("theme.used", { name })); setStudio(false); }} />
      )}
      {own && api.linkStatus && (
        <Dialog title={t("handoff.title")} onClose={() => setOwn(false)} footer={<button class="btn text" onClick={() => setOwn(false)}>{t("common.close")}</button>}>
          <AiHandoff sheet design={{ id: design.id, name: design.name, rev: design.rev ?? null, entities: design.pages.flatMap((p) => p.tiles.flatMap((x) => (x.entity ? [x.entity] : []))) }} panels={panelNames} onVersions={() => { setOwn(false); setAssist(true); }} />
        </Dialog>
      )}
      {assist && <AssistHistory board={board} panels={panels} onClose={() => setAssist(false)} />}
      {ai && <AiSheet name={design.name} board={board} filled={design.pages.some((p) => p.tiles.length)} present={design.pages} onLink={api.linkStatus ? () => { setAi(false); showOwnAi(); } : undefined} onClose={() => setAi(false)} onDraft={(drafted, replace) => {
        // Added pages are shown at once: the first of them.
        const added = !replace && design.pages.some((p) => p.tiles.length);
        const said = [t(added ? "ai.added" : "ai.drafted"), opensSaid(openIds(drafted, hass.states), hass.states, t)].filter(Boolean).join(" ");
        askFor(cur.current ?? design, drafted);
        edit((d) => ({ ...d, ...(headerForDevice(d, drafted, hass) ?? { pages: withDraft(d.pages, drafted, replace) }) }), said, undefined, false);
        setPage(added ? design.pages.length : 0); setSub(0); setSel(null); toast(said);
      }} />}
      {screensOpen && <SavedScreens current={designId} onClose={() => setScreensOpen(false)} onAdd={(drawn, name) => {
        const at = design.pages.some((p) => p.tiles.length) ? design.pages.length : 0;
        const said = t("screens.added", { name });
        edit((d) => ({ ...d, pages: withScreenPage(d.pages, drawn) }), said, undefined, false);
        setPage(at); setSub(0); setSel(null); setScreensOpen(false); toast(said);
      }} />}
      {changing && <ChangeWithAi draft={changing.draft} board={board} wears={{ theme: cur.current?.theme, look: cur.current?.look, header: cur.current?.header ?? undefined }} onClose={() => setChanging(null)} onNew={() => { setChanging(null); setAi(true); }} onDraft={(drawn, looked, limited) => {
        const told = [opensSaid(openIds([drawn], hass.states), hass.states, t), t("change.drafted"), looked].filter(Boolean).join(" ");  // what it opens first: a phone's strip shows three lines
        endName.current?.();
        const next = { ...cur.current!, pages: changedPage(cur.current!.pages, changing.draft, drawn, changing.page, changing.i) };
        edit(() => next, told, undefined, false);
        setSel(null); setChangeDrafted(ops.serialize(next)); setDraftedTold(told); setDraftedLimit(limited);
        if (narrow) setMtab("screen");  // the draft's Keep and Undo are over the screen, not in the inspector
      }} />}
      {install && <InstallDialog onClose={() => setInstall(false)} />}
      {sharing && <ShareSheet source={{ kind: "design", id: design.id }} board={board} unsaved={dirty} onClose={() => setSharing(false)} />}
      <div class="sr" aria-live="polite">{live}</div>
    </div>
  );
}
