/* A script tile's control (HA-25): the field it drives, picked from the script's own fields (its kind follows the
 * field's selector, tiles.py `field_control`), and constants for the others. */
import type { Size, Tile } from "../api/types";
import type { Json, Obj } from "../compile/py";
import { fieldControl } from "../compile/tiles";
import type { T } from "../i18n";

const KINDS = { number: "inspector.control_number", boolean: "inspector.control_boolean", select: "inspector.control_select" } as const;

function Constant({ name, field, value, t, onChange }: { name: string; field: Obj; value: Json; t: T; onChange: (v: Json | undefined) => void }) {
  const id = `df-t-const-${name}`;
  const label = String(field.name || name);
  const c = fieldControl(field);
  if (c?.[0] === "boolean") {
    // Three states: the script's default, on, off (a checkbox could not keep an explicit off).
    return (
      <div class="fld">
        <label for={id}>{label}</label>
        <select id={id} value={value == null ? "" : String(value)} onChange={(e) => { const v = (e.target as HTMLSelectElement).value; onChange(v === "" ? undefined : v === "true"); }}>
          <option value="">{t("inspector.constant_none")}</option>
          <option value="true">{t("inspector.constant_on")}</option>
          <option value="false">{t("inspector.constant_off")}</option>
        </select>
      </div>
    );
  }
  return (
    <div class="fld">
      <label for={id}>{label}</label>
      {c?.[0] === "select" ? (
        <select id={id} value={value == null ? "" : String(value)} onChange={(e) => onChange((e.target as HTMLSelectElement).value || undefined)}>
          <option value="">{t("inspector.constant_none")}</option>
          {c[1].options.map((o: string, i: number) => <option value={o}>{c[1].labels[i]}</option>)}
        </select>
      ) : (
        <input id={id} type={c?.[0] === "number" ? "number" : "text"} value={value == null ? "" : String(value)} placeholder={t("inspector.constant_none")}
          onChange={(e) => {
            const raw = (e.target as HTMLInputElement).value.trim();
            onChange(raw === "" ? undefined : c?.[0] === "number" ? Number(raw) : raw);
          }} />
      )}
    </div>
  );
}

export function ScriptControl({ tile, script, t, onTile }: { tile: Tile; script: Obj | undefined; t: T; onTile: (patch: Partial<Tile>) => void }) {
  const fields: Obj = script?.fields ?? {};
  const names = Object.keys(fields);
  if (!names.length) return null;
  const data: Record<string, Json> = tile.data ?? {};
  const withData = (next: Record<string, Json>): Partial<Tile> => ({ data: Object.keys(next).length ? next : undefined });
  const pick = (name: string) => {
    const { [name]: _driven, ...rest } = data;
    const patch: Partial<Tile> = { field: name || undefined, ...withData(rest) };
    // A slider needs the width a 1x1 tile lacks.
    if (fieldControl(fields[name])?.[0] === "number" && (tile.size ?? "1x1") === "1x1") patch.size = "2x1" as Size;
    onTile(patch);
  };
  const constant = (name: string, v: Json | undefined) => {
    const { [name]: _old, ...rest } = data;
    onTile(withData(v === undefined ? rest : { ...rest, [name]: v }));
  };
  return (
    <>
      <div class="fld">
        <label for="df-t-field">{t("inspector.control")}</label>
        <select id="df-t-field" value={tile.field ?? ""} onChange={(e) => pick((e.target as HTMLSelectElement).value)}>
          <option value="">{t("inspector.control_button")}</option>
          {names.map((n) => {
            const c = fieldControl(fields[n]);
            return <option value={n} disabled={!c}>{`${fields[n].name || n} · ${t(c ? KINDS[c[0] as keyof typeof KINDS] : "inspector.control_none")}`}</option>;
          })}
        </select>
      </div>
      {names.filter((n) => n !== tile.field).map((n) => <Constant name={n} field={fields[n]} value={data[n]} t={t} onChange={(v) => constant(n, v)} />)}
    </>
  );
}
