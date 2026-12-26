/* "Create your own with AI" (display-fleet HA-58): the person describes the screen, and their own conversation agent,
 * with LumiLang's LLM API (ai.py), drafts it. Nothing is sent before they ask (HA-18); the draft is one undoable
 * edit of the design's pages, made only of entities Home Assistant has.  @req HA-58 HA-80 */
import { useEffect, useState } from "preact/hooks";
import type { Board, Page, Tile } from "../api/types";
import { apiError } from "../api/ws";
import { useApp } from "../context";
import { newTile } from "../model/tiles";
import { Dialog } from "../ui/Dialog";
import { Icon } from "../ui/Icon";

interface Agent { id: string; name: string }
/** The answer's shape, as ai.py's prompt describes a spec. */
const EXAMPLE = '{"pages": [{"title": "Living room", "tiles": [{"entity": "light.living_room", "size": "1x1"}]}]}';

/** A draft's pages from an agent's answer: the first JSON object in it with `pages` (or `tiles`), only entities that exist. */
export function draftOf(answer: string, states: Record<string, unknown>): Page[] | null {
  for (let i = answer.indexOf("{"); i >= 0; i = answer.indexOf("{", i + 1)) {
    for (let j = answer.lastIndexOf("}"); j > i; j = answer.lastIndexOf("}", j - 1)) {
      let spec: any;
      try { spec = JSON.parse(answer.slice(i, j + 1)); } catch { continue; }
      const pages: any[] = Array.isArray(spec?.pages) ? spec.pages : Array.isArray(spec?.tiles) ? [{ title: spec.title, tiles: spec.tiles }] : [];
      const out = pages.map((p) => ({
        ...(typeof p?.title === "string" ? { title: p.title } : {}),
        tiles: (Array.isArray(p?.tiles) ? p.tiles : []).flatMap((x: any): Tile[] => {
          const id = typeof x === "string" ? x : x?.entity;
          if (typeof id !== "string" || !(id in states)) return [];
          const size = typeof x === "object" && ["1x1", "2x1", "2x2"].includes(x.size) ? { size: x.size } : {};
          return [{ ...newTile(id, states[id] as any), ...size }];
        }),
      })).filter((p) => p.tiles.length);
      if (out.length) return out;
    }
  }
  return null;
}

export function AiSheet({ name, board, onDraft, onClose, onLink }: { name: string; board: Board; onDraft: (pages: Page[]) => void; onClose: () => void; onLink?: () => void }) {
  const { hass, t } = useApp();
  const [agents, setAgents] = useState<Agent[] | null>(null);
  const [agent, setAgent] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  useEffect(() => {
    hass.callWS<{ agents: Agent[] }>({ type: "conversation/agent/list", language: hass.language })
      .then((r) => {
        // HA's own agent answers intents, not designs: the person's own (an LLM with LumiLang's API) first.
        const own = (r?.agents ?? []).filter((a) => a.id !== "conversation.home_assistant" && a.id !== "homeassistant");
        setAgents(own);
        setAgent(own[0]?.id ?? "");
      })
      .catch(() => setAgents([]));
  }, []);
  const ask = async () => {
    setBusy(true);
    setSaid(null);
    const prompt = `${t("ai.prompt", { name, w: String(board.w), h: String(board.h), what: text.trim() })} ${EXAMPLE}`;
    try {
      const r = await hass.callWS<{ response?: { speech?: { plain?: { speech?: string } } } }>({ type: "conversation/process", text: prompt, agent_id: agent, language: hass.language });
      const answer = r?.response?.speech?.plain?.speech ?? "";
      const pages = draftOf(answer, hass.states);
      if (pages) { onDraft(pages); onClose(); return; }
      setSaid(t("ai.no_draft", { answer: answer.slice(0, 300) || "…" }));
    } catch (e) {
      setSaid(t("ai.failed", { reason: (await apiError(hass, e)).message }));
    }
    setBusy(false);
  };
  const none = agents !== null && agents.length === 0;
  return (
    <Dialog title={t("ai.title")} onClose={onClose} footer={<>
      <button class="btn text" onClick={onClose}>{t("ai.later")}</button>
      <button class="btn" disabled={busy || none || !text.trim() || !agent} onClick={ask}>{busy ? t("ai.drafting") : t("ai.draft")}</button>
    </>}>
      <p class="muted" style={{ marginTop: 0 }}>{t("ai.body")}</p>
      {none ? (
        <>
          <div class="alert" role="status"><Icon name="information-outline" /><span>{t("ai.no_agent")}</span></div>
          {onLink && (
            <>
              <p class="muted">{t("ai.external")}</p>
              <button class="btn" onClick={onLink}>{t("ai.connect")}</button>
            </>
          )}
        </>
      ) : (
        <>
          {agents && agents.length > 1 && (
            <div class="fld">
              <label for="df-ai-agent">{t("ai.agent")}</label>
              <select id="df-ai-agent" value={agent} onChange={(e) => setAgent((e.target as HTMLSelectElement).value)}>
                {agents.map((a) => <option value={a.id}>{a.name}</option>)}
              </select>
            </div>
          )}
          <div class="fld">
            <label for="df-ai-text">{t("ai.what")}</label>
            <textarea id="df-ai-text" rows={4} value={text} placeholder={t("ai.placeholder")} onInput={(e) => setText((e.target as HTMLTextAreaElement).value)} />
          </div>
        </>
      )}
      {said && <div class="alert warn" role="status"><Icon name="alert-circle-outline" /><span>{said}</span></div>}
    </Dialog>
  );
}
