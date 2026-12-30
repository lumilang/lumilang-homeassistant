/* One store design (HA-30): what it is, its versions with what changed, its licence, its ratings and yours, and
 * "Use on a display" (the adopt sheet); once installed, re-map its entities or remove it from this home (HA-76). */
import { useEffect, useState } from "preact/hooks";
import { ApiError, type Board, type StoreItem, type StoreItemDetail } from "../api/types";
import type { AdoptMode } from "./AdoptSheet";
import { useApp } from "../context";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { Credit, OnPanels } from "./Credit";
import { RatingInput, refusal } from "./RatingInput";
import { Markdown } from "./Markdown";
import { StorePreview, versionOf } from "./StoreCard";
import { WorksWith } from "./WorksWith";

export function ItemSheet({ itemId, onClose, onAdopt, onRemoved, share, glass }: { itemId: string; share?: string; glass: (item: StoreItem) => Board; onClose: () => void; onAdopt: (item: StoreItem, mode: AdoptMode) => void; onRemoved?: () => void }) {
  const { t, api, confirm, toast } = useApp();
  const [d, setD] = useState<StoreItemDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [again, setAgain] = useState(0);
  useEffect(() => {
    let gone = false;
    api.storeItem!(itemId, share).then((x) => !gone && setD(x)).catch((e) => !gone && setError(e instanceof ApiError ? refusal(t, e.code) : String(e?.message ?? e)));
    return () => { gone = true; };
  }, [api, itemId, share, again]);
  const item = d?.item;
  // Its picture shows what its author shared it with; without those values, the design alone.
  const [sample, setSample] = useState<{ version: string; state?: Record<string, unknown> } | null>(null);
  useEffect(() => {
    if (!item) return;
    let gone = false;
    const { version } = item;
    (api.storePorts?.(version) ?? Promise.reject(new Error())).then((p) => !gone && setSample({ version, state: p.sample }), () => !gone && setSample({ version }));
    return () => { gone = true; };
  }, [api, item?.version]);
  const sum = d?.ratings?.summary;
  const remove = async () => {
    const file = item!.installed!.file;
    if (!(await confirm({ title: t("store.remove_title", { title: item!.title }), body: t("store.remove_body", { file }), ok: t("store.item.remove"), cancel: t("common.cancel"), danger: true }))) return;
    try {
      const r = await api.storeRemove!(file);
      toast(t("store.removed", { file, n: r.panels.length }));
      onRemoved?.();
      setAgain((n) => n + 1);
    } catch (e) {
      toast(t("common.error", { reason: refusal(t, e instanceof ApiError ? e.code : "unknown") }));
    }
  };
  return (
    <Dialog title={item?.title ?? t("common.loading")} onClose={onClose} wide footer={item && <>
      <button class="btn text" onClick={onClose}>{t("common.close")}</button>
      {item.installed && api.storeRemove && <button class="btn text danger" onClick={remove}>{t("store.item.remove")}</button>}
      {item.installed && api.storeRemap && <button class="btn out" onClick={() => onAdopt(item, "remap")}>{t("store.item.remap")}</button>}
      {item.update && <button class="btn out" onClick={() => onAdopt(item, "update")}>{t("store.item.update")}</button>}
      {api.storeMake && <button class="btn out" onClick={() => onAdopt(item, "make")}>{t("store.item.make")}</button>}
      <button class="btn" onClick={() => onAdopt(item, "adopt")}>{t("store.item.use")}</button>
    </>}>
      {error && <div class="alert err" role="alert">{t("common.error", { reason: error })}</div>}
      {!item && !error && <p class="muted" aria-busy="true">{t("common.loading")}</p>}
      {item && (
        <div class="store-item">
          <div class="store-shot">{sample && ((board) => <StorePreview entry={item} version={sample.version} board={board} state={sample.state} px={Math.min(1, 300 / board.w)} />)(glass(item))}</div>
          {item.description ? <Markdown text={item.description} /> : <p>{item.summary}</p>}
          <p class="muted">
            {item.author && t("store.by", { author: item.author })}
            {item.forked_from && <> · {t("store.item.forked_from", { title: item.forked_from.title })}</>}
          </p>
          {(item.based_on || !!item.on_panels) && <p class="row wrap"><Credit of={item.based_on} /><OnPanels n={item.on_panels} /></p>}
          {item.made_url && (item.installed || item.used_here) && <p><a class="btn out" href={item.made_url} target="_blank" rel="noopener noreferrer"><Icon name="open-in-new" />{t("store.add_photo")}</a></p>}
          <WorksWith list={item.works_with ?? []} />
          {item.ports.length > 0 && (
            <>
              <h3 class="sect">{t("store.item.ports")}</h3>
              <ul class="plain store-ports">
                {item.ports.map((p) => (
                  <li data-port={p.name}>
                    <b>{p.name.replace(/_/g, " ")}</b> <span class="muted">{p.direction === "out" ? t("store.item.port_out") : p.domain === "*" ? t("store.item.port_any") : p.domain}{p.device_class ? ` · ${p.device_class}` : ""}</span>
                    {p.required && <span class="chip">{t("adopt.port.required")}</span>}
                  </li>
                ))}
              </ul>
            </>
          )}
          <h3 class="sect">{t("store.item.versions")}</h3>
          <ul class="plain store-versions">
            {item.versions.map((v) => (
              <li>
                <b>{versionOf(v)}</b>{v.created_at && <span class="muted"> · {v.created_at.slice(0, 10)}</span>}
                {v.license && <span class="muted"> · {t("store.item.licence", { licence: v.license })}</span>}
                {v.changelog && <div class="muted">{t("store.item.changelog")}: {v.changelog}</div>}
              </li>
            ))}
          </ul>
          <h3 class="sect">{t("store.item.ratings")}{sum?.count ? <span class="chip">{t("store.rating", { avg: (sum.avg ?? 0).toFixed(1), count: sum.count })}</span> : null}</h3>
          {sum && sum.count > 0 && (
            <div class="store-hist" aria-hidden="true">
              {[5, 4, 3, 2, 1].map((s) => (
                <div class="row"><span>{s}★</span><span class="bar"><i style={{ width: `${(100 * (sum.hist[s - 1] ?? 0)) / sum.count}%` }} /></span><span class="muted">{sum.hist[s - 1] ?? 0}</span></div>
              ))}
            </div>
          )}
          {!sum?.count && <p class="muted">{t("store.rating.none")}</p>}
          <ul class="plain store-ratings">
            {d!.ratings?.ratings.map((r) => (
              <li key={r.id ?? `${r.author}-${r.updated_at}`}>
                <span aria-label={t("rate.stars", { n: String(r.stars) })}>{"★".repeat(r.stars)}{"☆".repeat(5 - r.stars)}</span>{" "}
                <b>{r.author ?? t("store.anonymous")}</b> <span class="muted">{r.updated_at.slice(0, 10)}</span>
                {r.comment && <div>{r.comment}</div>}
              </li>
            ))}
          </ul>
          {api.storeRate && share && !item.installed && <p class="muted" role="note">{t("rate.install_first")}</p>}
          {api.storeRate && (!share || item.installed) && (
            <section aria-label={t("rate.title")}>
              <h3 class="sect">{t("rate.title")}</h3>
              <RatingInput item={item.id} mine={d!.mine} account={d!.account} onChange={() => setAgain((n) => n + 1)} />
            </section>
          )}
        </div>
      )}
    </Dialog>
  );
}
