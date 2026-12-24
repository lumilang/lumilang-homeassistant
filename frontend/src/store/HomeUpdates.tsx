/* Home's update chips (HA-30, HA-76): each installed store design with a newer version, one row and an "Update
 * available" chip that opens the adopt sheet in update mode. Nothing is applied by itself. */
import { useEffect, useMemo, useState } from "preact/hooks";
import type { Panel, StoreItem, StorePin, StoreUpdate } from "../api/types";
import { useApp } from "../context";
import { boardById, productBoards, recommended } from "../model/boards";
import { AdoptSheet } from "./AdoptSheet";
import { versionOf } from "./StoreCard";

/** An installed pin as the item the adopt sheet needs (re-map, or with `u` an update to its newer version); a design
 * from a share link has no Store card to take it from. */
export function itemOfPin(pin: StorePin, u?: StoreUpdate): StoreItem {
  const next = u ? { version: u.latest.id, label: u.latest.label, seq: u.latest.seq } : null;
  return {
    id: pin.item, version: next?.version ?? pin.version, title: u?.title || pin.file.replace(/\.lumi\.json$/, ""), summary: "", boards: [], tags: [], licensed: true,
    label: next?.label ?? pin.label, seq: next?.seq ?? pin.seq, author: null, official: false, installs: 0, updated_at: null, rating: null, ports: [], forked_from: null,
    bindable: true, missing_domains: [], installed: pin, update: next,
  };
}

export const itemOfUpdate = (u: StoreUpdate) => itemOfPin({ ...u.pin, file: u.file, mapping: u.mapping ?? u.pin.mapping ?? {}, panel_ids: u.panel_ids }, u);

export function HomeUpdates({ panels, onCount }: { panels: Panel[]; onCount?: (n: number) => void }) {
  const { t, api, boards } = useApp();
  const [updates, setUpdates] = useState<StoreUpdate[]>([]);
  const [open, setOpen] = useState<StoreUpdate | null>(null);
  const [again, setAgain] = useState(0);
  useEffect(() => {
    api.storeUpdates?.().then((u) => { setUpdates(u); onCount?.(u.length); }, () => {});
  }, [api, again]);
  const board = useMemo(() => {
    const on = panels.find((p) => open?.panel_ids.includes(p.panel_id))?.board ?? panels.find((p) => p.board)?.board;
    return boardById(boards, on ?? recommended(productBoards(boards)));
  }, [panels, open, boards]);
  if (!api.storeInstall) return null;
  // The sheet is a sibling of the list, so it stays open (and keeps its result) when Apply empties the list.
  return (
    <>
      {!!updates.length && (
        <div class="card home-updates" role="region" aria-label={t("home.updates")}>
          {updates.map((u) => (
            <div class="row wrap" data-update={u.file}>
              <span class="grow">{t("home.update_row", { title: u.title || u.file, label: versionOf(u.latest), file: u.file })}</span>
              <button type="button" class="chip info chipbtn" onClick={() => setOpen(u)}>{t("store.update_available", { label: versionOf(u.latest) })}</button>
            </div>
          ))}
        </div>
      )}
      {open && <AdoptSheet item={itemOfUpdate(open)} mode="update" panels={panels} snaps={null} board={board} onClose={() => setOpen(null)} onDone={() => setAgain((n) => n + 1)} />}
    </>
  );
}
