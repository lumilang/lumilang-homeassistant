/* The setup's devices (docs/ux/journey.md §2 S4-S6, display-fleet HA-48): Home Assistant's devices by room and kind, each
 * drawn as the tile the panel will draw, and beside them the page they fill, cut into screens as the compile cuts it. @req HA-48 */
import type { ComponentChildren, RefObject } from "preact";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { ThemeFields, withKind } from "../editor/ThemeFields";
import type { Board, CustomTheme, Design } from "../api/types";
import { useApp } from "../context";
import { frameSize } from "../editor/Glass";
import { naturalScale, wholeScale } from "../editor/paper";
import { matches, paletteItems, type PaletteItem } from "../editor/Palette";
import type { Hass } from "../hass";
import type { Key } from "../i18n";
import { gridFor, pagesOf } from "../model/layout";
import { controllable, isSensor } from "../model/tiles";
import { lookOf, TOKENS, type Mode } from "../theme/custom";
import { Icon } from "../ui/Icon";
import { GlassShot, ShotCanvas, useInView, useShot, useTileShot, useWarmPanelLook, worn, type Compiler, type Drawn } from "./draw";
import { designOf, draft, fillOf, KINDS, kindOf, lookFor, PROPOSED, TILE, tileKind, type Choice } from "./model";
import { directionFor, isDark, liveOf, remixOf, seedOf, SWATCHES, withLook, type Live, type Remix } from "./remix";
import { LookSegment } from "./LookSegment";
import { TileSheets } from "./sheet";
import type { Snapshots } from "./Snapshots";

type Filter = "all" | "controllable" | "sensors";

