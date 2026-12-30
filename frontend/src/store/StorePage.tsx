/* The store page (/store, HA-30): search, tags, board, sort by rating, installs or newest, "only what I can bind", a
 * page of cards at a time. A card opens the item sheet (versions, ratings, your rating, Use on a display); an
 * "Update available" chip opens the adopt sheet in update mode, never applying anything itself. A share link opens an
 * unlisted design for the adopt sheet; My shares lists what this account shared. @req HA-30 @req HA-76 */
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { Board, Counting, Panel, StoreItem, StorePage as Page, StorePicks, StoreSort } from "../api/types";
import { useApp } from "../context";
import { boardById, productBoards } from "../model/boards";
import { boardSizes, glassFor } from "./glass";
import { SignInButton } from "../editor/SignIn";
import { Icon } from "../ui/Icon";
import { AdoptSheet, type AdoptMode } from "./AdoptSheet";
import { ItemSheet } from "./ItemSheet";
import { Installed } from "./Installed";
import { MyShares, OpenShare, pasted } from "./MyShares";
import { StoreCard, StoreOffline } from "./StoreCard";

/** ms after the last key before the search is asked. */
export const DEBOUNCE_MS = 300;

export function StorePage() {
  const { t, api, boards, hass } = useApp();
  const [q, setQ] = useState("");
  const [typed, setTyped] = useState("");
  const [tag, setTag] = useState("");
  const [board, setBoard] = useState("");
  const [sort, setSort] = useState<StoreSort>("rating");
  const [bindable, setBindable] = useState(false);
  const [page, setPage] = useState<Page | null>(null);
  const [more, setMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [panels, setPanels] = useState<Panel[]>([]);
  const [open, setOpen] = useState<{ id: string; share?: string } | null>(null);
  const [adopt, setAdopt] = useState<{ item: StoreItem; mode: AdoptMode } | null>(null);
  const [opening, setOpening] = useState<string | null>(null);
  const [again, setAgain] = useState(0);
  const [lapsed, setLapsed] = useState(false);
  const [address, setAddress] = useState("");
  const tags = useRef<Set<string>>(new Set());

  useEffect(() => { api.listPanels().then(setPanels).catch(() => {}); }, [api]);
  useEffect(() => {
    const id = setTimeout(() => setQ(typed.trim()), DEBOUNCE_MS);
    return () => clearTimeout(id);
  }, [typed]);
  const query = { q: q || undefined, tag: tag || undefined, board: board || undefined, sort, bindable_only: bindable || undefined };
  useEffect(() => {
    let gone = false;
    setError(null);
    api.storeList!(query).then((p) => {
      if (gone) return;
      p.items.forEach((i) => i.tags.forEach((x) => tags.current.add(x)));
      setPage(p);
    }).catch((e) => !gone && setError(e?.message ?? String(e)));
    return () => { gone = true; };
  }, [api, q, tag, board, sort, bindable, again]);
  const off = page?.state === "off";
  // Our pick and the starters stand on top of the page as it opens, not over what a search or a filter asked for.
  const lang = (hass.locale?.language ?? hass.language ?? "en").startsWith("de") ? "de" : "en";
  const [picks, setPicks] = useState<StorePicks | null>(null);
  const [counting, setCounting] = useState<Counting | null>(null);
  useEffect(() => {
    let gone = false;
    api.storePicks?.(lang).then((p) => !gone && setPicks(p)).catch(() => {});
    return () => { gone = true; };
  }, [api, lang, again]);
  useEffect(() => {
    let gone = false;
    api.storeCounting?.().then((c) => !gone && setCounting(c)).catch(() => {});
    return () => { gone = true; };
  }, [api, again]);
  const plain = !q && !tag && !board && !bindable;
  const count = async (on: boolean) => {
    try { setCounting(await api.storeCounting!({ on })); } catch (e: any) { setError(e?.message ?? String(e)); }
  };
  // A signed-out account also leaves no store, and Home Assistant refuses to link a second one.
  useEffect(() => { if (off) api.account?.().then((a) => setLapsed(a?.state === "signed_out")).catch(() => {}); }, [api, off]);
  const loadMore = async () => {
    if (!page?.next) return;
    setMore(true);
    try {
      const p = await api.storeList!({ ...query, cursor: page.next });
      p.items.forEach((i) => i.tags.forEach((x) => tags.current.add(x)));
      setPage({ ...p, items: [...page.items, ...p.items] });
    } catch (e: any) { setError(e?.message ?? String(e)); } finally { setMore(false); }
  };

  const panelBoards = useMemo(() => [...new Set(panels.map((p) => p.board).filter(Boolean))].map((id) => boardById(boards, id)), [panels, boards]);
  // Each design is drawn on a glass it was made for, or all of them on the one picked under "Preview on".
  const [shownOn, setShownOn] = useState("");
  const previewChoices = [...new Map([...panelBoards, ...productBoards(boards), ...boards].map((b) => [b.id, b])).values()];
  const glass = (item: Pick<StoreItem, "boards" | "tags">): Board => (shownOn ? boardById(boards, shownOn) : glassFor(item, boards, panelBoards));
  const boardChoices = useMemo(() => boardSizes(boards, panelBoards, page?.items ?? []), [boards, panelBoards, page]);

  // No address and no linked account: one button reads LumiLang's store, or another address typed right here. The
  // store is asked nothing before that press.
  if (off) {
    const use = async (url?: string) => {
      setError(null);
      try { await api.storeUse!(url); setPage(null); setAgain((n) => n + 1); } catch (e: any) { setError(e?.message ?? String(e)); }
    };
    return (
      <div class="pad store-off">
        <p>{t("store.off")}</p>
        {api.storeUse && <button class="btn" onClick={() => use()}><Icon name="cart-outline" />{t("store.use_lumilang")}</button>}
        {api.storeUse && (
          <details>
            <summary>{t("store.use_other")}</summary>
            <form class="store-address" onSubmit={(e) => { e.preventDefault(); if (address.trim()) use(address.trim()); }}>
              <label for="df-store-address">{t("store.address")}</label>
              <input id="df-store-address" type="url" value={address} onInput={(e) => setAddress((e.currentTarget as HTMLInputElement).value)} />
              <button class="btn text" type="submit" disabled={!address.trim()}>{t("store.use")}</button>
            </form>
          </details>
        )}
        {lapsed && <><p class="muted">{t("store.off.lapsed")}</p><SignInButton label={t("link.sign_in_again")} onDone={() => setAgain((n) => n + 1)} /></>}
        {error && <div class="alert err" role="alert"><Icon name="alert-circle-outline" /><span>{error}</span></div>}
      </div>
    );
  }
  const card = (i: StoreItem) => (
    <StoreCard key={i.id} item={i} board={glass(i)} panelBoards={panelBoards} onOpen={() => setOpen({ id: i.id })} onUpdate={() => setAdopt({ item: i, mode: "update" })}
      onMake={api.storeMake ? () => setAdopt({ item: i, mode: "make" }) : undefined} />
  );
  return (
    <div class="pad store-page">
      <div class="store-controls">
        <label class="search grow">
          <Icon name="magnify" />
          <input type="search" aria-label={t("store.search")} placeholder={t("store.search")} value={typed} onInput={(e) => setTyped((e.currentTarget as HTMLInputElement).value)} />
        </label>
        <label class="fld inline">
          <span class="lbl">{t("store.board")}</span>
          <select aria-label={t("store.board")} value={board} onChange={(e) => setBoard((e.currentTarget as HTMLSelectElement).value)}>
            <option value="">{t("store.board.any")}</option>
            {boardChoices.map((b) => <option value={b.value}>{b.label}</option>)}
          </select>
        </label>
        <label class="fld inline">
          <span class="lbl">{t("store.preview_on")}</span>
          <select aria-label={t("store.preview_on")} value={shownOn} onChange={(e) => setShownOn((e.currentTarget as HTMLSelectElement).value)}>
            <option value="">{t("store.preview_on.own")}</option>
            {previewChoices.map((b) => <option value={b.id}>{b.name}</option>)}
          </select>
        </label>
        <div class="seg" role="group" aria-label={t("store.sort")}>
          {(["rating", "installs", "new"] as const).map((s) => (
            <button type="button" aria-pressed={sort === s} onClick={() => setSort(s)}>{t(`store.sort.${s}`)}</button>
          ))}
        </div>
        <label class="chk"><input type="checkbox" checked={bindable} onChange={(e) => setBindable((e.currentTarget as HTMLInputElement).checked)} />{t("store.bindable_only")}</label>
        {api.storeOpenShare && <button type="button" class="btn text" onClick={async () => setOpening((await pasted()) ?? "")}><Icon name="link-variant" />{t("share.paste")}</button>}
      </div>
      {tags.current.size > 0 && (
        <div class="row wrap store-tags" role="group" aria-label={t("store.tags")}>
          <button type="button" class={`chip chipbtn${!tag ? " info" : ""}`} aria-pressed={!tag} onClick={() => setTag("")}>{t("store.tag.all")}</button>
          {[...tags.current].sort().map((x) => (
            <button type="button" class={`chip chipbtn${tag === x ? " info" : ""}`} aria-pressed={tag === x} onClick={() => setTag(tag === x ? "" : x)}>{x}</button>
          ))}
        </div>
      )}
      {error && <div class="alert err" role="alert"><Icon name="alert-circle-outline" /><span>{t("common.error", { reason: error })}</span></div>}
      {page?.state === "offline" && <StoreOffline reason={page.reason} />}
      {!page && !error && <p class="muted" aria-busy="true">{t("store.loading")}</p>}
      {page?.state === "ok" && !page.items.length && <p class="muted">{t("store.none_found")}</p>}
      {plain && picks?.pick && (
        <section aria-label={t(picks.current ? "picks.week" : "picks.ours")}>
          <h2 class="sect">{t(picks.current ? "picks.week" : "picks.ours")}</h2>
          <div class="bgrid thumbs store-picks">{card(picks.pick)}</div>
        </section>
      )}
      {plain && !!picks?.starters.length && (
        <section aria-label={t("picks.starters")}>
          <h2 class="sect">{t("picks.starters")}</h2>
          <div class="bgrid thumbs store-starters">{picks.starters.map(card)}</div>
          {!!page?.items.length && <h2 class="sect">{t("picks.all")}</h2>}
        </section>
      )}
      <div class="bgrid thumbs store-grid">{page?.items.map(card)}</div>
      {page?.next && <button type="button" class="btn out" disabled={more} onClick={loadMore}>{t("store.load_more")}</button>}
      <Installed panels={panels} board={glass({ boards: [], tags: [] })} again={again} onChange={() => setAgain((n) => n + 1)} />
      {api.storeShares && <MyShares />}
      {counting?.available && !picks?.absent && <label class="chk store-counting"><input type="checkbox" checked={counting.on} onChange={(e) => count((e.currentTarget as HTMLInputElement).checked)} />{t("store.counting")}</label>}
      {open && <ItemSheet glass={glass} itemId={open.id} share={open.share} onClose={() => setOpen(null)} onAdopt={(item, mode) => { setOpen(null); setAdopt({ item, mode }); }} onRemoved={() => setAgain((n) => n + 1)} />}
      {opening !== null && <OpenShare start={opening} onClose={() => setOpening(null)} onOpen={(item) => { setOpening(null); setOpen({ id: item.id, share: item.share }); }} />}
      {adopt && <AdoptSheet item={adopt.item} mode={adopt.mode} panels={panels} board={glass(adopt.item)} onClose={() => setAdopt(null)} onDone={() => setAgain((n) => n + 1)} />}
    </div>
  );
}
