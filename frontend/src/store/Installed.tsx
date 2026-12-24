/* On your displays (HA-76): every store design installed here, listed in the store or opened from a share link,
 * with the panels showing it, Re-map entities… and Remove… (both files go; its panels go back to their room). */
import { useEffect, useState } from "preact/hooks";
import { ApiError, type Board, type Panel, type StoreItem, type StorePin } from "../api/types";
import { useApp } from "../context";
import type { Snapshots } from "../setup/Snapshots";
import { AdoptSheet, type AdoptMode } from "./AdoptSheet";
import { ItemSheet } from "./ItemSheet";
import { itemOfPin } from "./HomeUpdates";
import { refusal } from "./RatingInput";
import { versionOf } from "./StoreCard";

export function Installed({ panels, board, snaps, again, onChange }: { panels: Panel[]; board: Board; snaps: Snapshots | null; again: number; onChange: () => void }) {
  const { t, api, toast, confirm } = useApp();
  const [pins, setPins] = useState<StorePin[]>([]);
  const [remap, setRemap] = useState<StorePin | null>(null);
  const [details, setDetails] = useState<StorePin | null>(null);
  const [adopt, setAdopt] = useState<{ item: StoreItem; mode: AdoptMode } | null>(null);
  useEffect(() => { api.storeInstalled?.().then(setPins, () => {}); }, [api, again]);
  if (!pins.length) return null;
  const remove = async (pin: StorePin) => {
    const title = pin.file.replace(/\.lumi\.json$/, "");
    if (!(await confirm({ title: t("store.remove_title", { title }), body: t("store.remove_body", { file: pin.file }), ok: t("store.item.remove"), cancel: t("common.cancel"), danger: true }))) return;
    try {
      const r = await api.storeRemove!(pin.file);
      toast(t("store.removed", { file: pin.file, n: r.panels.length }));
      onChange();
    } catch (e) {
      toast(t("common.error", { reason: refusal(t, e instanceof ApiError ? e.code : "unknown") }));
    }
  };
  const names = (ids: string[] = []) => ids.map((id) => panels.find((p) => p.panel_id === id)?.name ?? id).join(", ");
  return (
    <section class="my-shares" aria-label={t("installed.title")}>
      <h2 class="sect">{t("installed.title")}</h2>
      <ul class="plain">
        {pins.map((pin) => (
          <li class="share-row" data-installed={pin.file}>
            <div class="row wrap">
              <b>{pin.file}</b>
              <span class="chip info">{t("store.installed", { version: versionOf(pin) })}</span>
              {pin.share && <span class="chip">{t("shares.visibility.unlisted")}</span>}
              <span class="muted">{pin.panel_ids?.length ? t("installed.on", { panels: names(pin.panel_ids) }) : t("installed.nowhere")}</span>
            </div>
            <div class="row wrap">
              {pin.share && <button type="button" class="btn text" onClick={() => setDetails(pin)}>{t("installed.details")}</button>}
              {api.storeRemap && <button type="button" class="btn out" onClick={() => setRemap(pin)}>{t("store.item.remap")}</button>}
              {api.storeRemove && <button type="button" class="btn text danger" onClick={() => remove(pin)}>{t("store.item.remove")}</button>}
            </div>
          </li>
        ))}
      </ul>
      {details && <ItemSheet itemId={details.item} share={details.share} onClose={() => setDetails(null)} onAdopt={(item, mode) => { setDetails(null); setAdopt({ item, mode }); }} onRemoved={onChange} />}
      {adopt && <AdoptSheet item={adopt.item} mode={adopt.mode} panels={panels} snaps={snaps} board={board} onClose={() => setAdopt(null)} onDone={onChange} />}
      {remap && <AdoptSheet item={itemOfPin(remap)} mode="remap" panels={panels} snaps={snaps} board={board} onClose={() => setRemap(null)} onDone={onChange} />}
    </section>
  );
}
