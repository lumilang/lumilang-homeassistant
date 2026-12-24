/* "Connect an assistant" (display-fleet HA-80): the person sees exactly what a temporary link would share, accepts it,
 * and gets the link once. The assistant only reads that list and asks for checks; it never makes Home Assistant act.
 * Provisional until the account sign-in replaces the link.  @req HA-80 */
import { useEffect, useRef, useState } from "preact/hooks";
import type { ClaimSource, LinkConsent, LinkPreview, LinkStatus } from "../api/types";
import { useApp } from "../context";
import { formatTime, useDomainTitles } from "../hass";
import { Claim } from "./Claim";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";

/** Time left as m:ss, or h:mm:ss from an hour up. */
export function timeLeft(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const pad = (n: number) => String(n).padStart(2, "0");
  return s >= 3600 ? `${Math.floor(s / 3600)}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}` : `${Math.floor(s / 60)}:${pad(s % 60)}`;
}

const toggle = (list: string[], x: string, on: boolean) => (on ? [...new Set([...list, x])] : list.filter((y) => y !== x));

/**
 * The link itself: what it shares, Create, the link shown once with Copy and its countdown, and the links open now.
 * `designId` null: the assistant starts on an empty page (Connect your own AI's page offers no design to edit).
 */
export type MadeLink = { link_id: string; url: string; expires_at: number };

