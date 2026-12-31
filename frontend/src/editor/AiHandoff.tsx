/* Handing a design to the person's own AI (HA-176): one card, in a sheet the design editor's AI line opens and at the head of the
 * page "Design with AI (MCP)". It gives the start prompt ("Edit the LumiLang design 'abcd' for panel X for me") with a
 * Copy button, then says what Home Assistant itself can see of the assistant, and nothing more: that it connected, that
 * it asked about the home, that it read this design, that a version of it arrived. It never says the assistant is
 * finished, stopped or thinking: no signal says so. What the assistant does arrives by push (link/subscribe,
 * assist/subscribe), not by asking again.
 * Keep writes a screen file next to the design; the design itself is not written, and the card says so. */
import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import type { Assistant, AssistEntry, Design, LinkStatus, Maker, Panel } from "../api/types";
import { useApp } from "../context";
import { formatTime, friendlyName, type Hass } from "../hass";
import type { T } from "../i18n";
import { screenName } from "../home/PanelRow";
import { Icon } from "../ui/Icon";
import { countsText, Picture } from "./AssistHistory";
import { Claim } from "./Claim";
import { Asks, called, lifeText, Lifetime, LIFETIME, makerOf } from "./Lifetime";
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

/** The device the example wish names: the first one the design shows; without one there is no example. */
export function wishDevice(hass: Hass, entities: string[] | undefined): string | null {
  const first = entities?.find((e) => hass.states[e]);
  return first ? friendlyName(hass, first) : null;
}

export type Phase = "loading" | "signed_out" | "never" | "waiting" | "home" | "editing" | "version" | "quiet" | "reconnect" | "ended";

/** The connections that can read designs: made with the account, taken by an assistant, reading everything. */
const taken = (a: Assistant) => a.kind === "account" && a.first_seen !== null;
const reads = (a: Assistant) => taken(a) && a.all !== false && !a.ended;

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
  const open = status.assistants.filter((a) => taken(a) && !a.ended);
  const waits = status.assistants.some((a) => a.kind === "account" && !taken(a));
  const readers = status.assistants.filter(reads);
  if (open.length && !readers.length) return "reconnect";
  if (!readers.length && !waits && status.assistants.some((a) => a.ended)) return "ended";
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

/** What to paste. Names stand on lines of their own, without quotation marks: a name that ends in an inch sign (4.0") reads
 * broken inside them. The panel is left out where the design has none, and the design's id is added where another design has
 * the same name (`screens.read` accepts an id as a name). */
export function promptOf(t: T, design: Pick<HandoffDesign, "id" | "name">, panel: string | null, twice: boolean): string {
  const name = twice ? t("handoff.with_id", { name: design.name, id: design.id }) : design.name;
  return [t("handoff.prompt"), t("handoff.prompt_design", { name }), ...(panel ? [t("handoff.prompt_panel", { name: panel })] : [])].join("\n");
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
  const box = useRef<HTMLDivElement>(null);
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
      <div class="text" ref={box} id={id}>{text}</div>
      <button class="btn" onClick={copy}><Icon name={copied ? "check" : "content-copy"} />{copied ? t("link.copied") : t("handoff.copy")}</button>
      {manual && <p class="muted" role="status">{t("link.copy_manual")}</p>}
    </div>
  );
}

/** Which assistant reads this home and until when, with Extend, also after its end, and End access. One made before there
 * was a choice stays until the person ends it, and says so. */
function Access({ it, onChanged }: { it: Assistant; onChanged: () => void }) {
  const { api, t, hass } = useApp();
  const [lifetime, setLifetime] = useState(LIFETIME);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (what: () => Promise<void>) => {
    setBusy(true); setError(null);
    try { await what(); } catch (e) { setError((e as Error)?.message || String(e)); }
    setBusy(false); onChanged();
  };
  const name = called(t, it), time = it.expires_at === null ? "" : formatTime(hass, it.expires_at * 1000, { date: true });
  return (
    <div class={`handoff-access${it.ended ? " ended" : ""}`}>
      <p role="status">{it.expires_at === null ? t("access.forever", { name }) : it.ended ? t("access.ended", { name, time }) : t("access.until", { name, time })}</p>
      <div class="acts">
        {it.expires_at !== null && (
          <>
            <Lifetime more value={lifetime} onChange={setLifetime} />
            <button class={it.ended ? "btn" : "btn out"} disabled={busy} onClick={() => run(() => api.linkExtend!(it.id, lifetime))}>{t("access.extend")}</button>
          </>
        )}
        <button class="btn text" disabled={busy} onClick={() => run(() => api.linkRevoke!(it.id))}>{t(it.ended ? "access.remove" : "access.end")}</button>
      </div>
      {error && <p class="muted" role="alert">{error}</p>}
    </div>
  );
}

