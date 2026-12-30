/* Handing a design to the person's own AI (HA-176): one card, in a sheet the design editor's AI line opens and at the head of the
 * page "Design with AI (MCP)". It gives the start prompt ("Edit the LumiLang design 'abcd' for panel X for me") with a
 * Copy button, then says what Home Assistant itself can see of the assistant, and nothing more: that it connected, that
 * it asked about the home, that it read this design, that a version of it arrived. It never says the assistant is
 * finished, stopped or thinking: no signal says so. What the assistant does arrives by push (link/subscribe,
 * assist/subscribe), not by asking again.
 * Keep writes a screen file next to the design; the design itself is not written, and the card says so. */
import { useEffect, useRef, useState } from "preact/hooks";
import type { Assistant, AssistEntry, Design, LinkStatus, Panel } from "../api/types";
import { useApp } from "../context";
import { formatTime, friendlyName, type Hass } from "../hass";
import type { T } from "../i18n";
import { screenName } from "../home/PanelRow";
import { Icon } from "../ui/Icon";
import { countsText, Picture } from "./AssistHistory";
import { Claim } from "./Claim";
import { LinkPanel, type MadeLink } from "./LinkSheet";

/** Seconds without a call after which the card says nothing was heard. A guess to be set after a run with a real
 * assistant: an assistant is silent between calls and while a picture is drawn (up to 30 s), so this is no "finished". */
export const QUIET_AFTER_S = 120;

/** How often the card looks at its clock while a quiet period could begin. */
const TICK_MS = 5000;

/** The design the card is about: `rev` is the saved revision, null for one the integration does not number. */
export interface HandoffDesign { id: string; name: string; rev: number | null;
  /** The entity ids on the design's tiles, in order: the example wish names real devices of it, never invented ones. */
  entities?: string[] }

/** The devices an example wish names: the first one the design shows, and a temperature (else any) sensor of the home it does not show yet. */
export function wishDevices(hass: Hass, entities: string[] | undefined): { a: string; b: string | null } | null {
  const first = entities?.find((e) => hass.states[e]);
  if (!first) return null;
  const sensors = Object.keys(hass.states).filter((e) => e.startsWith("sensor.") && !entities!.includes(e));
  const temp = sensors.find((e) => hass.states[e].attributes?.device_class === "temperature") ?? sensors[0];
  return { a: friendlyName(hass, first), b: temp ? friendlyName(hass, temp) : null };
}

export type Phase = "loading" | "signed_out" | "never" | "waiting" | "home" | "editing" | "version" | "quiet" | "reconnect";

/** The connections that can read designs: made with the account, taken by an assistant, reading everything. */
const taken = (a: Assistant) => a.kind === "account" && a.first_seen !== null;
const reads = (a: Assistant) => taken(a) && a.all !== false;

/** The versions of `design` an assistant made as an edit of it, newest first. */
export const versionsOf = (entries: AssistEntry[], design: HandoffDesign) =>
  entries.filter((e) => e.screen?.kind === "design" && e.screen.id === design.id && !e.edited && !e.source);

/**
 * Which state the card is in, from what Home Assistant knows and nothing else.
 * `base`: each connection's calls (`ops`) when this card first showed the prompt; a call counts only if it came after.
 * `fresh`: a version of this design that arrived after the card was opened and that nobody kept or dismissed yet.
 * `now`: seconds, for the quiet period.
 */
