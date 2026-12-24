// @vitest-environment node
import { describe, expect, it } from "vitest";
import { EdgeStroke, PagePan, edgeAt } from "../src/editor/gesture";

/* The panel's system edge swipe (display-fleet panel/main/gesture.c), as the editor's glass recognises it. */
const G = { w: 480, h: 320, dpi: 165, round: false }; // the 3.5": 4 mm is 26 px
const mm = (v: number) => (v * G.dpi) / 25.4;

/** A stroke from (x0, y0) to (x1, y1) in `n` samples `dt` ms apart; its last phase and swipe. */
function stroke(x0: number, y0: number, x1: number, y1: number, n = 8, dt = 16, g = G) {
  const s = new EdgeStroke(g);
  s.feed(x0, y0, true, 0);
  for (let k = 1; k <= n; k++) s.feed(x0 + ((x1 - x0) * k) / n, y0 + ((y1 - y0) * k) / n, true, k * dt);
  s.feed(x1, y1, false, (n + 1) * dt);
  return { phase: s.phase, swipe: s.swipe };
}

describe("the glass's edge swipe", () => {
  it("names the strip a press is in, the nearest edge winning, and none inside the screen", () => {
    expect(edgeAt(G, 2, 160)).toBe("left");
    expect(edgeAt(G, 478, 160)).toBe("right");
    expect(edgeAt(G, 240, 318)).toBe("bottom");
    expect(edgeAt(G, 240, 160)).toBeNull();
    expect(edgeAt(G, mm(4) + 1, 160)).toBeNull();
  });

  it("is a swipe in from the right edge: the document's `left` (page.next)", () => {
    expect(stroke(478, 160, 478 - mm(20), 160)).toEqual({ phase: "commit", swipe: "left" });
    expect(stroke(1, 160, mm(20), 160)).toEqual({ phase: "commit", swipe: "right" });
  });

  it("stays the document's inside the screen, when slow, short or mostly along the edge", () => {
    expect(stroke(300, 160, 100, 160).swipe).toBeNull(); // a drag inside the screen: a scroll
    expect(stroke(478, 160, 478 - mm(20), 160, 8, 160).swipe).toBeNull(); // past CLAIM_MS before the claim
    expect(stroke(478, 160, 478 - mm(3), 160).phase).toBe("idle"); // never claimed: a tap at the edge reaches the app
    expect(stroke(478, 100, 478 - mm(6), 200).swipe).toBeNull(); // mostly down: a list's scroll
  });

  it("commits a short stroke only when it is thrown, and a pulled-back one never", () => {
    expect(stroke(478, 160, 478 - mm(8), 160, 4, 10).swipe).toBe("left"); // 8 mm in 50 ms: thrown
    const back = new EdgeStroke(G);
    back.feed(478, 160, true, 0);
    back.feed(478 - mm(14), 160, true, 40);
    back.feed(478 - mm(2), 160, true, 400);
    back.feed(478 - mm(2), 160, false, 800);
    expect(back.phase).toBe("cancel");
  });

  it("takes a round glass's ring outside the inscribed square as its strips", () => {
    const R = { w: 240, h: 240, dpi: 188, round: true };
    expect(edgeAt(R, 236, 120)).toBe("right");
    expect(edgeAt(R, 120, 120)).toBeNull();
    expect(stroke(236, 120, 150, 120, 8, 16, R).swipe).toBe("left");
  });
});

/* The page drag (display-fleet UI-98): the vectors panel/test/test_gesture.c holds for gest_pan_*, on a 3.5" glass. */
describe("PagePan", () => {
  const g = { w: 480, h: 320, dpi: 165, round: false };
  const stroke = (pts: [number, number, number][], owned = false) => {
    const p = new PagePan(g);
    let phase = p.feed(pts[0][0], pts[0][1], true, pts[0][2], owned);
    for (const [x, y, t] of pts.slice(1, -1)) phase = p.feed(x, y, true, t);
    const [x, y, t] = pts.at(-1)!;
    phase = p.feed(x, y, false, t);
    return { phase, step: p.step, pan: p };
  };
  it("needs 4 mm before it claims", () => {
    const p = new PagePan(g);
    p.feed(300, 160, true, 0);
    expect(p.feed(285, 160, true, 30)).toBe("watch");
    expect(p.feed(270, 161, true, 60)).toBe("drag");
    expect(p.dx).toBe(-30);
  });
  it("turns to the next page past a quarter of the width, and to the one before the other way", () => {
    expect(stroke([[300, 160, 0], [270, 160, 50], [200, 160, 400], [170, 160, 900]]).step).toBe(1);
    expect(stroke([[100, 160, 0], [130, 160, 50], [200, 160, 400], [230, 160, 900]]).step).toBe(-1);
  });
  it("springs back when short and slow, and turns when short and thrown", () => {
    expect(stroke([[300, 160, 0], [270, 160, 50], [240, 160, 600], [240, 160, 900]]).phase).toBe("cancel");
    expect(stroke([[300, 160, 0], [270, 160, 20], [255, 160, 40], [250, 160, 50]]).phase).toBe("commit");
  });
  it("leaves a vertical stroke, a slow press, an owned control and an edge strip to their owners", () => {
    expect(stroke([[300, 100, 0], [302, 140, 50], [305, 200, 100]]).phase).toBe("idle");
    expect(stroke([[300, 160, 0], [298, 160, 350], [200, 160, 500], [100, 160, 600]]).phase).toBe("idle");
    expect(stroke([[300, 160, 0], [250, 160, 50], [100, 160, 100]], true).phase).toBe("idle");
    expect(stroke([[478, 160, 0], [440, 160, 50], [300, 160, 100]]).phase).toBe("idle");
  });
});

describe("ownsDrag (UI-98's arbitration)", () => {
  const box = { x: 0, y: 0, w: 100, h: 100 };
  it("a slider and a sideways scroller keep their drag; the screen and a label's text do not", async () => {
    const { ownsDrag } = await import("../src/editor/PanelPreview");
    expect(ownsDrag([{ ...box, gesture: "exclude" }], 10, 10)).toBe(true);
    expect(ownsDrag([{ ...box, scroll: "x", type: "obj", depth: 2 }], 10, 10)).toBe(true);
    expect(ownsDrag([{ ...box, scroll: "xy", type: "obj", depth: 0 }, { ...box, scroll: "xy", type: "label", depth: 5 }], 10, 10)).toBe(false);
    expect(ownsDrag([{ ...box, scroll: "y", type: "obj", depth: 2 }], 10, 10)).toBe(false);
    expect(ownsDrag([{ ...box, gesture: "exclude" }], 150, 10)).toBe(false);
  });
});
