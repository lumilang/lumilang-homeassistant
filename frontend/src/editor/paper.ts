import type { Board } from "../api/types";
import { isPaper as isFlat } from "../compile/spec";

/** A board whose glass is e-paper (a 1-bit or grey class): drawn at whole device pixels, and optionally under paper. */
export const isPaper = (b: Pick<Board, "kind" | "color">): boolean => b.kind === "epaper" || isFlat(b);

/**
 * CSS px per panel pixel for a `w` x `h` image in a box `box` CSS px wide: the largest whole number of device pixels per panel
 * pixel that fits, and never fewer than one (a box too small crops or scrolls the image; it never shrinks it). Layout keeps
 * 1/64 CSS px: a size that is not a whole count of those is a fraction of a device pixel off and a column goes wrong, so
 * the largest count that is exact wins (at some zoom levels none is).
 */
export function wholeScale(w: number, h: number, box: number, dpr = globalThis.devicePixelRatio || 1): number {
  const top = Math.max(1, Math.floor((box * dpr) / w + 1e-9));
  const exact = (k: number) => [w, h].every((n) => Math.abs(((k * n) / dpr) * 64 - Math.round(((k * n) / dpr) * 64)) < 1e-6);
  for (let k = top; k >= 1; k--) if (exact(k)) return k / dpr;
  return top / dpr;
}

/** A glass `mmW` mm wide in a room of `fit` px/mm, as wholeScale. */
export const wholePixels = (board: Pick<Board, "w" | "h">, mmW: number, fit: number, dpr?: number): number => wholeScale(board.w, board.h, fit * mmW, dpr);

/** CSS px per panel pixel for a preview that is drawn at the panel's own size: 1 CSS px, as whole device pixels (never fewer than one). */
export const naturalScale = (dpr = globalThis.devicePixelRatio || 1): number => Math.max(1, Math.round(dpr)) / dpr;

/** Pixels' scale in px/mm of a glass drawn at `px` CSS px per panel pixel (Glass's `s`). */
export const mmScale = (board: Pick<Board, "w" | "mm" | "dpi">, px: number): number => (px * board.w) / (board.mm?.[0] ?? (board.w / board.dpi) * 25.4);

const KEY = "df-paper-look";
/** The viewer's choice, on unless turned off; a browser with no storage keeps the default. */
export const paperLook = (): boolean => { try { return localStorage.getItem(KEY) !== "0"; } catch { return true; } };
export const keepPaperLook = (on: boolean): void => { try { localStorage.setItem(KEY, on ? "1" : "0"); } catch { /* private mode: not remembered */ } };
