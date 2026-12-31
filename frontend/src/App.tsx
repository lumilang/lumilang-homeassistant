import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { Api, Board } from "./api/types";
import { App as Ctx, leave, type AppCtx, type Confirm } from "./context";
import { useArrivals } from "./connect/arrivals";
import { ConnectAi } from "./connect/ConnectAi";
import { StudioWaiting } from "./connect/StudioWaiting";
import { Editor } from "./editor/Editor";
import { preloadRenderer } from "./editor/PanelPreview";
import type { Hass } from "./hass";
import { Diagnostics } from "./home/Diagnostics";
import { Home } from "./home/Home";
import { PanelPage } from "./home/PanelPage";
import { Settings } from "./settings/Settings";
import { translator } from "./i18n";
import { DEFAULT_BOARD, FALLBACK_BOARDS, boardById, productBoards, recommended } from "./model/boards";
import { preload } from "./setup/Snapshots";
import { useThemeUpkeep } from "./theme/upkeep";
import { StorePage } from "./store/StorePage";
import { Dialog } from "./ui/Dialog";
import { Icon } from "./ui/Icon";
import { MenuButton } from "./ui/MenuButton";

export interface AppProps {
  hass: Hass;
  api: Api;
  narrow: boolean;
  path: string;
  navigate: (path: string, opts?: { replace?: boolean }) => void;
  /** HA's own sidebar toggle (the ☰ on narrow screens). */
  onMenu?: () => void;
}

