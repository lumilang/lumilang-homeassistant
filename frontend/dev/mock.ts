import type { Hass } from "../src/hass";
import { DEFAULT_BOARD, FALLBACK_BOARDS, boardById } from "../src/model/boards";
import { freeName } from "../src/model/names";
import { localCompile } from "../src/model/layout";
import { clone } from "../src/util";
import { lookOf } from "../src/compile/looks";
import { D } from "../src/compile/data";
import { domainOf, offersOf, tileSize, unmetInputs, type KindInput } from "../src/model/tiles";
import { kindOf } from "../src/model/wiring";
import { mockStoreApi } from "./mockStore";
import { ApiError, type Api, type Board, type CustomTheme, type Design, type Finding, type Fleet, type Reach, type FoundPanel, type Panel, type SetupData, type HomeSettings, type PanelLook, type PanelWake } from "../src/api/types";

/** wiring.py `check`'s mismatches, as designs/compile reports them: each drawn input of a tile its entity doesn't offer. */
export function mismatches(design: Design, hass?: Hass): Finding[] {
  if (!hass) return [];
  const inputs = D.wiring.INPUTS as Record<string, KindInput[]>;
  return design.pages.flatMap((p, page) => p.tiles.map((t) => ({ t, page }))).flatMap(({ t, page }, index) => {
    const st = t.entity ? hass.states[t.entity] : undefined;
    if (!st || st.state === "unavailable" || t.override) return [];
    const kind = kindOf(t);
    return unmetInputs(inputs[kind] ?? [], tileSize(t, st), domainOf(st.entity_id), offersOf(st), t.features).map((i): Finding => ({
      severity: "warning", code: "binding_mismatch", index, page, binding: i.name, message: `${st.entity_id} offers no ${i.part ?? i.type} (${i.type})`,
    }));
  });
}

/**
 * docs/api.md §1 served from memory: tests, `npm run dev`, and an integration release without the design commands.
 * `store` persists designs (the browser's localStorage then); nothing here talks to HA except `hass` for layout.
 */
