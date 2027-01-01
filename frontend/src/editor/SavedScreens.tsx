/* A drawn screen as a page, and "Change with AI" on a drawing in one (@req HA-174). Both go through `draft.py`: the
 * screen's tiles come from its own checked answer, and an answer's bindings and actions are written by the integration,
 * never taken from the AI; nothing is sent before the person asks. */
import { useEffect, useRef, useState } from "preact/hooks";
import { faultsIn, pictureOf, type Pages } from "./looks";
import type { Board, Design, Header, Page } from "../api/types";
import { useApp } from "../context";
import { BadAnswer, type Bad, LimitDialog, LimitWarning, ModelHint, useLimit } from "./AiLimit";
import { refusalSaid } from "./AiSheet";
import { PhotoKey, PhotoRow, seenSaid, usePhotos } from "./Photos";
import type { Talk } from "./Talk";
import { MissingSheet, expose, type Found } from "./MissingSheet";
import { isDrawnScreen } from "../model/screens";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";

/** What the integration says went wrong, and what the person reads for it. */
const FAILED = { ai_none: "change.failed.ai_none", ai_slow: "change.failed.ai_slow", ai_cut_off: "change.failed.ai_cut_off", ai_unfinished: "change.failed.ai_unfinished", ai_poor: "change.failed.ai_poor", ai_nothing: "change.failed.ai_nothing", ai_cannot: "change.failed.ai_cannot", ai_blind: "photos.blind", ai_edited: "change.failed.ai_edited", ai_gone: "change.failed.ai_gone" } as const;
/** Which way out goes with it. */
const BAD = { ai_cut_off: "cut", ai_unfinished: "cut", ai_poor: "poor", ai_nothing: "poor", ai_cannot: "poor", ai_failed: "service", ai_blind: "service" } as const;
const NOLOOK = { no_glass: "change.nolook.no_glass", by_hand: "change.nolook.by_hand", camera: "change.nolook.camera", slow: "change.nolook.slow", no_pictures: "change.nolook.no_pictures", picture: "change.nolook.picture", picture_bad: "change.nolook.picture_bad", failed: "change.nolook.failed", cut_off: "change.nolook.cut_off", look_slow: "change.nolook.look_slow", not_json: "change.nolook.not_json", no_code: "change.nolook.no_code", wrong_code: "change.nolook.wrong_code", cannot: "change.nolook.cannot", refused: "change.nolook.refused" } as const;
const STEPS = { drawing: "change.step.drawing", correcting: "change.step.correcting", checking: "change.step.checking", looking: "change.step.looking" } as const;

interface Agents { agents: { id: string; name: string }[]; preferred: string }
type Asked = { page: Page; pages?: Pages } | { faults: string[] } | null;

/** The saved drawn screens the person can add: the designs a drawn screen was kept as. */
export function SavedScreens({ current, onAdd, onClose }: { current: string; onAdd: (page: Page, name: string) => void; onClose: () => void }) {
  const { t, api, hass } = useApp();
  const [list, setList] = useState<Design[] | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  useEffect(() => { api.listDesigns().then((d) => setList(d.filter((x) => isDrawnScreen(x) && x.id !== current))).catch(() => setList([])); }, []);
  const add = async (d: Design) => {
    setSaid(null);
    try {
      const got = await hass.callWS<Asked>({ type: "lumilang/draft/page", draft: d.id });
      if (got && "page" in got) { onAdd(got.page, d.name); return; }
      setSaid(t(got ? "screens.faults" : "screens.gone", { name: d.name }));
    } catch { setSaid(t("screens.gone", { name: d.name })); }
  };
  return (
    <Dialog title={t("screens.title")} onClose={onClose} footer={<button class="btn text" onClick={onClose}>{t("ai.later")}</button>}>
      <p class="muted" style={{ marginTop: 0 }}>{t("screens.body")}</p>
      {list === null && <p class="fine">…</p>}
      {list?.length === 0 && <div class="alert" role="status"><Icon name="information-outline" /><span>{t("screens.none")}</span></div>}
      {list?.map((d) => (
        <div class="dev">
          <span class="t"><div>{d.name}</div></span>
          <button class="btn" onClick={() => add(d)}><Icon name="plus" />{t("screens.add")}</button>
        </div>
      ))}
      {said && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{said}</span></div>}
    </Dialog>
  );
}

/** One wish about a drawing an AI drew: the answer comes back as the screen's new page, for the editor to show as a
 * draft; nothing of the design is changed here. */
