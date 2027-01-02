/* The whole conversation with the person's own AI about a design, from the first request (@req HA-321): what was asked, with its
 * photos, what the AI answered or why nothing came, and each version of the screen it made. A version can be looked at and gone
 * back to; going back is an edit like any other, and the later versions stay in the list. Home Assistant keeps it (talks.py). */
import { useEffect, useRef, useState } from "preact/hooks";
import { src } from "../../../custom_components/lumilang/frontend/photos.js";
import { began } from "../../../custom_components/lumilang/frontend/talk.js";
import type { Board, Design, Header, Page } from "../api/types";
import { useApp } from "../context";
import { RenderedThumb, useDrawInfo } from "../setup/draw";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";
import { thumbScale } from "./Glass";
import type { Photo } from "./Photos";

export interface Turn {
  id: string; at?: string; wish: string; ai?: string; photos?: string[];
  state: "asked" | "made" | "failed" | "stopped" | "back";
  said?: string; seen?: string;
  /** The version's number, and what it holds: a design's pages or one drawing; without `kind` it is no longer kept. */
  n?: number; kind?: "page" | "drawn"; lost?: boolean;
  /** The version the person went back to. */
  back?: number;
}
interface Kept { talk: string | null; turns: Turn[]; dropped: number }
/** A version as it is opened: `draft` where it is one drawing and no whole design. */
export interface Version { pages: Page[]; header?: Header | null; draft?: string }
type Done = (state: "made" | "failed" | "stopped", more?: { said?: string; seen?: string | null; pages?: Page[]; header?: Header | null }) => Promise<void>;

export interface Talk extends Kept {
  /** A request goes out: kept at once; the answer tells what became of it. */
  begin: (wish: string, ai: string, photos?: Photo[]) => Done;
  back: (n: number) => void;
  open: (turn: string) => Promise<Version | null>;
  clear: () => Promise<void>;
  load: () => Promise<void>;
}

export function useTalk(designId: string): Talk {
  const { hass, t, toast } = useApp();
  const [kept, setKept] = useState<Kept>({ talk: null, turns: [], dropped: 0 });
  const live = useRef(designId);
  live.current = designId;
  const load = () => hass.callWS<Kept>({ type: "lumilang/talk/get", of: designId })
    .then((k) => { if (live.current === designId && k?.turns) setKept(k); }, () => {});
  useEffect(() => { setKept({ talk: null, turns: [], dropped: 0 }); void load(); }, [designId]);
  const send = (request: object) => began((m: object) => hass.callWS<any>(m as any), { of: designId, ...request }, (e: any) => {
    console.warn("LumiLang: this request is not kept in the conversation:", e?.message ?? e);
    if (e?.code !== "unknown_command") toast(t("talk.not_kept"));
  });
  return {
    ...kept, load,
    begin: (wish, ai, photos = []) => {
      const turn = send({ wish: wish.trim(), ai, ...(photos.length ? { photos: photos.map((p) => p.small) } : {}) });
      void turn.talk.then(load);
      return (state, more = {}) => turn.done(state, Object.fromEntries(Object.entries(more).filter(([, v]) => v))).then(load);
    },
    back: (n) => void send({ back: n }).talk.then(load),
    open: (turn) => hass.callWS<Version | null>({ type: "lumilang/talk/open", talk: kept.talk, turn }),
    clear: () => hass.callWS({ type: "lumilang/talk/clear", talk: kept.talk }).then(load),
  };
}