export function mockApi(opts: {
  hass?: () => Hass | undefined;
  designs?: Design[];
  panels?: Panel[];
  found?: FoundPanel[];
  reach?: Reach;
  boards?: Board[];
  themes?: CustomTheme[];
  store?: Pick<Storage, "getItem" | "setItem">;
  delay?: number;
  /** A first open of a store never seeded: `seed` makes the first display (HA-55). Off, it makes none. */
  firstOpen?: boolean;
  /** The store commands (store/*, assist/save|check|ports) from memory (mockStore.ts); absent: the page has no store. */
  shop?: Parameters<typeof mockStoreApi>[0];
} = {}): Api {
  const KEY = "lumilang.mock_designs";
  let designs: Design[] = opts.designs ? clone(opts.designs) : [];
  if (!opts.designs && opts.store) {
    try {
      designs = JSON.parse(opts.store.getItem(KEY) ?? "[]");
    } catch {
      designs = [];
    }
  }
  let panels: Panel[] = clone(opts.panels ?? []);
  let found: FoundPanel[] = clone(opts.found ?? []);
  const since = new Date().toISOString();
  let setupData: SetupData = { sent: 0, undeleted: 0 };
  const fleetSubs = new Set<(f: Fleet) => void>();
  const boards = opts.boards ?? FALLBACK_BOARDS;
  const panelSubs = new Set<(p: Panel[]) => void>();
  const designSubs = new Set<(d: Design[]) => void>();
  let shared: HomeSettings = { ask: [], ai_url: "", agents: [], store_url: "", cloud_url: "https://cloud.example", studio: { allowed: false, domains: [], choices: ["light", "sensor"] }, assistant_links: 1, records: { sent: 2, undeleted: 0 } };
  let wake: PanelWake = { supported: true, sensors: [], delay: 2 };
  let look: PanelLook = { model: "auto", models: ["auto", "square480", "custom"], theme: "ha", themes: [{ value: "ha", label: null }, { value: "custom:mine", label: "Mine" }], look: "standard", looks: ["standard", "glass"], seed: null, optimise: true, shapes: ["rect", "round"], glass: { w: 480, h: 480, dpi: 170, nodes: 200, shape: "rect" } };
  const wait = <T>(v: T) => new Promise<T>((r) => setTimeout(() => r(v === undefined ? v : clone(v)), opts.delay ?? 0));
  const changed = () => {
    opts.store?.setItem(KEY, JSON.stringify(designs));
    designSubs.forEach((cb) => cb(clone(designs)));
  };
  const panelsChanged = () => {
    panelSubs.forEach((cb) => cb(clone(panels)));
    fleetSubs.forEach((cb) => cb(clone({ panels, found, listening_since: since })));
  };
  const find = (id: string) => {
    const d = designs.find((x) => x.id === id);
    if (!d) throw new ApiError("not_found", `no design ${id}`);
    return d;
  };
  /** A taken name is numbered, as designs.py does (HA-56). */
  const unique = (name: string, except?: string) => freeName(name, designs.filter((d) => d.id !== except).map((d) => d.name));
  let seeded = !!opts.designs?.length || !opts.firstOpen;
  let themes: CustomTheme[] = clone(opts.themes ?? []);
  const themeSubs = new Set<(t: CustomTheme[]) => void>();
  const themesChanged = () => themeSubs.forEach((cb) => cb(clone(themes)));
  const findTheme = (id: string) => {
    const x = themes.find((t) => t.id === id);
    if (!x) throw new ApiError("not_found", `no theme ${id}`);
    return x;
  };
  const uniqueTheme = (name: string, except?: string) => {
    if (themes.some((x) => x.id !== except && x.name.toLowerCase() === name.toLowerCase()))
      throw new ApiError("invalid_theme", `a theme is already called '${name}'`);
  };
  // Every save a version, the last HISTORY_MAX kept, as versions.py does (lumilang-ha issue 247).
  const HISTORY_MAX = 100;
  const history = new Map<string, { versions: Design[]; saves: number }>();
  const record = (d: Design) => {
    const h = history.get(d.id) ?? { versions: [], saves: 0 };
    h.versions = [...h.versions.filter((v) => v.rev !== d.rev), clone({ ...d, updated: d.updated ?? new Date().toISOString() })].slice(-HISTORY_MAX);
    h.saves += 1;
    history.set(d.id, h);
  };
  const save = (did: string, baseRev: number, design: Design) => {
    const cur = find(did);
    if (cur.rev !== baseRev) throw new ApiError("conflict", "The design changed in another window.");
    if (!history.has(did)) record(cur);
    const name = unique(design.name, did);
    const next = { ...clone(design), name, id: did, rev: cur.rev + 1, panels: cur.panels, updated: new Date().toISOString() };
    designs = designs.map((x) => (x.id === did ? next : x));
    record(next);
    changed();
    return wait({ design: next, updates: next.panels.map((panel_id) => ({ panel_id, updated: true })), ...(name !== design.name.trim() ? { renamed: true } : {}) });
  };
  let n = designs.length;
  const newId = () => `d${Date.now().toString(36)}${(n++).toString(36)}`;
  const link = (did: string, ids: string[]) => {
    panels = panels.map((p) => (ids.includes(p.panel_id) ? { ...p, design_id: did } : p));
    designs = designs.map((d) => ({ ...d, panels: d.id === did ? [...new Set([...d.panels, ...ids])] : d.panels.filter((x) => !ids.includes(x)) }));
  };

  const api: Api = {
    kind: "mock",
    listDesigns: () => wait(designs),
    subscribeDesigns: async (cb) => {
      designSubs.add(cb);
      cb(clone(designs));
      return () => designSubs.delete(cb);
    },
    getDesign: async (id) => wait(find(id)),
    seed: async (theme) => {
      if (seeded || designs.length) { seeded = true; return wait(null); }
      seeded = true;
      const d: Design = { id: newId(), name: unique("Clock (sample)"), board: DEFAULT_BOARD, area_id: null, rev: 1, pages: [{ tiles: [{ tile: "clock" }] }], panels: [], ...(theme === "ha_light" || theme === "ha_dark" ? { theme } : {}) };
      designs.push(d);
      changed();
      return wait(d);
    },
    createDesign: async ({ name: asked, board, area_id, title }) => {
      const name = unique(asked);
      const d: Design = { id: newId(), name, title: title ?? name, board, area_id: area_id ?? null, rev: 1, pages: [{ title: title ?? name, tiles: [] }], panels: [] };
      designs.push(d);
      record(d);
      changed();
      return wait(d);
    },
    updateDesign: async (did, baseRev, design) => save(did, baseRev, design),
    history: async (did) => {
      find(did);
      const h = history.get(did) ?? { versions: [], saves: 0 };
      const versions = [...h.versions].reverse().map((v) => ({ rev: v.rev, saved: v.updated!, name: v.name, pages: v.pages.length, tiles: v.pages.reduce((a, p) => a + p.tiles.length, 0) }));
      return wait({ versions, kept: versions.length, saves: Math.max(h.saves, versions.length), dropped: Math.max(0, h.saves - versions.length), max: HISTORY_MAX });
    },
    restoreVersion: async (did, rev, baseRev) => {
      const v = history.get(did)?.versions.find((x) => x.rev === rev);
      if (!v) throw new ApiError("not_found", `version ${rev} is no longer kept`);
      return save(did, baseRev, { ...find(did), ...clone(v), pictures: v.pictures ?? null, id: did });  // the version's, or none, as designs.py
    },
    copyLayout: async (did, fromId, baseRev) => {
      if (did === fromId) throw new ApiError("invalid_design", "A display cannot copy the layout from itself.");
      const src = find(fromId);
      return save(did, baseRev, { ...find(did), pages: clone(src.pages), layout: src.layout, header: src.header });
    },
    exportDesign: async (did) => wait(JSON.stringify({ pages: find(did).pages }, null, 2)),
    importDesign: async (asked, text) => {
      let spec: { pages?: Design["pages"]; tiles?: Design["pages"][number]["tiles"] };
      try { spec = JSON.parse(text); } catch (e: any) { throw new ApiError("invalid_design", `not YAML: ${e?.message ?? e}`); }
      const pages = spec?.pages ?? (spec?.tiles ? [{ tiles: spec.tiles }] : null);
      if (!pages) throw new ApiError("invalid_design", "a spec has one of tiles, pages or area");
      const d: Design = { id: newId(), name: unique(asked), board: DEFAULT_BOARD, area_id: null, rev: 1, pages, panels: [] };
      designs.push(d);
      record(d);
      changed();
      return wait(d);
    },
    deleteDesign: async (did) => {
      find(did);
      designs = designs.filter((x) => x.id !== did);
      panels = panels.map((p) => (p.design_id === did ? { ...p, design_id: null } : p));
      changed();
      panelsChanged();
    },
    duplicateDesign: async (did) => {
      const src = find(did);
      const d = { ...clone(src), id: newId(), name: unique(`${src.name} copy`), rev: 1, panels: [] };
      designs.push(d);
      changed();
      return wait(d);
    },
    listBoards: () => wait(boards),
    subscribeThemes: async (cb) => {
      themeSubs.add(cb);
      cb(clone(themes));
      return () => themeSubs.delete(cb);
    },
    createTheme: async (input) => {
      uniqueTheme(input.name);
      const made: CustomTheme = { ...clone(input), id: `t${(0x10000000 + themes.length + n++).toString(16).slice(-8)}`, source: "editor", rev: 1 };
      themes.push(made);
      themesChanged();
      return wait(made);
    },
    updateTheme: async (id, changes, rederived = false) => {
      const cur = findTheme(id);
      if (cur.read_only) throw new ApiError("invalid_theme", `'${cur.name}' is defined in YAML: duplicate it to change it`);
      if (changes.name) uniqueTheme(changes.name, id);
      const next = { ...cur, ...clone(changes), rederived, rev: (cur.rev ?? 1) + 1 };
      themes = themes.map((x) => (x.id === id ? next : x));
      themesChanged();
      return wait(next);
    },
    deriveTheme: async (id, key, pin, variants) => {
      const cur = findTheme(id);
      if (cur.key !== key) throw new ApiError("invalid_theme", `'${cur.name}' changed in YAML since the editor read it`);
      const merged = Object.fromEntries(Object.entries(cur.variants).map(([m, v]) => [m, { ...v, ...(variants as any)[m] }]));
      const next = { ...cur, variants: merged, pin, rederived: cur.pin != null };
      themes = themes.map((x) => (x.id === id ? next : x));
      themesChanged();
      return wait(next);
    },
    setStyled: async () => { await wait(null); },
    styledWanted: async () => wait([]),
    duplicateTheme: async (id) => {
      const { id: _id, rev: _rev, ...src } = findTheme(id);
      let name = `${src.name} copy`;
      for (let i = 2; themes.some((x) => x.name.toLowerCase() === name.toLowerCase()); i++) name = `${src.name} copy ${i}`;
      return api.createTheme({ ...(clone(src) as any), name });
    },
    deleteTheme: async (id) => {
      if (findTheme(id).read_only) throw new ApiError("invalid_theme", "a YAML theme is removed in YAML");
      const wearing = designs.filter((d) => d.theme === lookOf(id)).map((d) => d.name);
      if (wearing.length) throw new ApiError("in_use", `Designs still wear this theme: ${wearing.join(", ")}.`, "theme_in_use", { designs: wearing.join(", ") });
      themes = themes.filter((x) => x.id !== id);
      themesChanged();
    },
    compile: async (design, board) => {
      const c = localCompile(design, boardById(boards, board ?? design.board), opts.hass?.());
      return wait({ ...c, findings: [...c.findings, ...mismatches(design, opts.hass?.())] });
    },
    assign: async (did, ids) => {
      find(did);
      link(did, ids);
      changed();
      panelsChanged();
      return wait(panels.filter((p) => ids.includes(p.panel_id)));
    },
    unassign: async (ids) => {
      panels = panels.map((p) => (ids.includes(p.panel_id) ? { ...p, design_id: null } : p));
      designs = designs.map((d) => ({ ...d, panels: d.panels.filter((x) => !ids.includes(x)) }));
      changed();
      panelsChanged();
      return wait(panels.filter((p) => ids.includes(p.panel_id)));
    },
    listPanels: () => wait(panels),
    subscribePanels: async (cb) => {
      panelSubs.add(cb);
      cb(clone(panels));
      return () => panelSubs.delete(cb);
    },
    subscribeFleet: async (cb) => {
      fleetSubs.add(cb);
      cb(clone({ panels, found, listening_since: since }));
      return () => fleetSubs.delete(cb);
    },
    panelReach: () => wait(opts.reach ?? { address: "192.168.1.20", problem: null, others: [] }),
    addPanel: async ({ panel_id, name, area_id, code }) => {
      const f = found.find((x) => x.panel_id === panel_id);
      if (f?.code && code !== "123456") throw new ApiError("not_added", "The code did not match. Check the panel and type the code it shows now: after three wrong ones it shows a new one.", "pairing_code_wrong");
      if (!f || f.state !== "waiting") throw new ApiError("not_added", `${panel_id} can't be added: ${f?.reason ?? "not seen"}`);
      if (f.again) {
        found = found.filter((x) => x !== f);
        panels = panels.map((p) => (p.panel_id === panel_id ? { ...p, status: "online" as const } : p));
        panelsChanged();
        return wait(`entry-${panel_id}`);
      }
      const room = area_id ? opts.hass?.()?.areas?.[area_id]?.name : null;
      found = found.filter((x) => x !== f);
      panels.push({ panel_id, name: name || f.name || (room ? `${room} panel` : panel_id), area_id, status: "online", board: f.board ?? null, fw: f.fw, last_seen: f.last_seen });
      panelsChanged();
      return wait(`entry-${panel_id}`);
    },
    about: async () => wait({ version: "0.2.0", sha: "0123456789abcdef", ref: "main" }),
    diagnostics: async () => wait({
      integration: { version: "0.2.0", sha: "0123456789abcdef", ref: "main" },
      brokers: [{ kind: "ha" as const, state: "connected" as const }],
      panels: panels.map((p) => ({ ...p, screen: true, render: "built", refused: null, dn: "ok" as const })),
      found, listening_since: since, issues: [], entries_not_loaded: [], setup_data: setupData,
    }),
    deleteSetupData: async () => {
      const deleted = setupData.sent;
      setupData = { sent: 0, undeleted: 0 };
      return wait({ ...setupData, deleted, failed: 0 });
    },
    forgetPanels: async (ids) => {
      const live = found.find((x) => ids.includes(x.panel_id) && x.heard);
      if (live) throw new ApiError("not_forgotten", `${live.panel_id} is still sending: switch it off first`);
      const gone = found.filter((x) => ids.includes(x.panel_id)).map((x) => x.panel_id);
      found = found.filter((x) => !gone.includes(x.panel_id));
      panelsChanged();
      return wait(gone);
    },
    settings: () => wait(shared),
    setSettings: async (changes) => {
      const { studio, ...rest } = changes;
      shared = { ...shared, ...rest, studio: { ...shared.studio, ...studio } };
      return wait(shared);
    },
    resetIdentity: async () => { const ended = shared.assistant_links; shared = { ...shared, assistant_links: 0 }; return wait({ ended }); },
    deleteRecords: async () => { const deleted = shared.records.sent; shared = { ...shared, records: { sent: 0, undeleted: 0 } }; return wait({ deleted, failed: 0 }); },
    panelWake: () => wait(wake),
    setPanelWake: async (_id, sensors, delay) => { wake = { ...wake, sensors, delay }; },
    panelLook: () => wait(look),
    setPanelLook: async (_id, next) => { const { glass, ...rest } = next; look = { ...look, ...rest, glass: glass ?? look.glass }; },
    removePanel: async (id) => {
      const p = panels.find((x) => x.panel_id === id);
      if (!p) throw new ApiError("not_removed", `${id} is not added.`);
      if (!p.virtual && p.status === "online") throw new ApiError("not_removed", `${id} is online, so it can't be removed. Switch it off first.`);
      panels = panels.filter((x) => x.panel_id !== id);
      panelsChanged();
      return wait(undefined);
    },
    livePreview: async () => {
      throw new ApiError("not_supported", "The live preview needs a newer LumiLang integration.");
    },
    previewBundle: async () => {
      throw new ApiError("not_supported", "The live preview needs a newer LumiLang integration.");
    },
    tryIt: async () => {
      throw new ApiError("not_supported", "Try it on the panel's renderer needs a newer LumiLang integration.");
    },
  };
  if (opts.shop) {
    const { items: _i, published: _p, shares: _s, ...shop } = mockStoreApi({ hass: opts.hass, delay: opts.delay, ...opts.shop });
    Object.assign(api, shop);
  }
  return api;
}
