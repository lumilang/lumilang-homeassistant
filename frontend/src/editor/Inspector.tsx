import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import { LookSegment } from "../setup/LookSegment";
import { PROPOSED } from "../setup/model";
import type { ActionSeq, Board, Compiled, CustomTheme, Design, Finding, Header, Hold, Layout, Panel, Size, Tap, Tile, WhileEntry } from "../api/types";
import { SIZES } from "../api/types";
import { D } from "../compile/data";
import { lookOf } from "../compile/looks";
import { check } from "../compile/value";
import { useApp } from "../context";
import type { Key } from "../i18n";
import type { Content } from "../model/design";
import { friendlyName } from "../hass";
import { nameParts } from "../model/rowNames";
import { statusLine, useIssueTitle } from "../home/PanelRow";
import { gridFor, typedTitled, sizeFits, sizesGrid, type Grid } from "../model/layout";
import { defaultLooks, domainOf, features, newTile, sizeSpan, sizedAs, tileSize, tone } from "../model/tiles";
import { EntityIcon, Icon } from "../ui/Icon";
import { useKeyboard } from "../ui/useKeyboard";
import type { Obj } from "../compile/py";
import { toneVar } from "./Glass";
import { isDrawing } from "../model/drawing";
import { DrawingInspector } from "./Drawing";
import { LayoutSelect } from "./LayoutSelect";
import { ScriptControl } from "./ScriptControl";
import type { Wired } from "../model/wiring";
/** How a history card may draw its hours, the default first (history.py `CHARTS`). */
const CHARTS: string[] = D.tiles.CHARTS;

type ActKind = "default" | "more_info" | "script" | "scene" | "service" | "page" | "none";

export function actKind(v: Tap | Hold | undefined, hold: boolean): { kind: ActKind; target?: string; page?: number; service?: string } {
  if (v === undefined) return { kind: hold ? "more_info" : "default" };
  if (v === "toggle") return { kind: "default" };
  if (v === "none") return { kind: "none" };
  if (v === "more_info") return { kind: "more_info" };
  if (!Array.isArray(v) && typeof v === "object" && "page" in v) return { kind: "page", page: v.page };
  if (Array.isArray(v) && v.length === 1) {
    const s = v[0] as any;
    const action: string = s.action ?? s.service ?? "";
    if (action === "lumilang.page") return { kind: "page", page: s.data?.page };
    if (action === "script.turn_on") return { kind: "script", target: s.target?.entity_id };
    if (action.startsWith("script.")) return { kind: "script", target: action };
    if (action === "scene.turn_on") return { kind: "scene", target: s.target?.entity_id };
    return { kind: "service", service: action };
  }
  return { kind: "service" };
}

function actValue(kind: ActKind, hold: boolean, x:{ target?: string; page?: number; service?: string; entity?: string }): Tap | Hold | undefined {
  switch (kind) {
    case "default": case "more_info": return undefined; // the tile's own default: its toggle, run, or (held) its sheet
    case "none": return "none";
    case "page": return hold ? { page: x.page ?? 1 } : [{ action: "lumilang.page", data: { device_id: "{{ device_id }}", page: x.page ?? 1 } }];
    case "script": return x.target ? [{ action: "script.turn_on", target: { entity_id: x.target } }] : undefined;
    case "scene": return x.target ? [{ action: "scene.turn_on", target: { entity_id: x.target } }] : undefined;
    case "service": return x.service ? ([{ action: x.service, ...(x.entity ? { target: { entity_id: x.entity } } : {}) }] as ActionSeq) : undefined;
  }
}

function SizePicto({ size }: { size: Size }) {
  const [w, h] = sizeSpan(size);
  return <i style={{ gridTemplateColumns: `repeat(${w},10px)`, gridTemplateRows: `repeat(${h},8px)` }}>{Array.from({ length: w * h }, () => <b />)}</i>;
}

