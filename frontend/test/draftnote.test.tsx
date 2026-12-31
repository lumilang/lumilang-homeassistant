/* A long report of the AI's change scrolls in its own box and does not move the glass (@req HA-257). */
import { render, screen, fireEvent, cleanup } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DraftNote, REPORT_LINES } from "../src/editor/DraftNote";
import { App as Ctx, type AppCtx } from "../src/context";
import { fakeHass } from "./fixtures";
import en from "../src/i18n/en.json";
import de from "../src/i18n/de.json";

/** @req HA-257: a long report of the AI's change must not move the glass; it scrolls in its own box. */
describe("the draft's note", () => {
  afterEach(cleanup);
  for (const [name, words] of [["English", en], ["German", de]] as const) {
    it(`keeps a report of 20 lines to ${REPORT_LINES} lines high at 360 px, ${name}, and the keys stay`, () => {
      const report = Array.from({ length: 20 }, (_, i) => `${words["change.second_failed"]} ${i + 1}`).join("\n");
      const onKeep = vi.fn(), onUndo = vi.fn();
      const { container } = render(<Ctx.Provider value={{ t: (k: string) => k, hass: fakeHass({}) } as unknown as AppCtx}><div style={{ width: "360px" }}><DraftNote said={`${words["change.drafted"]} ${report}`} keep={words["change.keep"]} undo={words["editor.undo"]} onKeep={onKeep} onUndo={onUndo} /></div></Ctx.Provider>);
      const box = container.querySelector(".alert") as HTMLElement, text = box.querySelector("span") as HTMLElement;
      expect(text.style.maxHeight).toBe(`calc(${REPORT_LINES} * 1.4em)`);  // the report never grows past three lines
      expect(text.style.overflowY).toBe("auto");  // and scrolls in its own place
      expect(box.style.overflowY).toBe("");  // the box and its keys do not scroll away with it
      expect(text.textContent).toContain("20");  // all of it is there to scroll to
      fireEvent.click(screen.getByRole("button", { name: words["change.keep"] }));
      fireEvent.click(screen.getByRole("button", { name: words["editor.undo"] }));
      expect(onKeep).toHaveBeenCalledTimes(1);
      expect(onUndo).toHaveBeenCalledTimes(1);
    });
  }
});
