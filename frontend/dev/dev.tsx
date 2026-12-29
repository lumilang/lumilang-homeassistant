/* `npm run dev` and the screenshots: the panel on the test house with the mock API.
 * URL: ?dark, ?lang=de, ?seed (two designs, two panels, panels waiting), #/design/<id>, #/panels.
 * ?account=in|none|lapsed: the account note; ?connect: the home offers Connect a screen; ?epaper: the home's first panel is an e-paper one. */
import { render } from "preact";
import { DisplaysApp } from "../src/App";
import { mismatches, mockApi } from "../src/api/mock";
import { mockStoreApi } from "../src/api/mockStore";
import type { AssistEntry, Board } from "../src/api/types";
import { FALLBACK_BOARDS } from "../src/model/boards";
import { css } from "../src/styles";
import { fakeHass } from "../test/fixtures";
import fx from "../../tests/fixtures/browser_compiler.json";
import { D } from "../src/compile/data";
import { compileDesign, type CompilerInfo } from "../src/compile/index";

const q = new URLSearchParams(location.search);
if (q.has("dark")) document.documentElement.classList.add("dark");
// HA's own light/dark (themes.darkMode) as ?dark sets the page's: what the app draws in "Home Assistant's mode" follows it.
const hass = fakeHass({ language: q.get("lang") ?? "en", locale: { language: q.get("lang") ?? "en" }, themes: { darkMode: q.has("dark") } });
const seed = q.has("seed");

// ?agent: Home Assistant has an AI assistant (Claude), so the editor's AI line is the working one, not the notice that none is set up.
if (q.has("agent")) {
  const was = hass.callWS.bind(hass);
  (hass as any).callWS = (msg: any) => (msg?.type === "conversation/agent/list" ? Promise.resolve({ agents: [{ id: "conversation.claude", name: "Claude" }] }) : was(msg));
}
// The catalogue's e-paper board (display.py nm-epd-420), so ?ai can land a version drawn for it.
const EPD: Board = { id: "nm-epd-420", name: 'NM-EPD-420 4.2" e-paper', w: 400, h: 300, dpi: 119, shape: "rect", touch: false, color: "bwr", kind: "epaper", nodes: 100, product: true };
const api = mockApi({
  hass: () => hass,
  boards: [...FALLBACK_BOARDS, EPD],
  designs: seed
    ? [
        { id: "kitchen", name: "Kitchen", board: "dlc35010r", area_id: "kitchen", rev: 3, panels: ["p1"], pages: [{ title: "Kitchen", tiles: [
          { entity: "light.kitchen_ceiling" }, { entity: "light.kitchen_counter" }, { entity: "climate.kitchen" },
          { entity: "cover.kitchen_blind" }, { entity: "script.good_morning" }, { entity: "switch.coffee" }] }] },
        { id: "hallway", name: "Hallway", board: "esp32_2432s024", area_id: "hallway", rev: 1, panels: [], pages: [{ title: "Hallway", tiles: [
          { entity: "lock.front_door" }, { entity: "alarm_control_panel.home" }, { entity: "light.hallway_old" }] }] },
      ]
    : [],
  panels: seed ? [{ panel_id: "p1", device_id: "d1", name: "Kitchen panel", area_id: "kitchen", status: "online", board: q.has("epaper") ? EPD.id : "dlc35010r", design_id: "kitchen" },
    { panel_id: "p2", device_id: "d2", name: "Hallway panel", area_id: "hallway", status: "offline", since: new Date(Date.now() - 3.6e6).toISOString(), last_seen: new Date(Date.now() - 3.6e6).toISOString(), board: "esp32_2432s024", design_id: null },
    { panel_id: "p3", device_id: "d3", name: "Bedroom panel", area_id: "bedroom", status: "unknown", last_seen: new Date(Date.now() - 7.2e6).toISOString(), board: "dlc35010r", design_id: null }] : [],
  found: seed ? [
    { panel_id: "dfp_3be0a1c2", board: "esp32_8048s070c", fw: "0.1.4", via: "ha_mqtt", state: "waiting", ignored: false, heard: true, last_seen: new Date(Date.now() - 4e4).toISOString() },
    { panel_id: "disp-c3", board: "esp32_2432s024", fw: "0.0.9", via: "ha_mqtt", state: "blocked", reason: "no_remote", ignored: false, heard: true, last_seen: new Date(Date.now() - 2e5).toISOString() },
    ...["lab-dispsettings2", "lab-newcomer", "ha-demo"].map((panel_id) => ({ panel_id, board: "dlc35010r", fw: "0.1.2", via: "ha_mqtt", state: "waiting" as const, ignored: false, heard: false })),
  ] : [],
});

