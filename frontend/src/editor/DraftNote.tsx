/* The draft's Keep and Undo with what the AI's change reports (@req HA-257). The report may be long on a phone: its text is
 * as high as three lines at most and scrolls inside its own place, so the note stays at most three lines high and Keep and
 * Undo stay in view beside it. */
import { useState } from "preact/hooks";
import { CutKey, LimitDialog, useLimit } from "./AiLimit";
import { Icon } from "../ui/Icon";

/** Lines of the report that show before it scrolls. */
export const REPORT_LINES = 3;

export function DraftNote({ said, keep, undo, onKeep, onUndo, limit }: { /** The agent whose answer was cut off: the steps to longer answers go with what is said. */ limit?: string; said: string; keep: string; undo: string; onKeep: () => void; onUndo: () => void }) {
  const [steps, setSteps] = useState(false);
  const now = useLimit(limit ?? "", !!limit);
  return <>
    <div class="alert" role="status" style={{ margin: "8px auto 0", maxWidth: "calc(100% - 16px)" }}>
      <Icon name="creation" />
      <span style={{ minWidth: 0, flex: "1 1 0", overflowWrap: "anywhere", lineHeight: "1.4em", maxHeight: `calc(${REPORT_LINES} * 1.4em)`, overflowY: "auto", overscrollBehavior: "contain" }}>{said}</span>
      {limit && <CutKey limit={now} onOpen={() => setSteps(true)} />}
      <button class="btn text" onClick={onKeep}>{keep}</button>
      <button class="btn text" onClick={onUndo}>{undo}</button>
    </div>
    {steps && <LimitDialog limit={now} onClose={() => setSteps(false)} />}
  </>;
}
