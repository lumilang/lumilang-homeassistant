import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { useApp } from "../context";
import { areaOf } from "../hass";
import { rowTitles } from "../model/rowNames";
import { domainOf, tone } from "../model/tiles";
import { EntityIcon, Icon } from "../ui/Icon";
import { toneVar } from "./Glass";
import { matches, paletteItems } from "./Palette";
import { PROPOSED, TILE } from "../setup/model";
import type { Key } from "../i18n";

const SHOWN = 60;

/**
 * The palette's search in a popover at a spot: an empty cell ("+"), or [Change] in the inspector.
 * `domainFirst` puts the tile's own domain first; `fits` narrows to what the cell can take.
 */
export function Picker({ anchor, onPick, onClose, domainFirst, query, fits, move, widgets }: {
  anchor: DOMRect;
  onPick: (entityId: string) => void;
  onClose: () => void;
  domainFirst?: string;
  /** What to look for as it opens (the word a placeholder has from the wish), where the home has something of that name. */
  query?: string;
  fits?: (entityId: string) => boolean;
  /** A free cell of a grid page with a tile selected: tap to place that tile here, before the search (HA-50). */
  move?: { label: string; run: () => void };
  /** Offer the widgets (clock, energy) above the devices; a pick is `tile:<kind>`. */
  widgets?: boolean;
}) {
  const { hass, t } = useApp();
  const [at, setAt] = useState(0);
  const pop = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const all = useMemo(() => paletteItems(hass, t), [hass.states, hass.entities, t]);
  const found = (word: string) => all.filter((i) => matches(i, word.trim(), (i.area && hass.areas?.[i.area]?.name) || null) && (!fits || fits(i.entityId)));
  const [q, setQ] = useState(() => (query && found(query).length ? query : ""));
  const hits = found(q).sort((a, b) => (domainFirst ? Number(b.domain === domainFirst) - Number(a.domain === domainFirst) : 0));
  const list = hits.slice(0, SHOWN);
  const titles = useMemo(() => rowTitles(all.map((i) => ({ deviceId: null, device: null, own: null, ...i }))), [all]); // HA-211: from every row, so a name stays while the search narrows
  useEffect(() => {
    input.current?.focus();
    input.current?.select();
    const away = (e: PointerEvent) => { if (!e.composedPath().includes(pop.current!)) onClose(); };
    window.addEventListener("pointerdown", away, true);
    return () => window.removeEventListener("pointerdown", away, true);
  }, []);
  const shown = widgets ? PROPOSED.filter((k) => !q.trim() || t(`setup.tile.${k}` as Key).toLowerCase().includes(q.trim().toLowerCase())) : [];
  const key = (e: KeyboardEvent) => {
    if (e.key === "Escape") { e.stopPropagation(); onClose(); }
    if (e.key === "ArrowDown") { e.preventDefault(); setAt(Math.min(list.length - 1, at + 1)); }
    if (e.key === "ArrowUp") { e.preventDefault(); setAt(Math.max(0, at - 1)); }
    if (e.key === "Enter" && list[at]) { e.preventDefault(); onPick(list[at].entityId); }
  };
  const left = Math.max(8, Math.min(anchor.left, window.innerWidth - 328));
  const top = anchor.bottom + 390 > window.innerHeight ? Math.max(8, anchor.top - 390) : anchor.bottom + 6;
  return (
    <div class="pop" ref={pop} style={{ left, top }} role="dialog" aria-label={t("editor.add_cell")} onKeyDown={key}>
      {move && <button type="button" class="btn move-here" onClick={move.run}><Icon name="drag" />{move.label}</button>}
      <label class="search">
        <Icon name="magnify" />
        <input ref={input} type="search" value={q} placeholder={t("editor.search")} aria-label={t("editor.search")} aria-controls="df-pick-list"
          aria-activedescendant={list[at] ? `df-pick-${at}` : undefined} onInput={(e) => { setQ((e.target as HTMLInputElement).value); setAt(0); }} />
      </label>
      <div id="df-pick-list" role="listbox">
        {shown.map((k) => (
          <div role="option" aria-selected={false} class="prow" onPointerDown={(e) => e.preventDefault()} onClick={() => onPick(`${TILE}${k}`)}>
            <span class="ei"><Icon name={k === "clock" ? "clock-outline" : "flash"} /></span>
            <span class="t"><div>{t(`setup.tile.${k}` as Key)}</div><small>{t("editor.widget")} · {t(`setup.tile.${k}.sub` as Key)}</small></span>
          </div>
        ))}
        {!list.length && !shown.length && <p class="muted" style={{ padding: "4px 8px" }}>{t("editor.no_match", { q })}</p>}
        {list.map((i, k) => {
          const st = hass.states[i.entityId];
          const tn = tone(st);
          const area = areaOf(hass, i.entityId), shownAs = titles.get(i.entityId)!;
          return (
            <div id={`df-pick-${k}`} role="option" aria-selected={k === at} class="prow" style={k === at ? { background: "var(--df-hover)" } : undefined}
              onPointerDown={(e) => e.preventDefault()} onClick={() => onPick(i.entityId)} onPointerEnter={() => setAt(k)}>
              <span class={`ei${tn ? " on" : ""}`} style={{ ["--df-t" as any]: toneVar(tn) }}><EntityIcon hass={hass} entityId={i.entityId} /></span>
              <span class="t"><div>{shownAs.title}</div><small>{[shownAs.device, area && hass.areas?.[area]?.name, i.sub].filter(Boolean).join(" · ")}</small></span>
              {domainFirst && domainOf(i.entityId) === domainFirst && <span />}
            </div>
          );
        })}
        {hits.length > SHOWN && <p class="muted" style={{ padding: "4px 8px" }}>{t("editor.more_match", { n: hits.length - SHOWN })}</p>}
      </div>
    </div>
  );
}