const when = (iso: string | undefined, language?: string) => {
  const d = new Date(iso ?? "");
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleString(language, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
};

export function TalkDialog({ talk, design, board, light, asking, onUse, onClose }: {
  talk: Talk; design: Design; board: Board; light?: boolean;
  /** A request is out: its turn waits for an answer, and is no lost one. */
  asking?: boolean;
  onUse: (version: Version, n: number) => void; onClose: () => void;
}) {
  const { t, hass, api, confirm, toast } = useApp();
  const info = useDrawInfo(api);
  const [shown, setShown] = useState<{ turn: Turn; version: Version } | null>(null);
  const [page, setPage] = useState(0);
  const [said, setSaid] = useState<string | null>(null);
  const end = useRef<HTMLLIElement>(null), from = useRef<string | null>(null), list = useRef<HTMLOListElement>(null), head = useRef<HTMLHeadingElement>(null);
  const last = talk.turns.length - 1;
  useEffect(() => { void talk.load(); }, []);
  // The newest is what one comes for; back from a version, the key it was opened with.
  useEffect(() => {
    if (shown) return head.current?.focus();
    const key = from.current ? list.current?.querySelector<HTMLElement>(`[data-turn="${from.current}"]`) : null;
    if (key) { key.focus(); key.scrollIntoView?.({ block: "center" }); } else end.current?.scrollIntoView?.({ block: "end" });
  }, [shown, last]);
  const open = async (turn: Turn) => {
    setSaid(null);
    const version = await talk.open(turn.id).catch(() => null);
    if (!version?.pages?.length) return setSaid(t("talk.gone", { n: turn.n! }));
    from.current = turn.id;
    setPage(0);
    setShown({ turn, version });
  };
  const clear = async () => {
    if (!(await confirm({ title: t("talk.clear_title"), body: t("talk.clear_body"), ok: t("talk.clear"), cancel: t("common.cancel"), danger: true }))) return;
    try { await talk.clear(); onClose(); toast(t("talk.cleared")); } catch (e: any) { setSaid(t("common.error", { reason: e?.message ?? String(e) })); }
  };
  if (shown) {
    const { turn, version } = shown, n = version.pages.length, close = () => setShown(null);
    const same = JSON.stringify(version.pages) === JSON.stringify(design.pages);
    return (
      <Dialog title={t("talk.version", { n: turn.n! })} onClose={onClose} wide footer={<>
        <button type="button" class="btn text" onClick={close}><Icon name="arrow-left" />{t("talk.to_list")}</button>
        {same ? <span class="chip info">{t("talk.now")}</span> : <button type="button" class="btn" onClick={() => { onUse(version, turn.n!); onClose(); }}><Icon name="history" />{t("talk.use")}</button>}
      </>}>
        <h3 class="talk-wish" tabIndex={-1} ref={head}>{turn.wish}</h3>
        <div class="talk-shot">
          <RenderedThumb api={api} board={board} design={{ ...design, pages: version.pages, header: version.header === undefined ? design.header : version.header } as Design} hass={hass} info={info} page={page} px={thumbScale(board, Math.min(460, (globalThis.innerWidth || 500) - 72))} label={t("talk.version", { n: turn.n! })} light={light} />
        </div>
        {n > 1 && (
          <div class="talk-pages">
            <button type="button" class="icb" aria-label={t("talk.page_before")} disabled={!page} onClick={() => setPage(page - 1)}><Icon name="chevron-left" /></button>
            <span aria-live="polite">{t("talk.page", { n: page + 1, of: n })}</span>
            <button type="button" class="icb" aria-label={t("talk.page_after")} disabled={page >= n - 1} onClick={() => setPage(page + 1)}><Icon name="chevron-right" /></button>
          </div>
        )}
        {!same && <p class="fine">{t(version.draft ? "talk.use_note_drawn" : "talk.use_note")}</p>}
      </Dialog>
    );
  }
  return (
    <Dialog title={t("talk.title")} onClose={onClose} wide footer={<>
      {talk.talk && <button type="button" class="btn text" disabled={asking} onClick={clear}><Icon name="delete-outline" />{t("talk.clear")}</button>}
      <button type="button" class="btn" onClick={onClose}>{t("common.close")}</button>
    </>}>
      {!talk.turns.length && <p class="muted" style={{ margin: 0 }}>{t("talk.empty")}</p>}
      {talk.dropped > 0 && <p class="fine" role="note">{t("talk.dropped", { n: talk.dropped })}</p>}
      {said && <div class="alert warn" role="alert"><Icon name="alert-circle-outline" /><span>{said}</span></div>}
      <ol class="talk" ref={list}>
        {talk.turns.map((x, i) => (
          <li ref={i === last ? end : undefined}>
            {x.state === "back" ? <p class="fine talk-back">{t("talk.went_back", { n: x.back ?? 0 })} {when(x.at, hass.language)}</p> : <>
              <div class="me">
                <span class="sr">{t("talk.you")}</span>
                {!!x.photos?.length && <div class="pics">{x.photos.map((p, k) => <img src={src(p)} alt={t("photos.one", { n: k + 1 })} />)}</div>}
                <p>{x.wish}</p>
                {x.at && <small>{when(x.at, hass.language)}</small>}
              </div>
              <div class={`ai${x.state === "failed" ? " bad" : ""}`}>
                <small>{x.ai || t("talk.ai")}</small>
                <p>{x.state === "asked" ? t(asking && i === last ? "talk.waiting" : "talk.no_answer") : x.state === "stopped" ? t("talk.stopped") : x.said || t(x.state === "made" ? "talk.made" : "talk.failed")}</p>
                {x.seen && <p class="fine">{t("photos.seen", { seen: x.seen })}</p>}
                {x.state === "made" && (x.kind
                  ? <button type="button" class="btn out" data-turn={x.id} onClick={() => void open(x)}><Icon name="tablet-dashboard" />{t("talk.look", { n: x.n! })}</button>
                  : <p class="fine">{t("talk.lost")}</p>)}
              </div>
            </>}
          </li>
        ))}
      </ol>
    </Dialog>
  );
}