/** `widget`: a tile with no entity (clock, energy) does nothing by itself or opens a page; it operates no device (HA-132). */
function ActionPicker({ label, hold, value, entity, widget, pages, onChange, id }: {
  label: string; hold: boolean; value: Tap | Hold | undefined; entity?: string; widget?: boolean; pages: string[]; onChange: (v: Tap | Hold | undefined) => void; id: string;
}) {
  const { t, hass } = useApp();
  const cur = actKind(value, hold);
  const d = entity ? domainOf(entity) : "";
  const runs = ["script", "scene", "button", "input_button"].includes(d);
  const defaultLabel = hold ? t("action.more_info") : runs ? t("action.run") : ["climate", "media_player", "alarm_control_panel", "select", "input_select", "number", "input_number", "weather", "sensor", "binary_sensor"].includes(d) ? t("action.more_info") : t("action.toggle");
  const kinds: [ActKind, string][] = widget ? [["none", t("action.none")], ["page", t("action.page")]] : [
    [hold ? "more_info" : "default", defaultLabel],
    ["script", t("action.script")], ["scene", t("action.scene")], ["service", t("action.service")], ["page", t("action.page")], ["none", t("action.none")],
  ];
  const list = (dom: string) => Object.keys(hass.states).filter((e) => domainOf(e) === dom).sort((a, b) => friendlyName(hass, a).localeCompare(friendlyName(hass, b)));
  const set = (kind: ActKind, x: { target?: string; page?: number; service?: string } = {}) => {
    const seed = kind === "script" ? x.target ?? list("script")[0] : kind === "scene" ? x.target ?? list("scene")[0] : x.target;
    onChange(actValue(kind, hold, { ...x, target: seed, entity }));
  };
  return (
    <div class="fld">
      <label for={id}>{label}</label>
      <select id={id} value={widget && cur.kind !== "page" ? "none" : cur.kind === "default" && hold ? "more_info" : cur.kind} onChange={(e) => set((e.target as HTMLSelectElement).value as ActKind)}>
        {kinds.map(([k, l]) => <option value={k}>{l}</option>)}
      </select>
      {(cur.kind === "script" || cur.kind === "scene") && (
        <select aria-label={cur.kind === "script" ? t("inspector.pick_script") : t("inspector.pick_scene")} value={cur.target} onChange={(e) => set(cur.kind, { target: (e.target as HTMLSelectElement).value })}>
          {list(cur.kind).map((e) => <option value={e}>{friendlyName(hass, e)}</option>)}
        </select>
      )}
      {cur.kind === "page" && (
        <select aria-label={t("inspector.pick_page")} value={String(cur.page ?? 1)} onChange={(e) => set("page", { page: Number((e.target as HTMLSelectElement).value) })}>
          {pages.map((title, i) => <option value={String(i + 1)}>{title || t("editor.page_n", { n: i + 1 })}</option>)}
        </select>
      )}
      {cur.kind === "service" && (
        <input aria-label={t("inspector.service")} placeholder={t("inspector.service_placeholder")} value={cur.service ?? ""} onChange={(e) => set("service", { service: (e.target as HTMLInputElement).value.trim() })} />
      )}
    </div>
  );
}

const TONES = ["light", "heat", "cool", "ok", "warn", "danger", "shade", "water"];