export function phaseOf(i: { status: LinkStatus | null; design: HandoffDesign; base: Record<string, number> | null; fresh: AssistEntry | null; now: number }): Phase {
  const { status, design, base, fresh, now } = i;
  if (!status) return "loading";
  const open = status.assistants.filter(taken);
  const readers = status.assistants.filter(reads);
  if (open.length && !readers.length) return "reconnect";
  if (!readers.length) return status.signed_in ? "never" : "signed_out";
  if (fresh) return "version";
  if (!base) return "waiting"; // the prompt was only now shown: no call can be after it yet
  const since = (a: Assistant) => base[a.id] ?? 0;
  const calls = readers.filter((a) => a.ops > since(a));
  if (!calls.length) return "waiting";
  const editing = calls.some((a) => a.editing?.kind === "design" && a.editing.id === design.id && (a.editing_op ?? 0) > since(a));
  const last = Math.max(...calls.map((a) => a.last_used ?? 0));
  if (now - last > QUIET_AFTER_S) return "quiet";
  return editing ? "editing" : "home";
}

/** The sentence to paste: the owner's wording, with the panel left out where the design has none and the design's id
 * where another design has the same name (`screens.read` accepts an id as a name). */
export function promptOf(t: T, design: HandoffDesign, panel: string | null, twice: boolean): string {
  const name = design.name;
  if (panel) return twice ? t("handoff.prompt_id", { name, panel, id: design.id }) : t("handoff.prompt", { name, panel });
  return twice ? t("handoff.prompt_nopanel_id", { name, id: design.id }) : t("handoff.prompt_nopanel", { name });
}

/** The clock in seconds, read again every few seconds while `on`: a quiet period begins without any event. */
function useClock(on: boolean): number {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    setNow(Date.now() / 1000);
    if (!on) return;
    const id = setInterval(() => setNow(Date.now() / 1000), TICK_MS);
    return () => clearInterval(id);
  }, [on]);
  return now;
}

/** `link/status` by push; an integration without the subscription is read once. */
function useLink(): [LinkStatus | null, () => void] {
  const { api } = useApp();
  const [status, setStatus] = useState<LinkStatus | null>(null);
  const read = () => void api.linkStatus?.().then(setStatus, () => {});
  useEffect(() => {
    let alive = true, off: (() => void) | null = null;
    if (api.subscribeLink) api.subscribeLink((s) => alive && setStatus(s)).then((u) => (alive ? (off = u) : u()), read);
    else read();
    return () => { alive = false; off?.(); };
  }, [api]);
  return [status, read];
}

/** The versions assistants made, by push; `fresh` names those that arrived after the first list. */
function useVersions(): { entries: AssistEntry[] | null; arrived: Set<string> } {
  const { api } = useApp();
  const [entries, setEntries] = useState<AssistEntry[] | null>(null);
  const first = useRef<Set<string> | null>(null);
  const [arrived, setArrived] = useState<Set<string>>(new Set());
  useEffect(() => {
    let alive = true, off: (() => void) | null = null;
    api.subscribeAssist?.((list) => {
      if (!alive) return;
      if (!first.current) first.current = new Set(list.map((e) => e.id));
      setArrived((was) => new Set([...was, ...list.filter((e) => !first.current!.has(e.id)).map((e) => e.id)]));
      setEntries(list);
    }).then((u) => (alive ? (off = u) : u()), () => alive && setEntries([]));
    return () => { alive = false; off?.(); };
  }, [api]);
  return { entries, arrived };
}

/** The MCP address as plain text, whole and wrapping, with a small Copy key (an icon: its name is "Copy address"). */
function AddressLine({ address }: { address: string }) {
  const { t } = useApp();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(address); setCopied(true); setTimeout(() => setCopied(false), 2500); } catch { /* the text is there to select */ }
  };
  return (
    <div class="handoff-addr">
      <code id="df-handoff-address">{address}</code>
      <button type="button" class="icb" aria-label={copied ? t("link.copied") : t("link.copy_address")} title={t("link.copy_address")} onClick={copy}><Icon name={copied ? "check" : "content-copy"} /></button>
    </div>
  );
}

