import { render } from "preact";
import { act } from "preact/test-utils";
import { afterEach, expect, it, vi } from "vitest";
import { Menu } from "../src/ui/Menu";

afterEach(() => { document.body.replaceChildren(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

/** Where the menu opens, 200 px high, 260 px wide, in a window 390 px wide and `tall` px high. */
async function opened(top: number, tall = 800, left = 100) {
  vi.stubGlobal("innerHeight", tall);
  vi.stubGlobal("innerWidth", 390);
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    return this.className === "menu-pop" ? new DOMRect(0, 0, 260, 200) : new DOMRect(left, top, 40, 40);
  });
  const at = document.body.appendChild(document.createElement("div"));
  await act(async () => render(<Menu label="More" items={[{ label: "Edit", run: () => {} }]} />, at));
  await act(async () => at.querySelector("button")!.click());
  const { style } = at.querySelector<HTMLElement>(".menu-pop")!;
  return { x: parseFloat(style.left), y: parseFloat(style.top) };
}

// @req HA-301 Planted: always below the button. Watched: at 760 the menu began at 804, below the window.
it("opens a menu where it shows whole", async () => {
  expect((await opened(100)).y).toBe(144);
  expect((await opened(760)).y).toBe(556);
  expect((await opened(150, 300)).y).toBe(92);
  expect((await opened(100, 800, 340)).x).toBe(122); // its right end 8 px inside the window
});
