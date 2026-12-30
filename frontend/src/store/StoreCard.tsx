/* A store design's card (HA-30): its preview drawn by the pinned renderer, title, author, rating, installs, whether it
 * fits this home's panels, the ports it needs and what is installed. The setup's cards draw with the same preview. */
import { useRef } from "preact/hooks";
import { ApiError, type Board, type StoreEntry, type StoreItem } from "../api/types";
import { useApp } from "../context";
import { thumbScale } from "../editor/Glass";
import { GlassShot, useInView, useShot } from "../setup/draw";
import type { Snapshots } from "../setup/Snapshots";
import { Credit, OnPanels } from "./Credit";
import { refusal } from "./RatingInput";

export const versionOf = (p: { label?: string; seq?: number }) => p.label || `v${p.seq ?? 0}`;

/** A version's document on `board`'s glass, drawn once in view; `state`: the values it shows (none: the version's samples). A design
 * the integration would not give says why here, so an unreadable or withdrawn one is never a blank panel. */
export function StorePreview({ entry, version, board, snaps, state, px }: { entry: Pick<StoreEntry, "title">; version: string; board: Board; snaps?: Snapshots | null; state?: Record<string, unknown>; px?: number }) {
  const { t, api } = useApp();
  const ref = useRef<HTMLDivElement>(null);
  const visible = useInView(ref);
  const key = `${board.id}:${state ? `${version}:${JSON.stringify(state)}` : version}`;
  const drawn = useShot(snaps ?? null, key, async () => {
    const got = await api.storeDocument!(version);
    return { screen: { document: got.document, state: state ?? got.state ?? {}, page: 0 }, crop: "glass" };
  }, visible, snaps === undefined ? { api, board } : undefined);
  return (
    <>
      <div class="gl" ref={ref}><GlassShot board={board} px={px ?? thumbScale(board)} drawn={drawn} label={entry.title} /></div>
      {drawn.error instanceof ApiError && <span class="alert warn" role="status">{t("store.preview_failed", { reason: refusal(t, drawn.error.code) })}</span>}
    </>
  );
}

/** Why the store's own designs are missing: it did not answer, or it answered something the integration cannot use. */
export function StoreOffline({ reason }: { reason?: string }) {
  const { t } = useApp();
  if (reason && reason !== "unreachable") {
    return <div class="alert warn" role="status">{t("store.offline.reason", { reason: refusal(t, reason) })}</div>;
  }
  return <div class="alert warn" role="status"><b>{t("store.offline")}</b> {t("store.offline.body")}</div>;
}

/** Whether the item suits one of `boards` (an item naming none suits any). */
export const fits = (item: Pick<StoreEntry, "boards">, boards: Board[]) =>
  !item.boards.length || boards.some((b) => item.boards.includes(b.id) || item.boards.includes(`${b.w}x${b.h}`));

/** "weather", "2 × sensor": the ports an item needs, as chips. */
export function portChips(item: Pick<StoreItem, "ports">): string[] {
  const n = new Map<string, number>();
  for (const p of item.ports.filter((x) => x.required)) n.set(p.domain, (n.get(p.domain) ?? 0) + 1);
  return [...n].map(([d, c]) => (c > 1 ? `${c} × ${d}` : d));
}

export function StoreCard({ item, board, panelBoards, onOpen, onUpdate, onMake }: { item: StoreItem; board: Board; panelBoards: Board[]; onOpen: () => void; onUpdate: () => void; onMake?: () => void }) {
  const { t } = useApp();
  const ok = fits(item, panelBoards);
  return (
    <div class="bcard store-card" role="group" aria-label={item.title} data-store={item.id}>
      <button type="button" class="plainbtn" onClick={onOpen} aria-label={t("store.open_item", { title: item.title })}>
        {/* Another board is another drawing: the last one is not shown in its bezel. */}
        <StorePreview key={board.id} entry={item} version={item.version} board={board} />
      </button>
      <h4>{item.title}</h4>
      <span class="spec">{item.summary}</span>
      <span class="spec">
        {item.author && t("store.by", { author: item.author })}
        {item.official && <> <span class="chip info">{t("store.official")}</span></>}
      </span>
      {(item.based_on || !!item.on_panels) && <span class="spec"><Credit of={item.based_on} /> <OnPanels n={item.on_panels} /></span>}
      <span class="row store-stats">
        <span class="store-stars" aria-label={item.rating?.count ? t("rate.stars", { n: String(item.rating.avg ?? 0) }) : undefined}>
          {item.rating?.count ? t("store.rating", { avg: (item.rating.avg ?? 0).toFixed(1), count: item.rating.count }) : t("store.rating.none")}
        </span>
        <span class="muted">· {t("store.installs", { n: item.installs })}</span>
      </span>
      <span class="row wrap">
        {!!panelBoards.length && <span class={`chip ${ok ? "ok" : ""}`}>{t(ok ? "store.fits" : "store.fits_not")}</span>}
        {portChips(item).map((c) => <span class="chip">{c}</span>)}
      </span>
      {!!item.missing_domains.length && <span class="chip warn" style={{ justifySelf: "start" }}>{t("store.missing_domains", { list: item.missing_domains.join(", ") })}</span>}
      {item.update ? (
        <button type="button" class="chip info chipbtn" style={{ justifySelf: "start" }} onClick={onUpdate}>{t("store.update_available", { label: versionOf(item.update) })}</button>
      ) : item.installed ? <span class="chip info" style={{ justifySelf: "start" }}>{t("store.installed", { version: versionOf(item.installed) })}</span> : null}
      <span class="row wrap">
        {onMake && <button type="button" class="btn out" onClick={onMake}>{t("store.item.make")}</button>}
        <button type="button" class="btn text" onClick={onOpen}>{t("store.open")}</button>
      </span>
    </div>
  );
}
