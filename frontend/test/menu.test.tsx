import { render } from "preact";
import { act } from "preact/test-utils";
import { afterEach, expect, it, vi } from "vitest";
import { Menu } from "../src/ui/Menu";

afterEach(() => { document.body.replaceChildren(); vi.restoreAllMocks(); });

/** Where the menu opens, 200 px high, in a window of `tall` px with its button at `top`. */
async function opened(top: number, tall = 800) {
  vi.stubGlobal("innerHeight", tall);
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    return this.className === "menu-pop" ? new DOMRect(0, 0, 180, 200) : new DOMRect(100, top, 40, 40);
  });
  const at = document.body.appendChild(document.createElement("div"));
  await act(async () => render(<Menu label="More" items={[{ label: "Edit", run: () => {} }]} />, at));
  await act(async () => at.querySelector("button")!.click());
  return parseFloat(at.querySelector<HTMLElement>(".menu-pop")!.style.top);
}

// @req HA-301 Planted: always below the button. Watched: at 760 the menu began at 804, below the window.
it("opens a menu where it shows whole", async () => {
  expect(await opened(100)).toBe(144);
  expect(await opened(760)).toBe(556);
  expect(await opened(150, 300)).toBe(92);
});
