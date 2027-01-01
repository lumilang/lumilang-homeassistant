/* The Connect sheet's two pickers (HA-145): every control a button could run, searchable, and which of a device's
 * numbers a value reads. */
import { useState } from "preact/hooks";
import type { ConnectButton, ConnectNeed, ConnectValue } from "../api/types";
import { useApp } from "../context";
import { friendlyName, roomOf, type Hass } from "../hass";
import type { Key, T } from "../i18n";

/** A key or verb as words: `entrance.unlock` → "Entrance unlock". */
export const words = (key: string): string => {
  const s = key.replace(/[._]+/g, " ").trim();
  return s.charAt(0).toUpperCase() + s.slice(1);
};

/** A file's name or a design's id as a name to suggest: `living-room` → "Living room". */
export const nameFrom = (id: string): string => words(id.replace(/-+/g, " "));

/** A control's name in the person's language; the words of one the catalogue lacks. */
export function controlLabel(t: T, control: string): string {
  const [name, ...word] = control.split(".");
  const key = `connect.ctl.${name}` as Key;
  const said = t(key);
  return [said || name.replace(/_/g, " "), ...word.map((w) => w.replace(/_/g, " "))].join(": ");
}

/** One thing a line can be connected to: `id` is what is kept, `text` what is said and searched. */
export interface Choice { id: string; text: string; /** What it says now; worked out only for a row that is listed. */ now?: () => string; likely?: boolean; safety?: boolean; /** Of another kind than what is asked: found by its name alone. */ unlike?: boolean }

/** The pressed one goes with the choice made: the line it belongs to has the focus then, not the top of the page. */
export const toLine = (e: Event) => (e.currentTarget as HTMLElement).closest(".crow")?.querySelector<HTMLElement>(".crow-head")?.focus();

/** How many of the devices that are no likely match are listed before anything is typed. */
const LISTED = 200;

/** The one way to choose, for a value and for a button: what fits well first, all others under it, and typing to find one. What is
 * chosen stands on the line above and is not said again. */
export function Pick({ choices, value, label, onChange }: { choices: Choice[]; value: string; label: string; onChange: (id: string) => void }) {
  const { t } = useApp();
  const [filter, setFilter] = useState("");
  const terms = filter.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const others = choices.filter((c) => c.id !== value);
  const found = terms.length ? others.filter((c) => terms.every((w) => `${c.text} ${c.id}`.toLowerCase().includes(w))) : others.filter((c) => c.likely).slice(0, 4);
  const rest = terms.length ? [] : others.filter((c) => !found.includes(c) && !c.unlike).sort((a, b) => a.text.localeCompare(b.text));
  const line = (c: Choice, now = c.now?.()) => <button type="button" key={c.id} class="cpick-row" data-choice={c.id} onClick={(e) => { toLine(e); setFilter(""); onChange(c.id); }}>
    <span>{c.text}{c.safety && <small> · {t("connect.asks")}</small>}</span>{now && <b>{now}</b>}</button>;
  return (
    <div class="cpick">
      <input class="inp" type="search" aria-label={t("connect.search_for", { what: label })} placeholder={t(value ? "connect.search_other" : "connect.search")} value={filter} onInput={(e) => setFilter((e.currentTarget as HTMLInputElement).value)} />
      {!!found.length && <div class="cpick-list" role="group" aria-label={t(terms.length ? "connect.found" : "adopt.suggested", { n: found.length })}>
        {found.slice(0, 30).map((c) => line(c))}
      </div>}
      {!!rest.length && <>
        <span class="muted cpick-more">{t(found.length ? "connect.other_devices" : "connect.all_devices")}</span>
        <div class="cpick-list all" role="group" aria-label={t(found.length ? "connect.other_devices" : "connect.all_devices")}>
          {rest.slice(0, LISTED).map((c) => line(c))}
          {rest.length > LISTED && <span class="muted">{t("connect.type_for_more", { n: rest.length - LISTED })}</span>}
        </div>
      </>}
      {!!terms.length && <span class="muted" role="status">{t("connect.found", { n: found.length })}</span>}
      {value && <button type="button" class="btn text cpick-off" onClick={(e) => { toLine(e); onChange(""); }}>{t("connect.disconnect")}</button>}
    </div>
  );
}

/** Every control a button could run, by device and in words. */
export function buttonChoices(t: T, hass: Hass | undefined, button: ConnectButton): Choice[] {
  const parts = button.key.split(/[._]/), says = (control: string) => parts.includes(control.split(".").at(-1)!); // `light.toggle` means toggle
  return button.candidates.flatMap((c) => [...c.controls].sort((a, b) => Number(says(b)) - Number(says(a))).map((control) => {
    const what = controlLabel(t, control.slice(c.entity_id.length + 1)), room = hass ? roomOf(hass, c.entity_id) : "";
    return { id: control, likely: !!c.score, safety: c.safety, text: `${c.name}${room && !c.name.includes(room) ? ` · ${room}` : ""} · ${what}` };
  }));
}