/** What a version lacks because another assistant sent one of the same design after this one's had read it. */
export const besideText = (t: T, by: Maker) => { const name = makerOf(t, by); return name ? t("handoff.beside", { name }) : t("handoff.beside_nameless"); };

/** One more assistant beside those connected: the same way in as for the first, opened by a press. While one is awaited,
 * and where no more fit, the button says so and does nothing. */
function Another({ status, waiting, onAllow, onCancel, asked, onChanged }: { status: LinkStatus; waiting: Assistant | undefined; onAllow: () => void; onCancel: () => void; asked: string | null; onChanged: () => void }) {
  const { t, hass } = useApp();
  const [open, setOpen] = useState(false);
  const max = status.max ?? 4, full = !waiting && status.assistants.filter((a) => !a.ended).length >= max;
  if (!waiting && !status.signed_in) return null;
  const until = waiting?.expires_at ? formatTime(hass, waiting.expires_at * 1000, { date: true }) : null;
  return (
    <div class="handoff-another">
      <button class="btn out" disabled={!!waiting || full} aria-expanded={waiting || full ? undefined : open} onClick={() => setOpen(!open)}>
        <Icon name={waiting ? "clock-outline" : "plus"} />{t(waiting ? "another.waits" : "another.connect")}
      </button>
      {full && <p class="muted" role="status">{t("another.full", { n: max })}</p>}
      {waiting && (
        <>
          <Asks it={waiting} onYes={onAllow} />
          {asked && <p class="muted" role="alert">{asked}</p>}
          <p class="muted">{until && `${t("handoff.line.left", { time: until })}. `}{t("another.how")}</p>
          <AddressLine address={status.address} />
          <p class="muted">{t("another.same")}</p>
          <button class="btn text" onClick={onCancel}>{t("common.cancel")}</button>
        </>
      )}
      {open && !waiting && !full && <LinkPanel designId={null} howTo={false} path part="now" onMade={() => { setOpen(false); onChanged(); }} />}
    </div>
  );
}

/** The connections, the trial link and what else is rare: opened only on request, so a closed card asks nothing. */
function Details({ designId, onMade, made }: { designId: string; made: MadeLink | null; onMade: (m: MadeLink | null) => void }) {
  const { t } = useApp();
  const [open, setOpen] = useState(false);
  return (
    <details class="handoff-details" onToggle={(e) => setOpen((e.currentTarget as HTMLDetailsElement).open)}>
      <summary>{t("path.more")}</summary>
      {open && <LinkPanel designId={designId} howTo={false} path part="more" made={made} onMade={onMade} />}
    </details>
  );
}

/** Whether the page's card is open: what the person chose last on this browser, else only where the page has nothing else. */
const FOLD_KEY = "lumilang.handoff.open";
function useFold(alone: boolean): [boolean, () => void] {
  const [chosen, setChosen] = useState<boolean | null>(() => {
    try { const v = localStorage.getItem(FOLD_KEY); return v === null ? null : v === "1"; } catch { return null; }
  });
  const open = chosen ?? alone;
  return [open, () => {
    setChosen(!open);
    try { localStorage.setItem(FOLD_KEY, open ? "0" : "1"); } catch { /* storage blocked: not remembered */ }
  }];
}

/** One step: its line, and what to do under it while it is the open one. */
function Step({ n, title, state, onOpen, children }: { n: number; title: string; state: "done" | "open" | "shut"; onOpen?: () => void; children?: ComponentChildren }) {
  return (
    <li class={state === "done" ? "done" : state === "open" ? "next" : ""}>
      <span class="n" aria-hidden="true">{state === "done" ? <Icon name="check" /> : n}</span>
      {state === "done" ? <div class="handoff-done">{title}{children}</div> : (
        <details open={state === "open"}>
          <summary onClick={(e) => { e.preventDefault(); onOpen?.(); }}>{title}</summary>
          {children}
        </details>
      )}
    </li>
  );
}

