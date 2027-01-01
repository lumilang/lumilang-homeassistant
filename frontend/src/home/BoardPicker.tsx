import { useMemo, useState } from "preact/hooks";
import type { Board, Design, Panel } from "../api/types";
import { statusLine, useIssueTitle } from "./PanelRow";
import { useApp } from "../context";
import { thumbScale } from "../editor/Glass";
import { RenderedThumb } from "../setup/draw";
import type { HassEntityState } from "../hass";
import { CUSTOM_DPI, CUSTOM_PX, allPriced, boardById, boardOfPanel as panelBoard, customBoard, customId, glassOf, glassWords, inches, mm, productBoards, recommended, type Glass } from "../model/boards";
import { newTile } from "../model/tiles";
import { demoStates } from "../setup/demo";
import { roomOf } from "../model/layout";
import { freeName } from "../model/names";
import { STEP_COUNT } from "../setup/Setup";
import { styleFor, type Start } from "../setup/model";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";

export function boardFacts(b: Board, t: ReturnType<typeof useApp>["t"]): string[] {
  const g = roomOf(b);
  const [w, h] = mm(b);
  const cm = `${(w / 10).toFixed(1)} × ${(h / 10).toFixed(1)}`;
  return [
    t("board.glass", { cm, inch: inches(b).toFixed(1) }),
    t("board.px", { w: b.w, h: b.h }),
    g.columns * g.rows === 1 ? t("board.focus") : t("board.grid", { cols: g.columns, rows: g.rows }),
    b.touch ? t("board.touch") : t("board.no_touch"),
  ];
}

/** A sample screen for the glass cards: the demo home's devices, laid out as the board lays them (HA-57). */
function sampleDesign(t: ReturnType<typeof useApp>["t"]): { design: Design; states: Record<string, HassEntityState> } {
  const states = demoStates(t);
  const ids = ["light.demo_ceiling", "climate.demo_heating", "switch.demo_coffee", "cover.demo_blind", "sensor.demo_temperature", "media_player.demo_tv"];
  return { states, design: { id: "sample", name: "", board: "", rev: 0, panels: [], pages: [{ tiles: ids.map((id) => newTile(id, states[id])) }] } };
}

/** One glass drawn with the sample screen by the panel's renderer, at its own pixels, page 1 as the board lays it. */
function Sample({ board }: { board: Board }) {
  const { hass, t, api } = useApp();
  const sample = useMemo(() => sampleDesign(t), [t]);
  const drawHass = useMemo(() => ({ ...hass, states: { ...sample.states, ...hass.states } }), [hass, sample]);
  // Home Assistant draws it, and has none of them: they go along (HA-57).
  const shown = useMemo(() => ({ states: Object.fromEntries(Object.entries(sample.states).map(([id, { state, attributes }]) => [id, { state, attributes }])) }), [sample]);
  // In the look a new display starts in (Setup's styleFor), so the sample is what Finish would show.
  const theme = styleFor(hass);
  const design = useMemo(() => ({ ...sample.design, board: board.id, theme }), [sample, board.id, theme]);
  return <RenderedThumb api={api} board={board} design={design} hass={drawHass} sample={shown} px={thumbScale(board)} light={hass.themes?.darkMode === false} />;
}

const CUSTOM = "custom";
const clampInt = (v: number, [lo, hi]: readonly [number, number]) => Math.max(lo, Math.min(hi, Math.round(v)));

/**
 * "Which display?": every catalogue board drawing one sample screen at a common millimetre scale, the 3.5" chosen, and
 * Custom (width, height, dpi, round); then a name, optional (HA-56/57), and a room. The setup's first step.  @req HA-57
 */
