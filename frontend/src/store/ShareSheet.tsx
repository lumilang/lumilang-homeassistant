/* Share a design (HA-281): the one dialog for an assistant's version, a tile design, a screen file and what a panel
 * shows. It opens filled in, and nothing in it is required: Continue opens the page on lumilang.ai where the person
 * confirms, and in the same press Home Assistant starts sending. Continue is a link the browser follows by itself, so
 * no pop-up blocker stands in the way; it stays shut while something is in the design that must not leave this home.
 * Without a linked account the same press leads to the sign-in, and the sending goes on once that is done (HA-42).
 * The old extras (tags, what changed, the values it reads, its texts) are in closed sections. @req HA-281 @req HA-282 */
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import type { Board } from "../api/types";
import { ApiError, type Account, type PublishPort, type PublishPreview, type PublishResult, type ShareSource, type WordsLeak, type WorksWithEntry } from "../api/types";
import { useApp } from "../context";
import { useSharing } from "./sharing";
import { SIGN_IN_POLL_MS, webAddress } from "../editor/SignIn";
import { usePages } from "../home/usePages";
import { GlassShot, useHeld, useShot } from "../setup/draw";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { Markdown } from "./Markdown";
import { refusal } from "./RatingInput";
import { Texts } from "./Texts";
import { Credit } from "./Credit";
import { WorksWithEdit } from "./WorksWith";

export const MAX_TAGS = 12, MAX_PHOTOS = 6, MAX_PHOTO_BYTES = 10 * 1024 * 1024;
export const MAX_SUMMARY = 280, MAX_DESCRIPTION = 8000; // the store's own
const LICENCES = ["CC-BY-4.0", "CC0-1.0"] as const;
/** How often a sent design is asked about, and for how long. */
export const RESULT_POLL_MS = 2000;
const RESULT_POLLS = 450;
/** The field a text stands in, named as its label on the sheet. */
const WHERE = { title: "sharing.name", description: "sharing.description", summary: "sharing.summary", tags: "sharing.tag", changelog: "sharing.changelog", photos: "sharing.photo.words" } as const;
const whyKey = (why: string) => `publish.leak.why.${why === "entity_id" || why === "host" || why === "email" || why === "secret" ? why : "secret"}` as const;
const LEFT = ["buttons", "pages", "theme", "service", "place", "all", "code", "by_hand", "grouped"] as const;

/** The number that joins this press to the page waiting for it: 24 random bytes, base64url. */
export function handoff(): string {
  return btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(24)))).replace(/\+/g, "-").replace(/\//g, "_");
}

/** `kept`: the design has it at the store already; its picture shows here only while the link is open. */
interface Photo { id: string; name: string; url: string | null; alt: string; kept?: true }
type Stage = { s: "form" } | { s: "signin"; code: string; url: string | null } | { s: "sending" } | { s: "waiting"; done: PublishResult } | { s: "shared"; url: string } | { s: "ended"; status: string } | { s: "refused"; done: PublishResult };

/** What the design shows, in the person's own words for it: "Light", "Temperature", each with how many. */
function useWords(shows: PublishPreview["shows"] | undefined): { name: string; n: number }[] | null {
  const { hass } = useApp();
  const [loc, setLoc] = useState<((key: string) => string) | null | undefined>(undefined);
  const domains = [...new Set((shows ?? []).map((s) => s.domain))];
  useEffect(() => {
    if (!shows) return;
    let on = true;
    const load = hass?.loadBackendTranslation?.("entity_component", domains as any) ?? Promise.resolve(null);
    load.then((f) => on && setLoc(() => f)).catch(() => on && setLoc(null));
    return () => { on = false; };
  }, [!!shows]);
  return useMemo(() => {
    if (!shows || loc === undefined) return null;
    const count = new Map<string, number>();
    for (const { domain, device_class: dc } of shows) {
      const plain = ((dc && /sensor/.test(domain) ? dc : domain).charAt(0).toUpperCase() + (dc && /sensor/.test(domain) ? dc : domain).slice(1)).replace(/_/g, " ");
      const name = (loc && ((dc && loc(`component.${domain}.entity_component.${dc}.name`)) || loc(`component.${domain}.entity_component._.name`))) || plain;
      count.set(name, (count.get(name) ?? 0) + 1);
    }
    return [...count].map(([name, n]) => ({ name, n }));
  }, [shows, loc]);
}

