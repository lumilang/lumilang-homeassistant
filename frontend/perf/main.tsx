/// <reference types="vite/client" />
/* The editor as HA runs it, for perf/run.mjs: the real Edit layout on the pinned renderer (served at /bundle/), a design
 * of tests/fixtures/browser_compiler.json on its board (or ?board=, in ?layout=), and an integration whose compile answers after `?rtt=` ms with
 * what designs/compile answers (the browser compiler's, equal to it by CI's parity job). ?design=stress30|kitchen.
 * ?store=1 starts on the home with no designs (with &first=1: the first open's one display, HA-55), keeps them in localStorage (a reload finds them) and exposes window.__api,
 * for perf/layouts.mjs; ?path=/design/<id> reopens one. ?lib=1: the pinned `ha` library (custom_components/lumilang/vendor) on boards
 * that announce what it needs, for perf/libtile.mjs. ?light: HA in light mode (else dark); window.__setDark(b) switches it live.
 * ?ones: every tile 1×1, the densest page. ?lang=<code>: HA's language; en-XA is the pseudo-locale (perf/pseudo.mjs), window.__t the page's translator. */
import { render } from "preact";
import catalogue from "../../tests/fixtures/board_catalogue.json";
import fx from "../../tests/fixtures/browser_compiler.json";
import { DisplaysApp } from "../src/App";
import { mockApi } from "../src/api/mock";
import type { Api, Board, CustomTheme, Design, Panel } from "../src/api/types";
import { TOKENS } from "../src/vendor/lumilang-theme/theme.js";
import { D } from "../src/compile/data";
import { glassOf } from "../src/model/boards";
import { compileDesign, type CompilerInfo } from "../src/compile/index";
import { css } from "../src/styles";
import { byMode } from "../src/theme/custom";
import { STRINGS, addCatalogue, translator } from "../src/i18n";
import { pseudo } from "../src/i18n/pseudo";

const q = new URLSearchParams(location.search);
const name = q.get("design") ?? "stress30";
const rtt = Number(q.get("rtt") ?? 18);
const f = fx as any;
const states = Object.fromEntries(f.states.map((s: any) => [s.entity_id, { ...s, last_changed: "", last_updated: "" }]));
// ?house=<n> (perf/setup.mjs): n entities over six rooms, each a copy of a fixture state, named for its room.
const ROOMS = ["Kitchen", "Living room", "Bedroom", "Hallway", "Office", "Bathroom"];
const roomOf: Record<string, string> = {};
const houseN = Number(q.get("house") ?? 0);
if (houseN) {
  const kinds = f.states.filter((s: any) => !["sun", "zone", "weather"].includes(s.entity_id.split(".")[0]));
  for (const id of Object.keys(states)) delete states[id];
  for (let i = 0; i < houseN; i++) {
    const src = kinds[i % kinds.length], room = ROOMS[i % ROOMS.length], [domain, obj] = src.entity_id.split(".");
    const id = `${domain}.${room.toLowerCase().replace(/ /g, "_")}_${obj}_${i}`;
    states[id] = { ...src, entity_id: id, attributes: { ...src.attributes, friendly_name: `${room} ${src.attributes.friendly_name ?? obj}` }, last_changed: "", last_updated: "" };
    roomOf[id] = room.toLowerCase().replace(/ /g, "_");
  }
}
let used: string[] = [];  // what the page shows, as the AI's line said when it asked
const hass: any = {
  states,
  entities: Object.fromEntries(Object.keys(states).map((id) => [id, { entity_id: id, area_id: roomOf[id] ?? "kitchen" }])),
  devices: {},
  areas: houseN ? Object.fromEntries(ROOMS.map((r) => [r.toLowerCase().replace(/ /g, "_"), { area_id: r.toLowerCase().replace(/ /g, "_"), name: r }])) : { kitchen: { area_id: "kitchen", name: "Kitchen" } },
  language: q.get("lang") ?? "en",
  locale: { language: q.get("lang") ?? "en" },
  themes: { themes: {}, default_theme: "default", default_dark_theme: null, darkMode: !q.has("light") },
  connection: { subscribeMessage: async () => async () => {} },
  // ?ai=ok|slow|error|none|low|cut: the AI's line (perf/aifit.mjs): an assistant that answers with a draft, never answers, fails with a long message,
  // or none set up; one with a low token limit, and one whose answer was cut off by it.
  callWS: async (m: any) => {
    const ai = q.get("ai");
    if (ai && m.type === "conversation/agent/list") return { agents: ai === "none" ? [] : [{ id: "conversation.claude", name: "Claude" }] };
    if (ai && m.type === "lumilang/draft/devices") used = m.used ?? [];
    if (ai && m.type === "lumilang/draft/devices") return { devices: Object.entries(states).map(([entity, s]: [string, any]) => ({ entity, name: s.attributes.friendly_name ?? entity })) };
    if (m.type === "lumilang/draft/limit" && (ai === "low" || ai === "cut")) return { model: "claude-haiku-5-5", limit: ai === "low" ? 3000 : 19400, small: ai === "low", name: "Claude conversation" };
    if (ai && m.type === "conversation/process") {
      if (ai === "cut") return { response: { response_type: "error", data: { code: "unknown" }, speech: { plain: { speech: "Claude reached the output token limit before completing the response" } } } };
      if (ai === "slow") return new Promise(() => {});
      if (ai === "error") throw { code: "home_assistant_error", message: "The assistant could not be reached just now, the service answered with a long explanation that goes on and on so that the line has to hold it." };
      // A device the page does not show yet: an answer that holds only what is there makes no draft (HA-308).
      const id = Object.keys(states).find((k) => /^(switch|fan|light|sensor)\./.test(k) && !used.includes(k)) ?? Object.keys(states)[3];
      return { response: { speech: { plain: { speech: JSON.stringify({ tiles: [id] }) } } } };
    }
    throw { code: "unknown_command", message: "Unknown command." };
  },
  callService: async () => {},
};
// Loaded only for ?lib=1, so the other perf runs load what they always did.
const pinned: any = q.has("lib") ? await Object.values(import.meta.glob("../../custom_components/lumilang/vendor/ha-*.lib.json", { import: "default" }))[0]() : null;
const library = pinned && { version: pinned.version, sha256: "", components: pinned.components, classes: pinned.classes };
const info: CompilerInfo = { texts: D.tiles.TEXTS, translations: f.translations, temp_unit: f.temp_unit, library, themes: { themes: {}, default: null, default_dark: null } };
// ?board=, ?layout= and ?theme= put the fixture design on another board or in another layout (perf/edges.mjs).
const design: Design = {
  id: name, rev: 1, panels: [], area_id: "kitchen", ...f.designs[name],
  ...(q.get("board") ? { board: q.get("board")! } : {}), ...(q.get("layout") ? { layout: q.get("layout") as Design["layout"] } : {}), ...(q.get("theme") ? { theme: q.get("theme")! } : {}), ...(q.get("look") ? { look: q.get("look")! } : {}),
};
// ?ones: every tile 1×1, so a screen holds as many as its glass takes (perf/resize.mjs: 24 on a 7").
if (q.has("ones")) design.pages = design.pages.map((pg) => ({ ...pg, tiles: pg.tiles.map(({ at: _, ...x }) => ({ ...x, size: "1x1" as const })) }));
const store = q.has("store");
if (q.get("lang") === "en-XA") addCatalogue("en-XA", pseudo(STRINGS.en as Record<string, string>));
(window as any).__t = translator(hass.language);
// What the page shows that is the home's own data, not the integration's words (perf/pseudo.mjs).
(window as any).__data = [...Object.values(states).map((s: any) => s.attributes.friendly_name), ...Object.values(hass.areas).map((a: any) => a.name), ...catalogue.map((b: any) => b.name),
  ...Object.values(f.designs).flatMap((d: any) => [d.name, d.title, ...(d.pages ?? []).map((pg: any) => pg.title)])];
