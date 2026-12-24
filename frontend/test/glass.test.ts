// @vitest-environment node
import { describe, expect, it, vi } from "vitest";
import { evenPixels } from "../src/editor/PanelPreview";
import { isPaper, keepPaperLook, naturalScale, paperLook, wholePixels, wholeScale } from "../src/editor/paper";

describe("the editor's glass", () => {
  const canvas = (cssW: number, w: number) => ({ width: w, style: {} as any, getBoundingClientRect: () => ({ width: cssW }) }) as unknown as HTMLCanvasElement;
  it("keeps square pixels at a whole device-pixel scale and scales smoothly between", () => {
    const at = (cssW: number, dpr: number) => { const c = canvas(cssW, 480); evenPixels(c, dpr); return c.style.imageRendering; };
    expect(at(960, 1)).toBe("pixelated");
    expect(at(480, 2)).toBe("pixelated");
    expect(at(700, 1)).toBe("auto");
    expect(at(480, 1.5)).toBe("auto");
    expect(at(320, 1)).toBe("auto");
  });
});

describe("e-paper on the editor's glass", () => {
  const epd = { w: 400, h: 300 };
  it("is told by the board's kind, or its 1-bit and grey colour classes", () => {
    expect(isPaper({ kind: "epaper", color: "bwr" })).toBe(true);
    expect(isPaper({ kind: "lcd", color: "bw" })).toBe(true);
    expect(isPaper({ kind: "lcd", color: "bwy" })).toBe(true);
    expect(isPaper({ color: "grey" })).toBe(true);
    expect(isPaper({ kind: "lcd", color: "rgb565" })).toBe(false);
    expect(isPaper({ kind: "amoled", color: "rgb565" })).toBe(false);
  });
  it("takes the largest whole number of device pixels per panel pixel that fits, and one where not even that fits", () => {
    // 85.4 mm of glass for 400 px: 4.68 px/mm is one css px per panel pixel
    expect(wholePixels(epd, 85.4, 12, 1)).toBe(2);
    expect(wholePixels(epd, 85.4, 4.6, 1)).toBe(1); // a room too small crops: never below one
    expect(wholePixels(epd, 85.4, 4.7, 1)).toBe(1);
    expect(wholePixels(epd, 85.4, 12, 2)).toBe(2.5); // 5 device px
    expect(wholePixels(epd, 85.4, 8, 3)).toBe(1); // 3 device px: 5 would be 666.66 css px, which layout cannot hold
  });
  it("remembers the viewer's paper look, on by default, and survives a browser with no storage", () => {
    const held = new Map<string, string>();
    vi.stubGlobal("localStorage", { getItem: (k: string) => held.get(k) ?? null, setItem: (k: string, v: string) => void held.set(k, v) });
    expect(paperLook()).toBe(true);
    keepPaperLook(false);
    expect(paperLook()).toBe(false);
    keepPaperLook(true);
    expect(paperLook()).toBe(true);
    const denied = () => { throw new Error("denied"); };
    vi.stubGlobal("localStorage", { getItem: denied, setItem: denied });
    expect(paperLook()).toBe(true);
    expect(() => keepPaperLook(false)).not.toThrow();
    vi.unstubAllGlobals();
  });
});

describe("previews are never drawn below 1x", () => {
  const sizes: [number, number][] = [[400, 300], [480, 480], [800, 480], [320, 240], [466, 466], [64, 64], [4096, 4096]];
  const dprs = [1, 1.25, 1.5, 2, 3];
  it("takes whole device pixels per panel pixel, at least one, and no more than the box holds", () => {
    for (const dpr of dprs) for (const [w, h] of sizes) for (const box of [50, 200, 340, 380, 799, 1000, 2500, 9000]) {
      const k = wholeScale(w, h, box, dpr) * dpr;
      expect(k, `${w}x${h} in ${box} at ${dpr}`).toBeGreaterThanOrEqual(1);
      expect(Math.abs(k - Math.round(k)), `${w}x${h} in ${box} at ${dpr}`).toBeLessThan(1e-9);
      if (box * dpr >= w) expect(w * (k / dpr)).toBeLessThanOrEqual(box + 1e-9);
    }
  });
  it("crops a box that is too small instead of shrinking the picture", () => {
    expect(wholeScale(800, 480, 312, 1)).toBe(1);
    expect(wholeScale(800, 480, 312, 2)).toBe(0.5); // one device pixel
    expect(wholeScale(240, 240, 700, 1)).toBe(2);
  });
  it("draws a card's picture at one css pixel, in whole device pixels", () => {
    expect([1, 1.25, 1.5, 2, 3].map((d) => naturalScale(d) * d)).toEqual([1, 1, 2, 2, 3]);
    expect(naturalScale(1)).toBe(1);
  });
});
