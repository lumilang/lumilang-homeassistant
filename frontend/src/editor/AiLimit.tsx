/* How long the person's AI may answer (@req HA-290): where Home Assistant tells that this is too short for whole screens, a
 * warning stands beside the field before anything is asked, with the steps to change it; it goes by itself once that is
 * done. Nothing is blocked, and an unknown limit says nothing until an answer was cut off. */
import { useEffect, useState } from "preact/hooks";
import { useApp } from "../context";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";

export interface Limit { model: string | null; limit: number | null; small: boolean; /** The agent's row on Home Assistant's page, whose gear holds the limit. */ name?: string | null; /** That page. */ settings?: string | null }

/** What the person is told to set: whole screens took up to 11,516 output tokens. */
export const ADVICE = 30_000;
/** How often a limit that is too small is read again, so that the warning goes once the person has raised it. */
const AGAIN_MS = 4000;

/** The documentation's steps for each AI integration, in the person's language (lumilang-web `HaAi.astro`). */
export const limitDocs = (language?: string) => `https://lumilang.ai${language?.startsWith("de") ? "/de" : ""}/home-assistant/ai/#token-limit`;

/** The limit of this agent or AI task; null while unread. One that is too small is read again until it is not. */
export function useLimit(agent: string): Limit | null {
  const { hass, t, toast } = useApp();
  const [got, setGot] = useState<{ agent: string; limit: Limit } | null>(null);
  const small = got?.agent === agent && got.limit.small;
  useEffect(() => {
    if (!agent) return;
    let live = true;
    const read = () => { if (!document.hidden) hass.callWS<Limit>({ type: "lumilang/draft/limit", agent }).then((limit) => {
      if (!live || !limit || (small && limit.limit === null)) return;
      if (small && !limit.small) toast?.(t("ai.limit.done"));
      setGot({ agent, limit });
    }).catch(() => {}); };
    // While Home Assistant starts the integration again a limit may not be readable: that is not a raised one.
    if (!small) read();
    const timer = small ? setInterval(read, AGAIN_MS) : undefined;
    if (small) document.addEventListener("visibilitychange", read);
    return () => { live = false; clearInterval(timer); document.removeEventListener("visibilitychange", read); };
  }, [agent, small]);
  return got?.agent === agent ? got.limit : null;
}

export function LimitDocs() {
  const { t, hass } = useApp();
  return <a class="btn text" href={limitDocs(hass.language)} target="_blank" rel="noopener">{t("ai.limit.docs")}</a>;
}

/** The button to the steps, and the steps: Home Assistant's own names for each switch and field, and its page. */
export function LimitSteps({ limit }: { limit: Limit | null }) {
  const { t, hass } = useApp();
  const [open, setOpen] = useState(false);
  const advice = ADVICE.toLocaleString(hass.language), known = !!limit?.settings, done = known && !limit!.small;
  return <>
    <button type="button" class="btn" onClick={() => setOpen(true)}>{t("ai.limit.how", { advice })}</button>
    {open && (
      <Dialog title={t("ai.limit.title")} onClose={() => setOpen(false)} footer={<>
        <button type="button" class={done ? "btn" : "btn text"} onClick={() => setOpen(false)}>{t("common.close")}</button>
        {known && !done && <a class="btn" href={limit!.settings!} target="_blank" rel="noopener">{t("ai.limit.open")}</a>}
      </>}>
        {done ? <div class="alert ok" role="status"><Icon name="check-circle" /><span>{t("ai.limit.done")}</span></div> : <>
          <p style={{ marginTop: 0 }}>{t(known ? "ai.limit.what" : "ai.limit.what_unknown", { advice })}</p>
          {known && <ol class="steps">
            <li>{t("ai.limit.step_open", { name: limit!.name ?? limit!.model ?? "" })}</li>
            <li>{t("ai.limit.step_switch")}</li>
            <li>{t("ai.limit.step_set", { advice: String(ADVICE) })}</li>
            <li>{t("ai.limit.step_end")}</li>
          </ol>}
          <p class="fine"><a href={limitDocs(hass.language)} target="_blank" rel="noopener">{t("ai.limit.docs")}</a></p>
        </>}
      </Dialog>
    )}
  </>;
}

/** The warning itself, beside the field and before anything is asked. */
export function LimitWarning({ limit }: { limit: Limit | null }) {
  const { t, hass } = useApp();
  if (!limit?.small) return null;
  return (
    <div class="alert warn ai-limit" role="note">
      <Icon name="alert-circle-outline" />
      <span>{t("ai.limit.short", { limit: (limit.limit ?? 0).toLocaleString(hass.language), advice: ADVICE.toLocaleString(hass.language) })}</span>
      <LimitSteps limit={limit} />
    </div>
  );
}
