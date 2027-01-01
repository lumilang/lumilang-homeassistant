/* How long the person's AI may answer (@req HA-290): where Home Assistant tells that this is too short for whole screens, a
 * warning stands beside the field before anything is asked, with the steps to change it; it goes by itself once that is
 * done. With such a limit no wish is sent, since the answer would mostly be cut off and billed: Send opens the steps, says
 * why, and sends the wish once the limit is raised. An unknown limit says nothing and stops nothing until an answer was cut off. */
import { useEffect, useRef, useState } from "preact/hooks";
import { useApp } from "../context";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";

export interface Limit { model: string | null; limit: number | null; small: boolean; /** The agent's row on Home Assistant's page, whose gear holds the limit. */ name?: string | null; /** That page. */ settings?: string | null }

/** What the person is told to set, from and to: whole screens took up to 11,516 output tokens. The least is what the
 * integration asks for (NEEDS in ai_limits.py; tests/test_ai_limits.py holds the two together). */
const LEAST = 15_000;
export const ADVICE = 30_000;
/** How often a limit that is too small is read again, so that the warning goes once the person has raised it. */
const AGAIN_MS = 4000;
/** Reads in a row without a limit before it counts as unknown: Home Assistant may only be starting the integration again. */
const BLANKS = 5;

/** The documentation's steps for each AI integration, in the person's language (lumilang-web `HaAi.astro`). */
export const limitDocs = (language?: string) => `https://lumilang.ai${language?.startsWith("de") ? "/de" : ""}/home-assistant/ai/#token-limit`;

/** The limit of this agent or AI task; null while unread. It is read again when the person comes back to the page, and every
 * few seconds while it is too small or `watch` (an answer was cut off, the steps are open). */
export function useLimit(agent: string, watch = false): Limit | null {
  const { hass, t, toast } = useApp();
  const [got, setGot] = useState<{ agent: string; limit: Limit } | null>(null);
  const watched = useRef(watch), wake = useRef<() => void>();
  watched.current = watch;
  useEffect(() => {
    if (!agent) return;
    let live = true, asked = 0, blanks = 0, seen: Limit | null = null, timer: ReturnType<typeof setTimeout> | undefined;
    const read = async () => {
      clearTimeout(timer);
      const me = ++asked;
      let lost = false;
      const limit = await hass.callWS<Limit>({ type: "lumilang/draft/limit", agent }).catch(() => { lost = true; return null; });
      if (!live || me !== asked) return;
      const told = limit?.limit != null;
      blanks = told ? 0 : lost && seen?.small ? blanks : blanks + 1;  // while Home Assistant is away, a small limit stays as it was
      if (told || !seen?.small || blanks >= BLANKS) {
        if (told && seen?.small && !limit!.small) toast?.(t("ai.limit.done"));
        if (limit || seen) setGot({ agent, limit: (seen = limit ?? { model: null, limit: null, small: false }) });
      }
      if (seen?.small || watched.current || (blanks > 0 && blanks < BLANKS)) timer = setTimeout(again, AGAIN_MS);
    };
    const again = () => { if (!document.hidden) void read(); };
    wake.current = again;
    void read();
    document.addEventListener("visibilitychange", again);
    return () => { live = false; clearTimeout(timer); document.removeEventListener("visibilitychange", again); };
  }, [agent]);
  useEffect(() => { if (watch) wake.current?.(); }, [watch]);
  return got?.agent === agent ? got.limit : null;
}

/** Whether the limit was raised since an answer was cut off or the steps were opened, and not large already. */
const raised = (from: Limit | null, now: Limit | null) => from?.limit != null && now?.limit != null && !now.small && now.limit > from.limit;
const large = (limit: Limit | null) => (limit?.limit ?? 0) >= ADVICE;

/** The way out beside a cut-off answer: the button to the steps, or that the limit was raised since. */
export function CutKey({ limit, onOpen }: { limit: Limit | null; onOpen: () => void }) {
  const { t } = useApp();
  const from = useRef(limit);
  from.current ??= limit;
  if (raised(from.current, limit)) return <strong>{t("ai.limit.done")}</strong>;
  return <button type="button" class="btn" onClick={onOpen}>{large(limit) ? t("ai.limit.what_now") : t("ai.limit.how")}</button>;
}

/** Why an answer brought nothing: it was cut off, it could not be used, or the AI's service gave none. */
export type Bad = "cut" | "poor" | "service";

/** What goes with the sentence about a bad answer (@req HA-185): the steps to longer answers where that is the reason;
 * the AI's page in Home Assistant where its service gave none. */
export function BadWay({ bad, limit, onOpen }: { bad: Bad | null; limit: Limit | null; onOpen: () => void }) {
  const { t } = useApp();
  if (bad === "cut") return <CutKey limit={limit} onOpen={onOpen} />;
  if (bad === "service") return <a class="btn" href={limit?.settings ?? "/config/integrations/dashboard"} target="_blank" rel="noopener">{t("ai.limit.open")}</a>;
  return null;
}

