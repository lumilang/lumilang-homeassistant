/* Pointer drag for palette rows and canvas tiles: mouse starts after 6 px, touch after a 400 ms long-press
 * (editor.md "Touch"), so a finger can still scroll the palette. */

export interface DragOpts {
  onStart: (x: number, y: number) => void;
  onMove: (x: number, y: number) => void;
  onEnd: (x: number, y: number, cancelled: boolean) => void;
  /** A grip made for dragging (the resize handle): a finger moves it at once, with no long-press. */
  immediate?: boolean;
}

let suppress = false;
/** Whether the click that follows a drag should be ignored (it isn't a click). */
export function consumeClickSuppression(): boolean {
  const s = suppress;
  suppress = false;
  return s;
}
// A click that follows a drag comes in the same task, if at all; one that doesn't come must not eat the next.
const release = () => setTimeout(() => (suppress = false), 0);

/** How far a finger may drift before the long press is a scroll, in CSS px: Android's own touch slop is 8 dp (AOSP
 * ViewConfiguration), and a press held for 0.4 s drifts about that far, so a tile was often not picked up (HA-240). */
const TOUCH_SLOP = 10;

export function beginDrag(e: PointerEvent, opts: DragOpts): void {
  if (e.button !== 0) return;
  const touch = e.pointerType === "touch";
  const x0 = e.clientX, y0 = e.clientY, id = e.pointerId;
  const el = e.currentTarget as HTMLElement;
  let started = false, timer = 0;
  const start = (x: number, y: number) => {
    started = true;
    suppress = true;
    try { el.setPointerCapture(id); } catch { /* the element may be gone */ }
    (navigator as any).vibrate?.(8);
    opts.onStart(x, y);
  };
  // Palette rows allow vertical panning; once a long-press has started a drag, the finger must move the tile,
  // not scroll the list (which would cancel the pointer).
  const noScroll = (ev: TouchEvent) => { if (started) ev.preventDefault(); };
  if (opts.immediate) start(x0, y0);
  else if (touch) {
    timer = window.setTimeout(() => start(x0, y0), 400);
    el.addEventListener("touchmove", noScroll, { passive: false });
  }
  const move = (ev: PointerEvent) => {
    if (ev.pointerId !== id) return;
    if (!started) {
      const far = Math.hypot(ev.clientX - x0, ev.clientY - y0) > (touch ? TOUCH_SLOP : 6);
      if (touch && far) return stop();   // a scroll, not a drag
      if (!touch && far) start(ev.clientX, ev.clientY);
      if (!started) return;
    }
    ev.preventDefault();
    opts.onMove(ev.clientX, ev.clientY);
  };
  const up = (ev: PointerEvent) => {
    if (ev.pointerId !== id) return;
    const was = started;
    stop();
    if (was) opts.onEnd(ev.clientX, ev.clientY, ev.type === "pointercancel");
    else suppress = false;
    release();
  };
  const key = (ev: KeyboardEvent) => {
    if (ev.key === "Escape" && started) {
      ev.preventDefault();
      stop();
      opts.onEnd(x0, y0, true);
      release();
    }
  };
  const stop = () => {
    clearTimeout(timer);
    el.removeEventListener("touchmove", noScroll);
    window.removeEventListener("pointermove", move, true);
    window.removeEventListener("pointerup", up, true);
    window.removeEventListener("pointercancel", up, true);
    window.removeEventListener("keydown", key, true);
  };
  window.addEventListener("pointermove", move, { capture: true, passive: false });
  window.addEventListener("pointerup", up, true);
  window.addEventListener("pointercancel", up, true);
  window.addEventListener("keydown", key, true);
}
