/* Your 1–5 rating of a store design (PLAN §3.3): five radio stars (arrow keys move, as a radio group does), an optional
 * comment, Save and Delete. The store says why it refuses (no account, not used yet, your own design); this says it. */
import { useState } from "preact/hooks";
import { ApiError, type MyRating } from "../api/types";
import { useApp } from "../context";
import { STRINGS, type Key } from "../i18n";

export const COMMENT_MAX = 1000;

/** The sentence for a refusal's code: rate.* where the sheet has one, else store.err.*, else that none was given. */
export function refusal(t: ReturnType<typeof useApp>["t"], code: string): string {
  const own: Record<string, Key> = { no_account: "rate.needs_account", "store-rating-needs-use": "rate.needs_use", "store-rating-own-item": "rate.own_item" };
  if (own[code]) return t(own[code]);
  const key = `store.err.${code}`;
  // Home Assistant's own `unknown_error`, a dropped socket, a code newer than this build: the person reads a
  // sentence and the code stays for a report, because a bare token tells them nothing.
  return key in STRINGS.en ? t(key as Key) : t("store.refusal.unknown", { code });
}

export function RatingInput({ item, mine, account, onChange }: { item: string; mine: MyRating | null; account: boolean; onChange: (r: MyRating | null) => void }) {
  const { t, api } = useApp();
  const [stars, setStars] = useState(mine?.stars ?? 0);
  const [comment, setComment] = useState(mine?.comment ?? "");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ bad: boolean; text: string } | null>(null);
  if (!account) return <p class="muted" role="note">{t("rate.needs_account")}</p>;
  const run = async (f: () => Promise<MyRating | null>) => {
    setBusy(true);
    setNote(null);
    try {
      const r = await f();
      onChange(r);
      setNote({ bad: false, text: t("rate.saved") });
    } catch (e) {
      setNote({ bad: true, text: refusal(t, e instanceof ApiError ? e.code : "unknown") });
    } finally { setBusy(false); }
  };
  const key = (e: KeyboardEvent) => {
    const by = e.key === "ArrowRight" || e.key === "ArrowUp" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowDown" ? -1 : 0;
    if (!by) return;
    e.preventDefault();
    const n = Math.min(5, Math.max(1, (stars || 0) + by));
    setStars(n);
    ((e.currentTarget as HTMLElement).querySelector(`[data-n="${n}"]`) as HTMLElement | null)?.focus();
  };
  return (
    <div class="rate">
      <div class="rate-stars" role="radiogroup" aria-label={t("rate.title")} onKeyDown={key}>
        {[1, 2, 3, 4, 5].map((n) => (
          <button type="button" role="radio" data-n={n} aria-checked={stars === n} aria-label={t("rate.stars", { n: String(n) })}
            tabIndex={stars ? (stars === n ? 0 : -1) : n === 1 ? 0 : -1} class={n <= stars ? "on" : ""} onClick={() => setStars(n)}>★</button>
        ))}
      </div>
      <label class="fld">
        <span class="lbl">{t("rate.comment")}</span>
        <textarea class="inp" rows={3} maxLength={COMMENT_MAX} value={comment} onInput={(e) => setComment((e.currentTarget as HTMLTextAreaElement).value)} />
      </label>
      <div class="row">
        <button type="button" class="btn" disabled={busy || !stars} onClick={() => run(() => api.storeRate!({ item, stars, comment: comment.trim() || undefined }))}>{t("rate.save")}</button>
        {mine && <button type="button" class="btn danger" disabled={busy} onClick={() => run(async () => { await api.storeUnrate!(item); setStars(0); setComment(""); return null; })}>{t("rate.delete")}</button>}
      </div>
      {note && (note.bad ? <div class="alert warn" role="status">{note.text}</div> : <p class="muted" role="status">{note.text}</p>)}
    </div>
  );
}
