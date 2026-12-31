/* "Connect an assistant" (lumilang-ha HA-80, HA-105): one MCP server address, two ways to be allowed in, and one list.
 * Signing in with a LumiLang account is the way the panel leads with: Connect lasts for the time
 * the person chooses, from the moment an assistant takes it. A trial link needs no account and always expires.
 * The person sees exactly what either would share and accepts it. The assistant only reads that list and asks for
 * checks; it never makes Home Assistant act.  @req HA-80 */
import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import type { Assistant, ClaimSource, DeadLink, LinkConsent, LinkPreview, LinkStatus } from "../api/types";
import { useApp } from "../context";
import { formatTime, useDomainTitles } from "../hass";
import { Claim } from "./Claim";
import { Icon } from "../ui/Icon";
import { Asks, called, Lifetime, LIFETIME } from "./Lifetime";
import { SignInButton } from "./SignIn";

/** How often the list is read again while a connection waits for its assistant or for its end. */
const WATCH_MS = 4000;

const toggle = (list: string[], x: string, on: boolean) => (on ? [...new Set([...list, x])] : list.filter((y) => y !== x));

/** The assistant just connected: an account one carries the shared address, a trial one its own secret address. */
export type MadeLink = { link_id: string; kind: "account" | "trial"; url: string; expires_at: number | null };

/** A readonly address field with its Copy button; `expires` states when it stops working, for a trial link. */
export function McpAddress({ address, trial = false, expires = null }: { address: string; trial?: boolean; expires?: number | null }) {
  const id = trial ? "df-trial-url" : "df-mcp-url";
  const { t, hass } = useApp();
  const [copied, setCopied] = useState(false);
  const [manual, setManual] = useState(false);
  const box = useRef<HTMLInputElement>(null);
  const copy = async () => {
    box.current?.select();
    try {
      if (!navigator.clipboard?.writeText) throw new Error("no clipboard");
      await navigator.clipboard.writeText(address);
      setCopied(true);
      setManual(false);
      setTimeout(() => setCopied(false), 3000);
    } catch {
      setManual(true);
    }
  };
  return (
    <div class={`fld link-address${trial ? " trial" : ""}`}>
      <label for={id}>{t(trial ? "link.trial.url" : "link.mcp.address")}</label>
      <input id={id} ref={box} readOnly value={address} onFocus={(e) => (e.target as HTMLInputElement).select()} />
      <button class={trial ? "btn text" : "btn"} onClick={copy}><Icon name={copied ? "check" : "content-copy"} />{copied ? t("link.copied") : t("link.copy_address")}</button>
      {manual && <p class="muted" role="status">{t("link.copy_manual")}</p>}
      {trial && expires !== null && <p role="timer">{t("link.trial.ends", { time: formatTime(hass, expires * 1000, { date: true }) })}</p>}
      {trial ? <p class="muted">{t("link.trial.once")}</p> : <p class="muted">{t("link.mcp.lead")}</p>}
    </div>
  );
}

/** A connected assistant waits until one has taken it. */
const waits = (it: Assistant) => it.kind === "account" && it.first_seen === null;

