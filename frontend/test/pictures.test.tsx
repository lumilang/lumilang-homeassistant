import { cleanup, render, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Design, Screen } from "../src/api/types";
import { usePictures } from "../src/editor/usePictures";

afterEach(cleanup);

const DESIGN = { id: "d1", name: "Hall", board: "dlc35010r", pages: [{ tiles: [{ entity: "camera.door" }] }] } as unknown as Design;
const SCREEN: Screen = { document: {}, state: { "t0.pic_on": 1 }, values: { "t0.pic_on": 1 }, page: 0 };
const BINDINGS = { "t0.pic": { camera: "camera.door", width: 100, height: 60, fit: "cover", pace: 5 }, "t0.txt": { template: "{{ 1 }}" } };

/** The hook as the editor uses it: what it asked for, and the screen it hands the canvas. */
function mount(api: any, bindings: Record<string, unknown> | undefined, page = 0, refused?: (why: string | null) => void) {
  const seen: { overlay?: (s: Screen) => Screen } = {};
  const Probe = ({ b }: { b: Record<string, unknown> | undefined }) => {
    seen.overlay = usePictures(api, DESIGN, "dlc35010r", page, b, refused);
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

  it("says why Home Assistant gave no link, and takes it back once nothing is asked for", async () => {
    const said: (string | null)[] = [];
    const api = { subscribePictures: vi.fn(async () => { throw new Error("Unauthorized"); }) };
    const { rerender } = mount(api, BINDINGS, 0, (why) => said.push(why));
    await waitFor(() => expect(said.at(-1)).toBe("Unauthorized"));
    rerender({ "t0.txt": { template: "{{ 1 }}" } });
    await waitFor(() => expect(said.at(-1)).toBeNull());
  });
});
