/* The LumiLang account at the top of Designs (HA-42): an invitation to connect while none is linked, who is signed in
 * once one is, with Unlink, and a new sign-in when it has lapsed. An integration without the command shows nothing.
 * @req HA-42 HA-163 */
import { useEffect, useRef, useState } from "preact/hooks";
import type { Account } from "../api/types";
import { useApp } from "../context";
import { SignInButton } from "../editor/SignIn";
import { Icon } from "../ui/Icon";

/** ms before an account the service has not confirmed yet is asked again, this many times. */
export const ASK_AGAIN_MS = 3000, ASK_AGAIN = 3;

export function AccountCard() {
  const { api, t, toast, confirm } = useApp();
  // undefined: not asked yet (or can't be), so nothing is claimed; null: no account is linked.
  const [account, setAccount] = useState<Account | null | undefined>(undefined);
  const asked = useRef(0);
  const load = () => { api.account?.().then(setAccount).catch(() => {}); };
  useEffect(load, [api]);
  // Right after a sign-in or a restart the service has not confirmed it yet: asked again shortly.
  useEffect(() => {
    if (account?.state !== "unreachable" || asked.current >= ASK_AGAIN) return;
    const id = setTimeout(() => { asked.current++; load(); }, ASK_AGAIN_MS);
    return () => clearTimeout(id);
  }, [account]);
  if (account === undefined) return null;
  const signedIn = () => { asked.current = 0; load(); };
  const unlink = async () => {
    if (!(await confirm({ title: t("panels.unlink_title"), body: t("panels.unlink_body"), ok: t("panels.unlink"), cancel: t("common.cancel"), danger: true }))) return;
    try {
      await api.unlinkAccount?.();
      setAccount(null);
    } catch (e: any) {
      toast(t("common.error", { reason: e?.message ?? String(e) }));
    }
  };
  const name = account?.name ?? "?";
  if (!account) {
    return (
      <section class="card account invite" aria-label={t("account.title")}>
        <span class="pico"><Icon name="account" /></span>
        <span class="pmeta">
          <b>{t("account.title")}</b>
          <span class="muted">{t("account.why")}</span>
        </span>
        {api.accountSignIn && <SignInButton label={t("account.connect")} onDone={signedIn} />}
      </section>
    );
  }
  const lapsed = account.state === "signed_out";
  return (
    <section class={`card account${lapsed ? " lapsed" : ""}`} aria-label={t("account.title")}>
      <span class="pico"><Icon name={lapsed ? "alert-circle-outline" : "account"} /></span>
      <span class="pmeta">
        <b>{t("account.title")}</b>
        <span class="muted" role="status">{lapsed ? t("account.lapsed") : account.state === "unreachable" ? t("account.unreachable", { name }) : t("panels.signed_in", { name })}</span>
      </span>
      <span class="pacts">
        {lapsed && api.accountSignIn && <SignInButton label={t("link.sign_in_again")} onDone={signedIn} />}
        {api.unlinkAccount && <button class="btn text" onClick={unlink}>{t("panels.unlink")}</button>}
      </span>
    </section>
  );
}