/** The prompt, one line of context and its Copy button. */
function Prompt({ text, id = "df-handoff-prompt" }: { text: string; id?: string }) {
  const { t } = useApp();
  const [copied, setCopied] = useState(false);
  const [manual, setManual] = useState(false);
  const box = useRef<HTMLQuoteElement>(null);
  const copy = async () => {
    try {
      if (!navigator.clipboard?.writeText) throw new Error("no clipboard");
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setManual(false);
      setTimeout(() => setCopied(false), 2500);
    } catch {
      setManual(true);
      const range = document.createRange();
      if (box.current) { range.selectNodeContents(box.current); const s = getSelection(); s?.removeAllRanges(); s?.addRange(range); }
    }
  };
  return (
    <div class="handoff-prompt">
      <q ref={box} id={id}>{text}</q>
      <button class="btn" onClick={copy}><Icon name={copied ? "check" : "content-copy"} />{copied ? t("link.copied") : t("handoff.copy")}</button>
      {manual && <p class="muted" role="status">{t("link.copy_manual")}</p>}
    </div>
  );
}

/** What a trial link and the account sign-in need is in the old panel: opened only on request, so a closed card asks nothing. */
function Details({ designId, onMade, made }: { designId: string; made: MadeLink | null; onMade: (m: MadeLink | null) => void }) {
  const { t } = useApp();
  const [open, setOpen] = useState(false);
  return (
    <details class="handoff-details" onToggle={(e) => setOpen((e.currentTarget as HTMLDetailsElement).open)}>
      <summary>{t("handoff.details")}</summary>
      {open && <LinkPanel designId={designId} howTo made={made} onMade={onMade} />}
    </details>
  );
}

/**
 * The card. `panels`: the names of the panels the design is assigned to (a choice where there are several; the prompt
 * leaves the panel out where there is none). `onVersions`: opens the list of every version (the editor's dialog); the
 * page of versions has no use for it. `onPage`: the page "Design with AI (MCP)" carries the address and the per-assistant steps
 * below the card, so the card leaves them out and hands its link status up (`onStatus`) for the page's address.
 */
