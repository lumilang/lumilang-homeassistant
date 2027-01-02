import { useMemo, useState } from "preact/hooks";
import { useApp } from "../context";
import { areaOf, friendlyName, ours, type Hass } from "../hass";
import { nameParts, rowTitles } from "../model/rowNames";
import { controllable, defaultKind, defaultSize, domainOf, isSensor, offer, tone } from "../model/tiles";
import { EntityIcon, Icon } from "../ui/Icon";
import { consumeClickSuppression } from "./drag";
import { toneVar } from "./Glass";

export interface PaletteItem {
  entityId: string;
  name: string;
  domain: string;
  area: string | null;
  sub: string;
  /** What its kind is called, for the search. */
  kind?: string;
  /** The device and the entity's own name in its friendly name (model/rowNames.ts). */
  deviceId?: string | null;
  device?: string | null;
  own?: string | null;
}

type Filter = "controllable" | "sensors" | "all";

// One list per states snapshot and language, shared by the palette and the pickers.
const cache = new WeakMap<object, { t: unknown; entities: unknown; items: PaletteItem[] }>();

/** Every entity a screen can show, hidden, disabled and panels' own left out (editor.md "Palette"). */
export function paletteItems(hass: Hass, t: ReturnType<typeof useApp>["t"]): PaletteItem[] {
  const hit = cache.get(hass.states);
  if (hit && hit.t === t && hit.entities === hass.entities) return hit.items;
  const items = buildItems(hass, t);
  cache.set(hass.states, { t, entities: hass.entities, items });
  return items;
}

function buildItems(hass: Hass, t: ReturnType<typeof useApp>["t"]): PaletteItem[] {
  const out: PaletteItem[] = [];
  for (const [id, st] of Object.entries(hass.states)) {
    const e = hass.entities?.[id];
    if (e?.hidden || e?.entity_category || ours(hass, id)) continue;
    const d = domainOf(id);
    if (["zone", "sun", "update", "persistent_notification", "conversation", "tts", "stt", "event", "image", "todo", "calendar", "device_tracker", "input_text", "input_datetime", "tag", "lumilang"].includes(d)) continue;
    const o = offer(st);
    const name = friendlyName(hass, id);
    out.push({ entityId: id, name, domain: d, area: areaOf(hass, id), sub: o.key ? t(o.key as any, o.args) : "", kind: t("editor.kind_words", { kind: d }), ...nameParts(hass, id, name) });
  }
  return out.sort((a, b) => a.name.localeCompare(b.name));
}

export function matches(item: PaletteItem, q: string, areaName: string | null): boolean {
  const said = `${item.name} ${item.entityId} ${areaName ?? ""} ${item.kind ?? ""}`.toLowerCase();
  return q.toLowerCase().split(/\s+/).every((word) => said.includes(word));
}

export interface PaletteProps {
  areaFirst?: string | null;
  placed: Map<string, number[]>;
  /** The number a page of the design has among all the panel turns through. */
  pageNo: (entity: string, page: number) => number;
  onAdd: (entityId: string) => void;
  onDragStart: (entityId: string, e: PointerEvent) => void;
  dragging?: string | null;
}