/** One row of the list: who it says it is, what it sees, when it was last used, and Revoke. */
function AssistantRow({ it, onRevoke, onMove, onCatchUp, onClaim }: {
  it: Assistant;
  onMove: (() => void) | null;
  onRevoke: () => void;
  onCatchUp: () => void;
  onClaim: (() => void) | null;
}) {
  const { t, hass } = useApp();
  const at = (s: number) => formatTime(hass, s * 1000, { date: true });
  if (waits(it)) {
    return (
      <li class="link-row">
        <span class="grow">
          <b>{t("link.item.waiting")}</b>
          {it.expires_at !== null && <p class="muted">{t("link.item.waiting_until", { time: at(it.expires_at) })}</p>}
          {onMove && <Asks it={it} onYes={onMove} />}
        </span>
        <button class="btn text" onClick={onRevoke}>{t("common.cancel")}</button>
      </li>
    );
  }
  return (
    <li class="link-row">
      <span class="grow">
        <Named it={it} />
        {it.kind === "account" && it.first_seen !== null && <p class="muted">{t(it.name ? "link.item.claimed" : "link.item.connected", { time: at(it.first_seen) })}</p>}
        <p class="muted">
          {it.expires_at === null ? t("link.item.forever") : t(it.ended ? "link.item.ended" : "link.item.until", { time: at(it.expires_at) })}
          {it.shares !== null && <> · {t("link.item.shares", { n: it.shares })}</>}
          {" · "}
          {it.last_used === null ? t("link.item.unused") : t("link.item.used", { time: at(it.last_used) })}
          {it.others > 0 && <> · {t("link.others", { n: String(it.others) })}</>}
          {it.missed > 0 && <> · {t("link.missed", { n: String(it.missed) })} <button class="btn text" onClick={onCatchUp}>{t("link.catch_up")}</button></>}
          {it.pad_gone && <> · {t("link.pad_gone")}</>}
        </p>
        {it.carried && <p class="muted" role="note">{t("link.item.carried")}</p>}
      </span>
      {onClaim && it.kind === "trial" && <button class="btn text" onClick={onClaim}>{t("claim.hand_over")}</button>}
      <button class="btn text" onClick={onRevoke}>{t("link.revoke")}</button>
    </li>
  );
}

/** A connection's name: what the assistant calls itself, or what the connection is. */
function Named({ it }: { it: DeadLink }) {
  const { t } = useApp();
  return <b>{it.host ? called(t, it) : it.name ? t("link.item.name", { name: it.name }) : t(it.kind === "trial" ? "link.item.trial" : "link.item.nameless")}</b>;
}

/** What a person chose to share; undefined until they change something: Home Assistant's defaults. */
export type Choice = Partial<LinkConsent> | undefined;

/**
 * Signing in and connecting, the trial link beneath it, what it shares, and every connected assistant with its Revoke.
 * `designId` null: the assistant starts on an empty page (Connect your own AI's page offers no design to edit).
 */
