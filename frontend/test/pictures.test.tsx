import { cleanup, render, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Design, Screen } from "../src/api/types";
import { usePictures } from "../src/editor/usePictures";

afterEach(cleanup);

const DESIGN = { id: "d1", name: "Hall", board: "dlc35010r", pages: [{ tiles: [{ entity: "camera.door" }] }] } as unknown as Design;
const SCREEN: Screen = { document: {}, state: { "t0.pic_on": 1 }, values: { "t0.pic_on": 1 }, page: 0 };
const BINDINGS = { "t0.pic": { camera: "camera.door", width: 100, height: 60, fit: "cover", pace: 5 }, "t0.txt": { template: "{{ 1 }}" } };

/** The hook as the editor uses it: what it asked for, and the screen it hands the canvas. */
function mount(api: any, bindings: Record<string, unknown> | undefined, page = 0) {
  const seen: Partial<ReturnType<typeof usePictures>> = {};
  const Probe = ({ b }: { b: Record<string, unknown> | undefined }) => {
    Object.assign(seen, usePictures(api, DESIGN, "dlc35010r", page, b));
    return null;
  };
  const r = render(<Probe b={bindings} />);
  return { seen, rerender: (b: Record<string, unknown> | undefined) => r.rerender(<Probe b={b} />) };
}

