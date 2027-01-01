import type { CompilerInfo } from "../compile/index";
import type { Hass, HassConnection } from "../hass";
import { translator } from "../i18n";
import { boardsIn, boardsOut } from "../model/boards";
import { TRY_NOTES, type TryNote } from "./types";
import type { Offer, Wiring } from "../model/wiring";
import { ApiError, type Api, type Board, type Compiled, type About, type Account, type AssistEntry, type CustomTheme, type Design, type DesignHistory, type Diagnostics, type Fleet, type Reach, type IdentityReset, type LinkPreview, type LinkStatus, type PreviewEvent, type SetupData, type Panel, type ScreenDraft, type ScreenFile, type PreviewBundle, type SaveResult, type SignIn, type StoreInstall, type StoreList, type StorePage, type StoreItemDetail, type MyRating, type StorePorts, type StoreCheck, type StoreUpdate, type StoreRemap, type ConnectCheck, type ConnectResult, type StorePin, type StoreRemoved, type StoreShare, type StoreItem, type StorePicks, type Counting, type DocCheck, type PublishPreview, type PublishResult, type SharedBefore, type Sharing, type WordsLeak, type WorksWithEntry, type Report, settled } from "./types";
import type { WaitingDesign } from "./types";

const T = "lumilang/";

/** An error the integration sent by translation key, in HA's UI language (strings.json `exceptions`); null if none. */
async function localized(hass: Hass, e: any): Promise<string | null> {
  if (!e?.translation_key || !e.translation_domain || !hass.loadBackendTranslation) return null;
  try {
    const localize = await hass.loadBackendTranslation("exceptions", e.translation_domain);
    return localize(`component.${e.translation_domain}.exceptions.${e.translation_key}.message`, e.translation_placeholders ?? {}) || null;
  } catch {
    return null;
  }
}

/** home-assistant-js-websocket's own codes (its errors.ts) that a loaded page can meet; the rest belong to its set-up. */
const LIBRARY_CODES: Record<number, "connection_lost" | "sign_in_lost"> = { 1: "connection_lost", 2: "sign_in_lost", 3: "connection_lost" };

/** What a websocket call was rejected with, as an ApiError whose message a person can read: Home Assistant's error, the
 * library's `{type, success: false, error}` around one, or its bare number. */
export async function apiError(hass: Hass, thrown: any): Promise<ApiError> {
  const e = typeof thrown === "number" ? { code: thrown } : thrown?.error?.code !== undefined ? thrown.error : thrown;
  const t = translator(hass.locale?.language ?? hass.language);
  if (typeof e?.code === "number") {
    const known = LIBRARY_CODES[e.code], code = known ?? `websocket_${e.code}`;
    return new ApiError(code, known ? t(`common.${known}`) : t("store.refusal.unknown", { code }));
  }
  const code = e?.code ?? "unknown_error";
  const message = (await localized(hass, e)) ?? e?.message ?? (typeof e === "string" ? e : t("store.refusal.unknown", { code }));
  return new ApiError(code, message, e?.translation_key, e?.translation_placeholders ?? {});
}
let sessions = 0;

/** A photo goes over HTTP: a websocket message holds no file (HA-281). */
function sharePhotos(hass: () => Hass): Pick<Api, "sharePhoto" | "dropSharePhoto"> {
  const PATH = "/api/lumilang/share/photos";
  const ask = async (path: string, init: RequestInit) => {
    const r = await hass().fetchWithAuth!(path, init).catch(() => null);
    const said = await r?.json().catch(() => null);
    if (!r?.ok) throw new ApiError(said?.code ?? (r?.status === 413 ? "photo_too_large" : "photo_failed"), said?.message ?? "");
    return said;
  };
  return {
    sharePhoto: async (file) => (await ask(PATH, { method: "POST", body: file, headers: { "Content-Type": file.type || "application/octet-stream" } })).id,
    dropSharePhoto: async (id) => void (await ask(`${PATH}/${encodeURIComponent(id)}`, { method: "DELETE" })),
  };
}

/** designs/update's answer (and restore's, copy_layout's): the design, what each panel did, and a renamed flag. */
type Saved = Design & { updates?: SaveResult["updates"]; renamed?: boolean };
function saveResult(r: Saved): SaveResult {
  const { updates, renamed, ...saved } = r;
  return { design: saved as Design, updates: updates ?? [], ...(renamed ? { renamed } : {}) };
}

