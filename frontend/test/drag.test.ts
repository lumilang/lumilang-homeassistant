import { describe, expect, it, vi } from "vitest";
import { beginDrag, consumeClickSuppression } from "../src/editor/drag";

const down = (el: HTMLElement, pointerType = "mouse") => {
  const e = new PointerEvent("pointerdown", { pointerId: 9, button: 0, pointerType, clientX: 0, clientY: 0 });
  Object.defineProperty(e, "currentTarget", { value: el });
  return e;
};

describe("drag", () => {
  it("a drag cancelled with Escape doesn't swallow the next click", async () => {
    const el = document.createElement("div");
    document.body.append(el);
    const onEnd = vi.fn();
    beginDrag(down(el), { onStart() {}, onMove() {}, onEnd });
    window.dispatchEvent(new PointerEvent("pointermove", { pointerId: 9, clientX: 40, clientY: 0 }));
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    expect(onEnd).toHaveBeenCalledWith(0, 0, true);
    await new Promise((r) => setTimeout(r, 0));
    expect(consumeClickSuppression()).toBe(false);
  });
  it("the click right after a drag is suppressed, once", () => {
    const el = document.createElement("div");
    beginDrag(down(el), { onStart() {}, onMove() {}, onEnd() {} });
    window.dispatchEvent(new PointerEvent("pointermove", { pointerId: 9, clientX: 40, clientY: 0 }));
    window.dispatchEvent(new PointerEvent("pointerup", { pointerId: 9, clientX: 40, clientY: 0 }));
    expect(consumeClickSuppression()).toBe(true);
    expect(consumeClickSuppression()).toBe(false);
  });
  it("a finger that drifts a little while it holds still picks the tile up (HA-240)", () => {
    // Android's own touch slop is 8 dp and its long press 400 ms (AOSP ViewConfiguration): a press of 0.4 s drifts about that far.
    vi.useFakeTimers();
    const el = document.createElement("div");
    const started = vi.fn(), moved = vi.fn();
    beginDrag(down(el, "touch"), { onStart: started, onMove: moved, onEnd() {} });
    window.dispatchEvent(new PointerEvent("pointermove", { pointerId: 9, clientX: 7, clientY: 5 })); // 8.6 px from where it went down
    vi.advanceTimersByTime(400);
    expect(started).toHaveBeenCalled();
    window.dispatchEvent(new PointerEvent("pointermove", { pointerId: 9, clientX: 60, clientY: 5 }));
    expect(moved).toHaveBeenCalledWith(60, 5);
    window.dispatchEvent(new PointerEvent("pointerup", { pointerId: 9, clientX: 60, clientY: 5 }));
    vi.useRealTimers();
  });
  it("a finger moves a grip at once, and a tile only after a long-press", () => {
    const el = document.createElement("div");
    const grip = vi.fn(), tile = vi.fn();
    beginDrag(down(el, "touch"), { immediate: true, onStart() {}, onMove: grip, onEnd() {} });
    window.dispatchEvent(new PointerEvent("pointermove", { pointerId: 9, clientX: 40, clientY: 0 }));
    expect(grip).toHaveBeenCalledWith(40, 0);
    window.dispatchEvent(new PointerEvent("pointerup", { pointerId: 9, clientX: 40, clientY: 0 }));
    beginDrag(down(el, "touch"), { onStart() {}, onMove: tile, onEnd() {} });
    window.dispatchEvent(new PointerEvent("pointermove", { pointerId: 9, clientX: 40, clientY: 0 }));
    expect(tile).not.toHaveBeenCalled(); // a scroll, before the long-press
    window.dispatchEvent(new PointerEvent("pointerup", { pointerId: 9, clientX: 40, clientY: 0 }));
  });
});