if (q.has("connect")) api.connectCheck = async () => { throw new Error("not in the mock"); };
const account = q.get("account");
if (account) {
  api.account = async () => (account === "none" ? null : { entry_id: "acc", name: "Alex", state: account === "lapsed" ? "signed_out" : "signed_in" });
  api.accountSignIn = async () => ({ state: "done" });
  api.unlinkAccount = async () => {};
}

if (seed) {
  // The seed's Diagnostics shows each kind of finding: the hallway panel gets no screen and a broker that won't serve dn/.
  const base = api.diagnostics;
  api.diagnostics = async () => {
    const d = await base();
    return { ...d, panels: d.panels.map((p) => (p.panel_id === "p2" ? { ...p, screen: false, dn: "unreadable" as const } : p)) };
  };
}

// The live preview as a panel answers it: someone tapped it 20 s ago, so the editor asks first.
api.livePreview = async (input) => {
  if (!input.force) throw Object.assign(new Error("tap:20"), { code: "in_use" });
  return { update: async () => {}, stop() {} };
};

// ?renderer: the pinned renderer from perf/bundle (perf/bundle.sh), so the glass draws as in HA.
if (q.has("renderer")) {
  api.previewBundle = async () => ({ url: "/perf/bundle/", fw: "dev" }) as any;
  // And the browser compiler as the integration answers designs/compile (perf/main.tsx): the setup's cards and the
  // editor's glass are the panel's drawing of the real document, not the local layout's.
  const info: CompilerInfo = { texts: D.tiles.TEXTS, translations: (fx as any).translations, temp_unit: "°C", library: null, themes: { themes: {}, default: null, default_dark: null } };
  api.compiler = async () => info;
  (api as { kind: string }).kind = "ws"; // the editor asks a "ws" integration to compile (Editor.tsx request)
  api.compile = async (d, board, opts = {}) => {
    const b = (await api.listBoards()).find((x) => x.id === (board ?? d.board)) ?? FALLBACK_BOARDS[0];
    const c = compileDesign(d, b, info, hass, opts.page ?? 0, opts.glass).compiled;
    return { ...c, findings: [...c.findings, ...mismatches(d, hass)] }; // what the integration's wiring check adds
  };
  // Try it as perf/main.tsx runs it: the compiled screen out as dn/ leaves, a tap named back as `would_run`.
  api.tryIt = async (input, onMessage) => {
    const b = (await api.listBoards()).find((x) => x.id === input.board) ?? FALLBACK_BOARDS[0];
    let at = input.page, pages = 1;
    const show = (page: number) => {
      const c = compileDesign(input.design, b, info, hass, page, null).compiled as any;
      pages = c.pages ?? 1;
      onMessage("dn/lumilang/doc", JSON.stringify(c.screen.document));
      onMessage("dn/lumilang/state", JSON.stringify({ ...c.screen.state, ...c.screen.values }));
    };
    show(at);
    return {
      stop() {},
      emit: async (leaf, payload) => {
        const verb = leaf === "up/lumilang/emit" ? JSON.parse(payload).v : null;
        if (verb === "page.next" || verb === "page.prev") return show((at = (at + (verb === "page.next" ? 1 : pages - 1)) % pages));
        if (verb) onMessage("would_run", JSON.stringify([verb]));
      },
    };
  };
}