export function AiHandoff({ design, panels, onVersions, onPage = false, sheet = false, onStatus }: { design: HandoffDesign; panels: string[]; onVersions?: () => void; onPage?: boolean; sheet?: boolean; onStatus?: (s: LinkStatus) => void }) {
  const { api, t, hass } = useApp();
  const [status, read] = useLink();
  useEffect(() => { if (status) onStatus?.(status); }, [status]);
  const { entries, arrived } = useVersions();
  const [panel, setPanel] = useState<string | null>(panels[0] ?? null);
  useEffect(() => { if (!panel || !panels.includes(panel)) setPanel(panels[0] ?? null); }, [panels.join("\n")]);
  // Another design or a screen file with the same name (as `find` reads names: case, spaces, - and _ make no
  // difference): the prompt carries this design's id, and the card says why. Kept again after a Keep, which writes one.
  const [twice, setTwice] = useState(false);
  const [kept, setKept] = useState<string | null>(null);
  useEffect(() => {
    let on = true;
    const key = (n: string) => n.replace(/[\s_-]+/g, " ").trim().toLowerCase();
    Promise.all([api.listDesigns?.().catch(() => []) ?? [], api.listScreens?.().catch(() => []) ?? []]).then(([designs, files]) => {
      const names = [...designs.filter((d) => d.id !== design.id).map((d) => d.name), ...files.map((f) => screenName(f.file))];
      if (on) setTwice(names.some((n) => key(n) === key(design.name)));
    });
    return () => { on = false; };
  }, [api, design.id, design.name, kept]);
  const [made, setMade] = useState<MadeLink | null>(null);
  const [gone, setGone] = useState<Set<string>>(new Set()); // versions kept or dismissed here
  const [dismissed, setDismissed] = useState(false);
  const [keeping, setKeeping] = useState<string | null>(null);
  // Each connection's calls when the prompt first showed: the card waits for a call after that, not an older one.
  const [base, setBase] = useState<Record<string, number> | null>(null);
  const [wasWaiting, setWasWaiting] = useState(false);
  const mine = entries ? versionsOf(entries, design) : [];
  const fresh = mine.find((e) => arrived.has(e.id) && !gone.has(e.id)) ?? null;
  const ready = !!status?.assistants.some(reads);
  // A connection this card saw waiting and then taken has no call before the prompt: the call that took it, and every one
  // after, count (its `ops` may already be 1 in the same push that says it was taken). Any other starts from its calls now.
  const waited = useRef<Set<string>>(new Set());
  useEffect(() => { for (const a of status?.assistants ?? []) if (a.kind === "account" && a.first_seen === null) waited.current.add(a.id); }, [status]);
  useEffect(() => {
    if (ready && !base) setBase(Object.fromEntries(status!.assistants.filter(reads).map((a) => [a.id, waited.current.has(a.id) ? 0 : a.ops])));
  }, [ready]);
  useEffect(() => { if (status?.assistants.some((a) => a.kind === "account" && a.first_seen === null)) setWasWaiting(true); else if (ready) setWasWaiting(false); }, [status]);
  const waitingOnClock = ready && !!base && !fresh;
  const now = useClock(waitingOnClock);
  const phase = phaseOf({ status, design, base: ready ? base : null, fresh, now });
  const text = promptOf(t, design, panel, twice);
  const diverged = !!fresh && fresh.screen?.rev !== undefined && design.rev !== null && design.rev > fresh.screen.rev;
  // A connection made with a picked list cannot open designs (HA-146): to open them it must read everything, which is wider
  // than what the person picked. So the person says yes first; the new connection is made before the old one is ended, and
  // a failure leaves the old one as it was and says so.
  const [leftAlone, setLeftAlone] = useState(false);
  const [reconnectNote, setReconnectNote] = useState<string | null>(null);
  const [connected, setConnected] = useState(false); // the new connection exists: pressing again would make a second
  const reconnect = async () => {
    const old = status?.assistants.filter((x) => x.kind === "account" && x.all === false) ?? [];
    setReconnectNote(null);
    try {
      const all = await api.linkPreview!(null, { all: true });
      await api.linkCreate!(null, all.consent, all.sha, {});
      setConnected(true);
    } catch (e) {
      setReconnectNote(t("handoff.reconnect_failed", { reason: (e as Error)?.message || String(e) }));
      read();
      return;
    }
    try {
      for (const a of old) await api.linkRevoke!(a.id);
    } catch (e) {
      setReconnectNote(t("handoff.reconnect_old", { reason: (e as Error)?.message || String(e) }));
    }
    read();
  };
  const number = fresh ? mine.length - mine.indexOf(fresh) : 0;
  const when = fresh ? formatTime(hass, Date.parse(fresh.time)) : "";
  // The prompt is there in every state, so a person sees what they will say; one example shows what a wish can be.
  const wish = hass ? wishDevices(hass, design.entities) : null;
  const example = wish ? `${text} ${wish.b ? t("handoff.wish", { a: wish.a, b: wish.b }) : t("handoff.wish_one", { a: wish.a })}` : null;
  const prompts = (
    <>
      <Prompt text={text} />
      {example && <><p class="muted">{t("handoff.example_lead")}</p><Prompt text={example} id="df-handoff-example" /></>}
    </>
  );
  const prompt = prompts;
  const guide = `https://lumilang.ai/${(hass?.language ?? "en").startsWith("de") ? "de/" : ""}home-assistant/ai/`;
  const connectedHere = !!status?.assistants.some((a) => a.kind === "account" && a.first_seen === null);
  const setup = phase === "signed_out" || phase === "never"; // the path has its own consent line and More options
  let body;
  if (phase === "loading") body = <p class="muted" aria-busy="true">{t("common.loading")}</p>;
  else if (phase === "signed_out" || phase === "never") {
    // The whole way, in the order it is done: connect here, add LumiLang in the assistant, paste the prompt (which may be copied now).
    body = (
      <ol class="handoff-steps">
        <li class={connectedHere ? "done" : "next"}>
          <span class="n" aria-hidden="true">{connectedHere ? <Icon name="check" /> : "1"}</span>
          <div>
            <p><b>{t(connectedHere ? "handoff.step1_done" : phase === "signed_out" ? "handoff.step1_signin" : "handoff.step1")}</b></p>
            {wasWaiting && phase === "never" && !status?.assistants.some((a) => a.kind === "account") && <p role="status">{t("handoff.wait_ended")}</p>}
            <LinkPanel designId={null} howTo={false} path addressBelow made={made} onMade={setMade} />
          </div>
        </li>
        <li class={connectedHere ? "next" : ""}>
          <span class="n" aria-hidden="true">2</span>
          <div>
            <p><b>{t(onPage ? "handoff.step2_below" : "handoff.step2")}</b></p>
            {!onPage && <AddressLine address={status?.address ?? ""} />}
          </div>
        </li>
        <li>
          <span class="n" aria-hidden="true">3</span>
          <div>
            <p><b>{t("handoff.step3")}</b> <span class="muted">{t("handoff.step3_first")}</span></p>
            {prompts}
          </div>
        </li>
      </ol>
    );
  } else if (phase === "reconnect") {
    body = leftAlone ? <p class="muted" role="status">{t("handoff.reconnect_left")}</p> : (
      <>
        <div class="alert warn" role="status">
          <Icon name="alert-circle-outline" /><span class="grow">{t("handoff.reconnect")}</span>
        </div>
        {!connected && (
          <div class="acts">
            <button class="btn" onClick={reconnect}>{t("handoff.reconnect_do")}</button>
            <button class="btn out" onClick={() => setLeftAlone(true)}>{t("handoff.reconnect_keep")}</button>
          </div>
        )}
        {reconnectNote && <p class="muted" role="alert">{reconnectNote}</p>}
      </>
    );
  } else {
    body = (
      <>
        <p class={`handoff-state ${phase}`} role="status"><span class="dot" aria-hidden="true" />{{
          waiting: t("handoff.waiting"),
          home: t("handoff.home"),
          editing: t("handoff.editing", { name: design.name }),
          version: t("handoff.version", { n: number }),
          quiet: t("handoff.quiet"),
        }[phase]}</p>
        {phase === "waiting" && <p class="muted">{t("handoff.paste")}</p>}
        {phase === "home" && <p class="muted">{t("handoff.home_more")}</p>}
        {phase === "editing" && <p class="muted">{t("handoff.working")}</p>}
        {phase === "quiet" && <p class="muted">{t("handoff.quiet_more")}</p>}
        {phase === "version" && fresh && (
          <div class="handoff-version">
            <div class="handoff-pic"><Picture entry={fresh} /></div>
            <div class="grow">
              <p><b>{t("handoff.version_line", { n: number, time: when })}</b> · {countsText(fresh, t)}</p>
              <p class="muted">{t("handoff.working")}</p>
              {diverged && (
                <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("handoff.diverged")} {t("handoff.diverged_loss")}</span></div>
              )}
              <div class="acts">
                {diverged ? (
                  <>
                    <button class="btn" onClick={() => setGone((g) => new Set([...g, fresh.id]))}>{t("handoff.keep_mine")}</button>
                    {api.claimReview && <button class="btn out" onClick={() => setKeeping(fresh.id)}>{t("handoff.keep_anyway")}</button>}
                  </>
                ) : (
                  <>
                    {api.claimReview && <button class="btn" onClick={() => setKeeping(fresh.id)}>{t("handoff.keep")}</button>}
                    <button class="btn out" onClick={() => { setGone((g) => new Set([...g, fresh.id])); setDismissed(true); setKept(null); }}>{t("handoff.dismiss")}</button>
                  </>
                )}
                {onVersions && <button class="btn text" onClick={onVersions}>{t("handoff.all_versions")}</button>}
              </div>
              <p class="muted">{t("handoff.unchanged")}</p>
            </div>
          </div>
        )}
        {phase !== "version" && kept && <p class="muted" role="status">{t("handoff.kept")}</p>}
        {phase !== "version" && dismissed && !kept && <p class="muted" role="status">{t("handoff.dismissed")}</p>}
        {phase !== "editing" && phase !== "version" && prompt}
        {twice && <p class="muted" role="note">{t("handoff.twice", { name: design.name })}</p>}
      </>
    );
  }
  return (
    <section class={`${sheet ? "" : "card "}handoff ${phase}`} data-phase={phase} aria-label={t("handoff.title")}>
      {!(sheet && panels.length <= 1) && <div class="handoff-head">
        {sheet ? <span class="grow" /> : <h3 class="grow">{t("handoff.title")}</h3>}
        {panels.length > 1 && (
          <select aria-label={t("assist.panel")} value={panel ?? ""} onChange={(e) => setPanel((e.target as HTMLSelectElement).value)}>
            {panels.map((p) => <option value={p}>{p}</option>)}
          </select>
        )}
      </div>}
      {phase !== "loading" && <p class="handoff-guide"><a href={guide} target="_blank" rel="noopener noreferrer">{t("handoff.guide")}<Icon name="open-in-new" /></a></p>}
      <p class="muted">{panel ? t("handoff.target", { name: design.name, panel }) : t("handoff.target_nopanel", { name: design.name })}</p>
      {body}
      {!setup && (
        <>
          <p class="muted handoff-consent">{t("handoff.consent")}</p>
          <Details designId={design.id} made={made} onMade={setMade} />
        </>
      )}
      {keeping && <Claim source={{ entry_id: keeping }} onClose={() => setKeeping(null)} onDone={() => { setGone((g) => new Set([...g, keeping])); setKept(keeping); setDismissed(false); }} />}
    </section>
  );
}

