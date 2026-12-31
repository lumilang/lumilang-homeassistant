/* The previews of a page with several boards: one renderer after another draws them all, and one that cannot be drawn
 * says so. @req HA-55 @req HA-150 @req HA-164 */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import { forgetDownloads } from "../src/editor/PanelPreview";
import { FALLBACK_BOARDS, boardOfScreen, customId } from "../src/model/boards";
import { drawOnBoard, forgetShots, holdRenderer, preload } from "../src/setup/Snapshots";
import { fakeHass, nativeApi } from "./fixtures";

const WASM = new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0]);
const [BIG, SMALL, OTHER] = FALLBACK_BOARDS;
const SQUARE = customId({ w: 480, h: 480, dpi: 169 });
const bundle = async () => import(/* @vite-ignore */ `file://${process.cwd()}/test/fake-bundle/panel.js`);
const doc = (id: string) => ({ lumilang: 1, id, root: { type: "col", children: [] } });
const drawing = (id: string) => async () => ({ document: doc(id), state: {}, page: 0 });
let before = [0, 0];

beforeEach(async () => {
  forgetDownloads();
  forgetShots();
  vi.stubGlobal("IntersectionObserver", undefined); // every card counts as in view
  vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(WASM));
  const b = await bundle();
  before = [b.started.length, b.closed.length];
});
afterEach(async () => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); (await bundle()).faults.refuse = false; });

it("a drawing whose renderer another board's took is asked again", async () => {
  const api = nativeApi(), bundled = api.previewBundle;
  api.previewBundle = async (id) => { await new Promise((ok) => setTimeout(ok, 50)); return bundled(id); };
  const asked = vi.spyOn(api, "previewBundle");
  const shot = drawOnBoard(api, SMALL, drawing("lost"), { gone: false });
  await waitFor(() => expect(asked).toHaveBeenCalled());
  preload(api, OTHER);
  expect(await shot).not.toBeNull();
});

it("gives up on one that is lost each time", async () => {
  const api = nativeApi(), bundled = api.previewBundle;
  api.previewBundle = async (id) => { if (id === SMALL.id) preload(api, OTHER); return bundled(id); };
  const asked = vi.spyOn(api, "previewBundle");
  expect(await drawOnBoard(api, SMALL, drawing("always"), { gone: false })).toBeNull();
  expect(asked.mock.calls.filter(([id]) => id === SMALL.id).length).toBeLessThanOrEqual(4);
});

it("a sheet opened while a thumbnail compiles keeps its renderer", async () => {
  const api = nativeApi(), asked = vi.spyOn(api, "previewBundle");
  let compiled!: () => void;
  const thumb = drawOnBoard(api, SMALL, async () => { await new Promise<void>((ok) => (compiled = ok)); return drawing("late")(); }, { gone: false });
  await waitFor(() => expect(compiled).toBeTruthy());
  const release = holdRenderer(OTHER);
  const first = compiled;
  first();
  await new Promise((ok) => setTimeout(ok, 50));
  expect(asked).not.toHaveBeenCalledWith(SMALL.id);
  release();
  await waitFor(() => expect(compiled).not.toBe(first));
  compiled();
  expect(await thumb).not.toBeNull();
});

function home(extra: Record<string, unknown> = {}) {
  const design = (id: string, board: string) => ({ id, name: id, board, area_id: null, rev: 1, panels: [], pages: [{ title: "Home", tiles: [{ entity: "light.kitchen_ceiling" }] }] });
  const api = nativeApi({
    designs: [design("one", SMALL.id), design("square", SQUARE), design("two", OTHER.id), design("three", SMALL.id)] as any,
    panels: [{ panel_id: "p1", name: "Hall", status: "online", board: BIG.id, design_id: null, file: "assistant.lumi.json" }] as any,
  });
  Object.assign(api, {
    listScreens: async () => ["assistant", "assistant-2"].map((n) => ({ file: `${n}.lumi.json`, origin: "assistant", board: BIG.id })),
    connectCheck: async ({ file }: any) => ({ needs: [], buttons: [], mapping: { values: {}, controls: {} }, values: {}, findings: [], document: doc(file), source: "document", state: {}, text: file }),
    ...extra,
  });
  render(<DisplaysApp hass={fakeHass()} api={api} narrow={false} path="" navigate={() => {}} />);
}
const drawn = () => [...document.querySelectorAll(".dcard")].map((c) => c.querySelector<HTMLElement>(".shotwrap")?.dataset.drawn);