const boards = catalogue.map((b) => ({ product: true, ...b, ...(library ? { caps: [...D.library.CAPS, "mdi"] } : {}) })) as unknown as Board[];
// ?epd=800x480: one more e-paper board of that size, 124 dpi (a 7.5" one), beside the catalogue's (perf/epaper.mjs).
const epd = /^(\d+)x(\d+)$/.exec(q.get("epd") ?? "");
if (epd) {
  const [w, h] = [Number(epd[1]), Number(epd[2])];
  boards.push({ ...boards.find((b) => b.kind === "epaper")!, id: "epd-custom", name: `Custom e-paper ${w}x${h}`, w, h, dpi: 124, mm: undefined });
  (D.boards as Record<string, unknown>)["epd-custom"] = { ...(D.boards as any)["nm-epd-420"], w, h, dpi: 124 };
}
// ?themes=1 (perf/themes.mjs): a theme registered in YAML, and a panel showing the design whose system names its own
// colours (one more, one fewer than lumilang-theme's).
const yaml: CustomTheme = { id: "y_harbour", name: "Harbour", source: "yaml", read_only: true, key: "harbour", pin: null,
  variants: { light: { seed: "#03a9f4", direction: "lumen", overrides: {}, message: null } } };
const own: Panel = { panel_id: "hall", name: "Hall panel", status: "offline", board: design.board, design_id: design.id, virtual: true,
  theme_tokens: [...TOKENS.filter((t) => t !== "grass"), "glow"] };
