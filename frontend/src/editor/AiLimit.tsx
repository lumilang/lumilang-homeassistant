/* What the person's AI is limited to (@req HA-290): a warning where its output limit is known to be too small for the
 * use, and the way to the steps that raise it. Nothing is blocked, and an unknown limit says nothing. */
import { useEffect, useState } from "preact/hooks";
import { useApp } from "../context";
import { Icon } from "../ui/Icon";

export interface Limit { model: string | null; limit: number | null; small: boolean; /** Ollama's context where it is too small for the use, and what that needs. */ context?: number; needs?: number; /** It is what the integration sends while nobody chose one. */ default_limit?: boolean; /** Its maker sells the model as a small one; null: not known. */ small_model?: boolean | null; /** Home Assistant's page with this agent's settings. */ settings?: string | null }

/** The documentation's steps for each AI integration, in the person's language (lumilang-web `HaAi.astro`). */
export const limitDocs = (language?: string) => `https://lumilang.ai${language?.startsWith("de") ? "/de" : ""}/home-assistant/ai/#token-limit`;

export function LimitDocs() {
  const { t, hass } = useApp();
  return <a class="btn text" href={limitDocs(hass.language)} target="_blank" rel="noopener">{t("ai.limit.how")}</a>;
}

/** The limit of this agent or AI task; null while unread, and where Home Assistant does not tell it. */
export function useLimit(agent: string): Limit | null {
  const { hass } = useApp();
  const [got, setGot] = useState<{ agent: string; limit: Limit } | null>(null);
  useEffect(() => {
    let live = true;
    if (agent) hass.callWS<Limit>({ type: "lumilang/draft/limit", agent }).then((limit) => { if (live) setGot({ agent, limit }); }).catch(() => {});
    return () => { live = false; };
  }, [agent]);
  return got?.agent === agent && got.limit?.small ? got.limit : null;
}

/** The warning itself, for a limit `useLimit` found small. `of`: the conversation agent of Ask AI, or the AI task that draws. */
export function LimitWarning({ limit, of }: { limit: Limit | null; of: "agent" | "task" }) {
  const { t, hass } = useApp();
  if (!limit) return null;
  return (
    <div class="alert warn ai-limit" role="note" style={{ flexWrap: "wrap", marginBottom: "12px" }}>
      <Icon name="alert-circle-outline" />
      <span style={{ flex: "1 1 200px", minWidth: 0 }}>{t(of === "agent" ? "ai.limit.agent" : "ai.limit.task", { model: limit.model ?? t("ai.limit.no_model"), limit: (limit.limit ?? 0).toLocaleString(hass.language) })}</span>
      <LimitDocs />
    </div>
  );
}