export function BoardPicker({ onClose, onNext, initial, taken = [], panels = [], designs = [] }: {
  onClose: () => void; onNext: (d: Start) => void; initial?: Partial<Start>; taken?: string[]; panels?: Panel[]; designs?: Design[];
}) {
  const { t, boards, hass } = useApp();
  const why = useIssueTitle();
  const list = productBoards(boards);
  const priced = allPriced(list);
  const rec = recommended(list);
  const was = initial?.board ? glassOf(initial.board) : null;
  // The user's own panels come first: one showing no display yet is chosen, and the new display goes on it at Finish.
  // A browser panel is one of them once HA knows its size; a wall panel is chosen before it. @req HA-154
  const showing = (pn: Panel) => designs.find((d) => d.id === pn.design_id || d.panels.includes(pn.panel_id));
  const own = panels.filter((pn) => !pn.virtual || pn.sized);
  const walls = own.filter((pn) => !pn.virtual), tabs = own.filter((pn) => pn.virtual);
  const free = walls.find((pn) => !showing(pn) && pn.status === "online") ?? walls.find((pn) => !showing(pn))
    ?? tabs.find((pn) => !showing(pn) && pn.status === "online");
  const [panelId, setPanelId] = useState<string | null>(initial ? initial.panel_id ?? null : free?.panel_id ?? null);
  // A panel's own board, else (a board the catalogue lacks) the glass it announced: the new display gets that panel's size.
  const boardOf = (pn: Panel | undefined) =>
    pn?.display?.w && pn.display.h ? panelBoard(pn, boards) : pn?.board && boards.some((b) => b.id === pn.board) ? pn.board : null;
  const [pick, setPick] = useState(
    boardOf(own.find((pn) => pn.panel_id === panelId)) ?? (was ? CUSTOM : initial?.board && list.some((b) => b.id === initial.board) ? initial.board : rec),
  );
  const [glass, setGlass] = useState<Glass>(was ?? { w: 480, h: 320, dpi: 160, shape: "rect" });
  const areas = Object.values(hass.areas ?? {}).sort((a, b) => a.name.localeCompare(b.name));
  const [area, setArea] = useState<string | null>(initial?.area_id ?? null);
  const [name, setName] = useState(initial?.auto ? "" : initial?.name ?? "");
  const fixed: Glass = { w: clampInt(glass.w, CUSTOM_PX), h: clampInt(glass.h, CUSTOM_PX), dpi: clampInt(glass.dpi, CUSTOM_DPI), shape: glass.shape };
  const custom = customBoard(customId(fixed), fixed);
  // A name is never refused (HA-56): the default is free, and a typed one that is taken says what it will be saved as.
  // Without a name or a room it says the glass's size, until Finish knows what was put on it.
  const glassAt = pick === CUSTOM ? custom : list.find((b) => b.id === pick) ?? boardById(boards, pick);
  const tab = tabs.find((pn) => pn.panel_id === panelId); // a browser's inches are not known, its name is
  const fallback = freeName((area && hass.areas?.[area]?.name) || tab?.name || t("board.name_default", { size: inches(glassAt).toFixed(1) }), taken);
  const saved = name.trim() ? freeName(name, taken) : fallback;
  const next = (ai?: boolean) => onNext({ name: saved, board: pick === CUSTOM ? custom.id : pick, area_id: area, panel_id: panelId, auto: !name.trim() && !area, ...(ai === true ? { ai } : {}) });
  const pickModel = (id: string) => { setPick(id); setPanelId(null); };
  const pickPanel = (pn: Panel) => { setPanelId(pn.panel_id); setPick(boardOf(pn) ?? pick); };
  const ids = [...list.map((b) => b.id), CUSTOM];
  const key = (e: KeyboardEvent) => {
    if ((e.target as HTMLElement).tagName === "INPUT" || (e.target as HTMLElement).tagName === "SELECT") return;
    const i = ids.indexOf(pick);
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const to = ids[(i + step + ids.length) % ids.length];
    pickModel(to);
    ((e.currentTarget as HTMLElement).querySelector(`[data-board="${to}"]`) as HTMLElement | null)?.focus();
  };
  const num = (k: "w" | "h" | "dpi", label: string, range: readonly [number, number]) => (
    <div class="fld" style={{ minWidth: 90, flex: 1 }}>
      <label for={`df-c-${k}`}>{label}</label>
      <input id={`df-c-${k}`} type="number" inputMode="numeric" min={range[0]} max={range[1]} value={glass[k]}
        onInput={(e) => { const v = Number((e.target as HTMLInputElement).value); if (Number.isFinite(v) && v > 0) setGlass({ ...glass, [k]: v }); }} />
    </div>
  );
  return (
    <Dialog
      title={t("board.title")}
      onClose={onClose}
      wide
      footer={
        <>
          <button class="btn text" onClick={onClose}>{t("common.cancel")}</button>
          <span class="grow" />
          {/* The other way to make it, offered beside Next: the design is made and the editor's AI sheet opens (HA-172). */}
          <button class="btn out" disabled={!pick} onClick={() => next(true)}><Icon name="creation" />{t("ai.design")}</button>
          <button class="btn" disabled={!pick} onClick={() => next()}>{t("setup.next")}</button>
        </>
      }
    >
      <p class="muted setup-step">{t("setup.step", { n: 1, of: STEP_COUNT, name: t("setup.step.board") })}</p>
      <div class="row" style={{ gap: 16, flexWrap: "wrap", marginBottom: 12 }}>
        <div class="fld grow" style={{ minWidth: 200 }}>
          <label for="df-name">{t("board.name")}</label>
          <input id="df-name" value={name} placeholder={fallback} aria-describedby="df-name-hint" onInput={(e) => setName((e.target as HTMLInputElement).value)} onKeyDown={(e) => e.key === "Enter" && next()} />
          {name.trim() && saved !== name.trim() && <span id="df-name-hint" class="fine" role="status">{t("names.will_be", { name: saved })}</span>}
        </div>
        <div class="fld grow" style={{ minWidth: 200 }}>
          <label for="df-room">{t("board.room")}</label>
          <select id="df-room" value={area ?? ""} onChange={(e) => setArea((e.target as HTMLSelectElement).value || null)}>
            <option value="">{t("board.room_none")}</option>
            {areas.map((a) => <option value={a.area_id}>{a.name}</option>)}
          </select>
        </div>
      </div>
      {own.length > 0 && (
        <>
          <h3 class="sect" style={{ margin: "4px 0 4px" }}>{t("board.yours")}</h3>
          <p class="muted" style={{ margin: "0 0 8px" }}>{t("board.yours_body")}</p>
          <div class="plist card" role="radiogroup" aria-label={t("board.yours")} style={{ marginBottom: 16 }}>
            {own.map((pn) => {
              const now = showing(pn);
              return (
                <label class="chk prow">
                  <input type="radio" name="df-own-panel" checked={panelId === pn.panel_id} onChange={() => pickPanel(pn)} />
                  <span>
                    <span>{pn.name}</span>
                    <small>{[...(pn.virtual && pn.display ? [t("board.yours_browser", { size: glassWords(pn.display, t("board.custom_round")) })] : []), statusLine(pn, t, hass.locale?.language ?? hass.language, why),
                      now ? t("board.yours_replaces", { name: now.name }) : t("board.yours_free")].join(" · ")}</small>
                  </span>
                </label>
              );
            })}
          </div>
          <h3 class="sect" style={{ margin: "4px 0 4px" }}>{t("board.models")}</h3>
        </>
      )}
      <p class="muted" style={{ margin: "0 0 12px" }}>{t(own.length ? "board.models_body" : "board.body")}</p>
      <div class="bgrid thumbs" role="radiogroup" aria-label={t("board.title")} onKeyDown={key}>
        {list.map((b) => (
          <button class="bcard" role="radio" data-board={b.id} aria-checked={!panelId && pick === b.id} autoFocus={!panelId && pick === b.id} tabIndex={pick === b.id ? 0 : -1} onClick={() => pickModel(b.id)} onDblClick={() => next()}>
            <span class="gl"><Sample board={b} /></span>
            <h4>{b.name}</h4>
            <span class="spec">{boardFacts(b, t).map((f) => <span>{f}</span>)}</span>
            {priced && <span class="spec">{t("board.price", { price: b.price_usd!.toFixed(2) })}</span>}
            {b.id === rec && !own.length && <span class="chip info" style={{ justifySelf: "start" }}>{t("board.recommended")}</span>}
          </button>
        ))}
        <button class="bcard" role="radio" data-board={CUSTOM} aria-checked={!panelId && pick === CUSTOM} tabIndex={pick === CUSTOM ? 0 : -1} onClick={() => pickModel(CUSTOM)}>
          <span class="gl"><Sample board={custom} /></span>
          <h4>{t("board.custom")}</h4>
          <span class="spec">{pick === CUSTOM ? boardFacts(custom, t).map((f) => <span>{f}</span>) : <span>{t("board.custom_hint")}</span>}</span>
        </button>
      </div>
      {pick === CUSTOM && (
        <div class="row" style={{ gap: 12, flexWrap: "wrap", marginBottom: 12 }} role="group" aria-label={t("board.custom")}>
          {num("w", t("board.custom_w"), CUSTOM_PX)}
          {num("h", t("board.custom_h"), CUSTOM_PX)}
          {num("dpi", t("board.custom_dpi"), CUSTOM_DPI)}
          <label class="chk" style={{ alignSelf: "end", paddingBottom: 10 }}>
            <input type="checkbox" checked={glass.shape === "round"} onChange={(e) => setGlass({ ...glass, shape: (e.target as HTMLInputElement).checked ? "round" : "rect" })} />
            {t("board.custom_round")}
          </label>
        </div>
      )}
    </Dialog>
  );
}
