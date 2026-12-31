/* Going on with a kept screen in the person's own AI: the prompt that names it, and whether an AI is connected. */
import { useEffect, useState } from "preact/hooks";
import type { LinkStatus, Panel } from "../api/types";
import { Prompt } from "../connect/GettingStarted";
import { useApp } from "../context";
import { ownPrompt } from "../editor/ownPrompt";
import type { T } from "../i18n";
import { Dialog } from "../ui/Dialog";
import { screenName } from "./PanelRow";

/** `screens.read` takes the file as a name, so the prompt means this one screen also where two have one name. */
export const filePrompt = (t: T, file: string, panel?: string): string =>
  ownPrompt(t, { name: screenName(file), id: file }, panel);

export function AskAi({ file, panels, onClose }: { file: string; panels: Panel[]; onClose: () => void }) {
  const { t, api, navigate } = useApp();
  const [status, setStatus] = useState<LinkStatus | null>(null);
  useEffect(() => {
    let off: (() => void) | undefined, alive = true;
    api.subscribeLink?.((s) => alive && setStatus(s)).then((u) => (alive ? (off = u) : u())).catch(() => {});
    if (!api.subscribeLink) api.linkStatus?.().then((s) => alive && setStatus(s)).catch(() => {});
    return () => { alive = false; off?.(); };
  }, []);
  const there = status?.assistants.filter((a) => a.first_seen && !a.ended) ?? [];
  const say = there.some((a) => a.all) ? "ready" : there.length ? "access" : status?.assistants.some((a) => a.ended) ? "ended" : "none";
  const on = panels.filter((p) => p.file === file).map((p) => p.name).join(", ");
  return (
    <Dialog title={t("ask_ai.title", { name: screenName(file) })} onClose={onClose} footer={<button class="btn text" onClick={onClose}>{t("common.close")}</button>}>
      {status && <p class="row wrap" role="status" data-ai={say}>
        <span class={`chip ${say === "ready" ? "ok" : "warn"}`}>{t(say === "ended" ? "handoff.line.ended" : `ask_ai.${say}`)}</span>
        {say !== "ready" && <button class="btn out" onClick={() => { onClose(); navigate("/ai"); }}>{t(say === "none" ? "ask_ai.connect" : say === "ended" ? "access.extend" : "ask_ai.allow")}</button>}
      </p>}
      <p>{t("ask_ai.lead")}</p>
      <Prompt text={filePrompt(t, file, on || undefined)} />
      <p class="muted">{t("handoff.chatgpt")}</p>
      <p class="muted">{t("ask_ai.after")}</p>
    </Dialog>
  );
}