export function LinkPanel({ designId, howTo = true, compact = false, onStatus, made: heldMade, onMade }: {
  designId: string | null;
  howTo?: boolean;
  /** What it shares as one line, the boxes behind "Change what it shares": the page leads with Create, not the list. */
  compact?: boolean;
  /** Each status read, and the link once made: the page says where the connection is. */
  onStatus?: (s: LinkStatus) => void;
  /** The link just made, held by the page (with `onMade`): it stays shown with Copy while the page changes around it
   * (the first version arriving, the connection card re-rendered) until the person revokes it or leaves the page. */
  made?: MadeLink | null;
  onMade?: (m: MadeLink | null) => void;
}) {
  const { api, t, toast, hass } = useApp();
  const [status, setStatus] = useState<LinkStatus | null>(null);
  const [withDesign, setWithDesign] = useState(designId !== null);
  const [consent, setConsent] = useState<Partial<LinkConsent> | undefined>(undefined);
  const [shown, setShown] = useState<LinkPreview | null>(null);
  const [ownMade, setOwnMade] = useState<MadeLink | null>(null);
  const made = onMade ? heldMade ?? null : ownMade;
  const setMade = onMade ?? setOwnMade;
  const [copied, setCopied] = useState(false);
  const [manual, setManual] = useState(false);
  const [now, setNow] = useState(() => Date.now() / 1000);
  const urlBox = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [claiming, setClaiming] = useState<ClaimSource | null>(null);
  const [pasted, setPasted] = useState("");
  const refresh = () => api.linkStatus?.().then((s) => { setStatus(s); onStatus?.(s); }).catch((e) => setError(e.message));
  useEffect(() => void refresh(), []);
  useEffect(() => {
    if (!status?.enabled) return;
    setShown(null);
    api.linkPreview?.(withDesign ? designId : null, consent).then(setShown).catch((e) => setError(e.message));
  }, [withDesign, consent, status?.enabled]);
  useEffect(() => {
    if (!made) return;
    const id = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(id);
  }, [made]);
  const open = status?.links ?? [];
  const copy = async () => {
    urlBox.current?.select();
    try {
      if (!navigator.clipboard?.writeText) throw new Error("no clipboard");
      await navigator.clipboard.writeText(made!.url);
      setCopied(true);
      setManual(false);
      setTimeout(() => setCopied(false), 3000);
    } catch {
      setManual(true);
    }
  };
  const create = async () => {
    if (!shown) return;
    setBusy(true);
    setError(null);
    try {
      // The assistant draws in HA's look as this person sees it: light or dark.
      const dark = hass?.themes?.darkMode, design = withDesign ? designId : null;
      setMade(await (dark === undefined ? api.linkCreate!(design, shown.consent, shown.sha) : api.linkCreate!(design, shown.consent, shown.sha, dark ? "dark" : "light")));
      refresh();
    } catch (e: any) {
      setError(e.message);
    }
    setBusy(false);
  };
  const revoke = async (id: string) => {
    try { await api.linkRevoke!(id); setMade(null); refresh(); toast(t("link.revoked")); } catch (e: any) { setError(e.message); }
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
  // `identity`: say what Home Assistant signs in as (the compact card says it beside Create already).
  const boxes = (shown: LinkPreview, identity = true) => (
    <div class="consent">
      <p>{t("link.shares")}</p>
      <ul class="plain">
        {shown.domains.map((d) => (
          <li><label><input type="checkbox" checked={d.ticked} onChange={(e) => setConsent({ ...shown.consent, domains: toggle(shown.consent.domains, d.domain, (e.target as HTMLInputElement).checked) })} /> {domainTitle(d.domain)} ({d.count})</label></li>
        ))}
      </ul>
      {shown.safety.length > 0 && (
        <>
          <p>{t("link.safety")}</p>
          <ul class="plain">
            {shown.safety.map((d) => (
              <li><label><input type="checkbox" checked={d.ticked} onChange={(e) => setConsent({ ...shown.consent, safety: toggle(shown.consent.safety, d.group, (e.target as HTMLInputElement).checked) })} /> {d.group} ({d.count})</label></li>
            ))}
          </ul>
        </>
      )}
      <label><input type="checkbox" checked={shown.consent.names} onChange={(e) => setConsent({ ...shown.consent, names: (e.target as HTMLInputElement).checked })} /> {t("link.names")}</label>
      <label><input type="checkbox" checked={shown.consent.areas} onChange={(e) => setConsent({ ...shown.consent, areas: (e.target as HTMLInputElement).checked })} /> {t("link.areas")}</label>
      <p class="muted">{t("link.never")}</p>
      {identity && status?.identity?.kind === "installation" && <p class="muted">{t("link.identity.consent")}</p>}
      <details>
        <summary>{t("link.exact")}</summary>
        <pre style={{ maxHeight: "16em", overflow: "auto" }}>{JSON.stringify(shown.catalog, null, 1)}</pre>
      </details>
    </div>
  );
  const at = (s: number) => formatTime(hass, s * 1000);
  return (
    <div class="link-panel">
      {status?.insecure && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("link.insecure")}</span></div>}
      {status?.identity?.renewed?.why === "restored" && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("link.identity.restored", { time: new Date(status.identity.renewed.at * 1000).toLocaleString() })}</span></div>}
      {status && !status.enabled && (
        <>
          <div class="alert" role="status"><Icon name="information-outline" /><span>{t("link.off")}</span></div>
          <div class="acts"><button class="btn" disabled><Icon name="link-variant" />{t("link.create")}</button></div>
        </>
      )}
      {made && (
        <div class="fld">
          <label for="df-link-url">{t("link.url", { time: at(made.expires_at) })}</label>
          <input id="df-link-url" ref={urlBox} readOnly value={made.url} onFocus={(e) => (e.target as HTMLInputElement).select()} />
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button class="btn" onClick={copy}><Icon name={copied ? "check" : "content-copy"} />{copied ? t("link.copied") : t("link.copy")}</button>
            <button class="btn text" onClick={() => revoke(made.link_id)}>{t("link.revoke")}</button>
          </div>
          {manual && <p class="muted" role="status">{t("link.copy_manual")}</p>}
          <p role="timer">{made.expires_at > now ? t("link.expires_in", { time: timeLeft(made.expires_at - now) }) : t("link.expired")}</p>
          <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("link.warn_url")}</span></div>
          <p class="muted">{t("link.once")}</p>
          {howTo && (
            <>
              <p>{t("link.how")}</p>
              <ul class="plain">
                <li>{t("link.how.claude")}</li>
                <li>{t("link.how.chatgpt")}</li>
                <li>{t("link.how.other")}</li>
              </ul>
            </>
          )}
        </div>
      )}
      {status?.enabled && !made && (
        <>
          {designId !== null && (
            <div class="fld">
              <label><input type="radio" name="df-link-pad" checked={withDesign} onChange={() => setWithDesign(true)} /> {t("link.edit_this")}</label>
              <label><input type="radio" name="df-link-pad" checked={!withDesign} onChange={() => setWithDesign(false)} /> {t("link.empty")}</label>
            </div>
          )}
          {withDesign && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{t("link.design_sent")}</span></div>}
          {compact ? (
            <>
              {shown && <p class="link-sum"><Icon name="information-outline" /><span>{t("link.shares_summary", { n: shown.domains.filter((d) => d.ticked).reduce((n, d) => n + d.count, 0), domains: shown.domains.filter((d) => d.ticked).map((d) => domainTitle(d.domain)).join(", ") })}</span></p>}
              {status.identity?.kind === "installation" && <p class="muted">{t("link.identity.consent")}</p>}
              {open.length > 0 && <p class="muted" role="note">{t("link.lost")}</p>}
              <div class="acts">
                <button class={open.length ? "btn text" : "btn"} disabled={busy || !shown || open.length >= 2} onClick={create}><Icon name="link-variant" />{open.length ? t("link.create_another") : t("link.create")}</button>
              </div>
              {shown && (
                <details class="link-more">
                  <summary>{t("link.change")}</summary>
                  {boxes(shown, false)}
                </details>
              )}
            </>
          ) : (
            <>
              {shown && boxes(shown)}
              <div class="acts">
                <button class="btn" disabled={busy || !shown || open.length >= 2} onClick={create}><Icon name="link-variant" />{t("link.create")}</button>
              </div>
            </>
          )}
        </>
      )}
      {open.some((l) => l.id !== made?.link_id) && (
        <ul class="plain">
          {open.filter((l) => l.id !== made?.link_id).map((l) => (
            <li>
              {t("link.open", { time: at(l.expires_at) })}{l.first_seen ? ` · ${t("link.connected")}` : ""}{l.others ? ` · ${t("link.others", { n: String(l.others) })}` : ""}
              {l.missed > 0 && <> · {t("link.missed", { n: String(l.missed) })} <button class="btn text" onClick={() => catchUp(l.id)}>{t("link.catch_up")}</button></>}
              {l.pad_gone && <> · {t("link.pad_gone")}</>}
              {api.claimReview && <button class="btn text" onClick={() => setClaiming({ link_id: l.id })}>{t("claim.hand_over")}</button>}
              <button class="btn text" onClick={() => revoke(l.id)}>{t("link.revoke")}</button>
            </li>
          ))}
        </ul>
      )}
      {api.claimReview && status?.enabled && (
        <div class="fld">
          <label for="df-claim-url">{t("claim.from_url")}</label>
          <input id="df-claim-url" value={pasted} onInput={(e) => setPasted((e.target as HTMLInputElement).value)} />
          <button class="btn text" disabled={!pasted.trim()} onClick={() => setClaiming({ url: pasted.trim() })}>{t("claim.review")}</button>
        </div>
      )}
      {status?.identity && api.linkResetIdentity && (
        <details class="link-identity">
          <summary>{t("link.identity.title")}</summary>
          <p>{t(status.identity.kind === "account" ? "link.identity.account" : "link.identity.what")}</p>
          {status.identity.renewed?.why === "reset" && <p class="muted">{t("link.identity.was_reset", { time: new Date(status.identity.renewed.at * 1000).toLocaleString() })}</p>}
          <button class={`btn ${confirming ? "" : "text"}`} disabled={busy} onClick={resetIdentity}><Icon name="account" />{t(confirming ? "link.identity.confirm" : "link.identity.reset")}</button>
        </details>
      )}
      {claiming && <Claim source={claiming} onClose={() => setClaiming(null)} onDone={() => { setPasted(""); refresh(); }} />}
      {error && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{error}</span></div>}
    </div>
  );
}

/** The editor's dialog: the link for this design, and the way to what the assistant drew. */
export function LinkSheet({ designId, onClose, onHistory }: { designId: string; onClose: () => void; onHistory: () => void }) {
  const { t } = useApp();
  return (
    <Dialog title={t("link.title")} onClose={onClose} footer={<>
      <button class="btn text" onClick={onHistory}>{t("assist.title")}</button>
      <button class="btn text" onClick={onClose}>{t("link.close")}</button>
    </>}>
      <p class="muted" style={{ marginTop: 0 }}>{t("link.body")}</p>
      <LinkPanel designId={designId} />
    </Dialog>
  );
}
