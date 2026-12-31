/* The preview's parts beside their rows (HA-145): the one whose row is open or pointed at stands out and the rest of the
 * screen is dimmed a little; a press on a part opens its row. The boxes are the engine's (connectPlaces.ts). */
import { useId } from "preact/hooks";
import type { Box } from "../model/layout";
import type { Off, Place } from "./connectPlaces";

export interface Part { key: string; title: string; open: boolean; place: Place; /** The button that leads to it, while a tap has to show it first. */ way?: Box }

const ARROW = { up: "▲", down: "▼", left: "◀", right: "▶" } as const;
/** An arrow at the edge of the glass towards a part that is not on it, with where it is in words; it moves nothing. The line in the list says the same to a reader. */
export function OffArrow({ off, now, words }: { off: Off; now?: number; words: string }) {
  const dir = off.why === "scroll" ? off.dir! : off.why === "page" ? ((off.page ?? 0) < (now ?? 0) ? "left" : "right") : null;
  return <div class={`offarrow ${dir ?? "none"}`} aria-hidden="true">{dir === "left" || dir === "up" ? `${ARROW[dir]} ${words}` : dir ? `${words} ${ARROW[dir]}` : words}</div>;
}

/** Room around a part, and the least a small one is marked with: a thin number is still seen. */
function around(b: Box, w: number, h: number): Box {
  const pad = Math.max(4, Math.min(w, h) * 0.012), min = Math.min(w, h) * 0.07;
  const W = Math.max(b.w + 2 * pad, min), H = Math.max(b.h + 2 * pad, min);
  const x = Math.max(1, b.x + b.w / 2 - W / 2), y = Math.max(1, b.y + b.h / 2 - H / 2);
  return { x, y, w: Math.min(W, w - 1 - x), h: Math.min(H, h - 1 - y) };
}

/** Whether there is a pointer that points without pressing: with a finger the last tap alone says which part is meant. */
export const points = (e: { pointerType: string }) => e.pointerType === "mouse" && !globalThis.matchMedia?.("(hover: none)").matches;

/** Where the name of a lit part stands: above, below or beside its ring, inside the glass, where it covers least of what
 * the screen says (`taken`). `size` is the name's own, in panel px. Null where no place is free of the part itself. */
export function namePlace(ring: Box, size: { w: number; h: number }, w: number, h: number, taken: Box[], gap: number): Box | null {
  const right = ring.x + ring.w - size.w, up = ring.y - gap - size.h, down = ring.y + ring.h + gap, mid = ring.y + ring.h / 2 - size.h / 2;
  const sides = ring.x + ring.w / 2 > w / 2 ? [right, ring.x] : [ring.x, right];
  const spots = [...[up, down].flatMap((y) => sides.map((x) => ({ x, y }))), { x: ring.x - gap - size.w, y: mid }, { x: ring.x + ring.w + gap, y: mid }]
    .map((p) => ({ x: Math.max(0, Math.min(p.x, w - size.w)), y: p.y, ...size, off: p.y === mid && (p.x < 0 || p.x + size.w > w) }))
    .filter((p) => !p.off && p.y >= 0 && p.y + p.h <= h);
  const over = (p: Box) => taken.reduce((sum, b) => sum + Math.max(0, Math.min(p.x + p.w, b.x + b.w) - Math.max(p.x, b.x)) * Math.max(0, Math.min(p.y + p.h, b.y + b.h) - Math.max(p.y, b.y)), 0);
  const best = spots.map((p) => ({ p, n: Math.round(over(p)) })).sort((a, b) => a.n - b.n)[0];  // the order above settles a tie
  return best ? { x: best.p.x, y: best.p.y, ...size } : null;
}

