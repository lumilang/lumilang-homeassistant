import type { ComponentChildren, RefObject } from "preact";
import { useLayoutEffect, useState } from "preact/hooks";
import type { Board } from "../api/types";
import { gridFor } from "../model/layout";
import { mmScale } from "./paper";

export const toneVar = (t: string | null) => (t ? `var(--df-tone-${t})` : undefined);

const dpr = () => globalThis.devicePixelRatio || 1;
const bezelOf = (s: number) => Math.round(3 * s * dpr()) / dpr(); // whole device pixels: the glass starts on one, so its canvas is not resampled

/** The CSS px a glass drawn at `px` per panel pixel takes with its bezel (a card is sized to it). */
export const frameSize = (board: Board, px: number): [number, number] => {
  const bezel = bezelOf(mmScale(board, px));
  return [board.w * px + 2 * bezel, board.h * px + 2 * bezel];
};

/** The width of a picker's thumbnail: two to a row on a phone, about 200 px elsewhere. */
export const thumbBox = (): number => {
  const vw = globalThis.innerWidth || 1024;
  return vw < 600 ? Math.max(120, Math.floor((vw - 42) / 2) - 24) : 200;
};

/**
 * CSS px per panel pixel for a thumbnail whose glass, bezel included, is at most `box` px wide and `box` tall: a picker
 * shows every choice side by side at one width, never larger than the panel's own pixels.
 */
export const thumbScale = (board: Board, box = thumbBox()): number => {
  const [w, h] = frameSize(board, 1);
  return Math.min(Math.max(1, Math.round(dpr())) / dpr(), box / w, (box * 0.8) / h);
};

const CARD = 240, CARD_PAD = 16; // .dthumb's padding, both sides

/** The width a design card has for its picture: `ref` is in the card, whose column is narrower than the window says beside
 * Home Assistant's sidebar and on a phone. */
export function useCardThumb(ref: RefObject<HTMLElement>): number {
  const [box, setBox] = useState(() => ((globalThis.innerWidth || 1024) < 600 ? thumbBox() : CARD));
  useLayoutEffect(() => {
    const card = ref.current?.closest(".dthumb");
    if (!card) return;
    const fit = () => { if (card.clientWidth > CARD_PAD) setBox(Math.min(CARD, card.clientWidth - CARD_PAD)); };
    fit();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(fit);
    ro.observe(card);
    return () => ro.disconnect();
  }, []);
  return box;
}

export interface GlassProps {
  board: Board;
  /** px per mm */
  s: number;
  /** CSS px per panel pixel where the glass is drawn at whole device pixels: its size is the panel's pixels', not the millimetres'. */
  px?: number;
  light?: boolean;
  mode: "thumb" | "edit" | "try";
  children?: ComponentChildren;
  /** What stands over the glass's lower edge, not cut by it: placed from the glass's upper left corner. */
  over?: ComponentChildren;
  glassRef?: (el: HTMLDivElement | null) => void;
  /** A scroller on the glass scrolls with the wheel (Edit layout has no touch). */
  onWheel?: (e: WheelEvent) => void;
}

/** The panel's glass with its bezel, drawn to scale: `s` px for every millimetre of the real panel. What is on it is
 * the children's: the panel's own renderer (Edit layout, Try it) or a thumbnail's drawing. */
export function Glass(p: GlassProps) {
  const g = gridFor(p.board, undefined, undefined, false);
  const { s } = p;
  const [gw, gh] = p.px ? [p.board.w * p.px, p.board.h * p.px] : [g.wMm * s, g.hMm * s];
  const bezel = bezelOf(s);
  const round = p.board.shape === "round";
  return (
    <div class={`frame${round ? " round" : ""}`} style={{ width: gw + 2 * bezel, height: gh + 2 * bezel, borderRadius: round ? "50%" : 4 * s }}>
      <div
        ref={p.glassRef}
        onWheel={p.onWheel}
        class={`glass ${p.mode}${p.light ? " light" : ""}${round ? " round" : ""}`}
        // Edit layout's glass is the panel's to touch (an edge swipe, a scroller's drag), never the browser's to pan.
        style={{ left: bezel, top: bezel, width: gw, height: gh, borderRadius: round ? "50%" : s, fontSize: 3 * s, touchAction: p.mode === "edit" ? "none" : undefined }}
      >
        {/* What a page drag moves (UI-98): the glass's content, following the finger, the bezel staying put. */}
        <div class="slide">{p.children}</div>
      </div>
      {p.over && <div class="over-glass" style={{ left: bezel, top: bezel, width: gw }}>{p.over}</div>}
    </div>
  );
}

/** px/mm that fits a board's glass (with bezel) into w × h px. */
export function fitScale(board: Board, w: number, h: number): number {
  const g = gridFor(board, undefined, undefined, false);
  return Math.max(0.1, Math.min((w - 8) / (g.wMm + 6), (h - 8) / (g.hMm + 6)));
}
