/* The one picture an AI is sent of a drawing: one page at twice its size, or every page at its real size. @req HA-257 */
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const states: any[] = [], put: any[] = [], said: any[] = [];
let size: number[] = [];
vi.mock("../src/setup/Snapshots", () => ({ drawOnBoard: async (_a: any, _b: any, make: () => Promise<any>) => {
  const screen = await make(), state = { ...screen.state, ...screen.values };  // as Snapshots' renderer reads them
  states.push(state);
  return { bitmap: { width: 480, height: 320, state }, w: 480, h: 320, density: 1 };
} }));
import { NAME, STRIP, pictureOf } from "../src/editor/looks";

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