export function DevicesStep({ board, choice, onChoice, snaps, compiler, themes }: { board: Board; choice: Choice; onChoice: (c: Choice) => void; snaps: Snapshots | null; compiler: Compiler; themes: CustomTheme[] }) {
  const { t, hass } = useApp();
  const [q, setQ] = useState("");
  // The colours: a remix is drawn on every tile and the page at once, in the variant being edited while More is open.
  const [more, setMore] = useState<{ was: Pick<Choice, "theme" | "remix"> } | null>(null);
  const [at, setAt] = useState<Mode>("dark");
  const hassDark = !!hass.themes?.darkMode;
  const look = lookFor(choice);
  const lastLive = useRef<Live | null>(null);
  const live = useMemo(() => {
    if (!choice.remix) return (lastLive.current = null);
    // A remix no colour can be placed for (an override mid-edit) keeps the last that could: a panel keeps its theme too.
    return (lastLive.current = liveOf(choice.remix, more ? at === "dark" : hassDark) ?? lastLive.current);
  }, [JSON.stringify(choice.remix), more, at, hassDark]);
  const liveKey = live ? JSON.stringify(live.message) : "";
  const [filter, setFilter] = useState<Filter>("all");
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const all = useMemo(() => paletteItems(hass, t), [hass.states, hass.entities, t]);
  const areas = hass.areas ?? {};
  const shown = all.filter((i) => (filter === "all" || (filter === "sensors" ? isSensor(i.domain) : controllable(i.domain))) && matches(i, q.trim(), (i.area && areas[i.area]?.name) || null));
  // Rooms, the design's own first, then "Everything else"; in each, the kinds in the order a sections page shows them.
  const rooms = new Map<string, PaletteItem[]>();
  for (const i of shown) { const k = i.area && areas[i.area] ? i.area : ""; rooms.set(k, [...(rooms.get(k) ?? []), i]); }
  const order = [...rooms.keys()].sort((a, b) => (!a ? 1 : !b ? -1 : a === choice.area_id ? -1 : b === choice.area_id ? 1 : areas[a].name.localeCompare(areas[b].name)));
  const picked = new Set(choice.picked);
  // Widgets that are no device, proposed first (the store's are not reachable from Home Assistant yet).
  const proposed = PROPOSED.filter((k) => !q.trim() || `${t(`setup.tile.${k}` as Key)} ${k}`.toLowerCase().includes(q.trim().toLowerCase()));
  const nameOf = (id: string) => { const k = tileKind(id); return k ? t(`setup.tile.${k}` as Key) : hass.states[id]?.attributes?.friendly_name ?? id; };
  // The page shown beside the catalogue follows the last device added: where it went is what the person wants to see.
  const [shownAt, setShownAt] = useState<{ page: number; screen: number } | null>(null);
  const [said, setSaid] = useState("");
  const toggle = (ids: string[], on: boolean) => {
    const next = { ...choice, picked: on ? [...choice.picked, ...ids.filter((id) => !picked.has(id))] : choice.picked.filter((id) => !ids.includes(id)) };
    // A room added whole: its page is the one shown.
    if (on && ids.length) setShownAt({ page: Math.max(0, designOf(next, draft(next), hass, board).pages.findIndex((p) => p.tiles.some((x) => x.entity === ids[0]))), screen: 0 });
    setSaid("");
    onChoice(next);
  };

  // The design the picks make, and what the compile makes of each page.
  // Colours lay nothing out: a remix picked keeps the design, its compile and the page's fill as they are.
  const design = useMemo(() => designOf({ ...choice, theme: look }, draft(choice), hass, board), [choice.name, choice.area_id, choice.picked, look, hass.states]);
  const fill = useMemo(() => (choice.picked.length ? fillOf(design, compiler.layout) : []), [design, compiler]);
  const add = (id: string) => {
    const next = { ...choice, picked: [...choice.picked, id] };
    const d = designOf(next, draft(next), hass, board);
    const kind = tileKind(id);
    const page = kind ? 0 : d.pages.findIndex((p) => p.tiles.some((x) => x.entity === id));
    const laid = compiler.layout(d), screens = pagesOf(laid, d, page);
    const index = kind ? d.pages[0].tiles.length - 1 : -1; // a widget goes last on the first page
    const screen = Math.max(0, screens.findIndex((s) => s.tiles.some((x) => (kind ? x.index === index : x.entity === id))));
    setShownAt({ page, screen });
    setSaid(screen > 0 && (kind ? screens[screen].tiles[0]?.index === index : screens[screen].tiles[0]?.entity === id) ? t("setup.overflow", { name: nameOf(id), n: screens[screen].page + 1, prev: screens[screen].page }) : "");
    onChoice(next);
  };
  const remove = (id: string) => toggle([id], false);
  // Every device's tile drawn a screen of tiles at a time, on the setup's one renderer.
  const sheet = useMemo(() => (snaps ? new TileSheets(snaps) : null), [snaps]);
  useEffect(() => () => sheet?.close(), [sheet]);
  // What the next sheet is compiled with: this render's compiler and style (a tile alone on the design's first page).
  if (sheet) [sheet.compiler, sheet.base] = [compiler, { ...draft(choice), theme: look }];
  // The chosen room first and open; the other rooms folded (a count each) once the house is larger than a screen of tiles,
  // so the step starts with what this display is for, not 100 cards. A search opens every room.
  const roomHas = !!choice.area_id && rooms.has(choice.area_id);
  const many = shown.length > 24;
  const isOpen = (k: string) => (q.trim() ? true : open[k] ?? (!many || (roomHas ? k === choice.area_id : false)));
  // A tile at its own pixels: the grid's cell is one column wide at 1x, a wider tile spans cells.
  const tileK = naturalScale();
  const g = gridFor(board);
  const cell = Math.max(104, Math.ceil(((g.columnMm * board.w) / g.wMm) * tileK));
  const pvw = frameSize(board, previewScale(board))[0];
  // The page beside the catalogue is drawn light where the design wears a light look: an empty page is not black.
  const glassLight = choice.remix ? (choice.remix.kind === "light" || (choice.remix.kind !== "dark" && !(more ? at === "dark" : hassDark))) : isDark(look, hassDark) === false;
  const energy = useEnergyReady(hass);
  // The energy flow draws HA's Energy dashboard: offered once that has a source, never as an empty card.
  const offered = proposed.filter((kind) => kind !== "energy" || energy === true || picked.has(`${TILE}${kind}`));
  const roomName = choice.area_id ? areas[choice.area_id]?.name : null;
  // The room picked for the display, whole, as its "Add all" adds it: offered again under an empty glass.
  const roomIds = choice.area_id ? KINDS.flatMap((k) => all.filter((i) => i.area === choice.area_id && kindOf(i.entityId) === k).map((i) => i.entityId)) : [];

  return (
    <>
    {/* Above both columns: on a phone the glass stacks over the catalogue, and the step still says first what it is for. */}
    {!choice.from && <p class="muted" style={{ margin: "0 0 12px" }}>{t("setup.devices.body")}</p>}
    <div class="setup-dev" style={{ ["--cell" as string]: `${cell}px`, ["--pvw" as string]: `${Math.max(BESIDE, Math.ceil(pvw))}px` }}>
      <div class="cat">
        <label class="search">
          <Icon name="magnify" />
          <input type="search" value={q} placeholder={t("editor.search")} aria-label={t("editor.search")} onInput={(e) => setQ((e.target as HTMLInputElement).value)} />
        </label>
        <div class="filters" role="group">
          {(["all", "controllable", "sensors"] as Filter[]).map((f) => <button aria-pressed={filter === f} onClick={() => setFilter(f)}>{t(`editor.filter.${f}`)}</button>)}
        </div>
        {!!offered.length && (
          <section class="grp" data-open="true" aria-label={t("setup.suggested")}>
            <div class="room"><button aria-expanded="true" disabled><Icon name="view-grid-plus" />{t("setup.suggested")}<span class="n">{offered.length}</span></button></div>
            <div class="kind">
              <div class="tiles" role="list">
                {offered.map((kind) => {
                  const id = `${TILE}${kind}`;
                  return <WidgetCard item={{ entityId: id, name: t(`setup.tile.${kind}` as Key), sub: t(`setup.tile.${kind}.sub` as Key), domain: "", area: null }} tile={kind} choice={choice} snaps={snaps}
                    compiler={compiler} k={tileK} cell={cell} on={picked.has(id)} themes={themes} look={look} live={live} liveKey={liveKey} onToggle={() => (picked.has(id) ? remove(id) : add(id))} />;
                })}
              </div>
            </div>
          </section>
        )}
        {roomName && !roomHas && !q.trim() && <div class="alert" role="status"><Icon name="information-outline" /><span>{t("setup.room_empty", { room: roomName })}</span></div>}
        {!shown.length && !proposed.length && <p class="muted">{q ? t("editor.no_match", { q }) : t("setup.devices.none")}</p>}
        {order.map((room) => {
          const items = rooms.get(room)!;
          const title = room ? areas[room].name : t("editor.group.other");
          const kinds = KINDS.map((k) => [k, items.filter((i) => kindOf(i.entityId) === k)] as const).filter(([, l]) => l.length);
          const ids = kinds.flatMap(([, l]) => l.map((i) => i.entityId)); // in the order shown
          const every = ids.every((id) => picked.has(id));
          return (
            <section class="grp" data-open={String(isOpen(room))} aria-label={title}>
              <div class="room">
                <button aria-expanded={isOpen(room)} onClick={() => setOpen({ ...open, [room]: !isOpen(room) })}>
                  <Icon name="chevron-down" />{title}<span class="n">{items.length}</span>
                </button>
                <button class="btn text" onClick={() => toggle(ids, !every)} aria-label={t(every ? "setup.remove_all_of" : "setup.add_all_of", { room: title })}>{t(every ? "setup.remove_all" : "setup.add_all")}</button>
              </div>
              {isOpen(room) && kinds.map(([k, list]) => (
                <div class="kind">
                  <h4>{t(`setup.kind.${k}` as Key)}</h4>
                  <div class="tiles" role="list">
                    {list.map((i) => <DeviceCard item={i} sheet={sheet} k={tileK} cell={cell} on={picked.has(i.entityId)} themes={themes} look={look} live={live} liveKey={liveKey}
                      onToggle={() => (picked.has(i.entityId) ? remove(i.entityId) : add(i.entityId))} />)}
                  </div>
                </div>
              ))}
            </section>
          );
        })}
      </div>
      <PagePreview light={glassLight} nameOf={nameOf} board={board} design={design} fill={fill} at={shownAt} onAt={setShownAt} said={said} snaps={snaps} compiler={compiler} onRemove={remove} live={live} liveKey={liveKey}
        addRoom={roomName && roomIds.length ? { room: roomName, run: () => toggle(roomIds, true) } : null}
        colours={<Colours choice={choice} onChoice={onChoice} hassDark={hassDark} more={!!more} onMore={() => setMore(more ? null : { was: { theme: choice.theme, remix: choice.remix } })} />}
        sheet={more && (
          <MoreColours choice={choice} at={at} onAt={setAt} hassDark={hassDark} onChoice={onChoice}
            onDone={() => setMore(null)} onCancel={() => { onChoice({ ...choice, ...more.was }); setMore(null); }} />
        )} />
    </div>
    </>
  );
}

