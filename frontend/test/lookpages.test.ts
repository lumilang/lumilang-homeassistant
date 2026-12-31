/* The one picture an AI is sent of a drawing: one page at twice its size, or every page at its real size. @req HA-257 */
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const states: any[] = [], put: any[] = [], said: any[] = [];
let size: number[] = [], trees: any[][] = [];
vi.mock("../src/setup/Snapshots", () => ({ drawOnBoard: async (_a: any, _b: any, make: () => Promise<any>) => {
  const screen = await make(), state = { ...screen.state, ...screen.values };  // as Snapshots' renderer reads them
  states.push(state);
  return { bitmap: { width: 480, height: 320, state }, w: 480, h: 320, density: 1, tree: trees[state.page] };
} }));
import { NAME, STRIP, faultsIn, pictureOf } from "../src/editor/looks";

beforeEach(() => {
  states.length = put.length = said.length = 0;
  vi.stubGlobal("OffscreenCanvas", class {
    constructor(w: number, h: number) { size = [w, h]; }
    getContext() { return { fillRect() {}, drawImage: (b: any, ...at: number[]) => put.push([b.state.page, ...at]), fillText: (t: string, x: number, y: number) => said.push([t, x, y]) }; }
    convertToBlob() { return Promise.resolve(new Blob(["png"])); }
  });
});
afterEach(() => vi.unstubAllGlobals());

const board = { id: "b", w: 480, h: 320, dpi: 165 } as any, page = { tiles: [] } as any;
const api = { compile: async () => ({ screen: { document: {}, state: { level: 7 }, values: { page: 1 }, page: 0 } }) } as any;

it("draws one page at twice its size, the code under it", async () => {
  expect(await pictureOf(api, board, page, "ABCD")).toBe(btoa("png"));
  expect(size).toEqual([960, 640 + STRIP]);
  expect(put).toEqual([[1, 0, 0, 960, 640]]);
  expect(said).toEqual([["A B C D", 12, 640 + STRIP / 2]]);
});

it("draws every page at its real size, each under its number, and changes only the page", async () => {
  await pictureOf(api, board, page, "ABCD", {}, { key: "page", values: [1, 0, 2], total: 3 });
  expect(states).toEqual([1, 0, 2].map((n) => ({ level: 7, page: n })));
  expect(size).toEqual([960, 2 * (320 + NAME) + STRIP]);
  expect(put).toEqual([[1, 0, NAME, 480, 320], [0, 480, NAME, 480, 320], [2, 0, 320 + 2 * NAME, 480, 320]]);
  expect(said.map((s) => s[0])).toEqual(["Page 1 of 3 (page = 1)", "Page 2 of 3 (page = 0)", "Page 3 of 3 (page = 2)", "A B C D"]);
});

// @req HA-270
it("measures every page and says where a fault is, unless it is on all of them", async () => {
  const text = (t: string, y = 10) => ({ depth: 1, text: t, x: 10, y, w: 80, h: 20 }), key = (name: string, w: number) => ({ depth: 1, name, emit: name, x: 300, y: 200, w, h: 60 });
  const pages = { key: "page", values: [1, 0, 2], total: 3 };
  trees = [[text("Heat"), key("menu", 20)], [text("Print"), key("menu", 20)], [text("Files", 310), key("menu", 20)]];
  const all = await faultsIn(api, board, page, {}, pages);
  expect(all.map((f) => [f.say.split(" at ")[0], f.texts])).toEqual([["the control [0] is 20 by 60 px", ["menu"]], ["where page is 2: the text [0] runs off the glass", ["Files"]]]);
  states.length = 0;
  expect((await faultsIn(api, board, page)).map((f) => f.texts)).toEqual([["menu"]]);  // one page: as before
  expect(states).toEqual([{ level: 7, page: 1 }]);
  // A page that could not be drawn says nothing of the others: what is on all that were drawn is said once.
  trees = [[], [key("menu", 20)], [key("menu", 20)]];
  expect((await faultsIn(api, board, page, {}, pages)).map((f) => f.say.split(" at ")[0])).toEqual(["the control [0] is 20 by 60 px"]);
  trees = [];
  expect(await faultsIn(api, board, page, {}, pages)).toEqual([]);
  // Twelve at most, and each page has its worst among them.
  trees = [0, 1, 2].map((p) => [0, 1, 2, 3, 4, 5].map((i) => text(`${p}${i}`, 320 + 30 * i)));
  const many = await faultsIn(api, board, page, {}, pages);
  expect(many).toHaveLength(12);
  expect(many.slice(0, 3).map((f) => f.say.slice(0, 15))).toEqual(["where page is 1", "where page is 0", "where page is 2"]);
});