/**
 * The card. `panels`: the names of the panels the design is assigned to (a choice where there are several; the prompt
 * leaves the panel out where there is none). `onVersions`: opens the list of every version (the editor's dialog); the
 * page of versions has no use for it. `sheet`: in the editor's dialog, always open; on the page it folds to one line that says
 * the state, open by itself only where the page has nothing else (`alone`). `pick`: the page's choice of design.
 */
export function AiHandoff({ design, panels, onVersions, sheet = false, alone = true, pick, onStatus }: { design: HandoffDesign; panels: string[]; onVersions?: () => void; sheet?: boolean; alone?: boolean; pick?: ComponentChildren; onStatus?: (s: LinkStatus) => void }) {
  const { api, t, hass } = useApp();
  const [open, toggle] = useFold(alone);
  const [status, read] = useLink();
  useEffect(() => { setKept(null); setDismissed(false); }, [design.id]); // the page picks another design in the same card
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
  // A connection that waits for its assistant: until when, and whether that ran out while this card watched.
  const waiting = status?.assistants.find((a) => a.kind === "account" && a.first_seen === null);
  const claim = ready ? undefined : waiting;
  const [cancelled, setCancelled] = useState(false);
  const [asked, setAsked] = useState<string | null>(null);
  const expired = wasWaiting && !claim && !ready && !cancelled;
  const [step, setStep] = useState<number | null>(null);
  useEffect(() => {
    if (claim) { setCancelled(false); setStep(wasWaiting ? 3 : null); } else setStep(null); // a second try: the prompt is what is missing
  }, [claim?.id]);
  const now = useClock(ready && !!base && !fresh);
  const until = claim?.expires_at ? formatTime(hass, claim.expires_at * 1000, { date: true }) : null;
  // An assistant that has sent a version before has the address already; else adding it is the step to show.
  const at = step ?? (!claim ? 1 : entries?.length ? 3 : 2);
  const cancel = async () => {
    setCancelled(true);
    try { await api.linkRevoke!(waiting!.id); } catch { /* the list says how it stands */ }
    read();
  };
  const allow = async () => {
    setAsked(null);
    try { await api.linkMove!(waiting!.id); } catch (e) { setAsked((e as Error)?.message || String(e)); }
    read();
  };
  const lasts = lifeText(t, claim?.lifetime_s);
  const readers = status?.assistants.filter(reads).length ?? 0;
  const phase = phaseOf({ status, design, base: ready ? base : null, fresh, now });
  const text = promptOf(t, design, panel, twice);
  const diverged = !!fresh && fresh.screen?.rev !== undefined && design.rev !== null && design.rev > fresh.screen.rev;
  // A connection made with a picked list cannot open designs (HA-146): to open them it must read everything, which is wider
  // than what the person picked. So the person says yes first, for that one connection, and it stays the same connection:
  // a new one would wait for an assistant that never takes a second, and a failure leaves it as it was.
  const [leftAlone, setLeftAlone] = useState(false);
  const [widenNote, setWidenNote] = useState<string | null>(null);
  const picked = status?.assistants.filter((a) => taken(a) && !a.ended && a.all === false) ?? [];
  const widen = async (id: string) => {
    setWidenNote(null);
    try {
      await api.linkWiden!(id, (await api.linkPreview!(null, { all: true })).sha);
    } catch (e) {
      setWidenNote(t("handoff.reconnect_failed", { reason: (e as Error)?.message || String(e) }));
    }
    read();
  };
  // The account the AI has to be signed in to as well: two accounts can carry one name, so its email is named where it is known.
  const me = status?.signed_in, who = me ? (me.email && me.name ? `${me.name} (${me.email})` : me.email ?? me.name) : null;
  const number = fresh ? mine.length - mine.indexOf(fresh) : 0;
  const when = fresh ? formatTime(hass, Date.parse(fresh.time)) : "";
  const wish = hass ? wishDevice(hass, design.entities) : null;
  const which = (pick || panels.length > 1) && (
    <div class="handoff-which">
      {pick}
      {panels.length > 1 && (
        <label>{t("assist.panel")}
          <select value={panel ?? ""} onChange={(e) => setPanel((e.target as HTMLSelectElement).value)}>
            {panels.map((p) => <option value={p}>{p}</option>)}
          </select>
        </label>
      )}
    </div>
  );
  const prompt = (
    <>
      <Prompt text={text} />
      {wish && <p class="muted">{t("handoff.wish", { a: wish })}</p>}
      {twice && <p class="muted" role="note">{t("handoff.twice")}</p>}
    </>
  );
  const guide = `https://lumilang.ai/${(hass?.language ?? "en").startsWith("de") ? "de/" : ""}home-assistant/ai/`;
  let body;
  if (phase === "loading") body = <p class="muted" aria-busy="true">{t("common.loading")}</p>;
  else if (phase === "signed_out" || phase === "never") {
    // One thing to do at a time: the step to take now is open, the others are their line; any of them opens on a press.
    const state = (n: number) => (at === n ? ("open" as const) : ("shut" as const));
    body = (
      <>
        {expired && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{who ? t("handoff.wait_ended", { who }) : t("handoff.wait_ended_nameless")}</span></div>}
        <ol class="handoff-steps">
          <Step n={1} state={claim ? "done" : state(1)} onOpen={() => setStep(1)} title={claim ? (until && lasts ? t("handoff.step1_until", { time: until, lasts }) : t("handoff.step1_done")) : t("handoff.step1")}>
            {claim ? <><Asks it={claim} onYes={allow} />{asked && <p class="muted" role="alert">{asked}</p>}<button class="btn text" onClick={cancel}>{t("common.cancel")}</button>{who && !claim.elsewhere && <p>{t("handoff.same_account", { who })}</p>}</>
              : <LinkPanel designId={design.id} howTo={false} path part="now" made={made} onMade={setMade} />}
          </Step>
          <Step n={2} state={state(2)} onOpen={() => setStep(2)} title={t("handoff.step2")}>
            <p>{t("handoff.step2_how")} <a class="handoff-guide" href={guide} target="_blank" rel="noopener noreferrer">{t("handoff.guide")}<Icon name="open-in-new" /></a></p>
            <AddressLine address={status?.address ?? ""} />
          </Step>
          <Step n={3} state={state(3)} onOpen={() => setStep(3)} title={t("handoff.step3")}>
            {which}
            {prompt}
          </Step>
        </ol>
      </>
    );
  } else if (phase === "ended") {
    body = null; // the line of each connection, below, says it and offers Extend
  } else if (phase === "reconnect") {
    body = leftAlone ? <p class="muted" role="status">{t("handoff.reconnect_left")}</p> : (
      <>
        <p role="status">{t("handoff.reconnect")}</p>
        <div class="acts">
          {picked.map((a) => <button class="btn" onClick={() => widen(a.id)}>{picked.length > 1 && a.name ? t("handoff.reconnect_do_for", { name: a.name }) : t("handoff.reconnect_do")}</button>)}
          <button class="btn out" onClick={() => setLeftAlone(true)}>{t("handoff.reconnect_keep")}</button>
        </div>
        {widenNote && <p class="muted" role="alert">{widenNote}</p>}
      </>
    );
  } else {
    body = (
      <>
        <p class={`handoff-state ${phase}`} role="status"><span class="dot" aria-hidden="true" /><span>{{
          waiting: t(readers > 1 ? "handoff.waiting_many" : "handoff.waiting"),
          home: t("handoff.home"),
          editing: t("handoff.editing"),
          version: fresh ? <>{t("handoff.version", { n: number })} <span class="muted">{[makerOf(t, fresh.by), when, countsText(fresh, t)].filter(Boolean).join(" · ")}</span></> : null,
          quiet: t("handoff.quiet"),
        }[phase]}</span></p>
        {which}
        {phase === "version" && fresh && (
          <div class="handoff-version">
            <div class="handoff-pic"><Picture entry={fresh} /></div>
            <div class="grow">
              <p>{diverged ? <>{t("handoff.diverged")} {t("handoff.diverged_loss")}</> : t("handoff.unchanged")}</p>
              {fresh.beside && <p>{besideText(t, fresh.beside)}</p>}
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
            </div>
          </div>
        )}
        {phase !== "version" && kept && <p class="muted" role="status">{t("handoff.kept")}</p>}
        {phase !== "version" && dismissed && !kept && <p class="muted" role="status">{t("handoff.dismissed")}</p>}
        {phase !== "editing" && phase !== "version" && prompt}
        <p class="muted handoff-consent">{t("handoff.consent")} {t("handoff.no_panel")}</p>
      </>
    );
  }
  const inner = (
    <div class="handoff-body">
      {body}
      {status?.assistants.filter(taken).map((a) => <Access key={a.id} it={a} onChanged={read} />)}
      {status?.assistants.some(taken) && phase !== "never" && phase !== "signed_out" && <Another status={status} waiting={waiting} onAllow={allow} onCancel={cancel} asked={asked} onChanged={read} />}
      {phase !== "loading" && <Details designId={design.id} made={made} onMade={setMade} />}
      {keeping && <Claim source={{ entry_id: keeping }} onClose={() => setKeeping(null)} onDone={() => { setGone((g) => new Set([...g, keeping])); setKept(keeping); setDismissed(false); }} />}
    </div>
  );
  if (sheet) return <section class={`handoff ${phase}`} data-phase={phase} aria-label={t("handoff.title")}>{inner}</section>;
  // The latest end among those that read; none where one of them has no end.
  const ends = status?.assistants.filter(reads).map((a) => a.expires_at) ?? [];
  const last = ends.length && !ends.includes(null) ? Math.max(...(ends as number[])) : null;
  // The one line: the state in a few words, so that what needs the person is said without opening the card.
  const [say, tone] = waiting?.elsewhere ? [t("handoff.line.asks"), "warn"] : claim ? [until ? t("handoff.line.left", { time: until }) : t("handoff.line.waits"), "info"]
    : phase === "ended" ? [t("handoff.line.ended"), "warn"]
    : expired ? [t("handoff.line.expired"), "warn"]
    : phase === "loading" ? ["", ""]
    : phase === "signed_out" || phase === "never" ? [t("handoff.line.none"), ""]
    : phase === "reconnect" ? [t("handoff.line.reconnect"), "warn"]
    : phase === "version" ? [t("handoff.line.version"), "info"]
    : phase === "editing" ? [t("handoff.line.editing"), "ok"]
    : readers > 1 ? [t("handoff.line.many", { n: readers }), "ok"]
    : last ? [t("handoff.line.until", { time: formatTime(hass, last * 1000, { date: true }) }), "ok"] : [t("cai.live"), "ok"];
  return (
    <details class={`card cai-conn handoff ${phase}`} data-phase={phase} open={open}>
      {/* The whole line is the control, and it says in words what a press does. It stays in view while the open card scrolls. */}
      <summary onClick={(e) => { e.preventDefault(); const line = e.currentTarget as HTMLElement; toggle(); line.focus({ preventScroll: true }); if (open) requestAnimationFrame(() => line.scrollIntoView?.({ block: "nearest" })); }}>
        <Icon name="robot-outline" />
        <span class="grow handoff-name"><span>{t("handoff.line")}</span>{say && <span class={`chip ${tone}`} role="status">{say}</span>}</span>
        <span class="btn out big handoff-toggle">{t(open ? "common.close" : "handoff.open")}<Icon name="chevron-down" /></span>
      </summary>
      {inner}
    </details>
  );
}

/** The page's card: the person picks the design, no longer the first design of the list. Nothing shows where there is no
 * design yet: the page then leads with how to ask for a first one. */
export function AiHandoffPick({ alone, onStatus }: { alone: boolean; onStatus?: (s: LinkStatus) => void }) {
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
  const pick = designs.length > 1 && (
    <label>{t("handoff.pick")}
      <select id="df-handoff-design" value={design.id} onChange={(e) => setPicked((e.target as HTMLSelectElement).value)}>
        {designs.map((d) => <option value={d.id}>{d.name}</option>)}
      </select>
    </label>
  );
  return (
    <AiHandoff alone={alone} pick={pick} onStatus={onStatus} design={{ id: design.id, name: design.name, rev: design.rev ?? null, entities: (design.pages ?? []).flatMap((p) => (p.tiles ?? []).flatMap((x) => (x.entity ? [x.entity] : []))) }} panels={panels.filter((p) => design.panels.includes(p.panel_id)).map((p) => p.name)} />
  );
}
