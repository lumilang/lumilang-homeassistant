/* A name edited where it stands on the glass: Enter or leaving the field keeps it, Escape throws it away, and an
 * empty field goes back to the generated name. It is a box over the renderer's drawing, never part of a drag: its pointer
 * and key events stop here. */
// @req HA-213
import { useEffect, useRef } from "preact/hooks";

export interface InlineNameProps {
  /** Where it sits over the glass (CSS px, the glass's own box). */
  box: { left: number; top: number; width: number; height: number };
  /** What the field starts with: the typed name, else the generated one to change. */
  value: string;
  /** The generated name, shown when the field is empty. */
  placeholder: string;
  label: string;
  /** `null`: thrown away; a string: kept (empty or equal to `generated`: the name goes back to the generated one). */
  onDone: (value: string | null) => void;
}

/** What a field's text means for a name: none (the generated one) when empty or the generated text itself. */
export function typedName(text: string, generated: string): string | undefined {
  const v = text.trim();
  return !v || v === generated ? undefined : v;
}

export function InlineName(p: InlineNameProps) {
  const field = useRef<HTMLInputElement>(null);
  const over = useRef(false);
  // The text is set once, not on every render: a redraw of the glass must not put back what was typed.
  useEffect(() => { const f = field.current; if (!f) return; f.value = p.value; f.focus({ preventScroll: true }); f.select(); }, []);
  const finish = (v: string | null) => { if (over.current) return; over.current = true; p.onDone(v); };
  return (
    <input ref={field} class="inline-name" placeholder={p.placeholder} aria-label={p.label} enterkeyhint="done" maxLength={80}
      style={{ left: p.box.left, top: p.box.top, width: p.box.width, height: p.box.height }}
      onPointerDown={(e) => e.stopPropagation()} onClick={(e) => e.stopPropagation()}
      onKeyDown={(e) => {
        e.stopPropagation(); // Delete and the arrows are the field's, not the tile's
        if (e.key === "Enter") { e.preventDefault(); finish((e.currentTarget as HTMLInputElement).value); }
        else if (e.key === "Escape") { e.preventDefault(); finish(null); }
      }}
      onBlur={(e) => finish((e.currentTarget as HTMLInputElement).value)} />
  );
}
