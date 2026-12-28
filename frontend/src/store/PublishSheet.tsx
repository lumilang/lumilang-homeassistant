/* Share a version an assistant drew (CLD-66, HA-30): every entity it reads becomes a port with a neutral name, the
 * person sees exactly what leaves Home Assistant, and a leak (an entity id, a name of this home) blocks Share with its
 * path. Home Assistant saves a private draft; a link or a public listing waits for the person's approval on the store
 * website, which this sheet links to and never does itself. When the store's checks refuse a link or listing, the
 * draft is still saved and the sheet lists each failed check in the store's words. Without a linked account it says
 * so (no silent hiding). */
import { useEffect, useState, useMemo } from "preact/hooks";
import type { Board } from "../api/types";
import { ApiError, type Account, type PublishPort, type PublishPreview, type PublishResult, type PublishTarget } from "../api/types";
import { useApp } from "../context";
import { thumbScale } from "../editor/Glass";
import { GlassShot, useShot } from "../setup/draw";
import { snapshotsFor } from "../setup/Snapshots";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { Texts } from "./Texts";
import { refusal } from "./RatingInput";

export const MAX_TAGS = 12;
const LICENCES = ["CC-BY-4.0", "CC-BY-SA-4.0", "CC0-1.0", "MIT"];

export function PublishSheet({ entryId, board, title: start, onClose, onLink }: { entryId: string; board?: Board; title?: string; onClose: () => void; onLink?: () => void }) {
  const { t, api, boards } = useApp();
  const [account, setAccount] = useState<Account | null | undefined>(undefined);
  const [preview, setPreview] = useState<PublishPreview | null>(null);
  const [ports, setPorts] = useState<PublishPort[] | null>(null);
  const [said, setSaid] = useState<Record<string, string>>({});
  const [title, setTitle] = useState(start ?? "");
  const [summary, setSummary] = useState("");
  const [tags, setTags] = useState<string[]>([]);
  const [tag, setTag] = useState("");
  const [licence, setLicence] = useState(LICENCES[0]);
  const [changelog, setChangelog] = useState("");
  const [target, setTarget] = useState<PublishTarget>("private");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<PublishResult | null>(null);
  const [failed, setFailed] = useState<string | null>(null);

  useEffect(() => { (api.account?.() ?? Promise.resolve(null)).then(setAccount).catch(() => setAccount(null)); }, [api]);
  // What would leave HA, asked again whenever the person renames a port or changes a hint.
  useEffect(() => {
    let gone = false;
    const id = setTimeout(() => {
      api.assistPorts!(entryId, ports ?? undefined, Object.keys(said).length ? said : undefined).then((p) => {
        if (gone) return;
        setPreview(p);
        if (ports) return;
        setPorts(p.ports);
        // The title starts as the screen's own id, which leaves with it anyway; never one that is a name of this home.
        const id = (p.document as { id?: unknown } | null)?.id;
        if (typeof id === "string" && !p.leaks.some((l) => l.field === "id" && !l.node)) {
          const said = id.replace(/[._-]+/g, " ").trim().slice(0, 80);
          setTitle((now) => now || said.charAt(0).toUpperCase() + said.slice(1));
        }
      }).catch((e) => !gone && setFailed(e?.message ?? String(e)));
    }, ports ? 250 : 0);
    return () => { gone = true; clearTimeout(id); };
  }, [api, entryId, ports, said]);

  // The screen as it would leave, on the glass it was drawn for.
  const glass = board ?? boards[0];
  const snaps = useMemo(() => (glass ? snapshotsFor(api, glass) : null), [glass?.id]);
  const drawn = useShot(snaps, JSON.stringify([preview?.document ?? null, preview?.state ?? null]), async () => ({ screen: preview ? { document: preview.document as any, state: preview.state, page: 0 } : null, crop: "glass" }), !!preview);
  const edit = (i: number, change: Partial<PublishPort>) => setPorts((ps) => ps!.map((p, j) => (j === i ? { ...p, ...change } : p)));
  const addTag = () => {
    const x = tag.trim().toLowerCase();
    if (x && !tags.includes(x) && tags.length < MAX_TAGS) setTags([...tags, x]);
    setTag("");
  };
  const leaks = preview?.leaks ?? [];
  // The store's gate refuses a public listing with no summary (`metadata`); said here before Share, not after.
  const needsSummary = target === "public" && !summary.trim();
  const publish = async () => {
    setBusy(true);
    setFailed(null);
    try {
      setDone(await api.storePublish!({ entry_id: entryId, title: title.trim(), summary: summary.trim(), tags, license: licence, ...(changelog.trim() ? { changelog: changelog.trim() } : {}), ports: ports ?? [], ...(Object.keys(said).length ? { replacements: said } : {}), target }));
    } catch (e) {
      const code = e instanceof ApiError ? e.code : "unknown";
      setFailed(code === "leak" ? t("publish.leak", { path: (e as Error).message }) : t("publish.failed", { reason: refusal(t, code) }));
    } finally { setBusy(false); }
  };

  if (account === null) {
    return (
      <Dialog title={t("publish.title")} onClose={onClose} footer={<>
        <button class="btn text" onClick={onClose}>{t("common.close")}</button>
        {onLink && <button class="btn" onClick={onLink}>{t("publish.link_account")}</button>}
      </>}>
        <div class="alert" role="note"><Icon name="account" /><span>{t("publish.needs_account")}</span></div>
      </Dialog>
    );
  }
  return (
    <Dialog wide title={t("publish.title")} onClose={onClose} footer={done ? <button class="btn" onClick={onClose}>{t("common.close")}</button> : <>
      <button class="btn text" onClick={onClose}>{t("common.cancel")}</button>
      <button class="btn" disabled={busy || !title.trim() || needsSummary || !preview || leaks.length > 0 || account === undefined} onClick={publish}>{t("publish.go")}</button>
    </>}>
      {done ? (
        <div class="publish-done" role="status">
          {done.gate ? (
            <>
              <p>{t("publish.gate_refused", { seq: done.seq, target: t(`publish.target.${done.gate.target}`) })}</p>
              <ul class="plain gate-lines">
                {done.gate.failed.map((l) => (
                  <li data-check={l.id}>
                    <span class={`chip ${l.status === "pending" ? "warn" : "err"}`}>{l.id}</span>{" "}
                    {l.what || (l.status === "pending" ? t("publish.gate.pending") : "")}
                    {l.fix && <div class="muted">{t("publish.gate.fix", { fix: l.fix })}</div>}
                  </li>
                ))}
              </ul>
            </>
          ) : done.submission ? (
            <>
              <p>{t("publish.done.pending", { seq: done.seq })}</p>
              <a class="btn" href={done.submission.approve_url} target="_blank" rel="noopener noreferrer"><Icon name="open-in-new" />{t("publish.approve")}</a>
            </>
          ) : <p>{t("publish.done.private", { seq: done.seq })}</p>}
        </div>
      ) : (
        <div class="publish">
          {preview && glass && <div class="gl publish-shot"><GlassShot board={glass} px={Math.min(1, 300 / glass.w) || thumbScale(glass)} drawn={drawn} label={t("adopt.preview")} /></div>}
          <label class="fld"><span class="lbl">{t("publish.field.title")}</span><input value={title} maxLength={80} onInput={(e) => setTitle((e.currentTarget as HTMLInputElement).value)} /></label>
          <div class="fld">
            <label class="lbl" for="df-pub-summary">{t("publish.field.summary")}</label>
            <input id="df-pub-summary" value={summary} maxLength={300} aria-invalid={needsSummary || undefined} aria-describedby="df-pub-summary-note" onInput={(e) => setSummary((e.currentTarget as HTMLInputElement).value)} />
            <span id="df-pub-summary-note" class={needsSummary ? "alert warn" : "muted"} role={needsSummary ? "alert" : undefined}>{t(needsSummary ? "publish.summary.needed" : "publish.summary.help")}</span>
          </div>
          <div class="fld">
            <label class="lbl" for="df-pub-tag">{t("publish.field.tags")}</label>
            <div class="row wrap">
              {tags.map((x) => <button type="button" class="chip chipbtn" onClick={() => setTags(tags.filter((y) => y !== x))}>{x} ×</button>)}
              {tags.length < MAX_TAGS && <input id="df-pub-tag" class="inp grow" value={tag} maxLength={24} onInput={(e) => setTag((e.currentTarget as HTMLInputElement).value)}
                onKeyDown={(e) => { if (e.key === "Enter" || e.key === ",") { e.preventDefault(); addTag(); } }} onBlur={addTag} />}
            </div>
          </div>
          <div class="row wrap">
            <label class="fld grow"><span class="lbl">{t("publish.field.licence")}</span>
              <select value={licence} onChange={(e) => setLicence((e.currentTarget as HTMLSelectElement).value)}>{LICENCES.map((l) => <option value={l}>{l}</option>)}</select>
            </label>
            <label class="fld grow"><span class="lbl">{t("publish.field.changelog")}</span><input value={changelog} maxLength={500} onInput={(e) => setChangelog((e.currentTarget as HTMLInputElement).value)} /></label>
          </div>
          <fieldset class="fld publish-target">
            <legend class="lbl">{t("publish.target")}</legend>
            {(["private", "unlisted", "public"] as const).map((x) => (
              <label class="chk"><input type="radio" name="df-pub-target" value={x} checked={target === x} onChange={() => setTarget(x)} /><span>{t(`publish.target.${x}`)}</span></label>
            ))}
            <p class="muted">{t("publish.target.help")}</p>
          </fieldset>
          <h3 class="sect">{t("publish.ports")}</h3>
          <p class="muted">{t("publish.ports.help")}</p>
          {ports && (
            <table class="publish-ports">
              <thead><tr><th>{t("publish.port.from")}</th><th>{t("publish.port.key")}</th><th>{t("publish.port.hint")}</th><th>{t("publish.port.required")}</th></tr></thead>
              <tbody>
                {ports.map((p, i) => (
                  <tr>
                    <td data-label={t("publish.port.from")}><code>{p.from}</code></td>
                    <td data-label={t("publish.port.key")}><input class="inp" aria-label={`${t("publish.port.key")} ${p.from}`} value={p.key} pattern="[a-z][a-z0-9_]{0,63}" onChange={(e) => edit(i, { key: (e.currentTarget as HTMLInputElement).value.toLowerCase().replace(/[^a-z0-9_]/g, "_").slice(0, 64) })} /></td>
                    <td data-label={t("publish.port.hint")}><input class="inp" aria-label={`${t("publish.port.hint")} ${p.from}`} value={p.name_hint} maxLength={80} onChange={(e) => edit(i, { name_hint: (e.currentTarget as HTMLInputElement).value })} /></td>
                    <td data-label={t("publish.port.required")}><input type="checkbox" aria-label={`${t("publish.port.required")} ${p.from}`} checked={p.required} onChange={(e) => edit(i, { required: (e.currentTarget as HTMLInputElement).checked })} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {preview && <Texts texts={preview.texts} leaks={leaks} onReplace={(more) => setSaid((now) => ({ ...now, ...more }))} />}
          {preview && (
            <details class="card publish-out">
              <summary>{t("publish.leaves_ha")}</summary>
              <pre>{JSON.stringify({ document: preview.document, "bindings.json": preview.bindings, state: preview.state }, null, 2)}</pre>
            </details>
          )}
          {failed && <div class="alert warn" role="status">{failed}</div>}
        </div>
      )}
    </Dialog>
  );
}
