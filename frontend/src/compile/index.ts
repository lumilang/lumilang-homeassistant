/* The editor's own compiler: designs/compile's answer, built in the browser from the Python compiler's tables and the
 * `ha` library the integration pins, so an edit reaches the glass without a round trip. The integration's compile
 * stays the authority (saves, panels, live values); CI's parity job holds this to it. @req HA-1 */
import type { Board, Compiled, Design } from "../api/types";
import type { Hass } from "../hass";
import { NoOutline } from "./icons";
import * as looks from "./looks";
import { isPaper } from "../editor/paper";
import { styledFor } from "../theme/styled";
import type { Json, Obj } from "./py";
import { SpecError, compileSpec, layoutOf, type Context, type Display, type Library } from "./spec";
import type { Entity } from "./tiles";
import type { EnergySetup } from "./energy";
import { valuesOf } from "./values";

export { NoOutline, SpecError };

/** designs/compiler's answer: what the compiler reads besides hass.states. */
export interface CompilerInfo {
  texts: Record<string, string>;
  translations: Record<string, string>;
  temp_unit: string;
  library: Library | null;
  themes: looks.Themes;
  /** Outlines by icon name (HA-280): the entities' icons and the tiles' own; absent from an integration older than them. */
  outlines?: Record<string, string>;
  /** Each script's own service and fields (HA-25); absent from an integration older than them. */
  scripts?: Record<string, Obj>;
  /** A demo Energy setup, for the setup's cards: with it an energy tile is compiled here, else it is the integration's. */
  energy?: EnergySetup;
}

type States = Record<string, { entity_id?: string; state: string; attributes: Obj }>;

/** What hass knows of an entity's device: the entity registry and the device registry (hass.entities, hass.devices). */
export type Registry = Pick<Hass, "entities" | "devices">;

const contexts = new WeakMap<CompilerInfo, WeakMap<States, { registry: Registry; ctx: Context }>>();

/** spec.py `async_context` from hass.states, one per (info, hass.states, registry): its memo outlives an edit, not a
 * state change. `registry`: each entity's device and its name, which tell an entity's own name from its full one. */
export function contextOf(info: CompilerInfo, states: States, registry: Registry = {}): Context {
  let byStates = contexts.get(info);
  if (!byStates) contexts.set(info, (byStates = new WeakMap()));
  const had = byStates.get(states);
  if (had && had.registry.entities === registry.entities && had.registry.devices === registry.devices) return had.ctx;
  const ctx = contextNow(info, states, registry);
  byStates.set(states, { registry: { entities: registry.entities, devices: registry.devices }, ctx });
  return ctx;
}

function contextNow(info: CompilerInfo, states: States, registry: Registry): Context {
  const entities: Record<string, Entity> = {};
  for (const [id, s] of Object.entries(states)) {
    const a = s.attributes || {};
    entities[id] = { entity_id: id, name: a.friendly_name || id, icon: a.icon ?? null, device_class: a.device_class ?? null, attributes: a };
    // spec.py `_devices_of`: the device an entity belongs to, and its name as a person sees it.
    const did = registry.entities?.[id]?.device_id, device = did ? registry.devices?.[did] : undefined;
    if (did && device) Object.assign(entities[id], { device_id: did, device: device.name_by_user || device.name || null });
  }
  return { entities, translations: info.translations, temp_unit: info.temp_unit, texts: info.texts, library: info.library, scripts: info.scripts ?? {}, outlines: info.outlines, energy: info.energy };
}

export const displayOf = (b: Pick<Board, "w" | "h" | "dpi" | "shape" | "touch" | "color" | "nodes" | "caps">): Display =>
  ({ w: b.w, h: b.h, dpi: b.dpi, shape: b.shape, touch: b.touch !== false, color: b.color, nodes: b.nodes ?? 100, caps: new Set(b.caps ?? []) });

/** designs.py `spec_of`: the spec a design stands for. */
export function specOf(design: Pick<Design, "pages" | "title" | "theme"> & Obj): Obj {
  const spec: Obj = { pages: design.pages?.length ? design.pages : [{ tiles: [] }] };
  for (const k of ["title", "theme", "look", "layout", "header", "empty", "exposed_to"]) if (design[k] != null) spec[k] = design[k];
  return spec;
}

export interface BrowserCompile {
  /** The answer as designs/compile gives it with `preview`: layout, findings, the page's screen with its values. */
  compiled: Compiled;
  /** The bindings' values (HA's own where `known` had them). */
  values: Obj;
}

/**
 * `design` on `board`, compiled page `page` with the look worn on `glass`, as designs/compile answers with `preview`.
 * `known`: a binding's value as HA last gave it, to prefer over the browser's own reading. Throws SpecError where the
 * integration would refuse the design (it then says why).
 */
export function compileDesign(design: Design, board: Board, info: CompilerInfo, hass: Pick<Hass, "states" | "entities" | "devices">, page: number,
  glass: "light" | "dark" | null | undefined, known?: (binding: Obj) => Json | undefined): BrowserCompile {
  // Left to the integration: a room screen (its tiles come from HA's registries) and a raw LumiLang tile (its verbs are
  // checked against its actions, which only the integration holds).
  if ((design as Obj).area || design.area_id && !design.pages?.length) throw new SpecError("a room screen is compiled by the integration");
  if (design.pages.some((p) => p.tiles.some((t) => t.tile === "lumilang" || (!t.entity && !["clock", "page"].includes(t.tile ?? "") && !(t.tile === "energy" && info.energy))))) {
    throw new SpecError("a raw LumiLang tile is compiled by the integration");
  }
  if (design.layout === "flow") throw new SpecError("one document for every screen is made by the integration");
  const spec = specOf(design);
  const d = displayOf(board);
  const states = hass.states as unknown as States;
  const ctx = contextOf(info, states, hass);
  const sun = looks.haMode(states);
  // A look (styles.py) wears its direction's colours, every token as the panel shows it, as the integration sends them.
  // An e-paper board's renderer themes it, white paper and black ink, whatever theme it is sent: no colours in the document.
  const styled = isPaper(board) ? null : styledFor(info.themes, spec.theme, spec.look, glass, sun);
  const theme = isPaper(board) ? null : styled ? { ...styled.message, colors: styled.shown } : looks.themeFor(info.themes, spec.theme, glass, sun);
  const screen = compileSpec(spec, d, ctx, null, page, theme);
  const answer = layoutOf(spec, screen, d, ctx, (e) => e in states);
  const values = valuesOf(screen.bindings, screen.evaluate, states, known);
  const compiled = {
    ok: !answer.findings.some((f) => f.severity === "error"),
    board: design.board,
    ...answer,
    screen: { document: screen.document, state: screen.state, bindings: screen.bindings, page: screen.page, values, theme },
  } as unknown as Compiled;
  return { compiled, values };
}