// ?ai: Connect your own AI with an assistant link service; window.__draw(doc, state?, png?, findings?, board?) lands a
// render as the cloud's would (board "WxH", 480x320 by default), window.__forget() empties the history.
if (q.has("ai")) {
  type Entry = AssistEntry & { document: unknown; state: Record<string, unknown>; png: string | null };
  let entries: Entry[] = [];
  const subs = new Set<(e: AssistEntry[]) => void>();
  const listed = () => entries.map(({ document: _d, state: _s, png: _p, ...e }) => e);
  const changed = () => subs.forEach((cb) => cb(listed()));
  // The link made here is "connected" 3 s later, as an assistant's first call would make it. ?account: signing in is a
  // LumiLang account's (?account=in: already signed in), the account's connection waits ?wait seconds (8) for "Claude".
  let made: { at: number; expires_at: number; kind: "trial" | "account" } | null = null;
  let signedIn = q.get("account") === "in", signAt = 0;
  const waitMs = Number(q.get("wait") ?? 8) * 1000;
  // window.__assistants(list) pushes that list as the connections (link/subscribe, as the card learns of each call); null goes back to the link made here.
  let pushed: any[] | null = null;
  const watchers = new Set<(s: any) => void>();
  api.subscribeLink = async (cb) => { watchers.add(cb); cb(await api.linkStatus!()); return () => watchers.delete(cb); };
  Object.assign(window, { __assistants: (list: any[] | null) => { pushed = list; void api.linkStatus!().then((st) => watchers.forEach((cb) => cb(st))); } });
  api.linkStatus = async () => ({ address: "https://lumilang.ai/mcp", state: "online",
    signed_in: signedIn ? { entry_id: "acc", name: "Alex", state: "signed_in" as const } : null,
    ...(q.has("account") ? { account_state: signedIn ? ("signed_in" as const) : null } : {}),
    assistants: pushed ?? (made ? [{ id: "l1", kind: made.kind, expires_at: made.expires_at,
      first_seen: Date.now() - made.at > (made.kind === "account" ? waitMs : 3000) ? made.at / 1000 + 3 : null, last_used: null, shares: 21,
      name: made.kind === "account" && Date.now() - made.at > waitMs ? "Claude" : null, carried: false, others: 0, ops: 0, missed: 0, pad_gone: false }] : []),
    identity: { kind: "installation", made_at: Date.now() / 1000, used: true, renewed: null } } as any);
  if (q.has("account")) {
    const pending = { state: "waiting" as const, flow_id: "f1", url: `${location.origin}/?device`, code: "WDJB-MJHT" };
    api.accountSignIn = async (flowId) => {
      if (!flowId) { signAt = Date.now(); return pending; }
      if (Date.now() - signAt < 3000) return pending;
      signedIn = true;
      return { state: "done" };
    };
  }
  api.linkPreview = async () => ({
    consent: { domains: ["light", "sensor", "climate"], names: true, areas: true, safety: [], exclude: [] },
    domains: [{ domain: "light", count: 6, ticked: true }, { domain: "sensor", count: 14, ticked: true }, { domain: "climate", count: 1, ticked: true }],
    safety: [{ group: "lock", count: 1, ticked: false }], catalog: {}, pad: null, sha: "dev",
  });
  api.linkCreate = async (_d, _c, _s, how) => {
    const kind = how?.kind === "account" ? "account" : "trial";
    made = { at: Date.now(), expires_at: Date.now() / 1000 + (kind === "account" ? 600 : 3600), kind };
    if (kind === "account") return { link_id: "l1", kind, url: "https://lumilang.ai/mcp", expires_at: made.expires_at };
    return { link_id: "l1", kind, url: `${location.origin}/mcp/l/dev-${Math.random().toString(36).slice(2, 14)}`, expires_at: made.expires_at };
  };
  api.linkRevoke = async () => { made = null; };
  api.linkResetIdentity = async () => { const n = made ? 1 : 0; made = null; return { revoked: n, unreached: 0, hub: "unsupported" }; };
  api.subscribeAssist = async (cb) => { const send = (e: AssistEntry[]) => cb(e, 0); subs.add(send); send(listed()); return () => subs.delete(send); };
  api.assistList = async () => listed();
  api.assistGet = async (id) => { const e = entries.find((x) => x.id === id); return { renderings: e?.png ? [{ board: e.board ?? "480x320", png: e.png }] : [] }; };
  api.claimReview = () => new Promise(() => {}); // "Keep as a design…" is offered; pressing it only waits
  api.assistPreview = async () => ({ stop() {} }); // "Show on a panel" is offered where there is a panel
  api.assistDelete = async (id) => { entries = entries.filter((e) => e.id !== id); changed(); };
  api.tryEntry = async (input, onMessage) => {
    const e = entries.find((x) => x.id === input.entry_id)!;
    // As assist.py's DocumentTry: an e-paper board wears the light theme a paper panel boots with.
    const paper = input.board === EPD.id;
    onMessage("dn/lumilang/theme", paper ? JSON.stringify({ seed: "#03a9f4", mode: "light" }) : "");
    onMessage("dn/lumilang/doc", JSON.stringify(e.document));
    onMessage("dn/lumilang/state", JSON.stringify(e.state));
    return { emit: async () => {}, stop() {} };
  };
  Object.assign(window, {
    __draw: (document: unknown, state: Record<string, unknown> = {}, png: string | null = null, findings: AssistEntry["findings"] = [], board = "480x320", screen?: AssistEntry["screen"]) => {
      const id = Math.random().toString(36).slice(2);
      entries = [{ id, time: new Date().toISOString(), link: "l1", board, errors: findings.filter((f) => f.severity === "error").length,
        warnings: findings.filter((f) => f.severity === "warning").length, touch_errors: 0, findings, pictures: png ? 1 : 0, caught_up: !png, document, state, png, ...(screen ? { screen } : {}) }, ...entries];
      changed();
    },
    __forget: () => { entries = []; changed(); },
    __entries: () => entries,
    __add: (e: Entry) => { entries = [{ ...e, png: null }, ...entries]; changed(); },
  });
}