function Looks({ tile, onChange }: { tile: Tile; onChange: (w: WhileEntry[] | undefined) => void }) {
  const { t, hass } = useApp();
  const [adding, setAdding] = useState(false);
  const [cond, setCond] = useState("pressed");
  const [colour, setColour] = useState("light");
  const [anim, setAnim] = useState<"" | "pulse" | "spin">("");
  const d = tile.entity ? domainOf(tile.entity) : "";
  const tappable = tile.tap !== "none";
  const defaults = defaultLooks(d, tappable);
  const own = tile.while ?? [];
  const st = tile.entity ? hass.states[tile.entity] : undefined;
  const states = [...new Set([st?.state, ...(({ light: ["on", "off"], switch: ["on", "off"], lock: ["locked", "unlocked", "locking", "unlocking", "jammed"], cover: ["open", "closed", "opening", "closing"], alarm_control_panel: ["disarmed", "armed_home", "armed_away", "triggered", "pending"], media_player: ["playing", "paused", "idle", "off"], fan: ["on", "off"], climate: ["heat", "cool", "off", "auto"] } as Record<string, string[]>)[d] ?? ["on", "off"])])].filter(Boolean) as string[];
  // A state as HA words it in the user's language, when the frontend can.
  const stateLabel = (s: string) => ((hass as any).formatEntityState && st ? (hass as any).formatEntityState(st, s) : s.replace(/_/g, " "));
  const describe = (w: WhileEntry) => {
    const cond = String(w.state ?? w.expr ?? w.$ ?? "");
    const raw = /^\{state == '(.*)'\}$/.exec(cond)?.[1] ?? /^state == '(.*)'$/.exec(cond)?.[1];
    const when = raw ? stateLabel(raw) : w.state && !cond.startsWith("{") ? t("look.add.when_pressed") : cond;
    const tintName = typeof w.tint === "string" && TONES.includes(w.tint) ? t(`tone.${w.tint}` as any) : null;
    const bits = [tintName, w.repeat === -1 && w.rotate ? t("look.add.spin") : w.repeat === -1 ? t("look.add.pulse") : null].filter(Boolean);
    return t("look.custom", { cond: when, what: bits.join(" · ") || "…" });
  };
  const add = () => {
    const c: WhileEntry = cond === "pressed" ? { state: "pressed" } : { state: check("state", "==", cond) };
    const e: WhileEntry = { ...c, tint: colour, duration: 180 };
    if (anim === "pulse") Object.assign(e, { repeat: -1, alternate: true, duration: 600 });
    if (anim === "spin") Object.assign(e, { rotate: { from: 0, to: 360 }, repeat: -1, alternate: false, duration: 1000 });
    onChange([...own, e]);
    setAdding(false);
  };
  return (
    <>
      {defaults.map((l) => (
        <div class="look">
          <span class={`sw${l.entry.repeat === -1 ? " anim" : ""}`} style={{ ["--df-t" as any]: toneVar(l.tone ?? null) ?? "var(--primary-color)" }} />
          <span class="grow">{t(l.label as any)}</span>
        </div>
      ))}
      {own.map((w, i) => (
        <div class="look">
          <span class={`sw${w.repeat === -1 ? " anim" : ""}`} style={{ ["--df-t" as any]: toneVar((w.tint as string) ?? null) ?? "var(--primary-color)" }} />
          <span class="grow">{describe(w)}</span>
          <button class="icb" aria-label={t("inspector.remove")} onClick={() => { const n = own.filter((_, k) => k !== i); onChange(n.length ? n : undefined); }}><Icon name="close" /></button>
        </div>
      ))}
      {adding ? (
        <div class="card" style={{ padding: 12 }}>
          <div class="fld">
            <label for="df-look-when">{t("look.add.when_device")}</label>
            <select id="df-look-when" value={cond} onChange={(e) => setCond((e.target as HTMLSelectElement).value)}>
              <option value="pressed">{t("look.add.when_pressed")}</option>
              {states.map((s) => <option value={s}>{stateLabel(s)}</option>)}
            </select>
          </div>
          <div class="fld">
            <label for="df-look-colour">{t("look.add.colour")}</label>
            <select id="df-look-colour" value={colour} onChange={(e) => setColour((e.target as HTMLSelectElement).value)}>
              {TONES.map((x) => <option value={x}>{t(`tone.${x}` as any)}</option>)}
            </select>
          </div>
          <div class="row" style={{ marginBottom: 10 }}>
            {(["", "pulse", "spin"] as const).map((a) => (
              <label class="chk" style={{ padding: 0, marginRight: 12 }}>
                <input type="radio" name="df-look-anim" checked={anim === a} onChange={() => setAnim(a)} />
                {a === "" ? t("inspector.looks_off") : a === "pulse" ? t("look.add.pulse") : t("look.add.spin")}
              </label>
            ))}
          </div>
          <div class="row" style={{ justifyContent: "flex-end" }}>
            <button class="btn text" onClick={() => setAdding(false)}>{t("common.cancel")}</button>
            <button class="btn" onClick={add}>{t("look.add.add")}</button>
          </div>
        </div>
      ) : (
        <button class="btn text" style={{ paddingLeft: 4 }} onClick={() => setAdding(true)}><Icon name="plus" />{t("inspector.add_look")}</button>
      )}
    </>
  );
}