/** The Displays panel: the home (designs, panels) at "", a design's editor at "/design/<id>". */
export function DisplaysApp(p: AppProps) {
  const t = useMemo(() => translator(p.hass.locale?.language ?? p.hass.language), [p.hass.locale?.language, p.hass.language]);
  const [boards, setBoards] = useState<Board[]>(FALLBACK_BOARDS);
  // How many store designs have an update: the home counts them, the header's Store button says it.
  const [updates, setUpdates] = useState(0);
  const [toastMsg, setToast] = useState<{ message: string; action?: { label: string; run: () => void } } | null>(null);
  const [ask, setAsk] = useState<(Confirm & { done: (ok: boolean) => void }) | null>(null);
  useThemeUpkeep(p.api);
  // The panel's renderer, fetched and compiled while the page is read: the editor's glass then starts without waiting.
  useEffect(() => preloadRenderer(p.api, DEFAULT_BOARD), [p.api]);
  useEffect(() => {
    p.api.listBoards().then((b) => b.length && setBoards(b)).catch(() => {});
  }, [p.api]);
  // The panel's renderer, ready before the setup or the editor needs it (2026-10-05): after the first paint.
  useEffect(() => {
    const id = setTimeout(() => preload(p.api, boardById(boards, recommended(productBoards(boards)))), 0);
    return () => clearTimeout(id);
  }, [p.api]);
  useEffect(() => {
    if (!toastMsg) return;
    const id = setTimeout(() => setToast(null), toastMsg.action ? 6000 : 3000);
    return () => clearTimeout(id);
  }, [toastMsg]);
  const answer = (ok: boolean) => {
    ask?.done(ok);
    setAsk(null);
  };
  const ctx: AppCtx = {
    hass: p.hass,
    api: p.api,
    t,
    boards,
    narrow: p.narrow,
    navigate: async (path, opts) => {
      if (leave.guard && !(await leave.guard())) return;
      leave.guard = null;
      p.navigate(path, opts);
    },
    toast: (message, action) => setToast({ message, action }),
    confirm: (q) => new Promise<boolean>((done) => setAsk({ ...q, done })),
  };
  // What the assistant draws is shown without the person looking for it: from the list of displays (no dialog open) the
  // page of its versions opens; elsewhere a note offers it.
  const root = useRef<HTMLDivElement>(null);
  useArrivals(p.api, (entry, live) => {
    if (p.path.startsWith("/ai")) return;
    // A version of the design open in the editor shows on its own card there (HA-176): no note beside it.
    const open = /^\/design\/([^/]+)/.exec(p.path)?.[1];
    if (open && entry.screen?.kind === "design" && entry.screen.id === open) return;
    if (live && (p.path === "" || p.path === "/") && !root.current?.querySelector('[role="dialog"]')) return ctx.navigate("/ai");
    ctx.toast(t("cai.arrived_elsewhere"), { label: t("cai.watch"), run: () => ctx.navigate("/ai") });
  });
  const m = /^\/design\/([^/]+)/.exec(p.path);
  // /panels was a page of its own: Designs holds it now (HA-162), so its address leads to the Panels section there.
  const oldPanels = /^\/panels\/?$/.test(p.path);
  const [toPanels, setToPanels] = useState(oldPanels);
  // Once per visit: a `navigate` that renders at once (perf/main.tsx) would run this effect again before it is done.
  const redirected = useRef(false);
  useEffect(() => {
    if (!oldPanels) { redirected.current = false; return; }
    if (redirected.current) return;
    redirected.current = true;
    setToPanels(true);
    p.navigate("", { replace: true });
  }, [oldPanels]);
  // Connect your own AI: a page of its own, beside the editor rather than inside it.
  const aiPage = p.path.startsWith("/ai");
  // The store: browse, rate, adopt (HA-30); an older integration without store/list has no such page.
  const storePage = p.path.startsWith("/store") && !!p.api.storeList;
  const diagPage = p.path.startsWith("/diagnostics");
  const panelId = /^\/panels\/([^/]+)/.exec(p.path)?.[1];
  const settingsPage = p.path.startsWith("/settings") && !!p.api.settings;
  return (
    <Ctx.Provider value={ctx}>
      <div class="app" ref={root}>
        {m ? (
          <Editor key={m[1]} designId={decodeURIComponent(m[1])} onMenu={p.onMenu} />
        ) : (
          <>
            <div class="top">
              <MenuButton onMenu={p.onMenu} />
              {(panelId || diagPage || aiPage || storePage || settingsPage) && <button class="icb" aria-label={diagPage ? t("home.panels") : t("home.back")} title={diagPage ? t("home.panels") : t("home.back")} onClick={() => ctx.navigate(diagPage ? "/panels" : "")}><Icon name="arrow-left" /></button>}
              <h1 class={aiPage ? "wrap" : undefined}>{storePage ? t("store.page.title") : aiPage ? t("cai.page") : diagPage ? t("diag.title") : settingsPage ? t("settings.title") : panelId ? t("page.title") : t("sidebar")}</h1>
              {!diagPage && !aiPage && !storePage && !settingsPage && !panelId && (
                <span class="toend">
                  {p.api.storeList && <button class="btn text" onClick={() => ctx.navigate("/store")} title={t("home.store.title")}><span class="hide-narrow"><Icon name="cart-outline" /></span>{t("home.store")}{updates > 0 && <span class="chip info">{updates}</span>}</button>}
                  {p.api.settings && <button class="btn text" onClick={() => ctx.navigate("/settings")}>{t("settings.title")}</button>}
                </span>
              )}
            </div>
            <div class="content">{!storePage && !diagPage && !settingsPage && <StudioWaiting />}{storePage ? <StorePage /> : aiPage ? <ConnectAi /> : diagPage ? <Diagnostics /> : settingsPage ? <Settings /> : panelId ? <PanelPage key={panelId} panelId={decodeURIComponent(panelId)} /> : <Home toPanels={toPanels} onAtPanels={() => setToPanels(false)} onUpdates={setUpdates} />}</div>
          </>
        )}
      </div>
      {toastMsg && (
        <div class="toast" role="status">
          <span>{toastMsg.message}</span>
          {toastMsg.action && <button onClick={() => { toastMsg.action!.run(); setToast(null); }}>{toastMsg.action.label}</button>}
        </div>
      )}
      {ask && (
        <Dialog title={ask.title} onClose={() => answer(false)} footer={<>
          <button class="btn text" autoFocus={!ask.focusOk} onClick={() => answer(false)}>{ask.cancel}</button>
          <button class="btn" autoFocus={ask.focusOk} style={ask.danger ? { background: "var(--error-color)" } : undefined} onClick={() => answer(true)}>{ask.ok}</button>
        </>}>
          <p style={{ margin: 0 }}>{ask.body}</p>
        </Dialog>
      )}
    </Ctx.Provider>
  );
}
