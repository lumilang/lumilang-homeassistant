/* A screen file among the displays (HA-55, HA-82): kept from an assistant, installed from the store or written by hand.
 * Its picture is what Connect would show of it, with the home's values now. */
import { useEffect, useRef, useState } from "preact/hooks";
import type { Board, ConnectCheck, Panel, ScreenFile } from "../api/types";
import { useApp } from "../context";
import { useSharing } from "../store/sharing";
import { thumbScale, useCardThumb } from "../editor/Glass";
import type { CompilerInfo } from "../compile/index";
import { boardOfScreen } from "../model/boards";
import { GlassShot, useInView, useShot } from "../setup/draw";
import { Icon } from "../ui/Icon";
import { Menu } from "../ui/Menu";
import { screenName } from "./PanelRow";

const FROM = { assistant: "panel.pick_kept", store: "panel.pick_store", file: "panel.pick_file" } as const;

/** A screen file's picture on `board`, its values as the home has them now, asked for and drawn once it is near the view;
 * an icon until it is read, and a line where it can't be drawn or no glass is known for it. `size`: at most this wide, else
 * as its card is. */
export function FileThumb({ file, board, size }: { file: string; board: Board | undefined; size?: number }) {
  const { api, t } = useApp();
  const ref = useRef<HTMLDivElement>(null);
  const visible = useInView(ref) && !!board;
  const card = useCardThumb(ref);
  const [check, setCheck] = useState<ConnectCheck | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => { if (visible && !check) api.connectCheck?.({ file, propose: false }).then(setCheck).catch(() => setFailed(true)); }, [file, visible]);
  const state = { ...(check?.state ?? {}), ...(check?.values ?? {}) };
  const drawn = useShot(null, JSON.stringify([board?.id, check?.text ?? "", state]), async () => ({ screen: check ? { document: check.document as any, state, page: 0 } : null, crop: "glass" }), visible && !!check, board && { api, board });
  const none = check ? drawn.fresh && !drawn.shot : failed;
  const line = !board ? t("screen.no_size") : none ? t("screen.no_preview") : "";
  return (
    <div ref={ref} style={line ? { textAlign: "center" } : undefined}>
      {board && check && !none ? <GlassShot board={board} px={thumbScale(board, size ?? card)} drawn={drawn} label={screenName(file)} /> : <Icon name="tablet-dashboard" size={40} />}
      {line && <div class="fine">{line}</div>}
    </div>
  );
}

export function ScreenCard({ screen, panels, onShowOn, onDashboard, onConnect, onEdit, onShare, onAsk }: {
  screen: ScreenFile; panels: Panel[]; info: CompilerInfo | null | undefined; onShowOn?: () => void; onDashboard?: () => void; onConnect?: () => void; onEdit?: () => void; onShare?: () => void; onAsk?: () => void;
}) {
  const { t, boards } = useApp();
  const { off: shareOff } = useSharing();
  const mine = panels.filter((p) => p.file === screen.file);
  const board = boardOfScreen(boards, panels, screen);
  const name = screenName(screen.file);
  const items = [
    ...(onEdit ? [{ label: t("screen.edit"), icon: "pencil", run: onEdit }] : []),
    ...(onAsk ? [{ label: t("ask_ai.open"), icon: "robot-outline", run: onAsk }] : []),
    ...(onShowOn ? [{ label: t("design.show_on"), icon: "tablet-dashboard", run: onShowOn }] : []),
    ...(onDashboard ? [{ label: t("dash.menu"), icon: "view-dashboard", run: onDashboard }] : []),
    ...(onShare ? [{ label: t("sharing.share"), icon: "share-variant", off: shareOff, run: onShare }] : []),
    ...(onConnect ? [{ label: t("connect.open"), icon: "link-variant", run: onConnect }] : []),
  ];
  return (
    <div class="card dcard" data-screen-file={screen.file}>
      <button class="open" disabled={!onEdit && !onShowOn && !onConnect} onClick={onEdit ?? onShowOn ?? onConnect} aria-label={t("design.open_name", { name })}>
        <div class="dthumb"><FileThumb file={screen.file} board={board} /></div>
        <div class="dmeta">
          <b>{name}</b>
          <span class="muted">{t(FROM[screen.origin])}</span>
          {screen.code && <span class="muted">{t("screen.has_code")}</span>}
          {!!screen.idle && <span class="row warn">{t("connect.idle", { n: screen.idle })}</span>}
          <span class={`chip ${mine.length ? "ok" : ""}`} style={{ justifySelf: "start" }}>
            {mine.length ? t("design.card.on", { panels: mine.map((p) => p.name).join(", ") }) : t("design.card.none")}
          </span>
        </div>
      </button>
      {items.length > 0 && <Menu class="more" label={t("design.menu", { name })} items={items} />}
    </div>
  );
}
