/* The pages of a design in its own editor and in the share dialog (home/usePages.tsx). @verifies HA-60 */
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/preact";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const made: any[] = [];
vi.mock("../src/setup/draw", async (real) => ({
  ...(await real<object>()),
  // What would be drawn, instead of a drawing.
  useShot: (_: unknown, key: string, make: () => Promise<any>, on: boolean) => { if (on) void make().then((m) => made.push(m.screen?.state)); return { shot: null, fresh: !!key }; },
  GlassShot: () => null,
}));
const { App } = await import("../src/context");
const { ScreenEdit } = await import("../src/home/ScreenEdit");
const { usePages } = await import("../src/home/usePages");
const { ShareSheet } = await import("../src/store/ShareSheet");
const { translator } = await import("../src/i18n");
const { mountWith } = await import("./storeHelpers");

const page = (n: number) => ({ type: "column", hidden: `{page != ${n}}`, children: [{ type: "label", text: `Text ${n}` }] });
const TABS = { type: "button", id: "t", on: { tap: { set: { page: 1 } } }, children: [] };
const doc = (n: number) => ({ lumilang: 1, id: "x", state: { page: 0 }, root: { type: "stack", children: [...Array.from({ length: n }, (_, i) => page(i)), TABS] } });
const board = { id: "x", name: "x", w: 480, h: 480, dpi: 170, shape: "rect" };
const mount = (api: any, node: any, lang = "en") => render(<App.Provider value={{ api, t: translator(lang), lang, toast: vi.fn(), confirm: vi.fn(), boards: [board], hass: { language: lang, states: {} } } as any}>{node}</App.Provider>);
const editor = (n: number) => mount({
  editScreen: vi.fn(async () => ({ text: "A", base: "b", versions: [], added: { values: {}, controls: {} }, parts: [], document: doc(n), state: { page: 0 }, problem: null })),
}, <ScreenEdit file="a.lumi.json" drawnFor="x" panels={[]} onClose={() => {}} />);

beforeEach(() => { made.length = 0; });
afterEach(cleanup);

async function walks() {
  // Planted: the preview left on its first page. Watched: page 2 of 3 could not be reached.
  await screen.findByText("Page 1 of 3");
  expect(screen.queryByLabelText("Previous screen")).toBeNull();
  fireEvent.click(screen.getByLabelText("Next screen"));
  fireEvent.click(screen.getByLabelText("Next screen"));
  await screen.findByText("Page 3 of 3");
  expect(screen.queryByLabelText("Next screen")).toBeNull();
  await waitFor(() => expect(made.at(-1).page).toBe(2));
}

it("reaches every page of a design in its editor", async () => { editor(3); await walks(); });

it("has no arrows for a design of one page", async () => {
  editor(1);
  await waitFor(() => expect(made.length).toBeGreaterThan(0));
  expect(screen.queryByLabelText("Next screen")).toBeNull();
});

it("reaches every page of a design before it is shared", async () => {
  const entry = { id: "e1", link: "l1", time: "2026-10-13T08:00:00Z", document: doc(3), state: { page: 0 } };
  mountWith(<ShareSheet source={{ kind: "assist", id: "e1" }} onClose={() => {}} />, { entries: [entry] } as any);
  await walks();
});

// Planted: the page kept by its place in the list. Watched: with the first page taken away, page 3 stood for page 2.
it("stays on its page when an edit takes another away", () => {
  const without = (...gone: number[]) => { const d = doc(4); return { ...d, root: { ...d.root, children: d.root.children.filter((_, i) => !gone.includes(i)) } }; };
  const { result, rerender } = renderHook(({ d }) => usePages(d, { page: 1 }), { initialProps: { d: doc(4) } });
  const turn = (step: number) => act(() => { (result.current.keys(null) as any).props.onTurn(step); });
  turn(1);
  expect(result.current.state).toEqual({ page: 2 });
  rerender({ d: without(0) });
  expect(result.current.state).toEqual({ page: 2 });
  rerender({ d: without(2) });
  expect(result.current.state).toEqual({ page: 1 });
});