/** That sentence in a window, right below the field and brought into view: on a phone the window may be scrolled. */
export function BadAnswer({ said, onClose, ...way }: { said: string; bad: Bad | null; limit: Limit | null; onOpen: () => void; onClose: () => void }) {
  const { t } = useApp();
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { box.current?.scrollIntoView?.({ block: "nearest" }); }, [said]);
  return (
    <div class="alert warn bad" role="alert" ref={box}>
      <Icon name="alert-circle-outline" /><span>{said}</span>
      <button type="button" class="icb" aria-label={t("common.close")} title={t("common.close")} onClick={onClose}><Icon name="close" /></button>
      <BadWay {...way} />
    </div>
  );
}

/** The steps: Home Assistant's own names for each switch and field, and its page. It stands beside the form, the message and
 * the dialog it is opened from, never inside; `field` gets the focus where the button that opened it is gone by then.
 * `onSend`: it was opened by Send, which sent nothing; it sends the wish once the limit allows it. */
export function LimitDialog({ limit: now, field, onSend, onClose }: { limit: Limit | null; field?: () => HTMLElement | null | undefined; onSend?: () => void; onClose: () => void }) {
  const { t, hass } = useApp();
  const from = useRef(now), key = useRef<HTMLButtonElement>(null);
  from.current ??= now;
  const limit = onSend && now?.limit == null ? from.current : now, sends = !!onSend && !now?.small;  // held: a limit that went unknown stops nothing, and its steps stay
  const least = LEAST.toLocaleString(hass.language), advice = ADVICE.toLocaleString(hass.language), known = !!limit?.settings, done = raised(from.current, limit), high = !done && large(limit);
  useEffect(() => { if (done) key.current?.focus(); }, [done]);  // the link that was used to get there is gone
  const close = () => {
    onClose();
    setTimeout(() => {
      const to = field?.(), at = (to?.getRootNode() as Document | ShadowRoot | undefined)?.activeElement;
      if (to && (!at || at === document.body)) to.focus();
    });
  };
  return (
    <Dialog title={t("ai.limit.title")} onClose={close} describedBy={onSend && !done ? "df-ai-held" : undefined} footer={<>
      <button ref={sends ? undefined : key} type="button" class={!sends && (done || high) ? "btn" : "btn text"} onClick={close}>{t("common.close")}</button>
      {sends && <button ref={key} type="button" class="btn" onClick={() => { close(); onSend!(); }}><Icon name="send" />{t("ai.limit.send_now")}</button>}
      {known && !done && !high && <a class="btn" href={limit!.settings!} target="_blank" rel="noopener">{t("ai.limit.open")}</a>}
    </>}>
      {done ? <div class="alert ok" role="status"><Icon name="check-circle" /><span>{t("ai.limit.done")}</span></div>
        : high ? <p style={{ marginTop: 0 }}>{t("ai.limit.high", { limit: limit!.limit!.toLocaleString(hass.language) })}</p> : <>
          {onSend && <p id="df-ai-held" style={{ marginTop: 0 }}><strong>{t("ai.limit.held", { limit: (limit?.limit ?? 0).toLocaleString(hass.language) })}</strong></p>}
          <p style={{ marginTop: 0 }}>{t(known ? "ai.limit.what" : "ai.limit.what_unknown", { least, advice })}</p>
          {known && <ol class="steps">
            <li>{t("ai.limit.step_open", { name: limit!.name ?? limit!.model ?? "" })}</li>
            <li>{t("ai.limit.step_switch")}</li>
            <li>{t("ai.limit.step_set", { least: String(LEAST), advice: String(ADVICE) })}</li>
            <li>{t("ai.limit.step_end")}</li>
          </ol>}
          <p class="fine"><a class="own-line" href={limitDocs(hass.language)} target="_blank" rel="noopener">{t("ai.limit.docs")}</a></p>
        </>}
    </Dialog>
  );
}

/** The warning itself, beside the field and before anything is asked. `unseen` keeps its room while a message stands in its
 * place, so that nothing moves. */
export function LimitWarning({ limit, unseen, onOpen }: { limit: Limit | null; unseen?: boolean; onOpen: () => void }) {
  const { t } = useApp();
  if (!limit?.small) return null;
  return (
    <div class="alert warn ai-limit" role="note" style={unseen ? { visibility: "hidden" } : undefined}>
      <Icon name="alert-circle-outline" />
      <span>{t("ai.limit.low")}</span>
      <button type="button" class="btn" onClick={onOpen}>{t("ai.limit.how")}</button>
    </div>
  );
}

/** The documentation on which model to choose, in the person's language. */
const modelDocs = (language?: string) => limitDocs(language).replace("#token-limit", "");

/** One quiet sentence where the AI draws the screen itself with a Haiku, which does badly at it; nothing is blocked. It adds
 * tiles well, so nothing is said there. */
export function ModelHint({ limit }: { limit: Limit | null }) {
  const { t, hass } = useApp();
  if (!/haiku/i.test(limit?.model ?? "")) return null;
  return <p class="ai-note"><Icon name="information-outline" /><span>{t("ai.hint.haiku")}<a class="own-line" href={modelDocs(hass.language)} target="_blank" rel="noopener">{t("ai.hint.haiku_how")}</a></span></p>;
}