export function Palette(p: PaletteProps) {
  const { hass, t } = useApp();
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState<Filter>("controllable");
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const all = useMemo(() => paletteItems(hass, t), [hass.states, hass.entities, t]);
  const areas = hass.areas ?? {};
  const areaName = (a: string | null) => (a ? areas[a]?.name ?? null : null);
  const term = q.trim();
  const hit = (i: (typeof all)[number]) => matches(i, term, areaName(i.area));
  const inFilter = all.filter((i) => (filter === "all" || (filter === "sensors" ? isSensor(i.domain) : controllable(i.domain))) && hit(i));
  // A search the filter hides entirely shows every match, so a typed name is never just "nothing".
  const found = term && !inFilter.length && filter !== "all" ? all.filter(hit) : [];
  const widened = found.length > 0;
  const shown = widened ? found : inFilter;

  // Groups: the design's room first, then each area, then scripts, scenes, and everything else.
  const groups: { key: string; title: string; items: PaletteItem[] }[] = [];
  const byArea = new Map<string, PaletteItem[]>();
  const scripts: PaletteItem[] = [], scenes: PaletteItem[] = [], cameras: PaletteItem[] = [], other: PaletteItem[] = [];
  for (const i of shown) {
    if (i.domain === "script") scripts.push(i);
    else if (i.domain === "scene") scenes.push(i);
    else if (i.area && areas[i.area]) byArea.set(i.area, [...(byArea.get(i.area) ?? []), i]);
    else if (i.domain === "camera") cameras.push(i); // one with no room is found as a camera, not among what has none
    else other.push(i);
  }
  const areaKeys = [...byArea.keys()].sort((a, b) => (a === p.areaFirst ? -1 : b === p.areaFirst ? 1 : areas[a].name.localeCompare(areas[b].name)));
  if (!Object.keys(areas).length) {
    groups.push({ key: "everything", title: t("editor.group.everything"), items: shown });
  } else {
    for (const a of areaKeys) groups.push({ key: a, title: areas[a].name, items: byArea.get(a)! });
    if (scripts.length) groups.push({ key: "scripts", title: t("editor.group.scripts"), items: scripts });
    if (scenes.length) groups.push({ key: "scenes", title: t("editor.group.scenes"), items: scenes });
    if (cameras.length) groups.push({ key: "cameras", title: t("editor.group.cameras"), items: cameras });
    if (other.length) groups.push({ key: "other", title: t("editor.group.other"), items: other });
  }
  const titles = useMemo(() => rowTitles(all.map((i) => ({ deviceId: null, device: null, own: null, ...i }))), [all]); // HA-211: from every row, so a name stays while the search narrows
  const firstKey = p.areaFirst && byArea.has(p.areaFirst) ? p.areaFirst : groups[0]?.key;
  const isOpen = (k: string) => (q.trim() ? true : open[k] ?? k === firstKey);

  return (
    <div>
      <h2 class="pane-title">{t("editor.tab.devices")}</h2>
      <label class="search">
        <Icon name="magnify" />
        <input type="search" value={q} placeholder={t("editor.search")} aria-label={t("editor.search")} onInput={(e) => setQ((e.target as HTMLInputElement).value)} />
      </label>
      <div class="filters" role="group">
        {(["controllable", "sensors", "all"] as Filter[]).map((f) => (
          <button aria-pressed={filter === f} onClick={() => setFilter(f)}>{t(`editor.filter.${f}`)}</button>
        ))}
      </div>
      {!shown.length && q && <p class="muted" style={{ padding: "8px 4px" }}>{t("editor.no_match", { q })}</p>}
      {widened && <p class="muted" style={{ padding: "8px 4px" }}>{t("editor.no_match_filter", { filter: t(`editor.filter.${filter}`) })}</p>}
      {groups.map((g) => (
        <div class="grp" data-open={String(isOpen(g.key))}>
          <button aria-expanded={isOpen(g.key)} onClick={() => setOpen({ ...open, [g.key]: !isOpen(g.key) })}>
            <Icon name="chevron-down" />
            {g.title}
            <span class="n">{g.items.length}</span>
          </button>
          {isOpen(g.key) && (
            <div role="list">
              {g.items.map((i) => {
                const st = hass.states[i.entityId];
                const tn = tone(st);
                const on = p.placed.get(i.entityId);
                const size = defaultSize(defaultKind(i.domain), st);
                const shownAs = titles.get(i.entityId)!;
                return (
                  <div
                    class={`prow${p.dragging === i.entityId ? " dragging" : ""}`}
                    role="listitem"
                    tabIndex={0}
                    aria-label={`${i.name}, ${i.sub}${on ? `, ${t("editor.on_page", { n: p.pageNo(i.entityId, on[0]) })}` : ""}`}
                    aria-roledescription="draggable"
                    data-entity={i.entityId}
                    data-size={size}
                    onPointerDown={(e) => p.onDragStart(i.entityId, e)}
                    onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); p.onAdd(i.entityId); } }}
                    onClick={() => { if (!consumeClickSuppression()) p.onAdd(i.entityId); }}
                  >
                    <span class={`ei${tn ? " on" : ""}`} style={{ ["--df-t" as any]: toneVar(tn) }}>
                      <EntityIcon hass={hass} entityId={i.entityId} />
                    </span>
                    <span class="t">
                      <div>{shownAs.title}</div>
                      <small>{[shownAs.device, i.sub].filter(Boolean).join(" · ")}</small>
                    </span>
                    {on && <span class="onp">{t("editor.on_page", { n: p.pageNo(i.entityId, on[0]) })}</span>}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

export { friendlyName };
