/* The preview's parts beside their rows (HA-145): the one whose row is open or pointed at stands out and the rest of the
 * screen is dimmed a little; a press on a part opens its row. The boxes are the engine's (connectPlaces.ts). */
import { useId } from "preact/hooks";
import type { Box } from "../model/layout";
import type { Place } from "./connectPlaces";

export interface Part { key: string; title: string; open: boolean; place: Place }

/** Room around a part, and the least a small one is marked with: a thin number is still seen. */
function around(b: Box, w: number, h: number): Box {
  const pad = Math.max(4, Math.min(w, h) * 0.012), min = Math.min(w, h) * 0.07;
  const W = Math.max(b.w + 2 * pad, min), H = Math.max(b.h + 2 * pad, min);
  const x = Math.max(1, b.x + b.w / 2 - W / 2), y = Math.max(1, b.y + b.h / 2 - H / 2);
  return { x, y, w: Math.min(W, w - 1 - x), h: Math.min(H, h - 1 - y) };
}

export function PartsOverlay({ parts, lit, w, h, onLit, onPick }: { parts: Part[]; lit: string | null; w: number; h: number; onLit: (key: string | null) => void; onPick: (key: string) => void }) {
  const id = useId();
  const on = parts.find((p) => p.key === lit)?.place.boxes.map((b) => around(b, w, h)) ?? [];
  const r = Math.min(w, h) * 0.015;
  return (
    <svg class="parts" viewBox={`0 0 ${w} ${h}`} aria-hidden="true">
      {!!on.length && <>
        <mask id={id}><rect width={w} height={h} fill="#fff" />{on.map((b) => <rect x={b.x} y={b.y} width={b.w} height={b.h} rx={r} fill="#000" />)}</mask>
        <rect class="dim" width={w} height={h} mask={`url(#${id})`} />
      </>}
      {/* the largest first, so a number inside a ring is the one a press meets */}
      {parts.flatMap((p) => p.place.boxes.map((b) => ({ p, b: around(b, w, h) }))).sort((x, y) => y.b.w * y.b.h - x.b.w * x.b.h).map(({ p, b }) => (
        <rect class={`part${p.open ? " open" : ""}${p.key === lit ? " lit" : ""}`} data-part={p.key} x={b.x} y={b.y} width={b.w} height={b.h} rx={r}
          onPointerEnter={(e) => e.pointerType === "mouse" && onLit(p.key)} onPointerLeave={(e) => e.pointerType === "mouse" && onLit(null)} onClick={() => onPick(p.key)}><title>{p.title}</title></rect>
      ))}
    </svg>
  );
}
