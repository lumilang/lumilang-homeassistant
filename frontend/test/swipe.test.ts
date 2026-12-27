// lumilang.js's page swipe: the browser panel turns pages as a panel's system layer does (HA-60).
import { beforeAll, describe, expect, it, vi } from "vitest";
import text from "../../custom_components/lumilang/frontend/text.json";

const load = async (): Promise<any> => await import("../../custom_components/lumilang/frontend/lumilang.js" as string);
// lumilang.js fetches its texts as it loads: answered here, or the run ends with the request cut off.
beforeAll(() => vi.stubGlobal("fetch", async () => new Response(JSON.stringify(text))));

const TURN = "{floor(page) >= 1 ? 0 : floor(page) + 1}";
const DOC = { id: "home", on: { swipe: { left: { set: { page: TURN }, emit: "page.show" }, right: { emit: "page.prev" } } } };
const SLIDER = { x: 0, y: 200, w: 480, h: 60, type: "slider", clickable: true, gesture: "" };

describe("a sideways drag on the browser panel", () => {
  it("is the page's only past the claim, sideways, off a control that owns its drag, on a screen that swipes", async () => {
    const { swipeStart, swipeMove, swipeEnd } = await load();
    const session = { screen: { doc: DOC, page: 0 } };
    expect(swipeStart({ screen: { doc: {}, page: 0 } }, [], 480, 400, 100, 0)).toBeNull();
    expect(swipeStart(session, [SLIDER], 480, 400, 220, 0)).toBeNull();
    const tap = swipeStart(session, [SLIDER], 480, 400, 100, 0);
    expect(swipeMove(tap, 395, 101)).toBe(false);
    const scroll = swipeStart(session, [], 480, 400, 100, 0);
    expect(swipeMove(scroll, 396, 160)).toBe(false);
    expect(swipeMove(scroll, 100, 160)).toBe(false);
    const drag = swipeStart(session, [], 480, 400, 100, 0);
    expect(swipeMove(drag, 340, 105)).toBe(true);
    expect(swipeEnd(drag, 340, 900)).toBeNull(); // short and slow
    expect(swipeEnd(drag, 200, 900)).toBe("left");
    expect(swipeEnd(drag, 340, 50)).toBe("left"); // short, but flung
    expect(swipeEnd({ ...drag, x: 200 }, 400, 900)).toBe("right");
  });

  it("writes the page the document sets and says its verb; else the verb alone", async () => {
    const { swipeTurn } = await load();
    const session = { screen: { doc: DOC, page: 1 } }, panel = { receive: vi.fn() }, emit = vi.fn();
    swipeTurn(session, panel, "left", emit);
    expect(panel.receive).toHaveBeenCalledWith("lumilang/patch", JSON.stringify({ page: 0 }));
    expect(JSON.parse(emit.mock.calls[0][0])).toEqual({ doc: "home", v: "page.show", from: "page", value: 0 });
    swipeTurn(session, panel, "right", emit);
    expect(panel.receive).toHaveBeenCalledTimes(1);
    expect(JSON.parse(emit.mock.calls[1][0])).toEqual({ doc: "home", v: "page.prev" });
  });
});
