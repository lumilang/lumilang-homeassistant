/* A screen file among the displays (HA-55, HA-82): kept from an assistant, installed from the store or written by hand.
 * Its picture is what Connect would show of it, with the home's values now. */
import { useEffect, useMemo, useState } from "preact/hooks";
import type { Board, ConnectCheck, Panel, ScreenFile } from "../api/types";
import { useApp } from "../context";
import { thumbScale } from "../editor/Glass";
import type { CompilerInfo } from "../compile/index";
import { boardById } from "../model/boards";
import { GlassShot, useShot } from "../setup/draw";
import { snapshotsFor } from "../setup/Snapshots";
import { Icon } from "../ui/Icon";
import { Menu } from "../ui/Menu";
import { screenName } from "./PanelRow";

const FROM = { assistant: "panel.pick_kept", store: "panel.pick_store", file: "panel.pick_file" } as const;

/** A screen file's picture on `board`, its values as the home has them now; an icon where it can't be drawn. */
export function FileThumb({ file, board, size }: { file: string; board: Board; size: number }) {
  const { api } = useApp();
  const [check, setCheck] = useState<ConnectCheck | null>(null);
  useEffect(() => { api.connectCheck?.({ file, propose: false }).then(setCheck).catch(() => {}); }, [file]);
  const snaps = useMemo(() => (check ? snapshotsFor(api, board) : null), [!!check, board.id]);
  const state = { ...(check?.state ?? {}), ...(check?.values ?? {}) };
  const drawn = useShot(snaps, JSON.stringify([check?.text ?? "", state]), async () => ({ screen: check ? { document: check.document as any, state, page: 0 } : null, crop: "glass" }), !!check);
  return check ? <GlassShot board={board} px={thumbScale(board, size)} drawn={drawn} label={screenName(file)} /> : <Icon name="tablet-dashboard" size={40} />;
}

export function ScreenCard({ screen, panels, onShowOn, onConnect, onEdit, onShare, onAsk }: {
  screen: ScreenFile; panels: Panel[]; info: CompilerInfo | null | undefined; onShowOn?: () => void; onConnect?: () => void; onEdit?: () => void; onShare?: () => void; onAsk?: () => void;
}) {
  const { t, boards } = useApp();
  const mine = panels.filter((p) => p.file === screen.file);
  const board = boardById(boards, mine[0]?.board);
  const name = screenName(screen.file);
  const items = [
    ...(onEdit ? [{ label: t("screen.edit"), icon: "pencil", run: onEdit }] : []),
    ...(onAsk ? [{ label: t("ask_ai.open"), icon: "robot-outline", run: onAsk }] : []),
    ...(onShowOn ? [{ label: t("design.show_on"), icon: "tablet-dashboard", run: onShowOn }] : []),
    ...(onShare ? [{ label: t("sharing.share"), icon: "share-variant", run: onShare }] : []),
    ...(onConnect ? [{ label: t("connect.open"), icon: "link-variant", run: onConnect }] : []),
  ];
  return (
    <div class="card dcard" data-screen-file={screen.file}>
      <button class="open" disabled={!onEdit && !onShowOn && !onConnect} onClick={onEdit ?? onShowOn ?? onConnect} aria-label={t("design.open_name", { name })}>
        <div class="dthumb"><FileThumb file={screen.file} board={board} size={240} /></div>
        <div class="dmeta">
          <b>{name}</b>
          <span class="muted">{t(FROM[screen.origin])}</span>
          <span class={`chip ${mine.length ? "ok" : ""}`} style={{ justifySelf: "start" }}>
            {mine.length ? t("design.card.on", { panels: mine.map((p) => p.name).join(", ") }) : t("design.card.none")}
          </span>
        </div>
      </button>
      {items.length > 0 && <Menu class="more" label={t("design.menu", { name })} items={items} />}
    </div>
  );
}
