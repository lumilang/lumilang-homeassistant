/* The page keys beside a design (ui/Pager.tsx), one component for the editor and the dialogs (@req HA-60). */
import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App as Ctx, type AppCtx } from "../src/context";
import { translator } from "../src/i18n";
import { Pager, type PagerProps } from "../src/ui/Pager";
import { pageOfDoc } from "../src/editor/PanelPreview";
import { fakeHass } from "./fixtures";

afterEach(cleanup);
const ctx = { hass: fakeHass(), t: translator("en") } as unknown as AppCtx;
const pager = (p: Partial<PagerProps>) => <Ctx.Provider value={ctx}><Pager at={0} count={3} onTurn={() => {}} {...p}><i>glass</i></Pager></Ctx.Provider>;
const names = () => screen.queryAllByRole("button").map((b) => b.getAttribute("aria-label") ?? b.textContent);

describe("the page keys", () => {
  it("are there only where a page is, and say which page is shown", () => {
    const view = render(pager({}));
    expect(names()).toEqual(["Next screen"]);
    view.rerender(pager({ at: 1, names: ["A", "Lights"] }));
    expect(names()).toEqual(["Previous screen", "Next screen"]);
    expect(screen.getByRole("status").textContent).toBe("Page 2 of 3: Lights");
    view.rerender(pager({ at: 2 }));
    expect(names()).toEqual(["Previous screen"]);
    expect(screen.getByRole("status").textContent).toBe("Page 3 of 3");
    view.rerender(pager({ count: 1 }));
    expect(names()).toEqual([]);
  });

  it("stand under the design where the room is narrow, so that it keeps the whole width", () => {
    const { container } = render(pager({ at: 1, under: true }));
    expect(container.querySelector(".pager")!.className).toContain("keys-under");
    expect(names()).toEqual(["Previous screen", "Next screen"]);
  });

  it("offer a new page on every page, once, and in the right key's place at the last", () => {
    const onPress = vi.fn(), add = { label: "Add page", onPress };
    const view = render(pager({ add }));
    expect(names()).toEqual(["Next screen", "Add page"]);
    view.rerender(pager({ add, at: 2 }));
    expect(names()).toEqual(["Previous screen", "Add page"]);
    expect(screen.getByRole("button", { name: "Add page" }).className).toContain("page-key on");
    fireEvent.click(screen.getByRole("button", { name: "Add page" }));
    expect(onPress).toHaveBeenCalledTimes(1);
  });

  it("take no room where there is one page: the row under the design adds the next", () => {
    render(pager({ count: 1, label: "Page 1", add: { label: "Add page", onPress() {} } }));
    expect(screen.getByRole("button", { name: "Add page" }).className).toBe("page-add");
    expect(document.querySelector(".pager.lone")).toBeTruthy();
  });

  it("hand the focus to the other key when the one pressed goes at an end", () => {
    const turns: number[] = [];
    const view = render(pager({ at: 1, onTurn: (s) => turns.push(s) }));
    const on = screen.getByRole("button", { name: "Next screen" });
    on.focus();
    fireEvent.click(on);
    view.rerender(pager({ at: 2 }));
    expect(turns).toEqual([1]);
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Previous screen" }));
  });
});

describe("the page a Try it session shows", () => {
  it("is in its state, or in the document's id where a document holds one page", () => {
    expect(pageOfDoc("k1_3", '{"mk": 1}')).toBe(2);
    expect(pageOfDoc("kitchen_2", '{"page": 0}')).toBeNull(); // every page in one document: the id is the design's own
    expect(pageOfDoc("k1", "{}")).toBeNull();
  });
});
