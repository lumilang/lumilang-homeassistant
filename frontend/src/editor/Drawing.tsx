/* The inspector of a drawing (HA-171): name, size and removal, and the devices it uses. Its parts are not edited here;
 * sizes that would cut it are off, with the reason. */
import type { Compiled, Finding, Tile } from "../api/types";
import { useApp } from "../context";
import { friendlyName } from "../hass";
import { devicesOf } from "../model/drawing";
import { waitsFor } from "../model/placeholder";
import { SCROLLING } from "../api/types";
import type { Grid } from "../model/layout";
import { EntityIcon, Icon } from "../ui/Icon";

export function DrawingInspector({ tile, index, finding, compiled, grid, onTile, onRemove, onChangeAi, onChoose }: {
  tile: Tile; index: number; finding?: Finding; compiled: Compiled | null; grid: Grid; onTile: (patch: Partial<Tile>) => void; onRemove: () => void; onChangeAi?: () => void; onChoose?: (anchor: DOMRect) => void;
}) {
  const { t, hass } = useApp();
  const page = compiled?.layout.find((l) => l.tiles.some((x) => x.index === index));
  const laid = page?.tiles.find((x) => x.index === index);
  const least = compiled?.drawn?.[String(index)];
  const rows = laid?.rows ?? tile.rows ?? 1, span = laid?.span ?? (tile.size && tile.size !== "1x1" ? 2 : 1);
  const scrolls = !!page?.layout && SCROLLING.includes(page.layout);
  // One tile a screen: there is no size to choose.
  const one = grid.focus || page?.layout === "focus";
  const most = scrolls ? Math.max(grid.rows, rows) : grid.rows;
  const needs = Math.min(least?.rows ?? 1, most);
  const narrow = (least?.span ?? 1) > 1 && grid.columns > 1;
  const waits = waitsFor(tile);  // a placeholder: the first thing to do is to choose its device
  const devices = devicesOf(tile, hass.states);
  return (
    <div>
      <h3>{t("drawing.name")}</h3>
      <p class="fine">{t(waits ? "missing.hint" : "drawing.hint")}</p>
      {waits && onChoose && <button class="btn" onClick={(e) => onChoose((e.currentTarget as HTMLElement).getBoundingClientRect())}><Icon name="plus" />{t("missing.pick", { kind: waits })}</button>}
      {finding && (
        <div class={`alert ${finding.severity === "error" ? "err" : finding.severity === "warning" ? "warn" : ""}`} style={{ marginTop: 12 }}>
          <Icon name={finding.severity === "info" ? "information-outline" : "alert-circle-outline"} />
          <span>{finding.message}</span>
        </div>
      )}
      {tile.made && onChangeAi && (
        <div class="fld" style={{ marginTop: 12 }}>
          <button class="btn" onClick={onChangeAi}><Icon name="creation" />{t("change.title")}</button>
        </div>
      )}
      <h3>{t("inspector.name")}</h3>
      <div class="fld">
        <label for="df-t-name" class="sr">{t("inspector.name")}</label>
        <input id="df-t-name" value={tile.name ?? ""} placeholder={t("drawing.name")} onChange={(e) => onTile({ name: (e.target as HTMLInputElement).value.trim() || undefined })} />
      </div>
      <h3>{t("inspector.size")}</h3>
      {one ? <p class="fine">{t("inspector.one_size")}</p> : (
        <>
          {grid.columns > 1 && (
            <div class="fld">
              <span class="lbl" id="df-dr-w">{t("drawing.width")}</span>
              <div class="sizes" role="group" aria-labelledby="df-dr-w">
                {[1, 2].map((n) => (
                  <button aria-pressed={span === n} disabled={narrow && n === 1} aria-describedby={narrow && n === 1 ? "df-dr-narrow" : undefined}
                    onClick={() => onTile({ size: n === 2 ? "2x1" : "1x1" })}>{t("drawing.columns", { n })}</button>
                ))}
              </div>
              {narrow && <span class="fine" id="df-dr-narrow">{t("drawing.needs_columns")}</span>}
            </div>
          )}
          <div class="fld">
            <span class="lbl" id="df-dr-h">{t("drawing.height")}</span>
            <div class="sizes wrap" role="group" aria-labelledby="df-dr-h">
              {Array.from({ length: most }, (_, i) => i + 1).map((n) => (
                <button aria-pressed={rows === n} disabled={n < needs} aria-describedby={n < needs ? "df-dr-short" : undefined}
                  onClick={() => onTile({ rows: n })}>{t("drawing.rows", { n })}</button>
              ))}
            </div>
            {needs > 1 && <span class="fine" id="df-dr-short">{t("drawing.needs_rows", { n: needs })}</span>}
          </div>
        </>
      )}
      <h3>{t("drawing.devices")}</h3>
      {!devices.length && <p class="fine">{t("drawing.no_devices")}</p>}
      {devices.map((d) => (
        <div class="dev">
          <span class="ei"><EntityIcon hass={hass} entityId={d.entity} /></span>
          <span class="t">
            <div>{friendlyName(hass, d.entity)}</div>
            <small>{t(d.shows && d.controls ? "drawing.shows_controls" : d.controls ? "drawing.controls" : "drawing.shows")}</small>
          </span>
        </div>
      ))}
      <div style={{ marginTop: 24 }}>
        <button class="btn danger" onClick={onRemove}><Icon name="delete-outline" />{t("inspector.remove")}</button>
      </div>
    </div>
  );
}