const themed = q.has("themes") ? { themes: [yaml], panels: [own] } : {};
const base = mockApi(store ? { hass: () => hass, boards, store: localStorage, firstOpen: q.has("first") } : { hass: () => hass, boards, designs: [design], ...themed });
/** designs/create's design: one untitled page (the mock titles it), whose empty first page the editor takes as blank. */
const created: Api["createDesign"] = async (input) => {
  const d = await base.createDesign(input);
  return (await base.updateDesign(d.id, d.rev, { ...d, pages: [{ tiles: [] }] })).design;
};
const wait = (ms: number) => new Promise((ok) => setTimeout(ok, ms));
// Custom themes as designs/compile wears them: each one's saved message, by id (perf/themes.mjs).
void base.subscribeThemes((themes) => { info.themes = { ...info.themes, custom: byMode(themes) }; });
const api: Api = {
  ...base,
  kind: "ws",
  linkStatus: async () => ({}) as never,
  createDesign: created,
  compile: async (d, board, opts = {}) => {
    const b = (await base.listBoards()).find((x) => x.id === (board ?? d.board))!;
    await wait(rtt);
    const compiled = compileDesign(d, b, info, hass, opts.page ?? 0, opts.glass).compiled;
    (window as any).__compiled = compiled; // perf/libtile.mjs: the document the glass is sent
    return compiled;
  },
  compiler: async () => info,
  previewBundle: async (board) => {
    const b = D.boards[board] ?? glassOf(board) ?? D.boards.dlc35010r;
    // ?x2: the bundle carries a render-2x.wasm (perf/firstpicture.mjs's stand-in), as HA says of one that has it.
    return { url: "/bundle/", fw: "perf", display: { w: b.w, h: b.h, dpi: b.dpi, shape: b.shape }, x2: new URLSearchParams(location.search).has("x2") };
  },
};

// Try it as the integration runs it (websocket.py TrySession): the compiled screen out as dn/ leaves; a page step pages a
// document a page, a page.show is only noted (the glass turned itself), any other tap is named back as `would_run`. window.__calls counts service calls: none expected.
(window as any).__calls = 0;
hass.callService = async () => { (window as any).__calls += 1; };
api.tryIt = async (input, onMessage) => {
  (window as any).__tries = ((window as any).__tries ?? 0) + 1; // sessions started: a page the glass turned to starts none
  const b = (await base.listBoards()).find((x) => x.id === input.board)!;
  let at = input.page, pages = 1, laid: any[] = [];
  const lay = (page: number) => {
    const c = compileDesign(input.design, b, info, hass, page, null).compiled as any;
    pages = c.pages ?? 1;
    (window as any).__pages = pages;
    laid = c.layout?.find((l: any) => l.page === c.screen.page)?.tiles ?? [];
    return c;
  };
  const show = (page: number) => {
    const c = lay(page);
    onMessage("dn/lumilang/doc", JSON.stringify(c.screen.document));
    onMessage("dn/lumilang/state", JSON.stringify({ ...c.screen.state, ...c.screen.values }));
  };
  (window as any).__trySend = onMessage; // what a session sends by itself, as after a tap on a page tile
  show(at);
  return {
    stop() {},
    emit: async (leaf, payload) => {
      const verb = leaf === "up/lumilang/emit" ? JSON.parse(payload).v : null;
      ((window as any).__emits ??= []).push(verb ?? leaf);
      if (verb === "page.next" || verb === "page.prev") return show((at = (at + (verb === "page.next" ? 1 : pages - 1)) % pages));
      if (verb === "page.show") { const v = JSON.parse(payload).value; if (typeof v === "number") lay((at = v)); return; }
      const n = /^t(\d+)\./.exec(verb ?? "");
      const tile = laid.find((t) => verb?.startsWith(`${t.tid}.`)) ?? (n ? laid[Number(n[1])] : undefined);
      if (verb) onMessage("would_run", JSON.stringify([tile?.entity ? `${tile.entity.split(".")[0]}.toggle · ${hass.states[tile.entity]?.attributes?.friendly_name ?? tile.entity}` : verb]));
    },
  };
};

const host = document.querySelector("lumilang-displays")!;
const root = host.attachShadow({ mode: "open" });
const style = document.createElement("style");
style.textContent = css;
const mount = document.createElement("div");
root.append(style, mount);
// HA's mode as the Displays element wears it (main.tsx): the page's theme variables and the element's `mode`.
const wear = (dark: boolean) => {
  document.documentElement.classList.toggle("light", !dark);
  host.setAttribute("mode", dark ? "dark" : "light");
};
wear(hass.themes.darkMode);
(window as any).__api = api;
let shown = "";
(window as any).__setDark = (dark: boolean) => {
  Object.assign(hass, { themes: { ...hass.themes, darkMode: dark } });
  wear(dark);
  show(shown);
};
const show = (path: string) => {
  shown = path;
  if (store) history.replaceState(null, "", `?store=1${q.has("lang") ? `&lang=${q.get("lang")}` : ""}&path=${encodeURIComponent(path)}`);
  render(<DisplaysApp hass={hass} api={api} narrow={false} path={path} navigate={store || home ? show : () => {}} />, mount);
};
// ?home=1 (perf/firstpicture.mjs): the Displays home first, where the renderer is preloaded, and a design opened from it.
const home = q.has("home");
show(store ? (q.get("path") ?? "") : home ? "" : `/design/${name}`);