export interface InspectorProps {
  design: Design;
  /** The last clock tile was just removed while the header shows the time: say where the time comes from (HA-143). */
  clockGone?: boolean;
  board: Board;
  /** The layout drawn: the sizes each tile's board can't show (`tall`) come from it. */
  compiled: Compiled | null;
  panels: Panel[];
  /** The panel whose glass is drawn, where that is another size than the design was made for. */
  /** The choice to see it on a panel of another size. */
  viewAs?: ComponentChildren;
  selected: { index: number; tile: Tile; finding?: Finding } | null;
  /** The selected tile's bindings as the integration checked them (HA-5). */
  wired?: Wired[];
  onTile: (patch: Partial<Tile>) => void;
  onChangeEntity: (anchor: DOMRect) => void;
  onRemove: () => void;
  /** Moves the tile one place on in its page's order. */
  onMove?: (step: 1 | -1) => void;
  /** "Change with AI" on the selected drawing an AI drew (HA-174). */
  onChangeAi?: () => void;
  onDesign: (patch: Partial<Content>) => void;
  /** The page shown, and its own layout choice (unset: the screen's). */
  page: number;
  onPageLayout: (layout: Layout | undefined) => void;
  /** Just made one document, not saved yet: another layout can still be chosen. */
  converting?: boolean;
  /** The page shown is the glass's (HA-60): its title and its deletion are here, not on a tab. */
  onPageTitle?: (title: string) => void;
  onPageDelete?: () => void;
  /** Counts the presses on the page's name under the panel: each brings the page's settings into view. */
  pageAsked?: number;
  /** The glass as the page shown lays it out: sizes a tile can take follow it. */
  grid?: Grid;
  onPanels: (ids: string[]) => void;
  /** Each script's own service and fields (designs/compiler), for a script tile's control. */
  scripts?: Record<string, Obj>;
  /** The person's own themes, offered beside the built-in looks; `onThemes` opens Themes. */
  themes?: CustomTheme[];
  onThemes?: () => void;
  /** Opens the size and type of the glass (SizeDialog). */
  onSize?: () => void;
}

function MoveKeys({ onMove }: { onMove: (step: 1 | -1) => void }) {
  const { t } = useApp();
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 12 }}>
      <button class="btn out" onClick={() => onMove(-1)}><Icon name="chevron-left" />{t("inspector.move_forward")}</button>
      <button class="btn out" onClick={() => onMove(1)}><Icon name="chevron-right" />{t("inspector.move_back")}</button>
    </div>
  );
}

/** The widgets a tile can be without an entity (setup/model.ts PROPOSED), named by `setup.tile.<kind>`. */
const WIDGET_NAMES: readonly string[] = PROPOSED;

