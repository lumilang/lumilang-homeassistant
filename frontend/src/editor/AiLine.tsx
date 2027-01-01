/* The AI's own line under the design: always there, with a send button; the answer comes back as a draft to keep or
 * undo. It adds and never replaces; the sheet behind "Ask AI" is where replacing is chosen. Without an AI set up
 * it stays and says how to get one. Room is left for handing the design to the person's own assistant (a notice that
 * names it beside the line), which is not built here.  @req HA-185 */
import type { ComponentChildren } from "preact";
import { useRef, useState } from "preact/hooks";
import type { Board, Page } from "../api/types";
import { useApp } from "../context";
import { Icon } from "../ui/Icon";
import { BadWay, LimitDialog, LimitWarning, useLimit } from "./AiLimit";
import { AiSends, OwnAi, useAgents, useAsk } from "./AiSheet";

export const AI_LINE = "df-ai-line";

/** The line, its answer to keep or undo, and the way to an assistant where none is set up. */
export function AiLine({ name, board, filled, placed = [], free, drafted, opens, unseen, onDraft, onKeep, onUndo, onOwn, children }: {
  /** Gets the line and the `aside` (draft, answer, error) to put in the add buttons' place, so that nothing grows. */
  children: (ai: { line: ComponentChildren; aside: ComponentChildren }) => ComponentChildren;
  /** The glass is being tried: the line keeps its room (so the glass does not move) but is not shown or reachable. */
  unseen?: boolean;
  name: string;
  board: Board;
  /** The design has tiles of its own: a bad answer says that they are as they were. */
  filled?: boolean;
  /** The entities on the page shown: the rest of their devices goes to the AI with a wish. */
  placed?: string[];
  /** How many small tiles still fit on that page, asked when a wish is sent. */
  free?: () => number;
  /** The last answer is in the design and still unkept: the line says so, with its two choices. */
  drafted: boolean;
  /** Which devices an answer brought that can open, unlock or disarm, as a sentence: they wait for a yes. Empty for none. */
  opens?: string;
  onDraft: (pages: Page[], wish: string) => void;
  onKeep: () => void;
  onUndo: () => void;
  /** Where a person sets up their own assistant (MCP); absent where the integration has no such page. */
  onOwn?: () => void;
}) {
  const { t } = useApp();
  const { agents, agent, setAgent, broken } = useAgents();
  const [text, setText] = useState("");
  const { ask, busy, said, bad, waited, cancel, clear } = useAsk(name, board, agent, placed, free, filled);
  const [steps, setSteps] = useState<boolean | "held">(false);  // the steps to longer answers; "held": opened by a wish that was not sent
  const limit = useLimit(agent, bad === "cut" || !!steps);
  const input = useRef<HTMLInputElement>(null);
  const none = agents !== null && agents.length === 0;
  const send = async (e?: Event) => {
    e?.preventDefault();
    if (!text.trim() || busy || none || !agent) return;
    if (limit?.small) return setSteps("held");
    const pages = await ask(text, undefined, true);
    if (pages) { setText(""); onDraft(pages, text); }
  };
  // The newest word first: the wait, then why the last question brought nothing, then the draft that waits to be kept. It
  // stood before the answer once, and a second wish seemed to do nothing.  @req HA-185
  // While the answer is awaited the strip says how long, with the way to stop: in the add keys' place, so that nothing grows.
  const aside = unseen ? null : busy ? (
    <div class="alert" role="status">
      <Icon name="creation" />
      <span class="grow" title={t("ai.waiting", { s: waited })}>{t("ai.waiting_line", { s: waited })}</span>
      <button type="button" class="btn out" onClick={cancel}>{t("ai.cancel")}</button>
    </div>
  ) : said ? (
    <div class={`alert warn${bad ? " cut" : ""}`} role="alert" title={said}>
      <Icon name="alert-circle-outline" />
      <span class="grow">{said}</span>
      <BadWay key={agent} bad={bad} limit={limit} onOpen={() => setSteps(true)} />
      <button type="button" class="icb" aria-label={t("common.close")} title={t("common.close")} onClick={clear}><Icon name="close" /></button>
      {/* The wish is still in the field and can be sent again as it is, to another AI too: what goes along stands here. */}
      {!none && text.trim() && <AiSends wish={text} placed={placed} />}
    </div>
  ) : drafted || opens ? (
    <div class={`alert draft${opens ? " opens" : ""}`} role="status">
      <Icon name="creation" />
      <span class="grow">{[opens, t(opens ? "ailine.ask" : "ailine.draft")].filter(Boolean).join(" ")}</span>
      {drafted && <button type="button" class="btn out" onClick={onUndo}>{t("ailine.undo")}</button>}
      <button type="button" class="btn" onClick={onKeep}>{t(opens ? "ailine.allow" : "ailine.keep")}</button>
    </div>
  ) : null;
  const line = (
    <form class={`ailine${unseen ? " unseen" : ""}${drafted || opens ? " waits" : ""}`} aria-hidden={unseen || undefined} inert={unseen || undefined} role="search" aria-label={t("ailine.title")} onSubmit={send}>
      <div class="row">
        <Icon name="creation" />
        <input id={AI_LINE} ref={input} type="text" value={text} aria-label={t("ailine.label")} placeholder={t("ailine.label")} autocomplete="off"
          onInput={(e) => setText((e.target as HTMLInputElement).value)} />
        {agents && agents.length > 1 && (
          <select aria-label={t("ai.agent")} value={agent} onChange={(e) => setAgent((e.target as HTMLSelectElement).value)}>
            {agents.map((a) => <option value={a.id}>{a.name}</option>)}
          </select>
        )}
        {/* Where the window is low the quiet line below goes, and its way stays here, one key by the star. */}
        {!none && onOwn && <button type="button" class="icb own-mini" aria-label={t("ai.own_connect")} title={`${t("ai.own_ask")} ${t("ai.own_connect")}`} onClick={onOwn}><Icon name="link-variant" /></button>}
        <button type="submit" class="btn" disabled={busy || none || !text.trim() || !agent}>
          <Icon name="send" />{busy ? t("ai.drafting") : t("ailine.send")}
        </button>
      </div>
      {none && broken && (
        <div class="alert warn" role="status">
          <Icon name="alert-circle-outline" />
          <span class="grow">{t("ai.broken", { name: broken.title })}</span>
          <a class="btn text" href={`/config/integrations/integration/${broken.domain}`} target="_blank" rel="noopener">{t("ai.open_integration", { name: broken.title })}</a>
        </div>
      )}
      {none && !broken && (
        <div class="alert" role="status">
          <Icon name="information-outline" />
          <span class="grow" title={t("ailine.none")}>{t("ailine.none")}</span>
          {/* The same link the sheet gives (HA-231): Home Assistant's page to add the AI provider's integration. */}
          <a class="btn text" href="/config/integrations/dashboard/add?domain=anthropic" target="_blank" rel="noopener">{t("ai.add_provider")}</a>
          {onOwn && <button type="button" class="btn out" onClick={onOwn}>{t("ailine.own")}</button>}
        </div>
      )}
      {!none && <LimitWarning limit={limit} unseen={!!said} onOpen={() => setSteps(true)} />}
      {!none && (text.trim() && !busy && !said ? <AiSends wish={text} placed={placed} /> : onOwn && <OwnAi onOpen={onOwn} />)}
    </form>
  );
  return <>{children({ line, aside })}{steps && <LimitDialog limit={limit} field={() => input.current} onSend={steps === "held" ? () => void send() : undefined} onClose={() => setSteps(false)} />}</>;
}
