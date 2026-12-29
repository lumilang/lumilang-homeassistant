/* The Connect sheet's two pickers (HA-145): every control a button could run, searchable, and which of a device's
 * numbers a value reads. */
import { useState } from "preact/hooks";
import type { ConnectButton, ConnectValue } from "../api/types";
import { useApp } from "../context";
import { roomOf } from "../hass";
import type { Key, T } from "../i18n";

/** A key or verb as words: `entrance.unlock` → "Entrance unlock". */
export const words = (key: string): string => {
  const s = key.replace(/[._]+/g, " ").trim();
  return s.charAt(0).toUpperCase() + s.slice(1);
};

/** A control's name in the person's language; the words of one the catalogue lacks. */
export function controlLabel(t: T, control: string): string {
  const [name, ...word] = control.split(".");
  const key = `connect.ctl.${name}` as Key;
  const said = t(key);
  return [said || name.replace(/_/g, " "), ...word.map((w) => w.replace(/_/g, " "))].join(": ");
}

export function ButtonPicker({ button, value, label, onChange }: { button: ConnectButton; value: string; label: string; onChange: (control: string) => void }) {
  const { t, hass } = useApp();
  const [filter, setFilter] = useState("");
  // A kept control its device does not offer just now (unavailable, gone): said in words all the same.
  const kept = (control: string) => {
    const [domain, entity, ...rest] = control.split("."), id = `${domain}.${entity}`;
    const name = hass?.states[id]?.attributes.friendly_name ?? id;
    return rest.length ? `${name} · ${controlLabel(t, rest.join("."))} (${id})` : control;
  };
  const all = button.candidates.flatMap((c) => c.controls.map((control) => {
    const what = controlLabel(t, control.slice(c.entity_id.length + 1));
    const room = hass ? roomOf(hass, c.entity_id) : "";
    return { control, likely: !!c.score, text: `${c.name}${room && !c.name.includes(room) ? ` · ${room}` : ""} · ${what} (${c.entity_id})` };
  }));
  const terms = filter.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const found = all.filter((o) => terms.every((w) => `${o.text} ${o.control}`.toLowerCase().includes(w)));
  const likely = terms.length ? [] : found.filter((o) => o.likely).slice(0, 8);
  const option = (o: (typeof all)[number]) => <option value={o.control}>{o.text}</option>;
  return (
    <div class="row wrap">
      {all.length > 8 && <input class="inp port-filter" type="search" aria-label={t("connect.filter_buttons", { button: label })} placeholder={t("adopt.port.filter")}
        value={filter} onInput={(e) => setFilter((e.currentTarget as HTMLInputElement).value)} />}
      <select class="inp grow" aria-label={label} value={value} onChange={(e) => onChange((e.currentTarget as HTMLSelectElement).value)}>
        <option value="">{t("connect.not_allowed")}</option>
        {value && !found.some((o) => o.control === value) && <option value={value}>{all.find((o) => o.control === value)?.text ?? kept(value)}</option>}
        {likely.length ? <>
          <optgroup label={t("adopt.suggested")}>{likely.map(option)}</optgroup>
          <optgroup label={t("connect.all_devices")}>{found.filter((o) => !likely.includes(o)).map(option)}</optgroup>
        </> : found.map(option)}
      </select>
      {!!terms.length && <span class="muted" role="status">{t("connect.found", { n: found.length })}</span>}
    </div>
  );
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