export function ShareSheet({ source, board, unsaved, onClose }: { source: ShareSource; board?: Board; unsaved?: boolean; onClose: () => void }) {
  const { t, api, boards, hass, toast } = useApp();
  const { known, off } = useSharing(true);
  const [account, setAccount] = useState<Account | null | undefined>(undefined);
  const [preview, setPreview] = useState<PublishPreview | null>(null);
  const [ports, setPorts] = useState<PublishPort[] | null>(null);
  const [said, setSaid] = useState<Record<string, string>>({});
  const [title, setTitle] = useState("");
  const [summary, setSummary] = useState("");
  const [text, setText] = useState<string | null>(null);
  const [showing, setShowing] = useState(false);
  const [works, setWorks] = useState<WorksWithEntry[] | null>(null);
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [adding, setAdding] = useState(false);
  const [tags, setTags] = useState<string[]>([]);
  const [tag, setTag] = useState("");
  const [licence, setLicence] = useState<(typeof LICENCES)[number]>(LICENCES[0]);
  /* A copy of a CC BY design cannot be given away as CC0: the store refuses it (CLD-19). */
  const byOnly = preview?.based_on?.license === "CC-BY-4.0";
  const [changelog, setChangelog] = useState("");
  const [stage, setStage] = useState<Stage>({ s: "form" });
  const [failed, setFailed] = useState<string | null>(null);
  const [number, setNumber] = useState(handoff);
  /** undefined: not known yet; null: never shared, or not to be read. */
  const [before, setBefore] = useState<{ link: string | null } | null | undefined>(undefined);
  const [wrong, setWrong] = useState<WordsLeak[]>([]);
  const flow = useRef<string | null>(null), gone = useRef(false), kept = useRef<Photo[]>([]);
  kept.current = photos;

  useEffect(() => {
    gone.current = false;
    return () => {
      gone.current = true;
      if (flow.current) void api.accountSignIn?.(flow.current, true).catch(() => {});
      kept.current.forEach((p) => p.url && !p.kept && URL.revokeObjectURL(p.url));
    };
  }, []);
  useEffect(() => { (api.account?.() ?? Promise.resolve(null)).then(setAccount).catch(() => setAccount(null)); }, [api]);
  // Shared before: it opens with what the person said then, never with a new draft over their words.
  useEffect(() => {
    (api.sharedBefore?.(source) ?? Promise.resolve(null)).then((b) => {
      if (gone.current) return;
      if (b) {
        if (b.title) setTitle(b.title);
        setText(b.description);
        setSummary(b.summary);
        setTags(b.tags);
        const l = LICENCES.find((x) => x === b.license);
        if (l) setLicence(l);
        setWorks(b.works_with);
        setPhotos((now) => [...b.photos.map((p, i) => ({ ...p, name: t("sharing.photo.nth", { n: i + 1 }), url: b.share_url ? `${b.share_url}/photos/${p.id}.webp` : null, kept: true as const })), ...now]);
      }
      setBefore(b && { link: b.share_url });
    }).catch(() => !gone.current && setBefore(null));
  }, [api]);
  useEffect(() => { (api.shareWorksWith?.({ source }) ?? Promise.resolve([])).then((w) => !gone.current && setWorks((now) => now ?? w)).catch(() => !gone.current && setWorks((now) => now ?? [])); }, [api]);
  // What would leave Home Assistant, asked again whenever the person changes a text or a value's name.
  useEffect(() => {
    let old = false;
    const id = setTimeout(() => {
      api.sharePreview!(source, ports ?? undefined, Object.keys(said).length ? said : undefined).then((p) => {
        if (old) return;
        setPreview(p);
        if (ports) return;
        setPorts(p.ports);
        // A design's own name; else the screen's id, which leaves with it anyway, never one that is found to be a leak.
        const id = (p.document as { id?: unknown } | null)?.id;
        const words = p.title || (typeof id === "string" && !p.leaks.some((l) => l.field === "id" && !l.node) ? id.replace(/[._-]+/g, " ").trim() : "");
        setTitle((now) => now || (words.charAt(0).toUpperCase() + words.slice(1)).slice(0, 80) || t("sharing.untitled"));
      }).catch((e) => !old && setFailed(refusal(t, e instanceof ApiError ? e.code : "unknown")));
    }, ports ? 250 : 0);
    return () => { old = true; clearTimeout(id); };
  }, [api, ports, said]);

  const words = useWords(preview?.shows);
  const size = preview?.boards[0]?.replace("x", " × ");
  const draft = words && preview ? [
    words.length ? [t("sharing.draft.shows"), "", ...words.map((w) => (w.n > 1 ? `- ${w.name} (${w.n})` : `- ${w.name}`))].join("\n") : "",
    [size && t("sharing.draft.size", { size }), preview.pages > 1 && t("sharing.draft.pages", { n: preview.pages })].filter(Boolean).join(" "),
  ].filter(Boolean).join("\n\n") : "";
  const description = text ?? draft;

  // Searched while they are written: a refusal after Continue leaves the opened page waiting for nothing.
  const said_of_it = JSON.stringify({ title, summary, description, tags, changelog, photos: photos.map((p) => p.alt) });
  useEffect(() => {
    let old = false;
    const id = setTimeout(() => { api.shareWords?.(JSON.parse(said_of_it)).then((l) => !old && setWrong(l)).catch(() => {}); }, 300);
    return () => { old = true; clearTimeout(id); };
  }, [api, said_of_it]);
  const wordy = (field: WordsLeak["field"]) => wrong.filter((x) => x.field === field).map((x) => <p class="alert err" role="alert" data-wrong={field}><Icon name="alert-circle-outline" /><span>{t("sharing.words", { where: t(WHERE[field]), why: t(whyKey(x.why)) })}</span></p>);

  // A screen file and what a panel shows are drawn on their own glass, which the catalogue may not have.
  const found = boards.find((b) => preview?.boards.includes(`${b.w}x${b.h}`));
  const glass = source.kind === "file" ? board ?? found : (source.kind === "panel" && board) || found || board || boards[0];
  useHeld(glass);
  const pages = usePages(preview?.document, preview?.state as any);
  const drawn = useShot(null, JSON.stringify([glass?.id, preview?.document ?? null, pages.state ?? null]), async () => ({ screen: preview ? { document: preview.document as any, state: pages.state as any, page: 0 } : null, crop: "glass" }), !!preview, glass && { api, board: glass });

  const edit = (i: number, change: Partial<PublishPort>) => setPorts((ps) => ps!.map((p, j) => (j === i ? { ...p, ...change } : p)));
  const addTag = () => {
    const x = tag.trim().toLowerCase();
    if (x && !tags.includes(x) && tags.length < MAX_TAGS) setTags([...tags, x]);
    setTag("");
  };
  const pick = async (files: FileList | null) => {
    setAdding(true);
    setFailed(null);
    for (const file of [...(files ?? [])].slice(0, MAX_PHOTOS - photos.length)) {
      if (file.size > MAX_PHOTO_BYTES) { setFailed(t("sharing.photo.too_large", { name: file.name })); continue; }
      try {
        const id = await api.sharePhoto!(file);
        if (gone.current) return;
        setPhotos((now) => [...now, { id, name: file.name, url: URL.createObjectURL(file), alt: "" }]);
      } catch (e) { setFailed(refusal(t, e instanceof ApiError ? e.code : "unknown")); }
    }
    setAdding(false);
  };
  const drop = (p: Photo) => {
    setPhotos((now) => now.filter((x) => x.id !== p.id));
    if (p.kept) return; // taken away from the design when it is sent
    if (p.url) URL.revokeObjectURL(p.url);
    void api.dropSharePhoto?.(p.id).catch(() => {});
  };

  const leaks = preview?.leaks ?? [];
  const ready = known && !off && !!preview && words !== null && !!title.trim() && !leaks.length && !wrong.length && before !== undefined && account !== undefined && !adding;
  const base = webAddress(account?.base) ? account.base!.replace(/\/$/, "") : null;
  const linked = !!account && account.state !== "signed_out" && !!base;
  const again = (why: string) => { setFailed(why); setStage({ s: "form" }); setNumber(handoff()); };

  const send = async (n: string) => {
    setFailed(null);
    setStage({ s: "sending" });
    try {
      const done = await api.sharePublish!({
        source, title: title.trim(), summary: summary.trim(), description: description.trim(), tags, license: byOnly ? LICENCES[0] : licence, ...(works ? { works_with: works } : {}), // not known yet: Home Assistant finds it out itself
        photos: photos.filter((p) => !p.kept).map((p) => ({ id: p.id, ...(p.alt.trim() ? { alt: p.alt.trim() } : {}) })),
        ...(before ? { kept: photos.filter((p) => p.kept).map((p) => ({ id: p.id, alt: p.alt.trim() })) } : {}),
        ...(changelog.trim() ? { changelog: changelog.trim() } : {}), ports: ports ?? [], ...(Object.keys(said).length ? { replacements: said } : {}), target: "unlisted", handoff: n,
      });
      if (gone.current) return;
      if (done.photos_failed?.length) setFailed(t("sharing.photo.failed", { n: done.photos_failed.length }));
      setStage(done.gate || !done.submission ? { s: "refused", done } : { s: "waiting", done });
      setNumber(handoff());
    } catch (e) {
      const code = e instanceof ApiError ? e.code : "unknown";
      if (!gone.current) again(code === "leak" ? t("sharing.leak", { path: placeOf((e as Error).message) }) : t("sharing.failed", { reason: refusal(t, code) }));
    }
  };
  /** Not linked yet: the tab opened in this press goes to the sign-in, which leads on to the waiting page. */
  const signIn = async () => {
    const n = number, tab = window.open("", "_blank");
    setFailed(null);
    setStage({ s: "signin", code: "", url: null });
    const stop = (why: string) => { tab?.close(); flow.current = null; again(t("sharing.failed", { reason: why })); };
    try {
      let s = await api.accountSignIn!();
      if (s.state === "waiting") {
        flow.current = s.flow_id;
        if (!webAddress(s.url)) return stop(t("signin.failed.cannot_connect"));
        const url = new URL(s.url);
        url.searchParams.set("then", n);
        if (tab) { tab.opener = null; tab.location.href = url.href; }
        setStage({ s: "signin", code: s.code ?? "", url: url.href });
      }
      while (s.state === "waiting") {
        await new Promise((done) => setTimeout(done, SIGN_IN_POLL_MS));
        if (gone.current || flow.current !== s.flow_id) return;
        s = await api.accountSignIn!(s.flow_id);
      }
      flow.current = null;
      if (gone.current) return;
      const why = s.state === "failed" ? s.reason ?? "?" : null;
      if (why && why !== "already_linked") return stop(t(why === "link_denied" ? "signin.failed.link_denied" : why === "link_expired" ? "signin.failed.link_expired" : why === "cannot_connect" ? "signin.failed.cannot_connect" : "signin.failed.other", { reason: why }));
      setAccount((await api.account?.()) ?? null);
      await send(n);
    } catch (e) { if (!gone.current) stop(e instanceof Error ? e.message : String(e)); }
  };
  const cancelSignIn = () => {
    if (flow.current) void api.accountSignIn!(flow.current, true).catch(() => {});
    flow.current = null;
    setStage({ s: "form" });
  };

  // Sent: the person confirms on lumilang.ai, and the link shows here too.
  const waiting = stage.s === "waiting" ? stage.done.submission!.id : null;
  useEffect(() => {
    if (!waiting || !api.shareResult) return;
    let on = true, left = RESULT_POLLS, timer = 0;
    const ask = () => {
      timer = window.setTimeout(async () => {
        const r = await api.shareResult!(waiting).catch(() => null);
        if (!on) return;
        if (r?.status === "approved" && r.share_url) setStage({ s: "shared", url: r.share_url });
        else if (r && !["pending", "approved", "unknown"].includes(r.status)) setStage({ s: "ended", status: r.status });
        else if (--left > 0) ask();
      }, RESULT_POLL_MS);
    };
    ask();
    return () => { on = false; clearTimeout(timer); };
  }, [waiting]);
  /** Where a text that stopped it stands: a field of this sheet by its label, else the place in the design. */
  const placeOf = (at: string) => (at in WHERE ? t(WHERE[at as keyof typeof WHERE]) : at);
  const copy = async (url: string) => {
    try { await navigator.clipboard.writeText(url); toast(t("shares.copied")); } catch { /* the link stays selectable beside the button */ }
  };

  const footer = off || stage.s !== "form" ? <button class="btn" onClick={onClose}>{t("common.close")}</button> : <>
    <button class="btn text" onClick={onClose}>{t("common.cancel")}</button>
    {ready && linked
      // The press sends after the browser has followed the link: a link taken off the page meanwhile leads nowhere.
      ? <a class="btn share-go" href={`${base}/store/share/wait?n=${number}`} target="_blank" rel="noopener" onClick={() => { const n = number; setTimeout(() => void send(n), 0); }}>{t("sharing.go")}</a>
      : <button class="btn share-go" disabled={!ready} onClick={signIn}>{t("sharing.go")}</button>}
  </>;
  if (off) return <Dialog title={t("sharing.title")} onClose={onClose} footer={footer}><p role="status">{off}</p></Dialog>;
  return (
    <Dialog wide title={t("sharing.title")} onClose={onClose} footer={footer}>
      {stage.s === "signin" && (
        <div class="alert" role="status"><Icon name="account" /><span>{t("sharing.signin", { code: stage.code })}{" "}
          {stage.url && <a class="btn text" href={stage.url} target="_blank" rel="noopener noreferrer">{t("signin.open")}</a>}
          <button class="btn text" onClick={cancelSignIn}>{t("common.cancel")}</button></span></div>
      )}
      {stage.s === "sending" && <p role="status" aria-busy="true">{t("sharing.sending")}</p>}
      {stage.s === "waiting" && (
        <div role="status">
          <p>{t("sharing.confirm")}</p>
          {webAddress(stage.done.submission!.approve_url) && <a class="btn out" href={stage.done.submission!.approve_url} target="_blank" rel="noopener noreferrer"><Icon name="open-in-new" />{t("sharing.confirm_open")}</a>}
        </div>
      )}
      {stage.s === "shared" && (
        <div class="share-done" role="status">
          <h3 class="sect">{t("sharing.done")}</h3>
          <div class="row wrap">
            <input class="inp grow" readOnly aria-label={t("shares.link")} value={stage.url} onFocus={(e) => (e.currentTarget as HTMLInputElement).select()} />
            <button type="button" class="btn out" onClick={() => copy(stage.url)}><Icon name="content-copy" />{t("shares.copy_link")}</button>
          </div>
          <p class="muted">{t("sharing.done_help")}</p>
        </div>
      )}
      {stage.s === "ended" && <p role="status">{t("sharing.ended")}</p>}
      {stage.s === "refused" && (
        <div role="status">
          <p>{t("sharing.refused")}</p>
          <ul class="plain gate-lines">
            {(stage.done.gate?.failed ?? []).map((l) => (
              <li data-check={l.id}>{l.id === "store-open" ? t("sharing.refused.not_open") : l.id === "lumilangcheck" ? <details><summary>{t("sharing.refused.faulty")}</summary>{l.what}</details> : <>{l.what || l.id}{l.fix && <div class="muted">{l.fix}</div>}</>}</li>
            ))}
          </ul>
        </div>
      )}
      {failed && <div class="alert warn" role="alert"><Icon name="alert-circle-outline" /><span>{failed}</span></div>}
      {stage.s === "form" && (
        <div class="share" tabIndex={-1} autofocus>
          <div class="share-top">
            <div class="gl publish-shot">{preview && glass ? pages.keys(<GlassShot board={glass} px={Math.min(1, (300 - pages.beside) / glass.w, 240 / glass.h)} drawn={drawn} label={t("sharing.picture")} />) : <span class="muted" aria-busy={!failed && !preview}>{failed ? "" : preview ? t("screen.no_size") : t("common.loading")}</span>}</div>
            <div class="share-main">
              <label class="fld"><span class="lbl">{t("sharing.name")}</span><input value={title} maxLength={80} onInput={(e) => setTitle((e.currentTarget as HTMLInputElement).value)} /></label>
              {wordy("title")}
              <fieldset class="fld share-licence">
                <legend class="lbl">{t("sharing.licence")}</legend>
                {LICENCES.map((l) => (
                  <label class="chk"><input type="radio" name="df-share-licence" value={l} checked={(byOnly ? LICENCES[0] : licence) === l} disabled={byOnly && l !== LICENCES[0]} onChange={() => setLicence(l)} /><span><b>{t(`sharing.licence.${l}`)}</b> <span class="muted">{t(`sharing.licence.${l}.help`)}</span></span></label>
                ))}
              </fieldset>
            </div>
          </div>
          {!!leaks.length && <div class="alert err" role="alert"><Icon name="alert-circle-outline" /><span>{t("sharing.leaks", { n: leaks.length })}</span></div>}
          {preview?.based_on && <p role="note"><Credit of={preview.based_on} />{byOnly && <> {t("sharing.licence.by_only")}</>}</p>}
          {before && <p class="muted" role="note">{t(before.link ? "sharing.again" : "sharing.again_stopped")}</p>}
          {unsaved && <p class="alert warn" role="note"><span>{t("sharing.unsaved")}</span></p>}
          <div class="fld">
            <div class="row"><label class="lbl grow" for="df-share-text">{t("sharing.description")}</label>
              <div class="seg" role="group" aria-label={t("sharing.description")}>
                <button type="button" aria-pressed={!showing} onClick={() => setShowing(false)}>{t("sharing.write")}</button>
                <button type="button" aria-pressed={showing} onClick={() => setShowing(true)}>{t("sharing.preview")}</button>
              </div></div>
            {showing ? <div class="share-md"><Markdown text={description} /></div>
              : <textarea id="df-share-text" rows={7} maxLength={MAX_DESCRIPTION} value={description} onInput={(e) => setText((e.currentTarget as HTMLTextAreaElement).value)} />}
            {wordy("description")}
            <span class="muted">{t(before ? "sharing.description.help_yours" : "sharing.description.help")}</span>
          </div>
          {api.shareWorksWith && <WorksWithEdit source={source} list={works} onChange={setWorks} />}
          {(preview?.left_out ?? []).filter((x) => (LEFT as readonly string[]).includes(x)).map((x) => <p class="muted" role="note" data-left={x}>{t(`sharing.left.${x as (typeof LEFT)[number]}`)}</p>)}
          {api.sharePhoto && (
            <details class="more share-photos">
              <summary>{t("sharing.photos", { n: photos.length })}</summary>
              <p class="muted">{t("sharing.photos.help")}</p>
              <ul class="plain">
                {photos.map((p) => (
                  <li class="row">
                    {p.url ? <img src={p.url} alt="" width={72} height={54} /> : <span class="muted">{p.name}</span>}
                    <input class="inp grow" maxLength={200} placeholder={t("sharing.photo.words")} aria-label={`${t("sharing.photo.words")} ${p.name}`} value={p.alt}
                      onInput={(e) => { const alt = (e.currentTarget as HTMLInputElement).value; setPhotos((now) => now.map((x) => (x.id === p.id ? { ...x, alt } : x))); }} />
                    <button type="button" class="icb" aria-label={t("sharing.photo.remove", { name: p.name })} onClick={() => drop(p)}><Icon name="close" /></button>
                  </li>
                ))}
              </ul>
              {wordy("photos")}
              {photos.length < MAX_PHOTOS && <label class={`btn out filebtn${adding ? " busy" : ""}`}><Icon name="plus" />{t("sharing.photo.add")}<input type="file" accept="image/jpeg,image/png,image/webp" multiple disabled={adding} onChange={(e) => { const i = e.currentTarget as HTMLInputElement; void pick(i.files).then(() => { i.value = ""; }); }} /></label>}
            </details>
          )}
          {preview && (
            <details class="more share-texts" open={leaks.length > 0 || undefined}>
              <summary>{t("sharing.texts", { n: preview.texts.length })}</summary>
              <Texts texts={preview.texts} leaks={leaks} onReplace={(more) => setSaid((now) => ({ ...now, ...more }))} />
            </details>
          )}
          <details class="more share-more" open={wrong.some((x) => x.field === "summary" || x.field === "tags" || x.field === "changelog") || undefined}>
            <summary>{t("sharing.more")}</summary>
            {wordy("summary")}{wordy("tags")}{wordy("changelog")}
            <label class="fld"><span class="lbl">{t("sharing.summary")}</span><input value={summary} maxLength={MAX_SUMMARY} onInput={(e) => setSummary((e.currentTarget as HTMLInputElement).value)} /></label>
            <div class="fld">
              <label class="lbl" for="df-share-tag">{t("sharing.tags")}</label>
              <div class="row wrap">
                {tags.map((x) => <button type="button" class="chip chipbtn" onClick={() => setTags(tags.filter((y) => y !== x))}>{x} ×</button>)}
                {tags.length < MAX_TAGS && <input id="df-share-tag" class="inp grow" value={tag} maxLength={24} onInput={(e) => setTag((e.currentTarget as HTMLInputElement).value)}
                  onKeyDown={(e) => { if (e.key === "Enter" || e.key === ",") { e.preventDefault(); addTag(); } }} onBlur={addTag} />}
              </div>
            </div>
            <label class="fld"><span class="lbl">{t("sharing.changelog")}</span><input value={changelog} maxLength={500} onInput={(e) => setChangelog((e.currentTarget as HTMLInputElement).value)} /></label>
            {!!ports?.length && (
              <section>
                <h3 class="sect">{t("sharing.values")}</h3>
                <p class="muted">{t("sharing.values.help")}</p>
                <table class="publish-ports">
                  <thead><tr><th>{t("sharing.value.from")}</th><th>{t("sharing.value.hint")}</th><th>{t("sharing.value.key")}</th><th>{t("sharing.value.required")}</th></tr></thead>
                  <tbody>
                    {ports.map((p, i) => (
                      <tr>
                        <td data-label={t("sharing.value.from")}>{hass?.states[p.from.split(".").slice(0, 2).join(".")]?.attributes?.friendly_name ?? <code>{p.from}</code>}</td>
                        <td data-label={t("sharing.value.hint")}><input class="inp" aria-label={`${t("sharing.value.hint")} ${p.from}`} value={p.name_hint} maxLength={80} onChange={(e) => edit(i, { name_hint: (e.currentTarget as HTMLInputElement).value })} /></td>
                        <td data-label={t("sharing.value.key")}><input class="inp" aria-label={`${t("sharing.value.key")} ${p.from}`} value={p.key} pattern="[a-z][a-z0-9_]{0,63}" onChange={(e) => edit(i, { key: (e.currentTarget as HTMLInputElement).value.toLowerCase().replace(/[^a-z0-9_]/g, "_").slice(0, 64) })} /></td>
                        <td data-label={t("sharing.value.required")}><input type="checkbox" aria-label={`${t("sharing.value.required")} ${p.from}`} checked={p.required} onChange={(e) => edit(i, { required: (e.currentTarget as HTMLInputElement).checked })} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
            )}
            {preview && (
              <details class="publish-out">
                <summary>{t("sharing.leaves_ha")}</summary>
                <pre>{JSON.stringify({ "main.lumi.json": preview.document, ...(preview.bindings ? { "bindings.json": preview.bindings } : {}), "state/sample.json": preview.state, ...(preview.design ? { "generator/design.json": preview.design } : {}), works_with: works ?? undefined }, null, 2)}</pre>
              </details>
            )}
          </details>
          <p class="muted">{t(before?.link ? "sharing.next_again" : linked || account === undefined ? "sharing.next" : "sharing.next_signin")}</p>
        </div>
      )}
    </Dialog>
  );
}
