/* The draft's Keep and Undo with what the AI's change reports (@req HA-257). The report may be long on a phone: its text is
 * as high as three lines at most and scrolls inside its own place, so the note stays at most three lines high and Keep and
 * Undo stay in view beside it. */
import { LimitDocs } from "./AiLimit";
import { Icon } from "../ui/Icon";

/** Lines of the report that show before it scrolls. */
export const REPORT_LINES = 3;

export function DraftNote({ said, keep, undo, onKeep, onUndo, limit }: { /** What is said is about the AI's output limit: the way to raise it goes with it. */ limit?: boolean; said: string; keep: string; undo: string; onKeep: () => void; onUndo: () => void }) {
  return (
    <div class="alert" role="status" style={{ margin: "8px auto 0", maxWidth: "calc(100% - 16px)" }}>
      <Icon name="creation" />
      <span style={{ minWidth: 0, flex: "1 1 0", overflowWrap: "anywhere", lineHeight: "1.4em", maxHeight: `calc(${REPORT_LINES} * 1.4em)`, overflowY: "auto", overscrollBehavior: "contain" }}>{said}</span>
      {limit && <LimitDocs />}
      <button class="btn text" onClick={onKeep}>{keep}</button>
      <button class="btn text" onClick={onUndo}>{undo}</button>
    </div>
  );
}
