/* The glass offers no tile to tap for a page that is no longer the one shown: after a page is added or turned to, the
   renderer's boxes are still the old page's until it has drawn the new one, and a tap there would select a tile of the
   page that is gone (@req HA-174). */
import { cleanup, render } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Design } from "../src/api/types";
import { App as Ctx, type AppCtx } from "../src/context";
import { Canvas } from "../src/editor/Canvas";
import { translator } from "../src/i18n";
import { FALLBACK_BOARDS, boardById } from "../src/model/boards";
import { fakeHass } from "./fixtures";

let drawn: ((screen: any, laid: any, boxes: any, level: number) => void) | undefined;
vi.mock("../src/editor/PanelPreview", () => ({
  PanelPreview: (p: any) => { drawn = p.onDrawn; return null; },
}));

afterEach(cleanup);

const tileAt = (i: number) => ({ index: i, page: 0, page_index: i, tid: `t${i}`, col: 0, row: i, span: 1, rows: 1, size: "1x1", shown_size: "1x1" });
const design = { id: "d", name: "n", board: "dlc35010r", rev: 1, panels: [], pages: [{ tiles: [{ entity: "light.a" }, { entity: "light.b" }] }, { tiles: [{ entity: "light.c" }] }] } as unknown as Design;
const board = boardById(FALLBACK_BOARDS, "dlc35010r")!;
const box = { x: 0, y: 0, w: 100, h: 50 };

function props(page: number, laid: any, compiled: any = laid): any {
  return {
    design, board, laid, titled: false, pages: 2, page, firstIndex: page ? 2 : 0, mode: "edit", light: false, oneToOne: false,
    selected: null, focused: null, findings: new Map(), moved: new Set(), drop: null, slots: null, replacing: null, lifted: null,
    sizing: undefined, blank: false, drawn: { screen: {}, laid: compiled }, canvasRef() {}, onSelect() {}, onTileDown() {}, onHandleDown() {},
    onTileKey() {}, onCell() {}, pager: { at: page, count: 2, onTurn() {} },
  };
}

describe("the boxes of a drawn page", () => {
  it("are offered while that page is shown, and no longer once another page is", () => {
    const first = { page: 0, tiles: [tileAt(0), tileAt(1)] };
    const second = { page: 1, tiles: [{ ...tileAt(2), page: 1, page_index: 0, row: 0 }] };
    const ctx = { hass: fakeHass(), t: translator("en") } as unknown as AppCtx;
    const view = render(<Ctx.Provider value={ctx}><Canvas {...props(0, first)} /></Ctx.Provider>);
    drawn!({}, first, { tiles: new Map([[0, box], [1, box]]), cells: new Map(), names: new Map(), dots: [], cellGrid: undefined, grid: undefined }, 0);
    view.rerender(<Ctx.Provider value={ctx}><Canvas {...props(0, first)} /></Ctx.Provider>);
    expect(document.querySelectorAll(".glass .tile.hit").length).toBe(2);
    view.rerender(<Ctx.Provider value={ctx}><Canvas {...props(1, second, first)} /></Ctx.Provider>);
    expect(document.querySelectorAll(".glass .tile.hit").length).toBe(0); // the second page is not compiled or drawn yet
    view.rerender(<Ctx.Provider value={ctx}><Canvas {...props(1, second)} /></Ctx.Provider>);
    expect(document.querySelectorAll(".glass .tile.hit").length).toBe(0); // compiled, not drawn yet
    drawn!({}, second, { tiles: new Map([[2, box]]), cells: new Map(), names: new Map(), dots: [], cellGrid: undefined, grid: undefined }, 0);
    view.rerender(<Ctx.Provider value={ctx}><Canvas {...props(1, second)} /></Ctx.Provider>);
    expect([...document.querySelectorAll(".glass .tile.hit")].map((e) => e.getAttribute("data-index"))).toEqual(["2"]);
  });
});

describe("the note on a camera without a picture", () => {  // @verifies HA-170
  it("has a row of its own under the design, outside what holds the page's name", () => {
    const laid = { page: 0, tiles: [tileAt(0)] }, ctx = { hass: fakeHass(), t: translator("en") } as unknown as AppCtx;
    render(<Ctx.Provider value={ctx}><Canvas {...props(0, laid)} pictureNote="No picture" /></Ctx.Provider>);
    const note = document.querySelector(".picture-fault")!;
    expect(note.textContent).toBe("No picture");
    expect(note.closest(".stage")).toBeNull();
    expect(note.previousElementSibling!.classList.contains("stage")).toBe(true);
  });
});