export function Inspector(p: InspectorProps) {
  const { t, hass } = useApp();
  const pageHead = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (p.pageAsked) { pageHead.current?.focus(); pageHead.current?.scrollIntoView?.({ block: "start" }); } }, [p.pageAsked]);
  const keys = useKeyboard();
  const issueTitle = useIssueTitle(); // "Needs attention" says which repair, as the Displays page does
  const g = p.grid ?? gridFor(p.board, p.design.header, undefined, typedTitled(p.design));
  if (!p.selected) {
    const areas = Object.values(hass.areas ?? {}).sort((a, b) => a.name.localeCompare(b.name));
    return (
      <div>
        <h3>{t("inspector.design")}</h3>
        {p.onSize && (
          <div class="fld">
            <span class="lbl">{t("size.title")}</span>
            <div class="row wrap">
              <span class="grow">{p.board.name.includes(`${p.board.w} × ${p.board.h}`) ? p.board.name : `${p.board.name} · ${p.board.w} × ${p.board.h}`}</span>
              <button class="btn out" id="df-d-board" onClick={p.onSize}>{t("size.change")}</button>
            </div>
            {p.viewAs}
          </div>
        )}
        <div class="fld">
          <label for="df-d-theme">{t("inspector.theme")}</label>
          <select id="df-d-theme" value={p.design.theme ?? "ha"} onChange={(e) => p.onDesign({ theme: (e.target as HTMLSelectElement).value })}>
            {(["ha", "ha_light", "ha_dark", "panel"] as const).map((x) => <option value={x}>{t(`inspector.theme.${x}`)}</option>)}
            {!!p.themes?.length && (
              <optgroup label={t("inspector.theme.custom")}>
                {p.themes.map((x) => <option value={lookOf(x.id)}>{x.name}</option>)}
              </optgroup>
            )}
          </select>
          {p.onThemes && (
            <button class="btn text" style={{ justifySelf: "start", paddingLeft: 4 }} title={t("inspector.theme.edit_hint")} onClick={p.onThemes}>
              <Icon name="palette" />{t("inspector.theme.edit")}
            </button>
          )}
        </div>
        {/* The layout decides what a page holds (a bedside clock is the layout's, not a tile): never folded away. */}
        {(p.design.layout !== "flow" || p.converting) && <div class="fld">
          <label for="df-d-layout">{t("layout.title")}</label>
          <LayoutSelect id="df-d-layout" board={p.board} value={p.design.layout} onChange={(layout) => p.onDesign({ layout })} />
          {p.design.layout === "flow" && <span class="fine">{t("layout.flow_hint")}</span>}
          {p.design.layout === "bedside" && <span class="fine">{t("layout.bedside_hint", { layout: t("layout.grid") })}</span>}
        </div>}
        {/* The time at the top is the header, not a tile: its setting stands beside the layout, never folded (HA-143). */}
        <div class="fld">
          <label for="df-d-header">{t("inspector.header")}</label>
          <select id="df-d-header" value={p.design.header ?? "status"} onChange={(e) => { const v = (e.target as HTMLSelectElement).value as Header; p.onDesign({ header: v === "status" ? undefined : v }); }}>
            {(["status", "title", "none"] as const).map((x) => <option value={x}>{t(`inspector.header.${x}`)}</option>)}
          </select>
          {p.clockGone && (p.design.header ?? "status") === "status" && (
            <div class="alert" role="status">
              <Icon name="clock-outline" />
              <span class="grow">{t("inspector.header_clock")}</span>
              <button class="btn text" onClick={() => p.onDesign({ header: "none" })}>{t("inspector.header_hide")}</button>
            </div>
          )}
        </div>
        {p.page < p.design.pages.length && (
          <section class="pg-sect" aria-labelledby="df-p-head">
            <h3 id="df-p-head" tabIndex={-1} ref={pageHead}>{p.design.pages.length > 1 ? t("inspector.this_page", { n: p.page + 1, of: p.design.pages.length }) : t("inspector.this_page_only")}</h3>
            {p.onPageTitle && (
              <div class="fld">
                <label for="df-p-title">{t(p.design.pages.length > 1 ? "inspector.page_title_n" : "inspector.page_title", { n: p.page + 1 })}</label>
                <input id="df-p-title" value={p.design.pages[p.page]?.title ?? ""} placeholder={t("editor.page_n", { n: p.page + 1 })}
                  onChange={(e) => p.onPageTitle!((e.target as HTMLInputElement).value.trim())} />
              </div>
            )}
            {p.design.layout !== "flow" && <div class="fld">
              <label for="df-p-layout">{t("layout.page")}</label>
              <LayoutSelect id="df-p-layout" board={p.board} value={p.design.pages[p.page]?.layout} inherited={p.design.layout ?? "grid"} onChange={p.onPageLayout} />
            </div>}
            {p.onPageDelete && p.design.pages.length > 1 && (
              <button class="btn text danger" style={{ justifySelf: "start" }} onClick={p.onPageDelete}><Icon name="delete-outline" />{t("inspector.page_delete")}</button>
            )}
          </section>
        )}
        <div class="fld">
          <label for="df-d-room">{t("inspector.room")}</label>
          <select id="df-d-room" value={p.design.area_id ?? ""} onChange={(e) => p.onDesign({ area_id: (e.target as HTMLSelectElement).value || null })}>
            <option value="">{t("board.room_none")}</option>
            {areas.map((a) => <option value={a.area_id}>{a.name}</option>)}
          </select>
        </div>
        <h3>{t("inspector.show_on")}</h3>
        {!p.panels.length && <p class="fine">{t("inspector.show_on_none")}</p>}
        {p.panels.map((pn) => (
          <label class="chk">
            <input type="checkbox" checked={p.design.panels.includes(pn.panel_id)} onChange={(e) => {
              const on = (e.target as HTMLInputElement).checked;
              p.onPanels(on ? [...p.design.panels, pn.panel_id] : p.design.panels.filter((x) => x !== pn.panel_id));
            }} />
            <span><span>{pn.name}</span><small>{[statusLine(pn, t, hass.locale?.language ?? hass.language, issueTitle),
              pn.design_id && pn.design_id !== p.design.id ? t("inspector.shows_other") : null].filter(Boolean).join(" · ")}</small></span>
          </label>
        ))}
        <details class="more">
          <summary>{t("inspector.more")}</summary>
          <div class="fld">
            <label for="df-d-look">{t("look.title")}</label>
            <LookSegment id="df-d-look" value={p.design.look} onPick={(look) => p.onDesign({ look: look === "standard" ? undefined : look })} />
          </div>
        </details>
        <div class="emptyins" style={{ paddingTop: 24 }}>
          <Icon name="gesture-tap" />
          <div>{t("inspector.nothing")}</div>
          {keys && <p class="fine">{t("editor.keys")}</p>}
        </div>
      </div>
    );
  }
  const { tile } = p.selected;
  if (isDrawing(tile)) return <><DrawingInspector tile={tile} index={p.selected.index} finding={p.selected.finding} compiled={p.compiled}
    grid={sizesGrid(p.design, p.board, g)} onTile={p.onTile} onRemove={p.onRemove} onChangeAi={p.onChangeAi} onChoose={p.onChangeEntity} />{p.onMove && <MoveKeys onMove={p.onMove} />}</>;
  const st = tile.entity ? hass.states[tile.entity] : undefined;
  const d = tile.entity ? domainOf(tile.entity) : "";
  const rec = tile.entity ? newTile(tile.entity, st).size! : "1x1"; // the size the palette and the setup give it
  const size = tileSize(tile, st);
  const sizes = sizesGrid(p.design, p.board, g);
  const fit = (s: Size) => sizeFits(p.compiled, sizes, p.selected!.index, s);
  const fits = (s: Size) => fit(s).ok;
  const why = (s: Size): string | undefined => {
    const f = fit(s);
    if (f.ok) return undefined;
    // "wide" is a layout or glass of one column: the tile is drawn there, one column wide (or one at a time), never cut.
    if (f.why === "wide") return oneColumn!;
    return t("inspector.too_tall", { rows: String(f.rows), fit: String(f.fit) });
  };
  // The layout's own reason holds for every size it rules out: said once above them, not in each.
  const wide = (s: Size) => { const f = fit(s); return !f.ok && f.why === "wide"; };
  const oneColumn = SIZES.some(wide) ? (sizes.focus ? t("inspector.one_size") : t("inspector.too_wide")) : null;
  const feats = features(st);
  const on = tile.features ?? feats.map((f) => f.key);
  const tn = tone(st);
  // A widget (clock, energy) has no entity: its kind's name, never "missing".
  const widget = !tile.entity && tile.tile && WIDGET_NAMES.includes(tile.tile) ? tile.tile : null;
  const name = tile.entity ? friendlyName(hass, tile.entity) : widget ? t(`setup.tile.${widget}` as Key) : tile.tile ?? "";
  // The sensible names, one tap each, where the short and the whole differ (HA-213). A tapped one is a name the person chose.
  const parts = tile.entity ? nameParts(hass, tile.entity, name) : null;
  const choices = parts?.own && parts.own !== name ? [{ key: "short", text: parts.own }, { key: "full", text: name }] as const : [];
  const pageTitles = p.design.pages.map((pg) => pg.title ?? "");
  const bigger = (need: Size) => sizeSpan(need)[0] > sizeSpan(size)[0] || sizeSpan(need)[1] > sizeSpan(size)[1];
  // A feature the tile is too small for is unticked: it doesn't show. Ticking it grows the tile to what it needs.
  const setFeature = (key: string, need: Size, checked: boolean) => {
    // A feature drawn only beside another comes and goes with it, so no choice leaves a part the tile can't draw.
    const needed = feats.find((f) => f.key === key)?.requires;
    const dependents = feats.filter((f) => f.requires === key).map((f) => f.key);
    const next = checked ? [...new Set([...on, key, ...(needed ? [needed] : [])])] : on.filter((x) => x !== key && !dependents.includes(x));
    const all = feats.map((f) => f.key);
    const patch: Partial<Tile> = { features: next.length === all.length && all.every((k) => next.includes(k)) ? undefined : next };
    if (checked && bigger(need)) patch.size = need;
    p.onTile(patch);
  };
  return (
    <div>
      <h3>{t("inspector.device")}</h3>
      <div class="dev">
        <span class={`ei${tn ? " on" : ""}`} style={{ ["--df-t" as any]: toneVar(tn) }}><EntityIcon hass={hass} entityId={tile.entity} icon={tile.icon} /></span>
        <span class="t">
          <div>{name}</div>
          <small>{st ? tile.entity : widget ? t("inspector.widget") : t("editor.missing_entity", { entity: tile.entity ?? "" })}</small>
        </span>
        {!widget && <button class="btn text" onClick={(e) => p.onChangeEntity((e.currentTarget as HTMLElement).getBoundingClientRect())}>{t("inspector.change")}</button>}
      </div>
      {p.selected.finding && (
        <div class={`alert ${p.selected.finding.severity === "error" ? "err" : p.selected.finding.severity === "warning" ? "warn" : ""}`} style={{ marginTop: 12 }}>
          <Icon name={p.selected.finding.severity === "info" ? "information-outline" : "alert-circle-outline"} />
          <span>{p.selected.finding.message}</span>
        </div>
      )}
      <h3>{t("inspector.size")}</h3>
      {oneColumn && <p class="fine" id="df-why-wide">{oneColumn}</p>}
      <div class="sizes" role="group" aria-label={t("inspector.size")}>
        {SIZES.map((s) => (
          <button aria-pressed={size === s} disabled={!fits(s) && size !== s} class={fits(s) ? undefined : "off"} title={why(s)}
            aria-describedby={fits(s) ? undefined : wide(s) ? "df-why-wide" : `df-why-${s}`} onClick={() => fits(s) && p.onTile(sizedAs(tile, s, st))}>
            <SizePicto size={s} />
            {s.replace("x", "×")}
            {s === rec && fits(s) && <span class="rec">{t("inspector.recommended")}</span>}
            {!fits(s) && !wide(s) && <span class="why" id={`df-why-${s}`}>{why(s)}</span>}
          </button>
        ))}
      </div>
      {p.onMove && <MoveKeys onMove={p.onMove} />}
      <h3>{t("inspector.name")}</h3>
      <div class="fld">
        <label for="df-t-name" class="sr">{t("inspector.name")}</label>
        <input id="df-t-name" value={tile.name ?? ""} placeholder={name} onChange={(e) => p.onTile({ name: (e.target as HTMLInputElement).value.trim() || undefined })} />
        {choices.length > 0 && (
          <div class="name-choices" role="group" aria-label={t("inspector.name_choose")}>
            {choices.map((c) => (
              <button type="button" class={`btn text${tile.name === c.text ? " on" : ""}`} aria-pressed={tile.name === c.text} title={c.text}
                onClick={() => p.onTile({ name: c.text })}><span>{t(`inspector.name_${c.key}` as Key)}: {c.text}</span></button>
            ))}
          </div>
        )}
      </div>
      <div class="fld">
        <label for="df-t-icon">{t("inspector.icon")}</label>
        <div class="row">
          <span class="ei"><EntityIcon hass={hass} entityId={tile.entity} icon={tile.icon} /></span>
          <input id="df-t-icon" class="inp grow" value={tile.icon ?? ""} placeholder={hass.entities?.[tile.entity ?? ""]?.icon ?? st?.attributes?.icon ?? t("inspector.icon_default")}
            onChange={(e) => { const v = (e.target as HTMLInputElement).value.trim(); p.onTile({ icon: v ? (v.includes(":") ? v : `mdi:${v}`) : undefined }); }} />
        </div>
      </div>
      <h3>{t("inspector.shows")}</h3>
      {!feats.length && d !== "camera" && d !== "media_player" && <p class="fine">{t("inspector.shows_none")}</p>}
      {feats.map((f) => {
        const need = bigger(f.needs);
        const sz = f.needs.replace("x", "×");
        return (
          <label class="chk">
            <input type="checkbox" checked={on.includes(f.key) && !need} disabled={need && !fits(f.needs)} onChange={(e) => setFeature(f.key, f.needs, (e.target as HTMLInputElement).checked)} />
            <span>{t(f.label as any)}{need && <small>{fits(f.needs) ? t("inspector.needs_size", { size: sz }) : t("inspector.needs_board", { size: sz })}</small>}</span>
          </label>
        );
      })}
      {size === "2x2" && feats.some((f) => f.key === "history") && on.includes("history") && (
        <div class="fld">
          <label for="df-t-chart">{t("inspector.chart")}</label>
          <select id="df-t-chart" value={tile.chart ?? CHARTS[0]} onChange={(e) => { const chart = (e.target as HTMLSelectElement).value; p.onTile({ chart: chart === CHARTS[0] ? undefined : chart }); }}>
            {CHARTS.map((chart) => <option value={chart}>{t(`inspector.chart_${chart}` as Key)}</option>)}
          </select>
        </div>
      )}
      {(d === "camera" || d === "media_player") && (
        <>
          <div class="fld">
            <label for="df-t-fit">{t("inspector.picture")}</label>
            <select id="df-t-fit" value={tile.fit ?? "cover"} onChange={(e) => { const fit = (e.target as HTMLSelectElement).value as Tile["fit"]; p.onTile({ fit: fit === "cover" ? undefined : fit, ...(fit === "cover" ? {} : { "object-position": undefined }) }); }}>
              {(["cover", "contain", "fill"] as const).map((fit) => <option value={fit}>{t(`inspector.picture_${fit}` as Key)}</option>)}
            </select>
          </div>
          {(tile.fit ?? "cover") === "cover" && (
            <div class="fld">
              <label for="df-t-keep">{t("inspector.picture_keep")}</label>
              <select id="df-t-keep" value={tile["object-position"] ?? "center"} onChange={(e) => { const at = (e.target as HTMLSelectElement).value; p.onTile({ "object-position": at === "center" ? undefined : at }); }}>
                {(["center", "top", "bottom", "left", "right"] as const).map((at) => <option value={at}>{t(`inspector.picture_${at}` as Key)}</option>)}
              </select>
            </div>
          )}
        </>
      )}
      {d === "alarm_control_panel" && (
        <label class="chk">
          <input type="checkbox" checked={tile.write === true} onChange={(e) => p.onTile({ write: (e.target as HTMLInputElement).checked || undefined })} />
          <span>{t("inspector.write")}<small>{t("inspector.write_hint")}</small></span>
        </label>
      )}
      {d === "script" && <ScriptControl tile={tile} script={p.scripts?.[tile.entity!]} t={t} onTile={p.onTile} />}
      {/* A widget has no entity: nothing to wire, and no "any entity" (HA-132). */}
      {!widget && <>
      <h3>{t("inspector.wiring")}</h3>
      {!!p.wired?.length && (
        <ul class="wired">
          {p.wired.map((w) => (
            <li class={w.status}>
              <Icon name={w.status === "ok" ? "check-circle" : "alert-circle-outline"} />
              <span>{t(`wiring.type.${w.type}` as Key)}: {w.entity ?? w.service ?? ""}</span>
              <small>{t(`wiring.status.${w.status}` as Key)}{w.message && w.status !== "ok" ? ` · ${w.message}` : ""}</small>
            </li>
          ))}
        </ul>
      )}
      <label class="chk">
        <input type="checkbox" checked={!!tile.override} onChange={(e) => p.onTile({ override: (e.target as HTMLInputElement).checked || undefined })} />
        <span>{t("inspector.override")}<small>{t("inspector.override_hint")}</small></span>
      </label>
      </>}
      <h3>{t("inspector.actions")}</h3>
      <ActionPicker id="df-tap" label={t("inspector.tap")} hold={false} value={tile.tap} entity={tile.entity} widget={!!widget} pages={pageTitles} onChange={(v) => p.onTile({ tap: v as Tap | undefined })} />
      <ActionPicker id="df-hold" label={t("inspector.hold")} hold value={tile.hold} entity={tile.entity} widget={!!widget} pages={pageTitles} onChange={(v) => p.onTile({ hold: v as Hold | undefined })} />
      {!widget && <>
      <h3>{t("inspector.looks")}</h3>
      <Looks tile={tile} onChange={(w) => p.onTile({ while: w })} />
      </>}
      <div style={{ marginTop: 24 }}>
        <button class="btn danger" onClick={p.onRemove}><Icon name="delete-outline" />{t("inspector.remove")}</button>
      </div>
    </div>
  );
}