export function LinkPanel({ designId, howTo = true, compact = false, path = false, part, addressBelow = false, waitingHelp, connectedHelp, onStatus, made: heldMade, onMade, choice: heldChoice, onChoice }: {
  designId: string | null;
  /** One path, one action at a time (sign in → connect → waiting → connected), every other option behind "More
   * options": the Connect your own AI page. `waitingHelp` and `connectedHelp` are the page's words for those states. */
  path?: boolean;
  /** The hand-off card shows the path in two places: the step to take now, and what is rare behind its "More options". */
  part?: "now" | "more";
  /** The address is shown under the waiting sentence, not above it (the card): the sentence says "below". */
  addressBelow?: boolean;
  waitingHelp?: ComponentChildren;
  connectedHelp?: ComponentChildren;
  /** The MCP server address and the step per assistant; false where the page around it gives them. */
  howTo?: boolean;
  /** What it shares as one line, the boxes behind "Change what it shares": the page leads with Connect, not the list. */
  compact?: boolean;
  /** Each status read, and the assistant once connected: the page says where the connection is. */
  onStatus?: (s: LinkStatus) => void;
  /** The assistant just connected, held by the page (with `onMade`): a trial link's address stays shown with Copy
   * while the page changes around it (the first version arriving, the connection card re-rendered). */
  made?: MadeLink | null;
  onMade?: (m: MadeLink | null) => void;
  /** What the person chose to share, held by the page (with `onChoice`), or it would be back at the defaults once the
   * page changes around the panel. */
  choice?: Choice;
  onChoice?: (c: Choice) => void;
}) {
  const { api, t, toast, hass } = useApp();
  const [status, setStatus] = useState<LinkStatus | null>(null);
  const [withDesign, setWithDesign] = useState(designId !== null);
  const [ownChoice, setOwnChoice] = useState<Choice>(undefined);
  const consent = onChoice ? heldChoice : ownChoice, setConsent = onChoice ?? setOwnChoice;
  const [shown, setShown] = useState<LinkPreview | null>(null);
  const [answered, setAnswered] = useState<{ withDesign: boolean; consent: typeof consent } | null>(null);
  // Whether the list shown answers the choice made last: decided as the page is drawn, never a frame later.
  const current = answered !== null && answered.withDesign === withDesign && answered.consent === consent;
  const [ownMade, setOwnMade] = useState<MadeLink | null>(null);
  const made = onMade ? heldMade ?? null : ownMade;
  const setMade = onMade ?? setOwnMade;
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [lifetime, setLifetime] = useState(LIFETIME);
  const howLong = <Lifetime value={lifetime} onChange={setLifetime} />;
  const [claiming, setClaiming] = useState<ClaimSource | null>(null);
  const [pasted, setPasted] = useState("");
  const refresh = () => api.linkStatus?.().then((s) => { setStatus(s); onStatus?.(s); }).catch((e) => setError(e.message));
  useEffect(() => void refresh(), []);
  const open = status?.assistants ?? [];
  const waiting = open.find(waits);
  const unsettled = !!waiting || !!status?.ending?.length;
  useEffect(() => {
    if (!unsettled) return;
    const id = setInterval(refresh, WATCH_MS);
    return () => clearInterval(id);
  }, [unsettled]);
  useEffect(() => {
    let last = true; // the old list stays while the new one is read, and connecting waits for it: an answer to an earlier choice is not the list to connect with
    api.linkPreview?.(withDesign ? designId : null, consent).then((s) => { if (last) { setShown(s); setAnswered({ withDesign, consent }); } }).catch((e) => last && setError(e.message));
    return () => { last = false; };
  }, [withDesign, consent]);
  const signedIn = status?.signed_in ?? null, account = status?.account_state ?? null;
  const full = open.filter((a) => !a.ended).length >= (status?.max ?? 4);
  const create = async (kind: "account" | "trial", replace = false) => {
    if (kind === "trial" && (!shown || !current)) return;
    setBusy(true);
    setError(null);
    try {
      // The assistant draws in HA's look as this person sees it: light or dark.
      const dark = hass?.themes?.darkMode, design = withDesign ? designId : null;
      const how = { kind, ...(kind === "account" ? { lifetime_s: lifetime, ...(replace ? { replace } : {}) } : {}), ...(dark === undefined ? {} : { mode: dark ? ("dark" as const) : ("light" as const) }) };
      // Through the account nothing is picked: the assistant reads the home and its screens, and controls nothing.
      const what = kind === "account" ? await api.linkPreview!(null, { all: true }) : shown!;
      setMade(await api.linkCreate!(kind === "account" ? null : design, what.consent, what.sha, how));
      refresh();
    } catch (e: any) {
      if (e.code === "grant_waiting") await refresh(); // the row of the one that waits says it, and offers to replace it
      else setError(e.message);
    }
    setBusy(false);
  };
  // Signing in from the one path is the person's yes to connecting too, unless an assistant is connected or awaited.
  const signedInHere = async () => {
    const now = await api.linkStatus?.().catch(() => undefined);
    if (!now) return refresh();
    setStatus(now);
    onStatus?.(now);
    if (now.signed_in && !(now.assistants ?? []).some((a) => a.kind === "account")) await create("account");
  };
  const revoke = async (id: string) => {
    try { await api.linkRevoke!(id); if (made?.link_id === id) setMade(null); refresh(); toast(t("link.item.revoked")); } catch (e: any) { setError(e.message); }
  };
  const move = async (id: string) => {
    try { await api.linkMove!(id); toast(t("link.moved")); } catch (e: any) { setError(e.message); }
    refresh();
  };
  const [confirming, setConfirming] = useState(false);
  const resetIdentity = async () => {
    if (!confirming) return setConfirming(true);
    setConfirming(false);
    setBusy(true);
    try {
      const done = await api.linkResetIdentity!();
      setMade(null);
      toast(t("link.identity.done", { n: String(done.revoked + done.unreached) }));
      if (done.unreached) setError(t("link.identity.unreached"));
      refresh();
    } catch (e: any) {
      setError(e.message);
    }
    setBusy(false);
  };
  const catchUp = async (id: string) => {
    try { toast(t("link.caught_up", { n: String(await api.linkCatchUp!(id)) })); refresh(); } catch (e: any) { setError(e.message); }
  };
  const domainTitle = useDomainTitles(hass, shown?.domains.map((d) => d.domain) ?? []);
  const boxes = (shown: LinkPreview, wanted: LinkConsent) => (
    <div class="consent">
      <p>{t("link.shares")}{!compact && ` ${t("link.shares_later")}`}</p>
      <ul class="plain">
        {shown.domains.map((d) => (
          <li><label><input type="checkbox" checked={wanted.domains.includes(d.domain)} onChange={(e) => setConsent({ ...wanted, domains: toggle(wanted.domains, d.domain, (e.target as HTMLInputElement).checked) })} /> {domainTitle(d.domain)} ({d.count})</label></li>
        ))}
      </ul>
      {shown.safety.length > 0 && (
        <>
          <p>{t("link.safety")}</p>
          <ul class="plain">
            {shown.safety.map((d) => (
              <li><label><input type="checkbox" checked={wanted.safety.includes(d.group)} onChange={(e) => setConsent({ ...wanted, safety: toggle(wanted.safety, d.group, (e.target as HTMLInputElement).checked) })} /> {d.group} ({d.count})</label></li>
            ))}
          </ul>
        </>
      )}
      <label><input type="checkbox" checked={wanted.names} onChange={(e) => setConsent({ ...wanted, names: (e.target as HTMLInputElement).checked })} /> {t("link.names")}</label>
      <label><input type="checkbox" checked={wanted.areas} onChange={(e) => setConsent({ ...wanted, areas: (e.target as HTMLInputElement).checked })} /> {t("link.areas")}</label>
      <p class="muted">{t("link.never")}</p>
      <details>
        <summary>{t("link.exact")}</summary>
        <pre style={{ maxHeight: "16em", overflow: "auto" }}>{JSON.stringify(shown.catalog, null, 1)}</pre>
      </details>
    </div>
  );
  const warnings = (
    <>
      {status?.insecure && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("link.address_insecure")}</span></div>}
      {status?.unusable && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("link.address_missing")}</span></div>}
      {status?.account_elsewhere && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("link.account_elsewhere")}</span></div>}
      {status?.identity?.renewed?.why === "restored" && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("link.identity.restored", { time: new Date(status.identity.renewed.at * 1000).toLocaleString() })}</span></div>}
    </>
  );
  const trialAddress = made?.kind === "trial" && (
    <>
      <McpAddress address={made.url} trial expires={made.expires_at} />
      <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("link.warn_url")}</span></div>
    </>
  );
  const list = (rows: Assistant[]) => (
    <>
      {rows.map((it) => (
        <AssistantRow key={it.id} it={it} onRevoke={() => revoke(it.id)} onMove={api.linkMove ? () => move(it.id) : null} onCatchUp={() => catchUp(it.id)}
          onClaim={api.claimReview ? () => setClaiming({ link_id: it.id }) : null} />
      ))}
      {status?.ending?.map((it) => (
        <li key={it.id} class="link-row">
          <span class="grow"><Named it={it} /> <span class="chip warn">{t("link.ending")}</span><p class="muted">{t("link.ending.why")}</p></span>
        </li>
      ))}
    </>
  );
  const away = status?.unknown?.filter((it) => it.waits) ?? [], strangers = status?.unknown?.filter((it) => !it.waits) ?? [];
  const waitsAway = away.length > 0 && (
    <div class="link-asks" role="status">
      <p>{t("link.waits_away")}</p>
      <span class="acts">
        {signedIn && <button class="btn" disabled={busy || full} onClick={() => create("account", true)}>{t("link.waits_replace")}</button>}
        <button class="btn text" disabled={busy} onClick={() => revoke(away[0].id)}>{t("link.waits_end")}</button>
      </span>
    </div>
  );
  const strange = strangers.length > 0 && (
    <div role="note">
      <p>{t("link.unknown", { n: (status!.unknown_count ?? status!.unknown!.length) - away.length })}</p>
      <ul class="plain">
        {strangers.map((it) => (
          <li key={it.id} class="link-row"><span class="grow"><Named it={it} /></span><button class="btn text" onClick={() => revoke(it.id)}>{t("link.revoke")}</button></li>
        ))}
      </ul>
      {(status!.unknown_count ?? 0) > status!.unknown!.length && <p class="muted">{t("link.unknown.more", { n: status!.unknown_count! - status!.unknown!.length })}</p>}
    </div>
  );
  const unknown = <>{waitsAway}{strange}</>;
  const claimField = api.claimReview && (
    <div class="fld">
      <label for="df-claim-url">{t("claim.from_url")}</label>
      <input id="df-claim-url" value={pasted} onInput={(e) => setPasted((e.target as HTMLInputElement).value)} />
      <button class="btn text" disabled={!pasted.trim()} onClick={() => setClaiming({ url: pasted.trim() })}>{t("claim.review")}</button>
    </div>
  );
  const identity = status?.identity?.kind === "installation" && api.linkResetIdentity && (
    <details class="link-identity">
      <summary>{t("link.identity.name")}</summary>
      <p>{t("link.identity.what")}</p>
      {status.identity.renewed?.why === "reset" && <p class="muted">{t("link.identity.was_reset", { time: new Date(status.identity.renewed.at * 1000).toLocaleString() })}</p>}
      <button class={`btn ${confirming ? "" : "text"}`} disabled={busy} onClick={resetIdentity}><Icon name="account" />{t(confirming ? "link.identity.confirm" : "link.identity.renew")}</button>
    </details>
  );

  if (path && part) {
    const connected = open.filter((a) => a.first_seen !== null);
    const said = <>{claiming && <Claim source={claiming} onClose={() => setClaiming(null)} onDone={() => { setPasted(""); refresh(); }} />}
      {error && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{error}</span></div>}</>;
    if (part === "now") return (
      <div class="link-now">
        {warnings}
        {signedIn && <p>{t("link.signed_in", { name: signedIn.email && signedIn.name ? `${signedIn.name} (${signedIn.email})` : signedIn.email ?? signedIn.name ?? "?" })}</p>}
        <p>{t("path.reads")} {t("handoff.no_panel")}</p>
        {account !== "unreachable" && howLong}
        {signedIn ? <button class="btn" disabled={busy || full} onClick={() => create("account")}><Icon name="link-variant" />{t("handoff.connect")}</button>
          : account === "unreachable" ? <p role="status">{t("link.sign_in_unsure")} <button class="btn text" onClick={refresh}>{t("link.sign_in_check")}</button></p>
          : <>{account === "signed_out" && <p role="status">{t("link.sign_in_ended")}</p>}<SignInButton label={t(account === "signed_out" ? "link.sign_in_again" : "link.main.title")} onDone={signedInHere} /></>}
        {full && <p class="muted" role="status">{t("link.full", { n: status?.max ?? 4 })}</p>}
        {unknown}
        {said}
      </div>
    );
    return (
      <div class="link-panel link-path">
        {(open.length > 0 || !!status?.ending?.length) && (
          <section class="link-list" aria-labelledby="df-link-list">
            <h4 id="df-link-list">{t("link.list")}</h4>
            <ul class="plain">{list(open)}</ul>
            {signedIn && !waiting && !full && connected.some((a) => a.kind === "account") && <>{howLong}<button class="btn text" disabled={busy} onClick={() => create("account")}><Icon name="link-variant" />{t("link.connect_another")}</button></>}
          </section>
        )}
        {connected.length > 0 && unknown}
        <section class="link-trial">
          <h4>{t("link.trial.title")}</h4>
          <p class="muted">{t("link.trial.body")}{!signedIn && ` ${t("link.identity.consent")}`}</p>
          {designId !== null && <p class="muted">{t("link.design_sent")}</p>}
          {shown && (
            <details class="link-consent">
              <summary>{t("path.sees", { n: shown.domains.filter((d) => d.ticked).reduce((n, d) => n + d.count, 0) })} <span class="link-change">{t("link.change")}</span></summary>
              {boxes(shown, { ...shown.consent, ...consent })}
            </details>
          )}
          <button class="btn text" disabled={busy || !current || full} onClick={() => create("trial")}><Icon name="link-variant" />{t("link.trial.create")}</button>
          {trialAddress}
        </section>
        {claimField}
        {identity}
        {said}
      </div>
    );
  }

  if (path) {
    // One step is the one to take now; a step that is done is one line with a tick; the rest waits under More options.
    const connected = open.filter((a) => a.first_seen !== null && !a.ended); // a trial link nobody has used yet is no assistant
    const toConnect = !!signedIn && !waiting && !connected.some((a) => a.kind === "account");
    const sees = shown?.domains.filter((d) => d.ticked).reduce((n, d) => n + d.count, 0) ?? 0;
    const consentLine = shown && (
      <details class="link-consent">
        <summary>{t("path.sees", { n: sees })} <span class="link-change">{t("link.change")}</span></summary>
        {boxes(shown, { ...shown.consent, ...consent })}
      </details>
    );
    return (
      <div class="link-panel link-path">
        {warnings}
        {signedIn ? (
          <p class="link-done" role="status"><Icon name="check" />{t("link.signed_in", { name: signedIn.name ?? "?" })}</p>
        ) : (
          <div class="link-now">
            {account === "signed_out" ? <p role="status">{t("link.sign_in_ended")}</p>
              : account ? <p role="status">{t("link.sign_in_unsure")} <button class="btn text" onClick={refresh}>{t("link.sign_in_check")}</button></p>
              : <p>{t("path.sign_in")}</p>}
            {account !== "unreachable" && <><p class="muted">{t("path.reads")} {t("handoff.no_panel")}</p>{howLong}<SignInButton label={t(account === "signed_out" ? "link.sign_in_again" : "link.main.title")} onDone={signedInHere} /></>}
          </div>
        )}
        {toConnect && (
          <div class="link-now">
            <p class="muted">{t("path.reads")} {t("handoff.no_panel")}</p>
            {howLong}
            <button class="btn" disabled={busy || full} onClick={() => create("account")}><Icon name="link-variant" />{t("link.connect")}</button>
          </div>
        )}
        {waiting && (
          <div class="link-now">
            <p role="status">{waiting.expires_at ? t(addressBelow ? "path.waiting_below" : "path.waiting", { time: formatTime(hass, waiting.expires_at * 1000, { date: true }) }) : t(addressBelow ? "path.waiting_open_below" : "path.waiting_open")}</p>
            {waitingHelp}
            <button class="btn text" onClick={() => revoke(waiting.id)}>{t("common.cancel")}</button>
          </div>
        )}
        {connected.length > 0 && (
          <div class="link-now">
            <p class="link-done" role="status"><Icon name="check" />{connected[0].name ? t("path.connected", { name: called(t, connected[0]) }) : t("path.connected_nameless")}</p>
            {connectedHelp}
          </div>
        )}
        {trialAddress}
        {made?.kind === "trial" && !waiting && !connected.some((a) => a.kind === "trial") && waitingHelp}
        {unknown /* connections nobody here made: shown whenever there are any, to be revoked */}
        <details class="link-more">
          <summary>{t("path.more")}</summary>
          {signedIn && !toConnect && !waiting && !full && (
            <>{howLong}<button class="btn text" disabled={busy} onClick={() => create("account")}><Icon name="link-variant" />{t("link.connect_another")}</button></>
          )}
          <section class="link-trial">
            <h4>{t("link.trial.title")}</h4>
            <p class="muted">{t("link.trial.body")}</p>
            {!signedIn && <p class="muted">{t("link.identity.consent")}</p>}
            {consentLine}
            <button class="btn text" disabled={busy || !current || full} onClick={() => create("trial")}><Icon name="link-variant" />{t("link.trial.create")}</button>
          </section>
          {(open.some((a) => a.first_seen !== null) || !!status?.ending?.length) && (
            <section class="link-list" aria-labelledby="df-link-list">
              <h4 id="df-link-list">{t("link.list")}</h4>
              <ul class="plain">{list(open.filter((a) => a.first_seen !== null)) /* the waiting one is the step above, with its Cancel */}</ul>
            </section>
          )}
          {full && <p class="muted" role="status">{t("link.full", { n: status?.max ?? 4 })}</p>}
          {claimField}
          {identity}
        </details>
        {claiming && <Claim source={claiming} onClose={() => setClaiming(null)} onDone={() => { setPasted(""); refresh(); }} />}
        {error && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{error}</span></div>}
      </div>
    );
  }

  return (
    <div class="link-panel">
      {warnings}

      {/* The way the page leads with: sign in, then connect. */}
      <section class="link-main" aria-label={t("link.main.title")}>
        {howTo && <McpAddress address={status?.address ?? ""} />}
        {howTo && <h3>{t("link.main.title")}</h3>}
        {signedIn ? (
          <p class="link-who" role="status"><Icon name="account" />{t("link.signed_in", { name: signedIn.name ?? "?" })}</p>
        ) : account === "signed_out" ? (
          <>
            <p role="status">{t("link.sign_in_ended")}</p>
            <SignInButton label={t("link.sign_in_again")} onDone={refresh} />
          </>
        ) : account ? (
          <p role="status">{t("link.sign_in_unsure")} <button class="btn text" onClick={refresh}>{t("link.sign_in_check")}</button></p>
        ) : (
          <>
            <p class="muted">{t("link.sign_in_why")}</p>
            <SignInButton label={t("link.sign_in")} onDone={refresh} />
          </>
        )}
        <p class="link-sum"><Icon name="information-outline" /><span>{t("path.reads")}</span></p>
        {signedIn && (
          <>
            {howLong}
            <div class="acts">
              <button class="btn" disabled={busy || full || !!waiting} onClick={() => create("account")}><Icon name="link-variant" />{t(open.some((a) => a.kind === "account" && !waits(a)) ? "link.connect_another" : "link.connect")}</button>
            </div>
            {waiting?.expires_at ? <div class="alert" role="status"><Icon name="information-outline" /><span>{t("link.connect.waiting", { time: formatTime(hass, waiting.expires_at * 1000, { date: true }) })}</span></div>
              : <p class="muted">{t("link.connect.hint")}</p>}
          </>
        )}
        {full && <p class="muted" role="status">{t("link.full", { n: status?.max ?? 4 })}</p>}
      </section>

      {/* Smaller, below it, with its own disclaimer: trying without an account. */}
      <details class="link-trial">
        <summary>{t("link.trial.title")}</summary>
        <p class="muted">{t("link.trial.body")}</p>
        {designId !== null && (
          <div class="fld">
            <label><input type="radio" name="df-link-pad" checked={withDesign} onChange={() => setWithDesign(true)} /> {t("link.edit_this")}</label>
            <label><input type="radio" name="df-link-pad" checked={!withDesign} onChange={() => setWithDesign(false)} /> {t("link.empty")}</label>
          </div>
        )}
        {withDesign && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("link.design_sent")}</span></div>}
        {!signedIn && <p class="muted">{t("link.identity.consent")}</p>}
        <div class="acts">
          <button class="btn text" disabled={busy || !current || full} onClick={() => create("trial")}><Icon name="link-variant" />{t("link.trial.create")}</button>
        </div>
      </details>
      {/* Outside the fold: a trial link is shown once, so collapsing the section must not take it away. */}
      {trialAddress}

      {shown && (
        <details class="link-more">
          <summary>{t("link.change")}</summary>
          {open.some((a) => !waits(a)) && <p role="note">{t("link.change.connected")}</p>}
          {boxes(shown, { ...shown.consent, ...consent })}
        </details>
      )}

      {howTo && (
        <>
          <p>{t("link.add")}</p>
          <ul class="plain">
            <li>{t("link.add.claude")}</li>
            <li>{t("link.add.chatgpt")}</li>
            <li>{t("link.add.other")}</li>
          </ul>
        </>
      )}

      {/* One list, both kinds, one Revoke each (HA-105). */}
      <section class="link-list" aria-labelledby="df-link-list">
        <h3 id="df-link-list">{t("link.list")}</h3>
        {open.length === 0 && !status?.ending?.length ? <p class="muted">{t("link.list.none")}</p> : (
          <ul class="plain">{list(open)}</ul>
        )}
        {unknown}
      </section>

      {claimField}
      {identity}
      {claiming && <Claim source={claiming} onClose={() => setClaiming(null)} onDone={() => { setPasted(""); refresh(); }} />}
      {error && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{error}</span></div>}
    </div>
  );
}