/** The page's head: the person picks the design (and, in the card, the panel), no longer the first design of the list.
 * Nothing shows where there is no design yet: the page then leads with how to ask for a first one. */
export function AiHandoffPick({ onPage = false, onStatus }: { onPage?: boolean; onStatus?: (s: LinkStatus) => void }) {
  const { api } = useApp();
  const [designs, setDesigns] = useState<Design[] | null>(null);
  const [panels, setPanels] = useState<Panel[]>([]);
  const [picked, setPicked] = useState<string | null>(null);
  useEffect(() => {
    let alive = true, off: (() => void) | null = null;
    if (api.subscribeDesigns) api.subscribeDesigns((d) => alive && setDesigns(d)).then((u) => (alive ? (off = u) : u()), () => {});
    else api.listDesigns?.().then((d) => alive && setDesigns(d), () => {});
    api.listPanels?.().then((p) => alive && setPanels(p), () => {});
    return () => { alive = false; off?.(); };
  }, [api]);
  const { t } = useApp();
  if (!designs?.length) return null;
  const design = designs.find((d) => d.id === picked) ?? designs[0];
  return (
    <div class="handoff-pick">
      {designs.length > 1 && (
        <div class="fld">
          <label for="df-handoff-design">{t("handoff.pick")}</label>
          <select id="df-handoff-design" value={design.id} onChange={(e) => setPicked((e.target as HTMLSelectElement).value)}>
            {designs.map((d) => <option value={d.id}>{d.name}</option>)}
          </select>
        </div>
      )}
      <AiHandoff key={design.id} onPage={onPage} onStatus={onStatus} design={{ id: design.id, name: design.name, rev: design.rev ?? null, entities: (design.pages ?? []).flatMap((p) => (p.tiles ?? []).flatMap((x) => (x.entity ? [x.entity] : []))) }} panels={panels.filter((p) => design.panels.includes(p.panel_id)).map((p) => p.name)} />
    </div>
  );
}