/** The integration's websocket commands (docs/api.md §1; every one admin-only). */
export function wsApi(hass: () => Hass): Api {
  const call = async <R>(type: string, body: Record<string, unknown> = {}): Promise<R> => {
    try {
      // A custom glass is an id in the editor and a {w, h, dpi…} in HA (model/boards.ts).
      return boardsIn(await hass().callWS<R>({ type: T + type, ...boardsOut(body) }));
    } catch (e: any) {
      throw await apiError(hass(), e);
    }
  };
  const listen: HassConnection["subscribeMessage"] = async (cb, msg, opts) => {
    try {
      return await hass().connection.subscribeMessage(cb, msg, opts);
    } catch (e) {
      throw await apiError(hass(), e);
    }
  };
  const subscribe = async <E>(type: string, cb: (e: E) => void, body: Record<string, unknown> = {}) => {
    const unsub = await listen<E>((e) => cb(boardsIn(e)), { type: T + type, ...boardsOut(body) });
    return () => void unsub().catch(() => {});
  };
  return {
    kind: "ws",
    listDesigns: async () => (await call<{ designs: Design[] }>("designs/list")).designs,
    subscribeDesigns: (cb) => subscribe<{ designs: Design[] }>("designs/subscribe", (e) => cb(e.designs)),
    getDesign: (id) => call<Design>("designs/get", { design_id: id }),
    seed: (theme) => call<Design | null>("designs/seed", theme ? { theme } : {}),
    store: () => call<StoreList>("designs/store"),
    storeDocument: async (version) => call<{ document: unknown; state?: Record<string, unknown> }>("designs/store_document", { version }),
    storeInstall: ({ item, version, panelId, name, mapping, pictures }) => call<StoreInstall>("designs/store_install", { item, version, panel_id: panelId, name, ...(mapping ? { mapping } : {}), ...(pictures === undefined ? {} : { pictures }) }),
    storeMake: ({ item, version, panelId, name, mapping, pictures }) => call<StoreInstall>("store/make", { item, version, name, ...(panelId ? { panel_id: panelId } : {}), ...(mapping ? { mapping } : {}), ...(pictures === undefined ? {} : { pictures }) }),
    storePicks: (lang) => call<StorePicks>("store/picks", { lang }),
    storeCounting: (change) => call<Counting>("store/counting", { ...change }),
    storeUse: async (url) => void (await call("store/use", url ? { url } : {})),
    storeList: (query) => call<StorePage>("store/list", Object.fromEntries(Object.entries(query).filter(([, v]) => v !== undefined && v !== "" && v !== false))),
    storeItem: (item, share) => call<StoreItemDetail>("store/item", { item, ...(share ? { share } : {}) }),
    storeRate: ({ item, stars, comment }) => call<MyRating>("store/rate", { item, stars, ...(comment ? { comment } : {}) }),
    storeUnrate: async (item) => void (await call("store/unrate", { item })),
    storePorts: (version, panelId) => call<StorePorts>("store/ports", { version, ...(panelId ? { panel_id: panelId } : {}) }),
    storeCheck: (input) => call<StoreCheck>("store/check", input),
    storeUpdates: async () => (await call<{ updates: StoreUpdate[] }>("store/updates")).updates,
    storeInstalled: async () => (await call<{ installed: StorePin[] }>("store/installed")).installed,
    storeRemap: (input) => call<StoreRemap>("store/remap", input),
    connectPictures: (input, cb) => subscribe<{ values: Record<string, unknown> }>("screens/connect_pictures", (e) => cb(e.values), { ...input }),
    connectCheck: (input) => call<ConnectCheck>("screens/connect_check", { ...input }),
    connectLive: (input) => call<{ values: Record<string, unknown> }>("screens/connect_check", { ...input, live: true }),
    connectScreen: (input) => call<ConnectResult>("screens/connect", { ...input }),
    editScreen: (input) => call<ScreenDraft>("screens/edit", { ...input }),
    saveScreen: (input) => call<ScreenDraft>("screens/edit_save", { ...input }),
    restoreScreen: (file, version) => call<ScreenDraft>("screens/edit_restore", { file, version }),
    storeRemove: (file) => call<StoreRemoved>("store/remove", { file }),
    storeShares: () => call<{ items: StoreShare[]; more: boolean }>("store/shares"),
    storeUnlist: async (item_id) => void (await call("store/unlist", { item_id })),
    storeOpenShare: async (url) => (await call<{ item: StoreItem }>("store/open_share", { url })).item,
    assistSave: async (input) => (await call<{ entry_id: string }>("assist/save", input)).entry_id,
    assistCheck: (input) => call<DocCheck>("assist/check", input),
    sharePreview: (source, ports, replacements) => call<PublishPreview>("assist/ports", { source, ...(ports ? { ports } : {}), ...(replacements ? { replacements } : {}) }),
    sharedBefore: async (source) => (await call<{ before: SharedBefore | null }>("store/shared_before", { source })).before,
    shareWords: async (words) => (await call<{ leaks: WordsLeak[] }>("store/share_words", { ...words })).leaks,
    sharing: async (pressed) => (await call<{ sharing: Sharing | null }>("store/sharing", { pressed })).sharing,
    sharePublish: (input) => call<PublishResult>("store/publish", { ...input }),
    shareResult: (submission) => call<{ status: string; share_url: string | null }>("store/share_result", { submission }),
    shareWorksWith: async (ask) => (await call<{ works_with: WorksWithEntry[] }>("store/works_with", { ...ask })).works_with,
    ...sharePhotos(hass),
    assistEntry: (entry_id) => call("assist/get", { entry_id }),
    createDesign: (input) => call<Design>("designs/create", input),
    updateDesign: async (id, base_rev, design) => saveResult(await call<Saved>("designs/update", { design_id: id, base_rev, design })),
    deleteDesign: async (id) => void (await call("designs/delete", { design_id: id })),
    duplicateDesign: (id) => call<Design>("designs/duplicate", { design_id: id }),
    history: (id) => call<DesignHistory>("designs/history", { design_id: id }),
    restoreVersion: async (id, rev, base_rev) => saveResult(await call<Saved>("designs/restore", { design_id: id, rev, base_rev })),
    copyLayout: async (id, from_id, base_rev) => saveResult(await call<Saved>("designs/copy_layout", { design_id: id, from_id, base_rev })),
    exportDesign: async (id) => (await call<{ yaml: string }>("designs/export", { design_id: id })).yaml,
    importDesign: (name, yaml, pictures, controls) => call<Design>("designs/import", { name, yaml, ...(pictures === undefined ? {} : { pictures }), ...(controls ? { controls } : {}) }),
    listBoards: async () => (await call<{ boards: Board[] }>("boards/list")).boards.map((b) => ({ product: true, ...b })),
    subscribeThemes: (cb) => subscribe<{ themes: CustomTheme[] }>("themes/subscribe", (e) => cb(e.themes)),
    createTheme: (input) => call<CustomTheme>("themes/create", { ...input }),
    updateTheme: (id, changes, rederived = false) => call<CustomTheme>("themes/update", { theme_id: id, ...changes, rederived }),
    deriveTheme: (id, key, pin, variants) => call<CustomTheme>("themes/derive", { theme_id: id, key, pin, variants }),
    setStyled: async (key, pin, message, shown) => void (await call("themes/styled", { key, pin, message, shown })),
    styledWanted: async () => (await call<{ keys: string[] }>("themes/styled_wanted")).keys,
    duplicateTheme: (id) => call<CustomTheme>("themes/duplicate", { theme_id: id }),
    deleteTheme: async (id) => void (await call("themes/delete", { theme_id: id })),
    subscribePictures: ({ design, board, page }, cb) => subscribe<{ values: Record<string, unknown>; reasons?: Record<string, string | null> }>("designs/pictures", (e) => cb(e.values, e.reasons ?? {}), { design, board, page }),
    compile: (design, board, opts = {}) => call<Compiled>("designs/compile", { design, ...(board ? { board } : {}), ...opts }),
    assign: async (design_id, panel_ids, wait) => {
      const { panels, reports } = await call<{ panels: Panel[]; reports: Record<string, Report | null> }>("designs/assign", { design_id, panel_ids, ...(wait ? { wait } : {}) });
      return settled(panels, reports);
    },
    listScreens: async () => (await call<{ screens: ScreenFile[] }>("screens/list")).screens,
    assignScreen: async (file, panel_ids, wait) => {
      const { panels, reports } = await call<{ panels: Panel[]; reports: Record<string, Report | null> }>("screens/assign", { file, panel_ids, ...(wait ? { wait } : {}) });
      return settled(panels, reports);
    },
    keepScreen: async (panel_id, screen) => void (await call("panels/keep_screen", { panel_id, screen })),
    unassign: async (panel_ids, wait) => {
      const { panels, errors, reports } = await call<{ panels: Panel[]; errors?: Record<string, string>; reports?: Record<string, Report | null> }>("designs/unassign", { panel_ids, ...(wait ? { wait } : {}) });
      const why = Object.values(errors ?? {})[0];
      if (why) throw new Error(why);
      return settled(panels, reports ?? {});
    },
    listPanels: async () => (await call<{ panels: Panel[] }>("panels/list")).panels,
    subscribePanels: (cb) => subscribe<{ panels: Panel[] }>("panels/subscribe", (e) => cb(e.panels)),
    subscribeFleet: (cb) => subscribe<Fleet>("panels/subscribe", (e) => cb({ ...e, found: e.found ?? [] })),
    panelReach: () => call<Reach>("panels/reach", { opened: location.origin }),
    addPanel: async (input) => (await call<{ entry_id: string }>("panels/add", input)).entry_id,
    about: () => call<About>("about"),
    account: () => call<Account | null>("account"),
    unlinkAccount: async () => void (await call("account/unlink")),
    accountSignIn: (flow_id, cancel) => call<SignIn>("account/sign_in", flow_id ? { flow_id, ...(cancel ? { cancel } : {}) } : {}),
    linkStatus: () => call<LinkStatus>("link/status"),
    subscribeLink: (cb) => subscribe<LinkStatus>("link/subscribe", cb),
    linkPreview: (design_id, consent) => call<LinkPreview>("link/preview", { design_id, ...(consent ? { consent } : {}) }),
    linkCreate: (design_id, consent, accepted, how) => call("link/create", { design_id, consent, accepted, ...(how ?? {}) }),
    linkWiden: async (link_id, accepted) => void (await call<{ widened: boolean }>("link/widen", { link_id, accepted })),
    linkMove: async (link_id) => void (await call<{ moved: boolean }>("link/move", { link_id })),
    linkExtend: async (link_id, lifetime_s) => void (await call<{ expires_at: number }>("link/extend", { link_id, lifetime_s })),
    linkRevoke: async (link_id) => void (await call<{ confirmed: boolean }>("link/revoke", { link_id })),
    linkResetIdentity: () => call<IdentityReset>("link/reset_identity"),
    linkCatchUp: async (link_id) => (await call<{ added: number }>("link/catch_up", { link_id })).added,
    claimReview: (source) => call("claim/review", source),
    claimApply: (input) => call("claim/apply", input),
    assistSaveDismiss: async (entry_id) => void (await call("assist/save_dismiss", { entry_id })),
    claimUndo: async (stem) => void (await call("claim/undo", { stem })),
    assistList: async () => (await call<{ entries: AssistEntry[] }>("assist/list")).entries,
    subscribeAssist: (cb) => subscribe<{ entries: AssistEntry[]; dropped?: number }>("assist/subscribe", (e) => cb(e.entries, e.dropped ?? 0)),
    subscribeWaiting: (cb) => subscribe<{ waiting?: WaitingDesign[] }>("assist/subscribe", (e) => cb(e.waiting ?? [])),
    studioAnswer: async (entry_id, show) => (await call<{ report: { t: string; why?: string } | null }>("studio/answer", { entry_id, show })).report,
    assistGet: (entry_id) => call("assist/get", { entry_id }),
    assistAssign: async (entry_id, kind, screen_id) => void (await call("assist/assign", { entry_id, kind, screen_id })),
    assistDelete: async (entry_id) => void (await call("assist/delete", { entry_id })),
    assistPreview: async (input, onEvent) => {
      const unsub = await listen<PreviewEvent>(onEvent, { type: T + "assist/preview", ...input }, { resubscribe: false });
      return { stop: () => void unsub().catch(() => {}) };
    },
    tryEntry: async (input, onMessage) => {
      const session = `en-${Date.now().toString(36)}-${(sessions++).toString(36)}`;
      const unsub = await listen<{ leaf?: string; payload?: string; error?: string; would_run?: string[] } & Partial<Record<TryNote, unknown>>>(
        (m) => {
          const note = TRY_NOTES.find((k) => m[k] !== undefined);
          if (m.error) onMessage("error", m.error);
          else if (m.would_run) onMessage("would_run", JSON.stringify(m.would_run));
          else if (note) onMessage(note, JSON.stringify(m[note]));
          else if (m.leaf != null && m.payload != null) onMessage(m.leaf, m.payload);
        },
        { type: T + "assist/try", session, ...input },
        { resubscribe: false },
      );
      return {
        emit: (leaf, payload) => call<void>("designs/try_emit", { session, leaf, payload }),
        act: (on) => call<void>("assist/try_act", { session, on }),
        confirm: (token: string) => call<void>("assist/try_confirm", { session, token }),
        stop: () => void unsub().catch(() => {}),
      };
    },
    diagnostics: () => call<Diagnostics>("diagnostics"),
    deleteSetupData: () => call<SetupData>("setup_data/delete"),
    forgetPanels: async (panel_ids) => (await call<{ forgotten: string[] }>("panels/forget", { panel_ids })).forgotten,
    removePanel: async (panel_id) => { await call("panels/remove", { panel_id }); },
    settings: () => call("settings/get"),
    setSettings: (changes) => call("settings/set", changes),
    resetIdentity: () => call("settings/reset_identity"),
    deleteRecords: () => call("settings/delete_records"),
    panelLook: (panel_id) => call("panels/look", { panel_id }),
    setPanelLook: async (panel_id, look) => void (await call("panels/set_look", { panel_id, ...look })),
    panelWake: (panel_id) => call("panels/wake", { panel_id }),
    setPanelWake: async (panel_id, sensors, delay) => void (await call("panels/set_wake", { panel_id, sensors, delay })),
    previewBundle: (board) => call<PreviewBundle>("designs/preview_bundle", { board }),
    compiler: () => call<CompilerInfo>("designs/compiler"),
    outlines: (names) => call<Record<string, string>>("designs/outlines", { names }),
    wiring: async () => {
      const [b, p] = await Promise.all([call<{ inputs: Wiring["inputs"] }>("boards/list"), call<{ items: { entity_id: string; kind: string; offers: Offer[] }[] }>("palette")]);
      return { inputs: b.inputs, items: Object.fromEntries(p.items.map((i) => [i.entity_id, { kind: i.kind, offers: i.offers }])) };
    },
    livePreview: async (input, onEvent) => {
      const unsub = await listen<PreviewEvent>(onEvent, { type: T + "designs/preview", ...boardsOut(input) }, { resubscribe: false });
      return {
        update: (design, page, glass) => call<void>("designs/preview_update", { panel_id: input.panel_id, design, page, ...(glass ? { glass } : {}) }),
        stop: () => void unsub().catch(() => {}),
      };
    },
    tryIt: async (input, onMessage) => {
      // try_emit finds the session by this name: the websocket library doesn't expose a subscription's id.
      const session = `ed-${Date.now().toString(36)}-${(sessions++).toString(36)}`;
      const unsub = await listen<{ leaf?: string; payload?: string; error?: string; would_run?: string[]; true?: string; with?: Record<string, string> } & Partial<Record<TryNote, unknown>>>(
        (m) => {
          const note = TRY_NOTES.find((k) => m[k] !== undefined);
          if (m.say) onMessage("say", JSON.stringify({ key: m.say, with: m.with ?? {} }));
          else if (m.true) onMessage("true", m.true);
          else if (note) onMessage(note, JSON.stringify(m[note]));
          else if (m.error) onMessage("error", m.error);
          else if (m.would_run) onMessage("would_run", JSON.stringify(m.would_run));
          else if (m.leaf != null && m.payload != null) onMessage(m.leaf, m.payload);
        },
        { type: T + "designs/try", session, ...boardsOut(input) },
        { resubscribe: false },
      );
      return {
        emit: (leaf, payload) => call<void>("designs/try_emit", { session, leaf, payload }),
        act: (on) => call<void>("designs/try_act", { session, on }),
        confirm: (token) => call<void>("designs/try_act", { session, confirm: token }),
        decline: (token) => call<void>("designs/try_act", { session, decline: token }),
        stop: () => void unsub().catch(() => {}),
      };
    },
  };
}

/** Whether the integration answers the design commands (a release without them gets the mock). */
export async function hasDesignApi(hass: Hass): Promise<boolean> {
  try {
    await hass.callWS({ type: T + "boards/list" });
    return true;
  } catch (e: any) {
    return e?.code !== "unknown_command";
  }
}