describe("the editor's canvas draws the camera picture (HA-170)", () => {
  it("asks for the links of the screen it shows and draws them", async () => {
    let push: (v: Record<string, unknown>) => void = () => {};
    const stop = vi.fn();
    const api = { subscribePictures: vi.fn(async (_i: unknown, cb: (v: Record<string, unknown>) => void) => ((push = cb), stop)) };
    const { seen } = mount(api, BINDINGS);
    await waitFor(() => expect(api.subscribePictures).toHaveBeenCalledTimes(1));
    expect(api.subscribePictures.mock.calls[0][0]).toMatchObject({ board: "dlc35010r", page: 0 });
    expect(seen.overlay!(SCREEN)).toBe(SCREEN); // no link yet: the screen as it is
    push({ "t0.pic": "https://ha.example/api/lumilang/camera/abc" });
    await waitFor(() => expect(seen.overlay!(SCREEN).values).toEqual({ "t0.pic_on": 1, "t0.pic": "https://ha.example/api/lumilang/camera/abc" }));
    const drawn = seen.overlay!(SCREEN);
    expect(seen.overlay!(SCREEN)).toBe(drawn); // the same screen and links: the same object, so no redraw
    push({ "t0.pic": "https://ha.example/api/lumilang/camera/def" }); // a rotation
    await waitFor(() => expect(seen.overlay!(SCREEN).values!["t0.pic"]).toBe("https://ha.example/api/lumilang/camera/def"));
    cleanup();
    expect(stop).toHaveBeenCalled(); // the links end with the editor
  });

  it("keeps a camera's link until the new ones come when its tile changes size, and never gives it to another camera (HA-22)", async () => {
    const pushes: ((v: Record<string, unknown>) => void)[] = [], stops: ReturnType<typeof vi.fn>[] = [];
    const api = { subscribePictures: vi.fn(async (_i: unknown, cb: (v: Record<string, unknown>) => void) => { pushes.push(cb); stops.push(vi.fn()); return stops.at(-1)!; }) };
    const { seen, rerender } = mount(api, BINDINGS);
    await waitFor(() => expect(pushes).toHaveLength(1));
    const wide = { "t0.pic": { ...BINDINGS["t0.pic"], width: 300 } }, other = { "t0.pic": { ...BINDINGS["t0.pic"], camera: "camera.yard" } };
    const link = (bindings: unknown) => seen.overlay!({ ...SCREEN, bindings } as Screen).values!["t0.pic"];
    pushes[0]({ "t0.pic": "https://ha.example/a" });
    await waitFor(() => expect(link(BINDINGS)).toBe("https://ha.example/a"));
    expect(link(wide)).toBe("https://ha.example/a"); // the size a drag shows, before it is made
    expect(link(other)).toBeUndefined();
    // A size passed over quickly: the one that never gave a link is ended, not the one on the glass.
    rerender({ "t0.pic": { ...BINDINGS["t0.pic"], width: 200 } });
    await waitFor(() => expect(pushes).toHaveLength(2));
    rerender(wide);
    await waitFor(() => expect(pushes).toHaveLength(3));
    expect(stops[1]).toHaveBeenCalledTimes(1);
    expect(link(wide)).toBe("https://ha.example/a");
    expect(stops[0]).not.toHaveBeenCalled(); // its link still answers
    pushes[2]({ "t0.pic": "https://ha.example/b" });
    await waitFor(() => expect(link(wide)).toBe("https://ha.example/b"));
    expect(stops[0]).not.toHaveBeenCalled(); // the glass may ask for it once more
    await waitFor(() => expect(stops[0]).toHaveBeenCalledTimes(1), { timeout: 3000 });
    cleanup();
    expect(stops[2]).toHaveBeenCalledTimes(1);
  });

  it("drops the links it had when the new ones are refused: those have ended", async () => {
    let push: (v: Record<string, unknown>) => void = () => {}, n = 0;
    const stop = vi.fn();
    const api = { subscribePictures: vi.fn(async (_i: unknown, cb: typeof push) => { if (n++) throw new Error("no"); push = cb; return stop; }) };
    const { seen, rerender } = mount(api, BINDINGS);
    await waitFor(() => expect(api.subscribePictures).toHaveBeenCalledTimes(1));
    push({ "t0.pic": "https://ha.example/a" });
    await waitFor(() => expect(seen.overlay!({ ...SCREEN, bindings: BINDINGS } as Screen).values!["t0.pic"]).toBeTruthy());
    const wide = { "t0.pic": { ...BINDINGS["t0.pic"], width: 300 } };
    rerender(wide);
    await waitFor(() => expect(stop).toHaveBeenCalledTimes(1));
    expect(seen.overlay!({ ...SCREEN, bindings: wide } as Screen).values!["t0.pic"]).toBeUndefined();
  });

  it("asks for nothing while the screen binds no camera, and starts again when one is added", async () => {
    const api = { subscribePictures: vi.fn(async () => () => {}) };
    const { rerender } = mount(api, { "t0.txt": { template: "{{ 1 }}" } });
    await new Promise((r) => setTimeout(r, 20));
    expect(api.subscribePictures).not.toHaveBeenCalled();
    rerender(BINDINGS);
    await waitFor(() => expect(api.subscribePictures).toHaveBeenCalledTimes(1));
  });

  it("does nothing against an integration that has no such subscription", async () => {
    const { seen } = mount({}, BINDINGS);
    await new Promise((r) => setTimeout(r, 20));
    expect(seen.overlay!(SCREEN)).toBe(SCREEN);
  });

  it("names each camera without a picture and why, until one arrives", async () => {
    let push: (v: Record<string, unknown>, why: Record<string, string | null>) => void = () => {};
    const api = { subscribePictures: vi.fn(async (_i: unknown, cb: typeof push) => ((push = cb), () => {})) };
    const both = { ...BINDINGS, "t0.big": { camera: "camera.door" }, cam: { camera: "camera.yard" } }; // a drawing's key is its own
    const { seen, rerender } = mount(api, both);
    await waitFor(() => expect(api.subscribePictures).toHaveBeenCalledTimes(1));
    push({}, { "t0.pic": "source timed out", "t0.big": "source timed out" });
    push({ "t0.pic": "" }, {}); // the feed takes the link away after a while: the reason stays
    push({}, { cam: "no address" });
    const yard = { index: null, camera: "camera.yard", reason: "no address" };
    await waitFor(() => expect(seen.missing).toEqual([{ index: 0, camera: "camera.door", reason: "source timed out" }, yard]));
    push({}, { "t0.pic": null, "t0.big": null });
    await waitFor(() => expect(seen.missing).toEqual([yard]));
    rerender({ "t0.txt": { template: "{{ 1 }}" } });
    await waitFor(() => expect(seen.missing).toEqual([]));
  });

  it("says why Home Assistant gave no links at all", async () => {
    const api = { subscribePictures: vi.fn(async () => { throw new Error("Unauthorized"); }) };
    const { seen } = mount(api, BINDINGS);
    await waitFor(() => expect(seen.missing).toEqual([{ index: null, camera: null, reason: "Unauthorized" }]));
  });
});
