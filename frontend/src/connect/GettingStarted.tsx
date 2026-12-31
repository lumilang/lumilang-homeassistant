/* What to do next on "Design with AI (MCP)", in every state (HA-173): chat with the assistant through the LumiLang MCP
 * server and the designs appear on this page. The same page says how to add the server to an assistant, per assistant, with
 * the steps its own documentation gives, and offers requests to copy. An assistant is named here only with the steps and the
 * link of its own documentation; none is said to work, because a real connection with it has not been tested (the pull
 * request that built this says which have been). @req HA-173 */
import { useState } from "preact/hooks";
import { useApp } from "../context";
import { promptOf } from "../editor/AiHandoff";
import { Icon } from "../ui/Icon";
import type { Phase } from "./ConnectAi";

/** The assistants that publish steps for adding a remote MCP server by address, each with its documentation page. */
export const CLIENTS = [
  { id: "claude", steps: ["cai.go.claude.1", "cai.go.claude.2", "cai.go.claude.3", "cai.go.claude.4", "cai.go.claude.5"], note: "cai.go.claude.note", docs: "https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp" },
  { id: "claude_code", steps: ["cai.go.claude_code.1", "cai.go.claude_code.2", "cai.go.claude_code.3"], note: null, docs: "https://code.claude.com/docs/en/mcp" },
  { id: "chatgpt", steps: ["cai.go.chatgpt.1", "cai.go.chatgpt.2", "cai.go.chatgpt.3", "cai.go.chatgpt.4"], note: "cai.go.chatgpt.note", docs: "https://developers.openai.com/api/docs/guides/developer-mode" },
  { id: "copilot", steps: ["cai.go.copilot.1", "cai.go.copilot.2", "cai.go.copilot.3", "cai.go.copilot.4"], note: "cai.go.copilot.note", docs: "https://code.visualstudio.com/docs/copilot/customization/mcp-servers" },
  { id: "other", steps: ["cai.go.other.1", "cai.go.other.2"], note: null, docs: null },
] as const;
type ClientId = (typeof CLIENTS)[number]["id"];

/** The line that says what to do now: where the connection is, and whether any design has arrived. */
export function Lead({ phase, versions }: { phase: Phase; versions: number }) {
  const { t } = useApp();
  const key = versions > 0 ? "versions" : phase === "connected" ? "connected" : phase === "connect" ? "linked" : "none";
  return (
    <div class="cai-lead" role="note">
      <Icon name="robot-outline" />
      <p><b>{t("cai.start.title")}</b> {t(`cai.start.${key}`)}</p>
    </div>
  );
}

/** How to add the server to each assistant: one at a time, chosen by tabs, in that assistant's documented steps. */
export function Setup({ address }: { address: string | null }) {
  const { t } = useApp();
  const [kind, setKind] = useState<ClientId>("claude");
  const client = CLIENTS.find((c) => c.id === kind)!;
  const where = address ?? t("cai.go.address_here");
  return (
    <section class="cai-clients" aria-labelledby="df-cai-go">
      <h2 id="df-cai-go" class="cai-h">{t("cai.go.title")}</h2>
      <p class="muted">{t("cai.go.lead")}</p>
      <div class="seg" role="tablist" aria-label={t("cai.go.title")}>
        {CLIENTS.map((c) => (
          <button role="tab" id={`df-cai-tab-${c.id}`} aria-selected={kind === c.id} aria-controls="df-cai-steps" class={kind === c.id ? "on" : ""} onClick={() => setKind(c.id)}>{t(`cai.go.${c.id}`)}</button>
        ))}
      </div>
      <div role="tabpanel" id="df-cai-steps" aria-labelledby={`df-cai-tab-${kind}`}>
        <ol class="cai-how">
          {client.steps.map((key) => <li>{t(key, { address: where })}</li>)}
        </ol>
        {kind === "claude_code" && <Prompt text={`claude mcp add --transport http lumilang ${address ?? "<MCP server address>"}`} code />}
        {client.note && <p class="muted">{t(client.note)}</p>}
        {client.docs && <p><a class="cai-doc" href={client.docs} target="_blank" rel="noopener noreferrer">{t("cai.go.docs", { name: t(`cai.go.${kind}`) })}<Icon name="open-in-new" /></a></p>}
      </div>
    </section>
  );
}

/** Requests to start with, each with its Copy button. */
export function Examples({ board, mine }: { board: string; mine: string | null }) {
  const { t } = useApp();
  const asks = [t("cai.prompt", { board }), t("cai.ex.bigger"), t("cai.ex.heating"), t("cai.ex.light_dark"), ...(mine ? [promptOf(t, { id: "", name: mine }, null, false)] : [])];
  return (
    <section class="cai-examples" aria-labelledby="df-cai-ex">
      <h2 id="df-cai-ex" class="cai-h">{t("cai.ex.title")}</h2>
      <p class="muted">{t("cai.ex.lead")}</p>
      <div class="cai-asks">{asks.map((a) => <Prompt text={a} />)}</div>
    </section>
  );
}

/** A request, or a command, and its Copy button. */
export function Prompt({ text, code = false }: { text: string; code?: boolean }) {
  const { t } = useApp();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setCopied(true); setTimeout(() => setCopied(false), 2500); } catch { /* the text is there to select */ }
  };
  return (
    <div class={`cai-prompt${code ? " code" : ""}`}>
      {code ? <code>{text}</code> : <q style={{ whiteSpace: "pre-line", quotes: "none", fontStyle: "normal" }}>{text}</q>}
      <button class="btn text" onClick={copy}><Icon name={copied ? "check" : "content-copy"} />{copied ? t("link.copied") : t("cai.copy_prompt")}</button>
    </div>
  );
}
