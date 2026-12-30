/* What this account shared (CLD-66, HA-30): each design, who can see it, its share link with Copy, an approval still
 * waiting on the store website, and Make private (the link stops opening it). Without a linked account it says so.
 * OpenShare takes a link someone sent and opens that design for the adopt sheet. */
import { useEffect, useState } from "preact/hooks";
import { ApiError, type StoreItem, type StoreShare } from "../api/types";
import { useApp } from "../context";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { Credit, OnPanels } from "./Credit";
import { refusal } from "./RatingInput";

export function MyShares() {
  const { t, api, toast, confirm } = useApp();
  const [list, setList] = useState<{ items: StoreShare[]; more: boolean } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [again, setAgain] = useState(0);
  useEffect(() => {
    let gone = false;
    api.storeShares!().then((x) => !gone && setList(x)).catch((e) => !gone && setError(e instanceof ApiError ? e.code : String(e?.message ?? e)));
    return () => { gone = true; };
  }, [api, again]);
  const copy = async (url: string) => {
    try { await navigator.clipboard.writeText(url); toast(t("shares.copied")); } catch { /* the link stays selectable beside the button */ }
  };
  const unlist = async (s: StoreShare) => {
    if (!(await confirm({ title: t("shares.unlist"), body: t("shares.unlist_body", { title: s.title }), ok: t("shares.unlist"), cancel: t("common.cancel") }))) return;
    try {
      await api.storeUnlist!(s.id);
      toast(t("shares.unlisted", { title: s.title }));
      setAgain((n) => n + 1);
    } catch (e) {
      toast(t("common.error", { reason: refusal(t, e instanceof ApiError ? e.code : "unknown") }));
    }
  };
  return (
    <section class="my-shares" aria-label={t("shares.title")}>
      <h2 class="sect">{t("shares.title")}</h2>
      {error === "no_account" && <p class="muted">{t("shares.needs_account")}</p>}
      {error && error !== "no_account" && <div class="alert err" role="alert">{t("common.error", { reason: refusal(t, error) })}</div>}
      {list && !list.items.length && <p class="muted">{t("shares.none")}</p>}
      <ul class="plain">
        {list?.items.map((s) => (
          <li class="share-row" data-share={s.id}>
            <div class="row wrap">
              <b>{s.title}</b>
              <span class="chip">{t(`shares.visibility.${s.visibility}`)}</span>
              <span class="muted">{t("shares.versions", { n: s.versions })}</span>
            </div>
            {(s.based_on || !!s.on_panels) && <div class="row wrap"><Credit of={s.based_on} /><OnPanels n={s.on_panels} /></div>}
            {!!s.made_count && s.made_url && <a class="btn text" href={s.made_url} target="_blank" rel="noopener noreferrer"><Icon name="open-in-new" />{t("shares.photos", { n: s.made_count })}</a>}
            {s.share_url && (
              <div class="row wrap">
                <input class="inp grow" readOnly aria-label={t("shares.link")} value={s.share_url} onFocus={(e) => (e.currentTarget as HTMLInputElement).select()} />
                <button type="button" class="btn out" onClick={() => copy(s.share_url!)}><Icon name="content-copy" />{t("shares.copy_link")}</button>
              </div>
            )}
            {s.submission && (
              <div class="row wrap">
                <span class="muted">{t("shares.pending", { target: t(`shares.visibility.${s.submission.target}`) })}</span>
                <a class="btn text" href={s.submission.approve_url} target="_blank" rel="noopener noreferrer"><Icon name="open-in-new" />{t("shares.approve")}</a>
              </div>
            )}
            {s.visibility !== "private" && api.storeUnlist && <button type="button" class="btn text" onClick={() => unlist(s)}>{t("shares.unlist")}</button>}
          </li>
        ))}
      </ul>
      {list?.more && <p class="muted">{t("shares.more", { n: list.items.length })}</p>}
    </section>
  );
}

/** The link the person copied, read in the press; null where the browser does not hand it out (a page over http). */
export async function pasted(): Promise<string | null> {
  try { return (await navigator.clipboard.readText()).trim() || null; } catch { return null; }
}

export function OpenShare({ onClose, onOpen, start }: { start?: string; onClose: () => void; onOpen: (item: StoreItem) => void }) {
  const { t, api } = useApp();
  const [url, setUrl] = useState(start ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const open = async () => {
    setBusy(true);
    setError(null);
    try { onOpen(await api.storeOpenShare!(url.trim())); } catch (e) {
      setError(e instanceof ApiError && e.code === "stopped" ? t("share.stopped") : t("common.error", { reason: refusal(t, e instanceof ApiError ? e.code : "unknown") }));
    } finally { setBusy(false); }
  };
  useEffect(() => { if (start) void open(); }, []); // read from the clipboard: nothing left to press
  return (
    <Dialog title={t("share.open_title")} onClose={onClose} footer={<>
      <button class="btn text" onClick={onClose}>{t("common.cancel")}</button>
      <button class="btn" disabled={busy || !url.trim()} onClick={open}>{t("share.open_go")}</button>
    </>}>
      <label class="fld"><span class="lbl">{t("share.open_field")}</span>
        <input value={url} maxLength={400} onInput={(e) => setUrl((e.currentTarget as HTMLInputElement).value)}
          onKeyDown={(e) => { if (e.key === "Enter" && url.trim()) open(); }} />
      </label>
      <p class="muted">{t("share.open_help")}</p>
      {error && <div class="alert err" role="alert">{error}</div>}
    </Dialog>
  );
}