/** A device as the tile the panel will draw (the chosen style, its default size), drawn once it is in view. */
function DeviceCard({ item, sheet, k, cell, on, onToggle, themes, look, live, liveKey }: { item: PaletteItem; sheet: TileSheets | null; k: number; cell: number; on: boolean; onToggle: () => void; themes: CustomTheme[]; look: string; live: Live | null; liveKey: string }) {
  const { hass } = useApp();
  const ref = useRef<HTMLDivElement>(null);
  const st = hass.states[item.entityId];
  const own = themes.find((x) => lookOf(x.id) === look);
  const key = JSON.stringify([item.entityId, st?.state, st?.attributes, look, own?.rev, liveKey]);
  const drawn = useTileShot(sheet, key, { entity: item.entityId }, ref, live);
  return <CardView cref={ref} item={item} drawn={drawn} k={k} cell={cell} on={on} onToggle={onToggle} />;
}

/** A proposed widget (no device) as the tile the panel will draw, alone on a page: it may need the integration's compile,
 * so it is asked for as the step opens (the two head the list), not once an observer has seen it. */
function WidgetCard({ item, tile, choice, snaps, compiler, k, cell, on, onToggle, themes, look, live, liveKey }: { item: PaletteItem; tile: string; choice: Choice; snaps: Snapshots | null; compiler: Compiler; k: number; cell: number; on: boolean; onToggle: () => void; themes: CustomTheme[]; look: string; live: Live | null; liveKey: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const alone: Design = { ...draft(choice), theme: look, pages: [{ title: choice.name, tiles: [{ tile }] }] };
  const own = themes.find((x) => lookOf(x.id) === look);
  const drawn = useShot(snaps, JSON.stringify([tile, look, own?.rev, liveKey]), async () => ({ screen: worn(await compiler.screen(alone, 0), live), crop: 0 }), true);
  useWarmPanelLook(compiler, alone, 0, drawn.fresh);
  return <CardView cref={ref} item={item} drawn={drawn} k={k} cell={cell} on={on} onToggle={onToggle} />;
}

function CardView({ cref, item, drawn, k, cell, on, onToggle }: { cell: number; cref: RefObject<HTMLDivElement>; item: PaletteItem; drawn: Drawn; k: number; on: boolean; onToggle: () => void }) {
  const { t } = useApp();
  // The cells a tile at its own width spans (the grid's gap is 8 px).
  const span = Math.max(1, Math.round(((((drawn.shot?.w ?? 0) / (drawn.shot?.density ?? 1)) * k + 8) / (cell + 8))));
  return (
    <div class={`dcard${on ? " on" : ""}`} style={span > 1 ? { gridColumn: `span ${span}` } : undefined} role="listitem" ref={cref} data-entity={item.entityId}>
      {/* The whole drawing adds or removes it (a pointer target as big as the tile); the button is the keyboard's. */}
      <div class="dt" data-drawn={!drawn.fresh ? "false" : drawn.shot ? "true" : "none"} onClick={onToggle} style={{ cursor: "pointer" }}>
        {drawn.shot ? <ShotCanvas shot={drawn.shot} scale={k} /> : <span class="ph" />}
        <button class="tog" aria-pressed={on} aria-label={t(on ? "setup.remove_one" : "setup.add_one", { name: item.name })} title={t(on ? "setup.added" : "setup.add")} onClick={(e) => { e.stopPropagation(); onToggle(); }}>
          <Icon name={on ? "check" : "plus"} />
        </button>
      </div>
      {/* A device's tile shows its name already: under it only what it offers. A widget's tile shows no name (the time,
          the flow), so the widget's name is said here. */}
      <span class="t">{!item.domain && <b>{item.name}</b>}{item.sub && <small>{item.sub}</small>}</span>
    </div>
  );
}

/** The page the picks fill, as the panel draws it, a screen at a time, with how full each page is. */
function PagePreview({ light, board, design, fill, at, onAt, said, snaps, compiler, onRemove, nameOf, live, liveKey, colours, sheet, addRoom }: { addRoom: { room: string; run: () => void } | null; light: boolean; nameOf: (id: string) => string; board: Board; design: Design; fill: ReturnType<typeof fillOf>; at: { page: number; screen: number } | null; onAt: (a: { page: number; screen: number }) => void; said: string; snaps: Snapshots | null; compiler: Compiler; onRemove: (id: string) => void; live: Live | null; liveKey: string; colours: ComponentChildren; sheet: ComponentChildren }) {
  const { t } = useApp();
  const ref = useRef<HTMLDivElement>(null);
  const compiled = useMemo(() => compiler.layout(design), [design, compiler]);
  const page = Math.min(at?.page ?? 0, design.pages.length - 1);
  const screens = pagesOf(compiled, design, page);
  const screen = Math.min(at?.screen ?? 0, screens.length - 1);
  const laid = screens[screen];
  const key = JSON.stringify([design.pages, design.theme, design.look, laid?.page, liveKey]);
  const inView = useInView(ref);
  const drawn = useShot(snaps, key, async () => ({ screen: laid && laid.page >= 0 ? worn(await compiler.screen(design, laid.page), live) : null, crop: "glass" }), inView);
  useWarmPanelLook(compiler, design, laid?.page ?? -1, inView && drawn.fresh && (laid?.page ?? -1) >= 0);
  const f = fill[page];
  const empty = !design.pages.some((p) => p.tiles.length);
  // Every screen of every page in a row, as a swipe walks them on the panel.
  const all = design.pages.flatMap((_, i) => pagesOf(compiled, design, i).map((__, k) => ({ page: i, screen: k })));
  const before = all.findIndex((x) => x.page === page); // counted as the dots on the panel are
  const index = Math.max(0, all.findIndex((x) => x.page === page && x.screen === screen));
  const turn = (step: number) => { const to = all[index + step]; if (to) onAt(to); };
  const swipe = useRef<number | null>(null);
  return (
    <aside class={`pv${sheet ? " theming" : ""}`} aria-label={t("setup.preview")} ref={ref}>
      {colours}
      <h3 class="sect">{t("setup.preview")}</h3>
      {/* Pages are the glass's (HA-59, HA-60): it is swiped, as the panel is; no tabs. */}
      <div class="pvglass" tabIndex={all.length > 1 ? 0 : -1} aria-label={t("setup.swipe_hint")} aria-describedby="df-pv-at"
        onPointerDown={(e) => { swipe.current = e.clientX; }}
        onPointerUp={(e) => { const x0 = swipe.current; swipe.current = null; if (x0 != null && Math.abs(e.clientX - x0) > 30) turn(e.clientX < x0 ? 1 : -1); }}
        onPointerCancel={() => { swipe.current = null; }}
        onKeyDown={(e) => { const k = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0; if (k) { e.preventDefault(); turn(k); } }}>
        <GlassShot board={board} px={previewScale(board)} light={light} drawn={empty ? { shot: null, fresh: true } : drawn} label={laid?.title ?? design.name} />
      </div>
      {all.length > 1 && <p id="df-pv-at" class="fine pvat" role="status">{t("editor.where.pages", { n: index + 1, of: all.length, page: design.pages[page]?.title ?? "" })}</p>}
      {sheet}
      {!sheet && <div role="status" class="fill">
        {empty ? <>
          <p class="muted">{t("setup.none_yet")}</p>
          {addRoom && <button class="btn out" onClick={addRoom.run}>{t("setup.add_room", { room: addRoom.room })}</button>}
        </> : f && (
          <>
            <p>{f.screens > 1 ? t("setup.fill.many", { page: f.title, n: f.tiles, screens: f.screens }) : t("setup.fill.one", { page: f.title, n: f.tiles })}</p>
            {f.full && <p class="chip warn">{t("setup.full", { page: f.title, n: before + f.screens, next: before + f.screens + 1 })}</p>}
            {said && <p class="muted">{said}</p>}
          </>
        )}
      </div>}
      {!empty && !sheet && (
        <ul class="picked" aria-label={t("setup.picked")}>
          {design.pages[page].tiles.map((x) => {
            const id = x.entity ?? `${TILE}${x.tile}`;
            return (
              <li>
                <span>{nameOf(id)}</span>
                <button class="icb" aria-label={t("setup.remove_one", { name: nameOf(id) })} onClick={() => onRemove(id)}><Icon name="close" /></button>
              </li>
            );
          })}
        </ul>
      )}
    </aside>
  );
}

/** A swatch's colour: its accent in `mode`, as the panel shows it. */
const accentOf = (seed: string, mode: "light" | "dark", direction?: string) => liveOf(remixOf(seed, mode, direction), mode === "dark")?.shown.accent ?? seed;
const SWATCH_NAMES = ["amber", "blue", "teal", "green", "violet", "pink"] as const;

/**
 * The colours above the page (S8): the style chosen, then a few colours that remix it into a theme of the design's own,
 * Light or Dark, and More for the theme's every field. A pick redraws every tile and the page in its colours at once.
 */
function Colours({ choice, onChoice, hassDark, more, onMore }: { choice: Choice; onChoice: (c: Choice) => void; hassDark: boolean; more: boolean; onMore: () => void }) {
  const { t } = useApp();
  const r = choice.remix;
  const base = isDark(choice.theme, hassDark);
  // Light or dark as drawn now: a remix's own, else the style's (none for a custom style, which is the theme's).
  const mode: "light" | "dark" | null = r ? (r.kind === "light" ? "light" : r.kind === "dark" ? "dark" : null) : base === null ? null : base ? "dark" : "light";
  const seed = r ? seedOf(r) : undefined;
  const swatchMode = mode ?? (hassDark ? "dark" : "light");
  const direction = directionFor(choice.look);
  const fills = useMemo(() => SWATCHES.map((s) => accentOf(s, swatchMode, direction)), [swatchMode, direction]);
  const ha = choice.theme === "ha" || choice.theme === "ha_light" || choice.theme === "ha_dark";
  const pick = (s: string) => {
    if (!r) return onChoice({ ...choice, remix: remixOf(s, swatchMode, direction) });
    // The remix keeps its brightness and style; only its colour changes (the panel's own style where that can't be).
    const next: Remix = { ...r, variants: Object.fromEntries(Object.entries(r.variants).map(([m, v]) => [m, { ...v!, seed: s }])) };
    onChoice({ ...choice, remix: Object.keys(next.variants).every((m) => liveOf(next, m === "dark")) ? next : remixOf(s, swatchMode, direction) });
  };
  const setMode = (m: "light" | "dark") => {
    if (r) return onChoice({ ...choice, remix: withKind(r, m, m) });
    if (ha) return onChoice({ ...choice, theme: m === "dark" ? "ha_dark" : "ha_light" });
    onChoice({ ...choice, remix: remixOf(SWATCHES[0], m, direction) }); // the panel's own look, light: its own colour, remixed
  };
  const own = t(`setup.colour.${choice.theme.startsWith("custom:") ? "custom" : choice.theme === "panel" ? "panel" : "ha"}` as Key);
  return (
    <div class="swbar">
      <h3 class="sect" id="df-setup-colours">{t("setup.colours")}</h3>
      <div class="swrow" role="radiogroup" aria-labelledby="df-setup-colours">
        <button class="sw own" role="radio" aria-checked={!r} aria-label={own} title={own} onClick={() => r && onChoice({ ...choice, remix: null })}>
          <Icon name={ha ? "home-assistant" : "palette"} />
        </button>
        {SWATCHES.map((s, i) => {
          const label = t(`setup.colour.${SWATCH_NAMES[i]}` as Key);
          return <button class="sw" role="radio" data-seed={s} aria-checked={seed === s.toLowerCase()} aria-label={label} title={label} style={{ background: fills[i] }} onClick={() => pick(s)} />;
        })}
      </div>
      <div class="swtail">
        <div class="seg" role="group" aria-label={t("theme.mode")}>
          {(["light", "dark"] as const).map((m) => (
            <button aria-pressed={mode === m} disabled={!r && base === null} onClick={() => setMode(m)}>
              <Icon name={m === "light" ? "white-balance-sunny" : "weather-night"} />{t(`theme.mode.${m}`)}
            </button>
          ))}
        </div>
        <LookSegment value={choice.look} onPick={(look) => onChoice(withLook(choice, look))} />
        <button class="btn text" aria-expanded={more} onClick={onMore}><Icon name="palette" />{t("setup.colours.more")}</button>
      </div>
    </div>
  );
}

/**
 * More (S9): the theme's every field, as Themes edits it, beside the tiles so each change is seen on them. Done keeps it;
 * Cancel puts back the colours as they were when More opened.
 */
function MoreColours({ choice, at, onAt, hassDark, onChoice, onDone, onCancel }: { choice: Choice; at: Mode; onAt: (m: Mode) => void; hassDark: boolean; onChoice: (c: Choice) => void; onDone: () => void; onCancel: () => void }) {
  const { t } = useApp();
  // Nothing remixed yet: the fields start from the panel's own colour in the brightness shown; the tiles change on the first edit.
  const value: Remix = choice.remix ?? remixOf(SWATCHES[0], isDark(choice.theme, hassDark) === false ? "light" : "dark", directionFor(choice.look));
  return (
    <section class="th-sheet" aria-label={t("setup.colours.sheet")}>
      <div class="th-sheet-head">
        <h3>{t("setup.colours.sheet")}</h3>
        <button class="btn text" onClick={onCancel}>{t("common.cancel")}</button>
        <button class="btn" onClick={onDone}>{t("setup.colours.done")}</button>
      </div>
      <ThemeFields value={value} at={at} onAt={onAt} onChange={(v) => onChoice({ ...choice, remix: { ...v, name: value.name } })} tokens={[...TOKENS]}
        top={(
          <div class="fld th-nm">
            <label for="df-th-name">{t("theme.name")}</label>
            <input id="df-th-name" value={value.name ?? ""} placeholder={choice.name} maxLength={60}
              onInput={(e) => onChoice({ ...choice, remix: { ...value, name: (e.target as HTMLInputElement).value } })} />
          </div>
        )} />
    </section>
  );
}

/** The narrowest column the page beside the catalogue has: its colours fit in it. */
const BESIDE = 380;

/** CSS px per panel pixel for the page beside the catalogue: whole device pixels, at least 340 px wide where there is room.
 * A wide panel is drawn smaller: the devices to choose stay in view beside it, and a cropped page would hide its tiles. On a
 * phone, where it is above them, it is as wide as the dialog. */
function previewScale(board: Board): number {
  const vw = globalThis.innerWidth || 1024;
  const room = vw <= 870 ? vw - 32 : Math.max(BESIDE, (Math.min(1120, vw - 32) - 48) * 0.42);
  const px = wholeScale(board.w, board.h, Math.max(340, frameSize(board, naturalScale())[0]));
  return Math.min(px, room / frameSize(board, 1)[0]);
}

/** Whether Home Assistant's Energy dashboard has a source (energy/get_prefs): undefined while asked or where it can't be. */
function useEnergyReady(hass: Hass): boolean | undefined {
  const [ready, setReady] = useState<boolean | undefined>(undefined);
  useEffect(() => {
    let gone = false;
    hass.callWS<{ energy_sources?: unknown[] }>({ type: "energy/get_prefs" })
      .then((p) => !gone && setReady(!!p?.energy_sources?.length))
      // "not_found": Energy was never set up; anything else (an old HA, no energy integration): don't guess.
      .catch((e) => !gone && setReady(e?.code === "not_found" ? false : undefined));
    return () => { gone = true; };
  }, [hass.connection]);
  return ready;
}
