/* One port of a store design and the entity of this home that feeds it: a picker of the port's domain (searchable),
 * the suggestions HA ranked with why, the live value; an optional port left empty says what the panel then shows (HA-76). A
 * safety port (lock, alarm, cover, garage/gate/door) is never picked for the person (HA-30). */
import type { ComponentChildren } from "preact";
import { useMemo, useState } from "preact/hooks";
import type { StorePort } from "../api/types";
import { useApp } from "../context";
import { friendlyName, roomOf } from "../hass";

/** A value as the panel would show it: the state, or the port's attribute. */
export function liveValue(hass: { states: Record<string, { state: string; attributes?: Record<string, any> }> } | undefined, port: Pick<StorePort, "attribute" | "as">, entityId: string): unknown {
  const st = hass?.states[entityId];
  if (!st) return undefined;
  const raw = port.attribute ? st.attributes?.[port.attribute] : st.state;
  if (port.as === "number" && typeof raw === "string" && raw.trim() !== "" && !Number.isNaN(Number(raw))) return Number(raw);
  return raw;
}

const shown = (v: unknown) => (v === undefined || v === null ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v));

export function PortRow({ port, value, onChange, isNew, title, bare, children }: { port: StorePort; value: string; onChange: (entityId: string) => void; isNew?: boolean; title?: string; /** Its name and what it is stand on the row that opened it. */ bare?: boolean; children?: ComponentChildren }) {
  const { t, hass } = useApp();
  const [filter, setFilter] = useState("");
  const all = useMemo(() => Object.values(hass?.states ?? {}).filter((s) => port.domain === "*" || s.entity_id.split(".")[0] === port.domain)
    .map((s) => ({ id: s.entity_id, name: friendlyName(hass!, s.entity_id), room: roomOf(hass!, s.entity_id) }))
    .sort((a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id)), [hass, port.domain]);
  const options = useMemo(() => {
    const words = filter.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return all.filter((o) => words.every((w) => `${o.name} ${o.room} ${o.id}`.toLowerCase().includes(w)));
  }, [all, filter]);
  const rooms = useMemo(() => [...new Set(options.map((o) => o.room))].sort((a, b) => (a && b ? a.localeCompare(b) : a ? -1 : b ? 1 : 0)), [options]);
  const option = (o: (typeof all)[number]) => <option value={o.id}>{o.name} ({o.id})</option>;
  const id = `df-port-${port.key}`;
  const now = value ? liveValue(hass, port, value) : undefined;
  const unit = value ? hass?.states[value]?.attributes?.unit_of_measurement : undefined;
  const empty = port.panel_only ? t("adopt.port.panel_only") : port.sample === undefined || port.sample === null ? t("adopt.port.stays_empty") : t("adopt.port.stays_empty_sample", { value: shown(port.sample) });
  return (
    <div class="port-row" role="group" aria-labelledby={id} data-port={port.key}>
      <div class={bare ? "sr" : "row wrap"}>
        <b id={id}>{title || port.name_hint || port.key.replace(/_/g, " ")}</b>
        {!!(port.domain !== "*" || port.device_class || port.unit) && <span class="chip">{[port.domain !== "*" && port.domain, port.device_class, port.unit].filter(Boolean).join(" · ")}</span>}
        {port.required && <span class="chip warn">{t("adopt.port.required")}</span>}
        {isNew && <span class="chip info">{t("adopt.new_port")}</span>}
      </div>
      {port.safety && <p class="muted" role="note">{t("adopt.safety_manual")}</p>}
      {!!port.candidates.length && (
        <div class="row wrap" role="group" aria-label={t("adopt.suggested")}>
          <span class="muted">{t("adopt.suggested")}:</span>
          {port.candidates.slice(0, 4).map((c) => (
            <button type="button" class={`chip chipbtn${value === c.entity_id ? " info" : ""}`} aria-pressed={value === c.entity_id}
              title={c.why.map((w) => t(`adopt.why.${w}`)).join(", ")} onClick={() => onChange(c.entity_id)}>
              {c.name}{c.area ? ` · ${c.area}` : ""}
            </button>
          ))}
        </div>
      )}
      <div class="row wrap">
        {/* by the whole list, never by what is left of it: a box that goes while being typed in hands the keys to Home Assistant */}
        {all.length > 8 && <input class="inp port-filter" type="search" aria-label={t("adopt.port.filter")} placeholder={t("adopt.port.filter")} value={filter} onInput={(e) => setFilter((e.currentTarget as HTMLInputElement).value)} />}
        <select class="inp grow" aria-label={title || port.name_hint || port.key} value={value} onChange={(e) => onChange((e.currentTarget as HTMLSelectElement).value)}>
          <option value="">{t("adopt.port.none")}</option>
          {value && !options.some((o) => o.id === value) && <option value={value}>{value}</option>}
          {rooms.length > 1 ? rooms.map((r) => <optgroup label={r || t("adopt.port.no_room")}>{options.filter((o) => o.room === r).map(option)}</optgroup>) : options.map(option)}
        </select>
        {value && <span class="muted">{t("adopt.port.now", { value: `${shown(now)}${unit ? ` ${unit}` : ""}` })}</span>}
      </div>
      {!value && !port.required && <p class="muted">{empty}</p>}
      {children}
    </div>
  );
}