it("every card of an overview with several boards is drawn, one renderer at a time", async () => {
  home();
  await waitFor(() => expect(drawn()).toEqual(Array(6).fill("true")), { timeout: 4000 });
  const b = await bundle();
  expect(b.started.length - before[0] - (b.closed.length - before[1])).toBeLessThanOrEqual(1);
});

it("a kept screen that cannot be read or is refused says so in its card", async () => {
  home({ connectCheck: async () => { throw new Error("no valid screen file"); } });
  const said = () => waitFor(() => expect(screen.getAllByText("No preview")).toHaveLength(2), { timeout: 4000 });
  await said();
  cleanup();
  (await bundle()).faults.refuse = true;
  home();
  await said();
});

it("the editor of a kept screen shows its preview over an overview of other boards", async () => {
  const parts = [{ path: "r/0", depth: 1, type: "label", text: "Hi", clock: false, devices: [], removable: true }];
  home({ editScreen: async () => ({ text: "T", added: { values: {}, controls: {} }, parts, document: doc("edit"), state: {}, problem: null, can_add: true, base: "b", versions: [] }) });
  fireEvent.click(await screen.findByRole("button", { name: "Open assistant-2" }));
  const sheet = within(await screen.findByRole("dialog"));
  await waitFor(() => expect(document.querySelector<HTMLElement>(".adopt-preview .shotwrap")?.dataset.drawn).toBe("true"), { timeout: 4000 });
  expect(sheet.getByDisplayValue("Hi")).toBeTruthy();
  fireEvent.click(sheet.getAllByRole("button", { name: "Close" })[0]);
  await waitFor(() => expect(drawn()).toEqual(Array(6).fill("true")), { timeout: 4000 });
});

const TAB = { w: 1280, h: 720, dpi: 294, shape: "rect" };
const onTab = { panel_id: "p9", name: "Tab5", status: "online", board: "m5stack_tab5", design_id: null, file: "assistant.lumi.json", display: TAB };
/** width / height of the glass in `el`. */
const ratio = (el: Element | null) => { const g = el!.querySelector<HTMLElement>(".glass")!.style; return parseFloat(g.width) / parseFloat(g.height); };
const card = (file: string) => document.querySelector(`[data-screen-file="${file}"]`);

it("a kept screen is drawn on its panel's announced glass, though the catalogue has no such board (HA-82)", () => {
  const on = (screen: any, panels: any[]) => boardOfScreen(FALLBACK_BOARDS, panels, screen);
  expect(on({ file: "assistant.lumi.json", board: SMALL.id }, [onTab])).toMatchObject(TAB);
  expect(on({ file: "a", board: customId({ ...TAB, shape: "rect" }) }, [onTab])).toMatchObject(TAB);
  expect(on({ file: "a", board: SMALL.id }, [])).toBe(FALLBACK_BOARDS.find((b) => b.id === SMALL.id));
  expect(on({ file: "a" }, [onTab])).toBeUndefined();
  expect(on({ file: "a" }, [{ ...onTab, file: "a", display: null }])).toBeUndefined(); // a board nobody knows
});

it("the card and the editor draw it at its size, and one of unknown size is never drawn at another's", async () => {
  const parts = [{ path: "r/0", depth: 1, type: "label", text: "Hi", clock: false, devices: [], removable: true }];
  home({
    subscribeFleet: async (cb: any) => { cb({ panels: [onTab], found: [], listening_since: null }); return () => {}; },
    listScreens: async () => ["assistant", "assistant-2"].map((n) => ({ file: `${n}.lumi.json`, origin: "assistant", board: null })),
    editScreen: async ({ file }: any) => ({ text: file, added: { values: {}, controls: {} }, parts, document: doc(file), state: {}, problem: null, can_add: true, base: "b", versions: [] }),
  });
  await waitFor(() => expect(card("assistant.lumi.json")!.querySelector<HTMLElement>(".shotwrap")?.dataset.drawn).toBe("true"), { timeout: 4000 });
  expect(ratio(card("assistant.lumi.json"))).toBeCloseTo(1280 / 720, 1);
  expect(card("assistant-2.lumi.json")!.textContent).toContain("Size unknown");
  expect(card("assistant-2.lumi.json")!.querySelector(".glass")).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "Open assistant-2" }));
  const pick = await screen.findByLabelText(/size of this design is not known/);
  expect(document.querySelector(".adopt-preview .glass")).toBeNull();
  fireEvent.change(pick, { target: { value: [...pick.querySelectorAll("option")].find((o) => o.textContent === "Tab5")!.value } });
  await waitFor(() => expect(ratio(document.querySelector(".adopt-preview"))).toBeCloseTo(1280 / 720, 1));
});
