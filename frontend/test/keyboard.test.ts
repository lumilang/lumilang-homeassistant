/* The help for the keyboard shows only where there is one (ui/useKeyboard.ts). */
import { act, cleanup, renderHook } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useKeyboard } from "../src/ui/useKeyboard";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const pointer = (coarse: boolean) => vi.stubGlobal("matchMedia", (q: string) => ({ matches: coarse && q.includes("coarse"), addEventListener() {}, removeEventListener() {} }));
const press = (key: string) => act(() => { window.dispatchEvent(new KeyboardEvent("keydown", { key })); });

describe("whether the person has a keyboard", () => {
  it("is so on a computer from the start", () => {
    pointer(false);
    expect(renderHook(() => useKeyboard()).result.current).toBe(true);
  });

  it("is not so on a phone, whose own keyboard types letters, until a Tab or an arrow comes", () => {
    pointer(true);
    const { result } = renderHook(() => useKeyboard());
    expect(result.current).toBe(false);
    press("a");
    expect(result.current).toBe(false);
    press("ArrowDown");
    expect(result.current).toBe(true);
  });
});
