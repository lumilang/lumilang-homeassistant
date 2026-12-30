/* A name edited where it stands on the glass: Enter or leaving the field keeps it, Escape throws it away, and an
 * empty field goes back to the generated name. It is a box over the renderer's drawing, never part of a drag: its pointer
 * and key events stop here. */
// @req HA-213
import type { MutableRef } from "preact/hooks";
import { useLayoutEffect, useRef } from "preact/hooks";
import type { Tile } from "../api/types";
import { isDrawing } from "../model/drawing";

export interface InlineNameProps {
  /** Where it sits over the glass (CSS px, the glass's own box). */
  box: { left: number; top: number; width: number; height: number };
  /** What the field starts with: the typed name, else the generated one to change. */
  value: string;
  /** The generated name, shown when the field is empty. */
  placeholder: string;
  label: string;
  /** `null`: thrown away; a string: what the field holds, whole (empty: the name goes back to the generated one). `byKey`: ended by Enter or Escape, so the
   *  focus goes back to where it was; a press elsewhere has already put it there. */
  onDone: (value: string | null, byKey: boolean) => void;
  /** Set while the field is open: ends it and keeps what it holds. The editor calls it before it changes the design. */
  end?: MutableRef<(() => void) | null>;
}

/** What the tile is, to know it again when its place may have changed: the entity (or the widget's kind). */
export const offerKey = (t: { entity?: string; tile?: string }): string => t.entity ?? (t.tile ? `tile:${t.tile}` : "");

/** A tile whose glass shows no name of its own (a clock is its time, a drawing its document): there is none to change there. */
export const nameless = (t: Tile): boolean => isDrawing(t) || t.tile === "clock";

export function InlineName(p: InlineNameProps) {
  const field = useRef<HTMLInputElement>(null);
  const over = useRef(false);
  // The text is set once, not on every render: a redraw of the glass must not put back what was typed.
  // Before the browser paints, so a letter typed right after F2 is in the field and not lost on the tile.
  useLayoutEffect(() => { const f = field.current; if (!f) return; f.value = p.value; f.focus({ preventScroll: true }); f.select(); }, []);
  const done = useRef(p.onDone);
  done.current = p.onDone;
  const finish = (v: string | null, byKey: boolean) => { if (over.current) return; over.current = true; done.current(v, byKey); };
  // What is typed is kept however the field goes: the page turns, the design changes, or a browser takes it away without a blur.
  useLayoutEffect(() => {
    const f = field.current!, keep = () => finish(f.value, false);
    if (p.end) p.end.current = keep;
    return () => { if (p.end?.current === keep) p.end.current = null; keep(); };
  }, []);
  return (
    <input ref={field} class="inline-name" placeholder={p.placeholder} aria-label={p.label} enterkeyhint="done"
      style={{ left: p.box.left, top: p.box.top, width: p.box.width, height: p.box.height }}
      onPointerDown={(e) => e.stopPropagation()} onClick={(e) => e.stopPropagation()}
      onKeyDown={(e) => {
        if (e.isComposing) { e.stopPropagation(); return; } // Enter and Escape are the input method's while a word is composed
        e.stopPropagation(); // Delete and the arrows are the field's, not the tile's
        if (e.key === "Enter") { e.preventDefault(); finish((e.currentTarget as HTMLInputElement).value, true); }
        else if (e.key === "Escape") { e.preventDefault(); finish(null, true); }
      }}
      onBlur={(e) => finish((e.currentTarget as HTMLInputElement).value, false)} />
  );
}
