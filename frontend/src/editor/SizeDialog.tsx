/* The size and type of a display's glass (HA-57), changed after it was made: any catalogue panel, or a glass of its
 * own (pixels, density, round). A panel showing the display draws it on its own glass, so there the choice is to copy
 * the display for the other size. */
import { useState } from "preact/hooks";
import type { Board } from "../api/types";
import { useApp } from "../context";
import { boardFacts } from "../home/BoardPicker";
import { CUSTOM_DPI, CUSTOM_PX, customBoard, customId, glassOf, productBoards, type Glass } from "../model/boards";
import { Dialog } from "../ui/Dialog";

const CUSTOM = "custom";
const clampInt = (v: number, [lo, hi]: readonly [number, number]) => Math.max(lo, Math.min(hi, Math.round(v)));

export function SizeDialog({ value, drawn, shownOn, onUse, onCopy, onClose }: {
  /** The display's own board id; `drawn`, the glass the editor draws it on now. */
  value: string; drawn: Board; shownOn: string[]; onUse: (board: string) => void; onCopy?: (board: string) => void; onClose: () => void;
}) {
  const { t, boards } = useApp();
  const list = productBoards(boards);
  const was = glassOf(value);
  const [pick, setPick] = useState(was ? CUSTOM : value);
  const [glass, setGlass] = useState<Glass>(was ?? { w: drawn.w, h: drawn.h, dpi: drawn.dpi, shape: drawn.shape });
  const fixed: Glass = { ...glass, w: clampInt(glass.w, CUSTOM_PX), h: clampInt(glass.h, CUSTOM_PX), dpi: clampInt(glass.dpi, CUSTOM_DPI) };
  const custom = customBoard(customId(fixed), fixed);
  const chosen = pick === CUSTOM ? custom.id : pick;
  const num = (k: "w" | "h" | "dpi", label: string, range: readonly [number, number]) => (
    <div class="fld" style={{ minWidth: 90, flex: 1 }}>
      <label for={`df-s-${k}`}>{label}</label>
      <input id={`df-s-${k}`} type="number" inputMode="numeric" min={range[0]} max={range[1]} value={glass[k]}
        onInput={(e) => { const v = Number((e.target as HTMLInputElement).value); if (Number.isFinite(v) && v > 0) setGlass({ ...glass, [k]: v }); }} />
    </div>
  );
  const row = (id: string, b: Board, name: string) => (
    <label class="chk prow">
      <input type="radio" name="df-size" value={id} checked={pick === id} onChange={() => setPick(id)} />
      <span><span>{name}</span><small>{id === CUSTOM && pick !== CUSTOM ? t("board.custom_hint") : boardFacts(b, t).join(" · ")}</small></span>
    </label>
  );
  return (
    <Dialog title={t("size.title")} onClose={onClose} footer={<>
      <button class="btn text" onClick={onClose}>{t("common.cancel")}</button>
      <span class="grow" />
      {shownOn.length > 0 && onCopy
        ? <button class="btn" disabled={chosen === value} onClick={() => onCopy(chosen)}>{t("size.copy")}</button>
        : <button class="btn" disabled={chosen === value} onClick={() => onUse(chosen)}>{t("size.use")}</button>}
    </>}>
      {shownOn.length > 0 && <div class="alert" role="note"><span>{t("size.on_panel", { panels: shownOn.join(", "), size: `${drawn.w} × ${drawn.h}` })}</span></div>}
      <div class="plist card" role="radiogroup" aria-label={t("size.title")}>
        {list.map((b) => row(b.id, b, b.name))}
        {row(CUSTOM, custom, t("board.custom"))}
      </div>
      {pick === CUSTOM && (
        <div class="row" style={{ gap: 12, flexWrap: "wrap", marginTop: 12 }} role="group" aria-label={t("board.custom")}>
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
