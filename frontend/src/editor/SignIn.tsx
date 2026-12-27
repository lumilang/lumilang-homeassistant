/* One press signs in to LumiLang (HA-42): the integration starts its own device grant, LumiLang's sign-in page opens in
 * a new tab, and this page goes on by itself once the person has approved there. No Home Assistant page, menu or
 * confirmation in between: Home Assistant's "add integration" route always asks first. @req HA-42 */
import { useEffect, useRef, useState } from "preact/hooks";
import type { SignIn } from "../api/types";
import { useApp } from "../context";
import { Icon } from "../ui/Icon";

/** How often a waiting sign-in is asked whether the person has approved it. */
export const SIGN_IN_POLL_MS = 2000;

type Waiting = Extract<SignIn, { state: "waiting" }>;
const REASONS = ["cannot_connect", "link_denied", "link_expired", "wrong_account", "cloud_insecure", "already_linked"] as const;
const known = (reason: string | null): reason is (typeof REASONS)[number] => (REASONS as readonly (string | null)[]).includes(reason);

/** Only a web address is ever put into the new tab: a `javascript:` one would run as Home Assistant itself. */
export const webAddress = (url: unknown): url is string => {
  try { return typeof url === "string" && ["http:", "https:"].includes(new URL(url).protocol); } catch { return false; }
};

export function SignInButton({ label, onDone }: { label: string; onDone: () => void }) {
  const { api, t } = useApp();
  const [waiting, setWaiting] = useState<Waiting | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const live = useRef<string | null>(null); // the flow this button started and has not seen end
  const cancel = () => {
    const id = live.current;
    live.current = null;
    setWaiting(null);
    if (id) api.accountSignIn!(id, true).catch(() => {}); // ends it on the server; a grant already fetched is revoked
  };
  useEffect(() => cancel, []); // leaving the page ends a sign-in still waiting
  const failed = (reason: string | null) =>
    setError(known(reason) ? t(`signin.failed.${reason}`) : t("signin.failed.other", { reason: reason ?? "?" }));
  const settle = (s: SignIn) => {
    if (s.state === "waiting") return;
    live.current = null;
    setWaiting(null);
    if (s.state === "done") onDone();
    else failed(s.reason);
  };
  const start = async () => {
    // Opened within the press, so no pop-up blocker stops it; it is sent to the sign-in once the address is known.
    const tab = window.open("", "_blank");
    setBusy(true);
    setError(null);
    try {
      const s = await api.accountSignIn!();
      if (s.state === "waiting" && webAddress(s.url)) {
        if (tab) {
          tab.opener = null; // the sign-in page gets no handle on Home Assistant's window
          tab.location.href = s.url;
        }
        live.current = s.flow_id;
        setWaiting(s);
      } else if (s.state === "waiting") {
        tab?.close();
        live.current = s.flow_id;
        cancel();
        failed("cannot_connect");
      } else {
        tab?.close();
        settle(s);
      }
    } catch (e: any) {
      tab?.close();
      setError(e.message);
    }
    setBusy(false);
  };
  useEffect(() => {
    if (!waiting) return;
    let on = true, timer = 0;
    const ask = () => {
      timer = window.setTimeout(async () => {
        try {
          const s = await api.accountSignIn!(waiting.flow_id);
          if (!on) return;
          if (s.state === "waiting") ask();
          else settle(s);
        } catch (e: any) {
          if (on) { live.current = null; setWaiting(null); setError(e.message); }
        }
      }, SIGN_IN_POLL_MS);
    };
    ask();
    return () => { on = false; clearTimeout(timer); };
  }, [waiting?.flow_id]);
  return (
    <div class="sign-in">
      {waiting ? (
        <div class="alert" role="status">
          <Icon name="account" />
          <span>
            {t("signin.waiting", { code: waiting.code })}{" "}
            <a class="btn text" href={waiting.url ?? undefined} target="_blank" rel="noopener noreferrer">{t("signin.open")}</a>
            <button class="btn text" onClick={cancel}>{t("common.cancel")}</button>
          </span>
        </div>
      ) : (
        <button class="btn" disabled={busy} onClick={start}><Icon name="account" />{label}</button>
      )}
      {error && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{error}</span></div>}
    </div>
  );
}
