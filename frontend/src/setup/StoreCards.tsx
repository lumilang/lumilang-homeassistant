/* The setup's cards from the person's own store (HA-30): read-only previews drawn by the pinned renderer,
 * the first nine fetched as they come into view. Without an address nothing shows; an unreachable store says so, and the
 * pinned cards above stay. A card shows its design on a panel as a screen file whose values stay empty, and
 * says which version it installed; the person's own entities for its values are a later step (HA-76). @req HA-30 @req HA-76 */
import { useEffect, useState } from "preact/hooks";
import { ApiError, type Board, type Panel, type StoreEntry, type StoreList } from "../api/types";
import { useApp } from "../context";
import { refusal } from "../store/RatingInput";
import { StoreOffline, StorePreview, versionOf } from "../store/StoreCard";
import type { Snapshots } from "./Snapshots";
import { useAskPictures } from "../ui/AskPictures";

/** Previews drawn at most; the rest are listed by name. */
export const SHOWN = 9;

export function StoreCards({ board, snaps }: { board: Board; snaps: Snapshots | null }) {
  const { t, api } = useApp();
  const [list, setList] = useState<StoreList | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [again, setAgain] = useState(0);
  useEffect(() => {
    let gone = false;
    (api.store?.() ?? Promise.resolve<StoreList>({ state: "off", items: [] }))
      .then((l) => { if (!gone) { setFailed(null); setList(l); } })
      // Home Assistant did not answer the page: that says nothing about the store.
      .catch((e) => !gone && setFailed(e?.message ?? String(e)));
    return () => { gone = true; };
  }, [api, again]);
  if (failed) return <div class="alert err" role="alert">{t("common.error", { reason: failed })}</div>;
  if (!list || list.state === "off") return null;
  return (
    <section aria-labelledby="df-setup-store">
      <h3 class="sect" id="df-setup-store">{t("store.title")}</h3>
      {list.state === "offline" && <StoreOffline reason={list.reason} />}
      {list.state === "ok" && !list.items.length && <p class="muted">{t("store.empty")}</p>}
      <div class="bgrid thumbs">
        {list.items.slice(0, SHOWN).map((e) => <StoreCard key={e.version} entry={e} board={board} snaps={snaps} installed={() => setAgain((n) => n + 1)} />)}
      </div>
      {list.items.length > SHOWN && <p class="muted">{t("store.more", { n: list.items.length - SHOWN })}</p>}
    </section>
  );
}

/** The file stem an install reuses: the one the item already has, else its title (the integration makes it a safe name). */
const stem = (e: StoreEntry) => e.installed?.file.replace(/\.lumi\.json$/, "") ?? e.title;

function StoreCard({ entry, board, snaps, installed }: { entry: StoreEntry; board: Board; snaps: Snapshots | null; installed: () => void }) {
  const { t, api } = useApp();
  return (
    <div class="bcard" role="group" aria-label={entry.title} data-store={entry.id}>
      <StorePreview entry={entry} version={entry.version} board={board} snaps={snaps} />
      <h4>{entry.title}</h4>
      <span class="spec">{entry.summary}</span>
      {!!entry.boards.length && <span class="spec">{t("store.boards", { boards: entry.boards.join(", ") })}</span>}
      {entry.installed && <span class="chip info" style={{ justifySelf: "start" }}>{t("store.installed", { version: versionOf(entry.installed) })}</span>}
      {api.storeInstall && <ShowOnPanel entry={entry} done={installed} />}
    </div>
  );
}

/** "Show on panel…": a panel chooser, then the install; its outcome or the reason it failed stays on the card. */
function ShowOnPanel({ entry, done }: { entry: StoreEntry; done: () => void }) {
  const { t, api } = useApp();
  const [panels, setPanels] = useState<Panel[] | null>(null);
  const [open, setOpen] = useState(false);
  const [panel, setPanel] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ bad: boolean; text: string } | null>(null);
  const choose = () => {
    setOpen(true);
    api.listPanels().then((p) => { setPanels(p); setPanel((cur) => cur || p[0]?.panel_id || ""); }).catch(() => setPanels([]));
  };
  const { ask, question } = useAskPictures();
  const go = async () => {
    setBusy(true);
    setNote(null);
    try {
      const r = await ask((pictures) => api.storeInstall!({ item: entry.id, version: entry.version, panelId: panel, name: stem(entry), pictures }));
      if (!r) return;
      const name = panels?.find((p) => p.panel_id === panel)?.name ?? panel;
      setNote(r.shown ? { bad: false, text: t("store.done", { panel: name, file: r.file ?? r.name ?? "" }) } : { bad: true, text: t("store.saved", { file: r.file ?? r.name ?? "", problem: r.problem ?? "" }) });
      setOpen(false);
      done();
    } catch (e) {
      setNote({ bad: true, text: t("store.err", { reason: refusal(t, e instanceof ApiError ? e.code : "unknown") }) });
    } finally { setBusy(false); }
  };
  return (
    <div class="store-install">
      {question}
      {!open && <button type="button" class="btn" onClick={choose}>{t("store.show")}</button>}
      {open && (
        <div role="group" aria-label={t("store.show")}>
          {panels && !panels.length && <p class="muted">{t("store.show.none")}</p>}
          {!!panels?.length && (
            <label>{t("store.show.panel")}{" "}
              <select value={panel} onChange={(e) => setPanel((e.currentTarget as HTMLSelectElement).value)}>
                {panels.map((p) => <option key={p.panel_id} value={p.panel_id}>{p.name}</option>)}
              </select>
            </label>
          )}
          <p class="muted">{t("store.values_empty")}</p>
          <button type="button" class="btn" disabled={busy || !panel} onClick={go}>{t("store.show.go")}</button>{" "}
          <button type="button" class="btn text" onClick={() => setOpen(false)}>{t("store.show.cancel")}</button>
        </div>
      )}
      {note && (note.bad ? <div class="alert warn" role="status">{note.text}</div> : <p class="muted" role="status">{note.text}</p>)}
    </div>
  );
}