/** A value as the tiles write it: a number with the language's decimal mark, nothing made shorter or rounded. */
export function shownValue(value: unknown, language?: string): string {
  const s = String(value);
  if (!/^-?\d+(\.\d+)?$/.test(s) || s.length > 15) return s;
  return Number(s).toLocaleString(language, { useGrouping: false, minimumFractionDigits: (s.split(".")[1] ?? "").length, maximumFractionDigits: 15 });
}

/** What an entity says now, in the person's language; one that is away says so, and no unit after it. */
function nowOf(t: T, hass: Hass, s: Hass["states"][string]): string {
  if (s.state === "unavailable" || s.state === "unknown") return t("connect.away");
  const unit = s.attributes.unit_of_measurement;
  return saidOf(hass, s).slice(0, 24) + (unit ? ` ${unit}` : "");
}

/** An entity's state without its unit: a number as the tiles write it, a word in Home Assistant's own translation. */
export function saidOf(hass: Hass, s: Hass["states"][string]): string {
  const plain = shownValue(s.state, hass.language);
  return (plain === s.state && !s.attributes.unit_of_measurement && hass.formatEntityState?.(s)) || plain;
}

/** Every entity a value could be read from: Home Assistant's best first, then the rest by name. */
export function valueChoices(t: T, hass: Hass | undefined, need: ConnectNeed): Choice[] {
  const all = Object.values(hass?.states ?? {}).filter((s) => need.domain === "*" || s.entity_id.split(".")[0] === need.domain);
  const best = new Map(need.candidates.filter((c) => !c.unlike && c.state !== "unavailable" && c.state !== "unknown").map((c, i) => [c.entity_id, i]));
  const unlike = new Set(need.candidates.filter((c) => c.unlike).map((c) => c.entity_id)), kind = (u: unknown) => (/^°[CF]$/.test(String(u)) ? "°" : u);
  const gives = (s: (typeof all)[number]) => !need.unit || kind(s.attributes.unit_of_measurement) === kind(need.unit) || attributesOf(s).length > 0;
  return all.map((s) => {
    const name = friendlyName(hass!, s.entity_id), room = roomOf(hass!, s.entity_id);
    return { id: s.entity_id, likely: best.has(s.entity_id), unlike: !best.has(s.entity_id) && (unlike.has(s.entity_id) || !gives(s)), text: `${name}${room && !name.includes(room) ? ` · ${room}` : ""}`, now: () => nowOf(t, hass!, s) };
  }).sort((a, b) => (best.get(a.id) ?? 99) - (best.get(b.id) ?? 99) || a.text.localeCompare(b.text));
}

/** A share of a full amount the person can set: "71 % of 1000 g = 710 g". */
export function ShareOf({ now, unit, spec, shows, onChange }: { now: string; unit: string; spec: { entity_id: string; attribute?: string; scale?: number[]; step?: number }; shows: unknown; onChange: (v: ConnectValue) => void }) {
  const { t } = useApp();
  const full = spec.scale![3];
  return <p class="cshare">{t("connect.share_of", { now })} <input class="inp" type="number" min={1} step="any" aria-label={t("connect.full")} value={full}
    onChange={(e) => { const v = Number((e.currentTarget as HTMLInputElement).value); if (v > 0) onChange({ ...spec, scale: [spec.scale![0], spec.scale![1], spec.scale![2], v] }); }} /> {unit} = <b>{String(shows ?? "–")} {unit}</b></p>;
}

/* The numbers a screen may read instead of a device's state. */
const ATTRIBUTES = ["brightness", "temperature", "current_temperature", "current_position", "current_tilt_position", "percentage", "humidity", "current_humidity", "volume_level", "wind_speed", "pressure"];

export function attributesOf(state: { entity_id: string; attributes?: Record<string, any> } | undefined): string[] {
  if (!state) return [];
  const have = state.attributes ?? {};
  // A lamp that is off reports no brightness, and has one all the same.
  const dims = state.entity_id.startsWith("light.") && (have.supported_color_modes ?? []).some((m: string) => m !== "onoff");
  return ATTRIBUTES.filter((a) => typeof have[a] === "number" || (a === "brightness" && dims));
}

export function ReadPicker({ entity, spec, label, onChange }: { entity: string; spec: ConnectValue; label: string; onChange: (value: ConnectValue) => void }) {
  const { t, hass } = useApp();
  const now = typeof spec === "string" ? spec.split(".")[2] ?? "" : spec.attribute ?? "";
  const list = attributesOf(hass?.states[entity]);
  if (now && !list.includes(now)) list.push(now);
  if (!list.length) return null;
  return (
    <label class="row wrap"><span class="muted">{t("connect.read")}</span>
      <select class="inp" style={{ width: "auto" }} aria-label={t("connect.read_of", { value: label })} value={now}
        onChange={(e) => { const attribute = (e.currentTarget as HTMLSelectElement).value; onChange(attribute ? { entity_id: entity, attribute } : { entity_id: entity }); }}>
        <option value="">{t("connect.read.state")}</option>
        {list.map((a) => { const key = `connect.attr.${a}` as Key, said = t(key); return <option value={a}>{said || a.replace(/_/g, " ")}</option>; })}
      </select>
    </label>
  );
}
