/* A design the LumiLang studio sent waits here for the person's yes (HA-100): a line on Designs, on a panel's page and on
 * Connect your own AI, and behind it the design as its panel would show it, what it reads and what it asks for. The panel
 * keeps what it shows until the yes, which counts for exactly the version looked at.  @req HA-100 */
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import type { WaitingDesign } from "../api/types";
import { useApp } from "../context";
import { Glass } from "../editor/Glass";
import { PanelPreview } from "../editor/PanelPreview";
import { isPaper, mmScale, paperLook } from "../editor/paper";
import { formatTime } from "../hass";
import { controlLabel } from "../home/ConnectPickers";
import { customBoard, customId } from "../model/boards";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { fitScale } from "./ConnectAi";

export function StudioWaiting() {
  const { api, t } = useApp();
  const [waiting, setWaiting] = useState<WaitingDesign[]>([]);
  const [open, setOpen] = useState<WaitingDesign | null>(null);
  useEffect(() => {
    let on = true, stop: (() => void) | null = null;
    api.subscribeWaiting?.((w) => { if (on) setWaiting(w); }).then((u) => (on ? (stop = u) : u()), () => {}); // no administrator: nothing to answer
    return () => { on = false; stop?.(); };
  }, [api]);
  return (
    <>
      {waiting.length > 0 && (
        <div class="pad studio-waiting">
          {waiting.map((w) => (
            <div class="alert" role="status" key={w.panel_id}>
              <Icon name="tablet-dashboard" />
              <span class="grow">{t(w.newer ? "waiting.line_newer" : "waiting.line", { panel: w.panel })}</span>
              <button class="btn" onClick={() => setOpen(w)}>{t("waiting.look")}</button>
            </div>
          ))}
        </div>
      )}
      {open && <Review key={open.id} design={open} gone={!waiting.some((w) => w.id === open.id)} onClose={() => setOpen(null)} />}
    </>
  );
}

function Review({ design: w, gone, onClose }: { design: WaitingDesign; gone: boolean; onClose: () => void }) {
  const { api, t, toast, hass } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [room, setRoom] = useState(0);
  const at = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const fit = () => setRoom(at.current?.clientWidth ?? 0);
    fit();
    addEventListener("resize", fit);
    return () => removeEventListener("resize", fit);
  }, []);
  const glass = { ...w.display, dpi: w.display.dpi ?? 160 };
  const board = customBoard(customId(glass), glass);
  const px = fitScale(board, room, Math.max(200, innerHeight * 0.5));
  const answer = async (show: boolean) => {
    setBusy(true);
    setError(null);
    try {
      const report = await api.studioAnswer!(w.id, show);
      onClose();
      if (show) toast(t(report?.t === "built" ? "waiting.shown" : report?.t === "refused" ? "waiting.not_drawn" : "waiting.sent", { panel: w.panel }));
    } catch (e: any) {
      setError(e?.message ?? String(e));
      setBusy(false);
    }
  };
  const over = gone && !busy;
  return (
    <Dialog title={t("waiting.title", { panel: w.panel })} onClose={onClose} wide footer={over ? <button class="btn text" onClick={onClose}>{t("common.close")}</button> : <>
      <button class="btn text" disabled={busy} onClick={() => answer(false)}>{t("waiting.no")}</button>
      <button class="btn" disabled={busy} onClick={() => answer(true)}>{t("waiting.yes", { panel: w.panel })}</button>
    </>}>
      {over && <div class="alert warn" role="alert"><Icon name="alert-circle-outline" /><span>{t("waiting.gone")}</span></div>}
      {error && <div class="alert err" role="alert"><Icon name="alert-circle-outline" /><span>{error}</span></div>}
      <div class="waiting-look">
        <div class="waiting-glass" ref={at}>
          {room > 0 && !over && (
            <Glass board={board} s={mmScale(board, px)} px={px} mode="try" light={isPaper(board)}>
              <PanelPreview session={{ entry: w.id }} board={board} />
              {isPaper(board) && paperLook() && <><div class="paper" aria-hidden="true" /><div class="ink" aria-hidden="true" /></>}
            </Glass>
          )}
        </div>
        <div class="waiting-facts">
          <p>{t(w.newer ? "waiting.from_newer" : "waiting.from", { panel: w.panel })}</p>
          <h3>{t("waiting.reads")}</h3>
          {w.reads.length ? <ul>{w.reads.map((name) => <li>{name}</li>)}</ul> : <p>{t("waiting.reads_none")}</p>}
          <h3>{t("waiting.buttons")}</h3>
          {w.buttons.length ? <>
            <ul>{w.buttons.map((b) => <li>{b.name}{b.control && `: ${controlLabel(t, b.control)}`}</li>)}</ul>
            <p>{t("waiting.buttons_note")}</p>
          </> : <p>{t("waiting.buttons_none")}</p>}
          {w.links.length > 0 && <>
            <h3>{t("waiting.links")}</h3>
            <ul>{w.links.map((link) => <li class="waiting-link">{link}</li>)}</ul>
            <p>{t("waiting.links_note")}</p>
          </>}
          {w.follow && <p>{t(w.buttons.length ? "waiting.follow_until" : "waiting.follow", { panel: w.panel })}</p>}
          {!w.online && <p>{t("waiting.offline", { panel: w.panel })}</p>}
          <p class="muted">{t("waiting.until", { when: formatTime(hass, w.until, { date: true }) })}</p>
        </div>
      </div>
    </Dialog>
  );
}