// ?store: the store page, the adopt, publish and edit sheets on mockStore.ts (the Kitchen panel's weather pinned at 1.1.0,
// so an update waits); ?store&noaccount: no account linked.
if (q.has("store")) {
  const add = (entity_id: string, state: string, attributes: Record<string, unknown>) => { hass.states[entity_id] = { entity_id, state, attributes }; };
  add("weather.home", "partlycloudy", { friendly_name: "Home", temperature: 14 });
  add("sensor.outdoor_temperature", "13.8", { friendly_name: "Outdoor temperature", unit_of_measurement: "°C", device_class: "temperature" });
  add("sensor.living_humidity", "52", { friendly_name: "Living room humidity", unit_of_measurement: "%", device_class: "humidity" });
  add("sensor.living_temperature", "21.4", { friendly_name: "Living room temperature", unit_of_measurement: "°C", device_class: "temperature" });
  const ai = window as unknown as { __entries?: () => any[]; __add?: (e: any) => void };
  const { items: _i, published: _p, ...shop } = mockStoreApi({ hass: () => hass, account: !q.has("noaccount"), entries: () => ai.__entries?.() ?? [], addEntry: (e) => ai.__add?.(e) });
  Object.assign(api, shop);
  api.account = async () => (q.has("noaccount") ? null : { entry_id: "acc", name: "Alex", state: "signed_in" });
}

const host = document.querySelector("lumilang-displays")!;
const root = host.attachShadow({ mode: "open" });
const style = document.createElement("style");
style.textContent = css;
const mount = document.createElement("div");
root.append(style, mount);
const draw = () =>
  render(
    <DisplaysApp hass={hass} api={api} narrow={innerWidth < 870} path={location.hash.slice(1)} navigate={(p) => { location.hash = p; }} />,
    mount,
  );
addEventListener("hashchange", draw);
addEventListener("resize", draw);
draw();
