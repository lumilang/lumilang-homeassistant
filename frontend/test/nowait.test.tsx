import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import type { Api, Design } from "../src/api/types";
import { fakeHass, nativeApi } from "./fixtures";

/* @req HA-313: no picture in the editor waits for Home Assistant. For the kinds in tile_kinds.json. */
const design: Design = {
  id: "k1", name: "Kitchen", board: "dlc35010r", area_id: "kitchen", rev: 1, panels: [],
  pages: [{ title: "Kitchen", tiles: [{ entity: "light.kitchen_ceiling" }, { entity: "sensor.hallway_temp" }] }, { title: "Two", tiles: [{ entity: "climate.kitchen", size: "2x1" }] }],
};
function Harness({ api, hass }: { api: Api; hass: any }) {
  const [path, setPath] = useState("/design/k1");
  return <DisplaysApp hass={hass} api={api} narrow={false} path={path} navigate={(p) => setPath(p)} />;
}
const tiles = () => [...document.querySelectorAll(".glass .tile.hit")] as HTMLElement[];

beforeEach(() => {
  localStorage.clear();
  vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({ createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }), putImageData() {} } as never);
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    const glass = (this as HTMLElement).classList?.contains("glass"), [x, y, w, h] = glass ? [100, 100, 592, 392] : [0, 0, 0, 0];
    return { left: x, top: y, right: x + w, bottom: y + h, width: w, height: h, x, y, toJSON() {} } as DOMRect;
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

/** The editor open on two tiles, then Home Assistant as before, `slow` (5 s an answer) or `gone`; `shown`: what the glass was last sent. */
async function open(state: "here" | "slow" | "gone") {
  const { sent } = await import(/* @vite-ignore */ `file://${__dirname}/fake-bundle/panel.js`);
  const base = nativeApi({ designs: [design] });
  let on = false;
  const late = <A extends unknown[], R>(f: (...a: A) => Promise<R>) => async (...a: A): Promise<R> => {
    if (on && state === "gone") throw new Error("connection lost");
    if (on && state === "slow") await new Promise((r) => setTimeout(r, 5000));
    return f(...a);
  };
  const api = { ...base, compile: late(base.compile) } as Api;
  render(<Harness api={api} hass={fakeHass()} />);
  await waitFor(() => expect(tiles()).toHaveLength(2), { timeout: 10000 });
  await act(async () => {});
  on = true;
  // A tile is a `t` node in a `w` one, which the editor's marks give its width.
  const page = (n: any): any[] => (n?.children ?? []).flatMap((k: any) => (/^w\d+$/.test(k.id) ? [[k.children[0].text, k.width, k.children[0].type]] : page(k)));
  const drawn = () => sent.filter(([l]: [string]) => l === "lumilang/doc").map(([, text]: [string, string]) => page(JSON.parse(text).root));
  const shown = () => drawn().at(-1);
  const soon = () => act(async () => { await new Promise((r) => setTimeout(r, 400)); }); // the 50 ms are the speed check's (perf/run.mjs)
  const hold = async (i: number) => { fireEvent.keyDown(tiles()[i], { key: "Enter" }); await soon(); }; // picked up with the keys
  return { shown, drawn, soon, hold, api, back: () => { on = false; } };
}

describe("the editor shows an edit without an answer (HA-313)", () => {
  for (const state of ["here", "slow", "gone"] as const) {
    it(`a tile removed and brought back: Home Assistant ${state}`, async () => {
      const { shown, soon, hold } = await open(state);
      await hold(1);
      fireEvent.keyDown(tiles()[1], { key: "Delete" });
      await soon();
      expect(shown()).toHaveLength(1);
      fireEvent.click(screen.getByTitle("Undo (Ctrl+Z)"));
      await soon();
      expect(shown()).toHaveLength(2);
    }, 20000);
    it(`a tile made another size with the keys: Home Assistant ${state}`, async () => {
      const { shown, soon, hold } = await open(state), was = shown();
      await hold(1);
      fireEvent.keyDown(tiles()[1], { key: "ArrowRight", shiftKey: true });
      await soon();
      expect(shown()).not.toEqual(was);
    }, 20000);
    it(`a page turned: Home Assistant ${state}`, async () => {
      const { shown, soon } = await open(state);
      fireEvent.keyDown(document.querySelector("section.center")!, { key: "PageDown" });
      await soon();
      expect(shown()).toHaveLength(1);
    }, 20000);
    it.each(["added with a tap", "dropped on the glass"])(`a device %s is its real tile, and is saved as the same design: Home Assistant ${state}`, async (how) => {
      const { shown, soon, api, back } = await open(state);
      const row = await screen.findByRole("listitem", { name: /Kitchen heating/ }), t = tiles()[0].style;
      const at = { clientX: 100 + parseFloat(t.left) + parseFloat(t.width) * 0.25, clientY: 100 + parseFloat(t.top) + parseFloat(t.height) / 2 };
      if (how === "added with a tap") fireEvent.click(row);
      else await act(async () => {
        fireEvent.pointerDown(row, { pointerId: 1, button: 0, pointerType: "mouse", clientX: 10, clientY: 10 });
        fireEvent.pointerMove(window, { pointerId: 1, ...at });
        fireEvent.pointerUp(window, { pointerId: 1, ...at });
      });
      await soon();
      expect(shown()).toHaveLength(3);
      if (state !== "here") expect(shown().map((x) => x[2])).toContain("climate"); // here: the test's own answer, without components
      back();
      fireEvent.click(screen.getByRole("button", { name: /^Save/ }));
      await waitFor(async () => expect((await api.getDesign("k1")).pages[0].tiles.map((x) => x.entity).sort()).toEqual(["climate.kitchen", "light.kitchen_ceiling", "sensor.hallway_temp"]));
    }, 20000);
  }
  it("the late answer to an edit before does not take the glass back", async () => {
    const { drawn, soon, hold } = await open("slow");
    await hold(1);
    fireEvent.keyDown(tiles()[1], { key: "Delete" });
    await soon();
    fireEvent.click(screen.getByTitle("Undo (Ctrl+Z)"));
    await soon();
    const at = drawn().length - 1;
    await act(async () => { await new Promise((r) => setTimeout(r, 5500)); });
    expect(drawn().slice(at).map((d: any[]) => d.length)).toEqual(drawn().slice(at).map(() => 2));
  }, 20000);
});