export function ChangeWithAi({ draft, board, wears, onDraft, onNew, onClose, talk, onTalk }: { draft: string; board: Board; /** How the design wears its screens, as the picture is drawn. */ wears?: { theme?: string; look?: string; header?: Header }; /** Gives the design as it is with the change in it. */ onDraft: (page: Page, told?: string, limit?: string) => Design | void; /** The history is gone: the person may make a new one instead. */ onNew: () => void; onClose: () => void; /** Keeps the request and its answer.  @req HA-321 */ talk?: Talk; onTalk?: () => void }) {
  const { t, hass, api } = useApp();
  const [known, setKnown] = useState<Agents | null>(null);
  const [agent, setAgent] = useState("");
  /** Whether the assistant is also sent a picture of what it drew, to look at it again: the person's choice, made for each wish. */
  const [look, setLook] = useState(false);
  /** What is told after the drawing is handed over: a look that did not happen, or the keys it changed. */
  const told = useRef("");
  /** Whether the drawing handed over is still taller than the glass, so that it scrolls. */
  const scrolls = useRef(false);
  const [round, setRound] = useState<{ round: number; of: number } | null>(null);
  const [improved, setImproved] = useState<string | null>(null);
  const latest = useRef<string | null>(null);
  const [wish, setWish] = useState("");
  const [step, setStep] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [bad, setBad] = useState<Bad | null>(null);  // what kind of bad answer is said: its way out goes with it
  const [steps, setSteps] = useState<boolean | "held">(false);  // the steps to longer answers; "held": opened by a wish that was not sent
  const photos = usePhotos(agent, known?.agents ?? null);
  const limit = useLimit(agent, bad === "cut" || !!steps);
  /** This request's turn in the conversation, and what the AI says of its drawing and of the photos. */
  const turn = useRef<ReturnType<Talk["begin"]> | null>(null);
  const heard = useRef<{ said?: string; seen?: string | null }>({});
  const end = (...how: Parameters<ReturnType<Talk["begin"]>>) => { void turn.current?.(...how); turn.current = null; };
  const field = useRef<HTMLTextAreaElement>(null);
  /** Whether what is told after the drawing is about the output limit, so that the note gets the agent and offers the steps. */
  const about = useRef(false);
  const [gone, setGone] = useState(false);
  const off = useRef<(() => void) | null>(null);
  const run = useRef<{ done?: boolean } | null>(null);
  useEffect(() => {
    // Whether the drawing's history is still there, before the person writes a wish it could not be changed by.
    hass.callWS<Asked>({ type: "lumilang/draft/page", draft }).then((got) => { if (got === null) setGone(true); }).catch(() => {});
    hass.callWS<Agents>({ type: "lumilang/draft/agents" }).then((a) => { setKnown(a); setAgent(a.preferred); }).catch(() => setKnown({ agents: [], preferred: "" }));
    return () => off.current?.();
  }, []);
  const stop = () => { if (run.current) run.current.done = true; off.current?.(); off.current = null; setStep(null); };
  const fail = (key: string, { missing, ...vars }: Record<string, any> = {}) => {
    stop();
    if (key === "ai_gone") setGone(true);
    if (first.current) setGap({ found: { matches: [], absent: [] }, page: first.current });
    else if (missing?.matches.length) { setSaid(null); setGap({ found: missing }); return; }
    setBad(BAD[key as keyof typeof BAD] ?? null);
    const why = key === "ai_failed" ? refusalSaid(vars, t) : t(FAILED[key as keyof typeof FAILED] ?? FAILED.ai_poor, vars);
    setSaid(why);
    if (!first.current) end("failed", { said: why });
    if (key === "ai_blind") photos.again();
  };
  const toldNow = () => [photos.list.length ? seenSaid(heard.current.seen, t) : "", told.current, scrolls.current ? t("change.scrolls") : ""].filter(Boolean).join(" ") || undefined;
  /** What the drawing lacks and the home may have; asked about once the drawing is there.  @req HA-292 */
  const lacks = useRef<(Found & { kinds?: string[] }) | null>(null);
  const [gap, setGap] = useState<{ found: Found; page?: Page } | null>(null);
  const first = useRef<Page | null>(null);  // the drawing there was before the devices were exposed: it stands if the next one fails
  const over = (page: Page) => {
    const now = about.current ? onDraft(page, toldNow(), agent) : onDraft(page, toldNow());
    end("made", { ...heard.current, ...(now ? { pages: now.pages, header: now.header } : {}) });
    onClose();
  };
  const hand = (page: Page) => {
    const found = lacks.current;
    if (!first.current && found?.kinds?.length && (found.matches.length || found.absent.length)) setGap({ found, page }); else over(page);
  };
  const chosen = async (ids: string[] | null) => {
    const { page } = gap!;
    if (!ids) { setGap(null); if (page) over(page); else { setSaid(t("change.failed.ai_cannot")); end("failed", { said: t("change.failed.ai_cannot") }); } return; }
    try { await expose(hass, ids); } catch { setSaid(t("missing.failed")); return; }
    first.current = page ?? null;
    setGap(null);
    void ask();
  };
  /** The drawing as it is now, handed over as the draft; where the AI is still looking, what it has made so far. */
  const finish = async (screenId: string) => {
    if (run.current?.done) return;  // handed over already: by the key "Use it as it is", or by the end of the look
    run.current!.done = true;
    try {
      const got = await hass.callWS<Asked>({ type: "lumilang/draft/page", draft: screenId });
      stop();
      if (got && "page" in got) { hand(got.page); } else { setBad("poor"); setSaid(t("change.failed.ai_poor")); }
    } catch { fail("ai_failed"); }
  };
  /** The server asked for a picture of the drawing: draw it and answer once; no answer is a look that does not happen. */
  const answerLook = async (asked: { draft: string; round: number; code: string; pages?: Pages }) => {
    try {
      const got = await hass.callWS<Asked>({ type: "lumilang/draft/page", draft: asked.draft });
      const png = got && "page" in got ? await pictureOf(api, board, got.page, asked.code, wears, asked.pages) : null;
      if (png) await hass.callWS({ type: "lumilang/draft/look", draft: asked.draft, round: asked.round, png, findings: [] });
    } catch { /* the server waits a few seconds, then keeps the drawing as it is */ }
  };
  /** One ask. `mend`: a drawing that is there already and what the engine measured wrong in it, for the one time it is mended. */
  const ask = async (mend?: { screen: string; wish: string; faults: { say: string; texts: string[] }[] }) => {
    setSaid(null);
    setBad(null);
    setImproved(null);
    told.current = "";
    about.current = false;
    scrolls.current = false;
    setRound(null);
    if (!mend) lacks.current = null;
    latest.current = mend?.screen ?? null;  // a mending that fails leaves the drawing it was to mend
    setStep(mend ? "correcting" : "drawing");
    const asked = mend?.wish ?? wish.trim();
    const mine: { done?: boolean } = (run.current = {});
    turn.current ??= talk?.begin(asked, known?.agents.find((a) => a.id === agent)?.name ?? "", photos.list) ?? null;
    try {
      const unsub = await hass.connection.subscribeMessage<any>(async (ev) => {
        if (mine.done) return;
        if (ev.step === "looking" && ev.look) { setStep("looking"); setRound({ round: ev.look.round, of: ev.look.of }); void answerLook(ev.look); return; }
        if (ev.step) return setStep(ev.step);
        if (ev.failed) { return latest.current ? finish(latest.current) : fail(ev.failed, ev.with ?? {}); }
        if (ev.improved) { latest.current = ev.improved.screen; setImproved(ev.improved.why || ""); told.current = ev.improved.keys?.length ? t("change.keys", { keys: ev.improved.keys.join(", ") }) : ""; return; }
        if (ev.looked) {
          if (ev.looked.ended) {
            // After a first change the second look failed: one sentence for that, the keys changed stay told.
            const why = ev.looked.improved ? t("change.second_failed") : t(NOLOOK[(ev.looked.ended === "slow" ? "look_slow" : ev.looked.ended) as keyof typeof NOLOOK] ?? NOLOOK.failed);
            told.current = [told.current, why].filter(Boolean).join(" ");
            about.current ||= ev.looked.ended === "cut_off";
          }
          scrolls.current = !!ev.looked.scrolls;
          return finish(ev.looked.screen);
        }
        if (!ev.made) return;
        heard.current = { said: ev.made.note || undefined, seen: ev.made.seen ?? (mend ? heard.current.seen : undefined) };
        scrolls.current = !!ev.made.scrolls;
        if (ev.made.missing?.kinds.length) lacks.current = ev.made.missing;
        if (ev.nolook) told.current = t(NOLOOK[ev.nolook as keyof typeof NOLOOK] ?? NOLOOK.no_pictures);
        if (ev.made.looks) { latest.current = ev.made.screen; return; }  // shown when the assistant has looked
        try {
          const got = await hass.callWS<Asked>({ type: "lumilang/draft/page", draft: ev.made.screen });
          // Measured on this glass before the person sees it, and mended once: not where it was mended already.
          const faults = got && "page" in got && !mend && !ev.made.mended ? await faultsIn(api, board, got.page, wears, got.pages) : [];
          if (mine.done) return;
          stop();
          if (faults.length) return void ask({ screen: ev.made.screen, wish: asked, faults });
          if (got && "page" in got) { hand(got.page); } else { setBad("poor"); setSaid(t("change.failed.ai_poor")); }
        } catch { fail("ai_failed"); }
      }, { type: "lumilang/draft/make", wish: asked, width: Math.min(2400, Math.max(200, board.w)), glass: { w: board.w, h: board.h, dpi: board.dpi, shape: board.shape, ...(wears?.header ? { header: wears.header } : {}) }, ...(look ? { look: true } : {}), language: hass.language ?? "en", agent, draft: mend?.screen ?? draft, ...(mend ? { faults: mend.faults } : {}), ...(photos.list.length ? { photos: photos.list.map((p) => p.full) } : {}) }, { resubscribe: false });
      off.current = () => { unsub().catch(() => {}); };
      if (mine.done) stop();  // the answer came before the subscription was ours to cancel
    } catch (e: any) { console.warn("LumiLang: the AI could not be asked:", e?.message ?? e); fail("ai_failed"); }
  };
  const leave = () => { stop(); end("stopped"); onClose(); };
  const send = () => { if (limit?.small) setSteps("held"); else void ask(); };
  const none = known !== null && known.agents.length === 0;
  const busy = step !== null;
  if (gap) return <MissingSheet found={gap.found} drawn={!!gap.page} said={said} onDone={chosen} />;
  return <>
    <Dialog title={t("change.title")} onClose={leave} footer={<>
      <button class="btn text" onClick={leave}>{t(busy ? "ai.cancel" : "ai.later")}</button>
      {step === "looking" && latest.current && <button class="btn text" onClick={() => finish(latest.current!)}>{t("change.use")}</button>}
      {gone
        ? <button class="btn" onClick={onNew}><Icon name="creation" />{t("change.new")}</button>
        : <button class="btn" disabled={busy || none || wish.trim().length < 2 || !agent || !photos.ready} onClick={send}>{busy ? t("change.working") : t("change.ask")}</button>}
    </>}>
      <p class="muted" style={{ marginTop: 0 }}>{t("change.body")}</p>
      {gone ? <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("change.failed.ai_gone")}</span></div> : none ? <div class="alert" role="status"><Icon name="information-outline" /><span>{t("change.no_agent")}</span></div> : (
        <>
          {known && known.agents.length > 1 && (
            <div class="fld">
              <label for="df-ch-agent">{t("ai.agent")}</label>
              <select id="df-ch-agent" value={agent} onChange={(e) => setAgent((e.target as HTMLSelectElement).value)}>
                {known.agents.map((a) => <option value={a.id}>{a.name}</option>)}
              </select>
            </div>
          )}
          {!said && <LimitWarning limit={limit} onOpen={() => setSteps(true)} />}
          <ModelHint limit={limit} />
          <div class="fld" onPaste={photos.onPaste} onDragOver={photos.onDragOver} onDrop={photos.onDrop}>
            <label for="df-ch-text">{t("change.what")}</label>
            <textarea id="df-ch-text" ref={field} rows={3} value={wish} placeholder={t("change.placeholder")} onInput={(e) => setWish((e.target as HTMLTextAreaElement).value)} />
            <PhotoRow photos={photos} agent={agent} agents={known?.agents ?? null} onAgent={setAgent} busy={busy} />
            <div class="photo-keys">
              <PhotoKey photos={photos} disabled={busy} />
              {!!talk?.turns.length && onTalk && <button type="button" class="btn text" disabled={busy} onClick={onTalk}><Icon name="forum-outline" />{t("talk.title")}</button>}
            </div>
          </div>
          {step && <p class="fine" role="status">{step === "looking" && round ? t("change.step.looking", { n: round.round, of: round.of }) : t(STEPS[step as keyof typeof STEPS] ?? STEPS.drawing)}</p>}
          {said && <BadAnswer key={agent} said={said} bad={bad} limit={limit} onOpen={() => setSteps(true)} onClose={() => setSaid(null)} />}
          <p class="fine">{t("ai.guarded")}</p>
          <label><input type="checkbox" checked={look} disabled={busy} onChange={(e) => setLook((e.target as HTMLInputElement).checked)} /> {t("change.look")}</label>
          {look && <p class="fine">{t("change.look_note")}</p>}
          {improved && <p class="fine" role="status">{t("change.improved", { why: improved })}{told.current ? ` ${told.current}` : ""}</p>}
        </>
      )}
    </Dialog>
    {steps && <LimitDialog limit={limit} field={() => field.current} onSend={steps === "held" ? send : undefined} onClose={() => setSteps(false)} />}
  </>;
}