export function PartsOverlay({ parts, lit, w, h, px, taken, round, onLit, onPick }: { parts: Part[]; lit: string | null; w: number; h: number; /** CSS px a panel px takes. */ px: number; /** The texts and controls on the glass, which a name is kept off. */ taken: Box[]; /** A round glass cuts the corners of a mark as wide as itself off: a circle marks that. */ round?: boolean; onLit: (key: string | null) => void; onPick: (key: string) => void }) {
  const id = useId();
  const boxesOf = (p: Part) => (p.place.boxes.length ? p.place.boxes : p.way ? [p.way] : []);
  const at = parts.find((p) => p.key === lit);
  // The ring stands off the part, so that a thin line of text is not under it.
  const off = Math.min(w, h) * 0.008, edge = Math.min(w, h) * 0.01;
  const on = (at ? boxesOf(at) : []).map((b) => around(b, w, h)).map((b) => {
    const x = Math.max(edge, b.x - off), y = Math.max(edge, b.y - off);
    return { x, y, w: Math.min(b.x + b.w + off, w - edge) - x, h: Math.min(b.y + b.h + off, h - edge) - y };
  });
  const r = Math.min(w, h) * 0.015, bend = (b: Box) => (round && Math.min(b.w / w, b.h / h) > 0.7 ? Math.min(b.w, b.h) / 2 : r), arm = Math.min(w, h) * 0.035;
  const corners = (b: Box) => {
    if (bend(b) !== r) {
      const c = [b.x + b.w / 2, b.y + b.h / 2], R = bend(b) - r / 2, at = (deg: number) => `${c[0] + R * Math.cos((deg * Math.PI) / 180)} ${c[1] + R * Math.sin((deg * Math.PI) / 180)}`;
      return [45, 135, 225, 315].map((d) => `M${at(d - 9)}A${R} ${R} 0 0 1 ${at(d + 9)}`).join("");
    }
    const a = Math.min(arm, b.w / 3, b.h / 3), R = b.x + b.w, B = b.y + b.h;
    return `M${b.x} ${b.y + a}V${b.y}H${b.x + a}M${R - a} ${b.y}H${R}V${b.y + a}M${R} ${B - a}V${B}H${R - a}M${b.x + a} ${B}H${b.x}V${B - a}`;
  };
  // A line of text keeps its own colours: ring and label mark it, only a larger part is tinted.
  const small = (b: Box) => b.h < h * 0.13;
  const all = parts.flatMap((p) => boxesOf(p).map((b) => ({ p, b: around(b, w, h) })));
  // The name stands off the ring, never on the value; a part as high as the glass has it in the list only.
  const first = [...on].sort((a, b) => a.y - b.y)[0], text = at?.title ?? "";
  const size = { w: Math.min(0.7 * w, (text.length * 7.6 + 18) / px), h: 22 / px };
  const name = first && namePlace(first, size, w, h, taken.filter((b) => !(b.x < first.x + first.w && first.x < b.x + b.w && b.y < first.y + first.h && first.y < b.y + b.h)), 6 / px);
  const ends = !!name && Math.abs(name.x + name.w - first!.x - first!.w) < 1, before = !!name && name.x + name.w < first!.x;
  return <>
    <svg class={`parts${on.length ? " picked" : ""}`} viewBox={`0 0 ${w} ${h}`} aria-hidden="true">
      {!!on.length && <>
        <mask id={id}><rect class="keep" width={w} height={h} />{on.map((b) => <rect class="cut" x={b.x} y={b.y} width={b.w} height={b.h} rx={bend(b)} />)}</mask>
        <rect class="dim" width={w} height={h} mask={`url(#${id})`} />
      </>}
      {all.filter(({ p }) => p.open && p.key !== lit).map(({ b }) => <><path class="corner under" d={corners(b)} /><path class="corner" d={corners(b)} /></>)}
      {on.map((b) => <g class="ring"><rect class="edge" x={b.x} y={b.y} width={b.w} height={b.h} rx={bend(b)} /><rect class="line" x={b.x} y={b.y} width={b.w} height={b.h} rx={bend(b)} /></g>)}
      {/* the largest first, so a number inside a ring is the one a press meets */}
      {all.sort((x, y) => y.b.w * y.b.h - x.b.w * x.b.h).map(({ p, b }) => (
        <rect class={`part${p.open ? " open" : ""}${p.key === lit ? " lit" : ""}${small(b) ? " small" : ""}`} data-part={p.key} x={b.x} y={b.y} width={b.w} height={b.h} rx={bend(b)}
          onPointerEnter={(e) => points(e) && onLit(p.key)} onPointerLeave={(e) => points(e) && onLit(null)} onClick={() => onPick(p.key)}><title>{p.title}</title></rect>
      ))}
    </svg>
    {at && name && <span class="part-name" aria-hidden="true" style={{
      ...(ends || before ? { right: `${100 * (1 - (name.x + name.w) / w)}%` } : { left: `${(100 * name.x) / w}%` }), top: `${(100 * name.y) / h}%`,
    }}>{at.title}</span>}
  </>;
}
