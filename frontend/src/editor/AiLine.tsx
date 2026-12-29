/* The AI's own line under the design: always there, with a send button; the answer comes back as a draft to keep or
 * undo. It adds pages and never replaces; the sheet behind "Ask AI" is where replacing is chosen. Without an AI set up
 * it stays and says how to get one. "Your own AI" (HA-176) sits in the same row and opens the hand-off sheet.  @req HA-185 */
import type { ComponentChildren } from "preact";
import { useRef, useState } from "preact/hooks";
import type { Board, Page } from "../api/types";
import { useApp } from "../context";
import { Icon } from "../ui/Icon";
import { useAgents, useAsk } from "./AiSheet";

export const AI_LINE = "df-ai-line";

/** The line, its answer to keep or undo, and the way to an assistant where none is set up. */
export function AiLine({ name, board, drafted, unseen, onDraft, onKeep, onUndo, onOwn, children }: {
  /** Gets the line and the `aside` (draft, answer, error) to put in the add buttons' place, so that nothing grows. */
  children: (ai: { line: ComponentChildren; aside: ComponentChildren }) => ComponentChildren;
  /** The glass is being tried: the line keeps its room (so the glass does not move) but is not shown or reachable. */
  unseen?: boolean;
  name: string;
  board: Board;
  /** The last answer is in the design and still unkept: the line says so, with its two choices. */
  drafted: boolean;
  onDraft: (pages: Page[]) => void;
  onKeep: () => void;
  onUndo: () => void;
  /** Where a person sets up their own assistant (MCP); absent where the integration has no such page. */
  onOwn?: () => void;
}) {
  const { t } = useApp();
  const { agents, agent, setAgent } = useAgents();
  const [text, setText] = useState("");
  const { ask, busy, said, clear } = useAsk(name, board, agent);
  const input = useRef<HTMLInputElement>(null);
  const none = agents !== null && agents.length === 0;
  const send = async (e?: Event) => {
    e?.preventDefault();
    if (!text.trim() || busy || none || !agent) return;
    const pages = await ask(text);
    if (pages) { setText(""); onDraft(pages); }
  };
  const aside = unseen ? null : drafted ? (
    <div class="alert draft" role="status">
      <Icon name="creation" />
      <span class="grow">{t("ailine.draft")}</span>
      <button type="button" class="btn out" onClick={onUndo}>{t("ailine.undo")}</button>
      <button type="button" class="btn" onClick={onKeep}>{t("ailine.keep")}</button>
    </div>
  ) : said ? <div class="alert warn" role="status" title={said}><Icon name="alert-circle-outline" /><span class="grow">{said}</span></div> : null;
  const line = (
    <form class={`ailine${unseen ? " unseen" : ""}`} aria-hidden={unseen || undefined} inert={unseen || undefined} role="search" aria-label={t("ailine.title")} onSubmit={send}>
      <div class="row">
        <Icon name="creation" />
        <input id={AI_LINE} ref={input} type="text" value={text} aria-label={t("ailine.label")} placeholder={none ? t("ailine.none_short") : t("ailine.label")} title={none ? t("ailine.none") : undefined} autocomplete="off"
          onInput={(e) => { setText((e.target as HTMLInputElement).value); if (said) clear(); }} />
        {agents && agents.length > 1 && (
          <select aria-label={t("ai.agent")} value={agent} onChange={(e) => setAgent((e.target as HTMLSelectElement).value)}>
            {agents.map((a) => <option value={a.id}>{a.name}</option>)}
          </select>
        )}
        <button type="submit" class="btn" aria-label={t("ailine.send")} disabled={busy || none || !text.trim() || !agent}>
          <Icon name="send" /><span class="send-t">{busy ? t("ai.drafting") : t("ailine.send")}</span>
        </button>
        {none && (
          /* The same link the sheet gives (HA-231): Home Assistant's page to add the AI provider's integration. One row, so the glass keeps its room. */
          <a class="btn text" href="/config/integrations/dashboard/add?domain=anthropic" target="_blank" rel="noopener" aria-label={t("ai.add_provider")} title={t("ai.add_provider")}>{t("ailine.add_ai")}</a>
        )}
        {onOwn && (
          <button type="button" class="btn out own" onClick={onOwn} title={t("ailine.own")} aria-label={t("ailine.own")}>
            <Icon name="robot-outline" /><span class="own-t">{t("ailine.own")}</span>
          </button>
        )}
      </div>
      {none && <span class="sr" role="status">{t("ailine.none")}</span>}
    </form>
  );
  return <>{children({ line, aside })}</>;
}
