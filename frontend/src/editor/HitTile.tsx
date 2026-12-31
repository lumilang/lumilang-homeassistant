import type { Box } from "../model/layout";
import { Icon } from "../ui/Icon";

/** A drawn tile at least this wide or tall (px) carries the remove control in its corner: its middle is then 26 px or more clear of it. */
export const REMOVE_MIN = 140;
/** Two 44 px hit areas: the remove control (top right) and the grip (bottom right) never overlap below this height. */
export const REMOVE_CLEAR_H = 88;

export interface HitTileProps {
  index: number;
  /** Where the panel's renderer drew the tile (mm). */
  box: Box;
  /** px per mm */
  s: number;
  radius: number;
  label: string;
  selected: boolean;
  /** The one tile the canvas's Tab stop lands on (a roving tabindex). */
  tabbable: boolean;
  /** Why the tile is here, when it moved up from later in the design to fill a gap. */
  moved?: string;
  title?: string;
  /** A scroller's tile that is partly scrolled out: its corner is not on the glass, so it has no resize handle. */
  clipped?: boolean;
  /** A drawing: no resize handle, its size is the inspector's (HA-171). */
  fixed?: boolean;
  onPointerDown: (e: PointerEvent) => void;
  onClick: (e: MouseEvent) => void;
  onKeyDown: (e: KeyboardEvent) => void;
  onHandleDown: (e: PointerEvent) => void;
  /** Takes the selected tile off the page: a visible control, so removing needs no key (Delete does the same). */
  onRemove?: () => void;
  removeLabel?: string;
  /** Edits the selected tile's name where it stands (HA-213); `offered`: just added, the control says so in words. */
  onRename?: () => void;
  renameLabel?: string;
  offered?: string;
  /** The tile's grip is held: what the size under the pointer does, in words on its upper edge, where the other controls stand at rest. */
  sizing?: { tag: string; bad: boolean; leaves: boolean; left: boolean };
  /** The pointer or keyboard focus is over the tile (or left it). */
  onHover: (on: boolean, keyboard: boolean) => void;
}

/** A tile of Edit layout: the panel's renderer draws it and its marks; this is the transparent target for pointer, keyboard and screen reader. */
export function HitTile(p: HitTileProps) {
  const { box, s, sizing } = p;
  const controls = p.selected && !sizing;
  return (
    <div
      class={`tile hit${p.selected ? " sel" : ""}${sizing?.bad ? " refused" : sizing?.leaves ? " leaves" : ""}`}
      data-index={p.index}
      data-offered={p.offered ? "true" : undefined}
      role="button"
      tabIndex={p.tabbable ? 0 : -1}
      aria-label={[p.label, p.moved, p.title].filter(Boolean).join(". ")}
      aria-pressed={p.selected}
      title={p.title}
      style={{ left: box.x * s, top: box.y * s, width: box.w * s, height: box.h * s, borderRadius: p.radius * s }}
      onPointerDown={p.onPointerDown}
      onClick={p.onClick}
      onKeyDown={p.onKeyDown}
      // A finger has no hover (TOUCH.md rule 5): its mark's patch landing just after the press dropped the drag (HA-50).
      onPointerEnter={(e) => e.pointerType !== "touch" && p.onHover(true, false)}
      onPointerLeave={() => p.onHover(false, false)}
      onFocus={(e) => p.onHover((e.currentTarget as HTMLElement).matches(":focus-visible"), true)}
      onBlur={() => p.onHover(false, true)}
    >
      {/* The renderer draws the grip on the corner; this is its 44 px hit area. */}
      {p.selected && (!p.clipped || sizing) && !p.fixed && <span class="handle" aria-hidden="true" onPointerDown={p.onHandleDown} />}
      {sizing && <span class={`size-note${sizing.left ? "" : " right"}`} role="status" style={{ top: Math.max(-24, 2 - box.y * s) /* never past the glass's edge, which cuts it */ }}>{sizing.tag}</span>}
      {/* Only on a tile roomy enough that a tap in its middle stays clear of it: a browser moves a finger's tap onto a
          button near it, so on a small key (a bedside one) a tap to select would remove. On a short tile it would cover the grip.
          There, Delete and the inspector's Remove. */}
      {controls && p.onRename && (box.w * s >= REMOVE_MIN || box.h * s >= REMOVE_MIN) && box.h * s >= REMOVE_CLEAR_H && (
        <button class={p.offered ? "tile-pen offer" : "tile-pen"} type="button" aria-label={p.renameLabel} title={p.renameLabel}
          onPointerDown={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()} onClick={(e) => { e.stopPropagation(); p.onRename!(); }}><Icon name="pencil" />{p.offered && <span>{p.offered}</span>}</button>
      )}
      {controls && p.onRemove && (box.w * s >= REMOVE_MIN || box.h * s >= REMOVE_MIN) && box.h * s >= REMOVE_CLEAR_H && (
        <button class="tile-x" type="button" aria-label={p.removeLabel} title={p.removeLabel}
          onPointerDown={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()} onClick={(e) => { e.stopPropagation(); p.onRemove!(); }}><Icon name="delete-outline" /></button>
      )}
    </div>
  );
}
