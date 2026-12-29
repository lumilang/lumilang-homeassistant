/* The draft's Keep and Undo with what the AI's change reports (@req HA-257). The report may be long on a phone: the box
 * is as high as three lines at most and the report scrolls inside it, so the glass under it stays where it is. */
import { Icon } from "../ui/Icon";

/** Lines of the report that show before it scrolls; the keys stay in view beside it. */
export const REPORT_LINES = 3;

export function DraftNote({ said, keep, undo, onKeep, onUndo }: { said: string; keep: string; undo: string; onKeep: () => void; onUndo: () => void }) {
  return (
    <div class="alert" role="status" style={{ margin: "8px auto 0", maxWidth: "calc(100% - 16px)", maxHeight: `calc(${REPORT_LINES} * 1.4em + 16px)`, overflowY: "auto", overscrollBehavior: "contain" }}>
      <Icon name="creation" /><span style={{ minWidth: 0, overflowWrap: "anywhere", lineHeight: "1.4em" }}>{said}</span>
      <button class="btn text" onClick={onKeep}>{keep}</button>
      <button class="btn text" onClick={onUndo}>{undo}</button>
    </div>
  );
}
