/* The editor's screen size and type (HA-57): shown in the bar, changed there, and copied where a panel shows the display. */
import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App as Ctx, type AppCtx } from "../src/context";
import { SizeDialog } from "../src/editor/SizeDialog";
import { translator } from "../src/i18n";
import { FALLBACK_BOARDS, boardById, glassOf } from "../src/model/boards";

afterEach(cleanup);

function open(shownOn: string[]) {
  const onUse = vi.fn(), onCopy = vi.fn();
  render(<Ctx.Provider value={{ t: translator("en"), boards: FALLBACK_BOARDS } as unknown as AppCtx}>
    <SizeDialog value="dlc35010r" drawn={boardById(FALLBACK_BOARDS, "dlc35010r")} shownOn={shownOn} onUse={onUse} onCopy={onCopy} onClose={() => {}} />
  </Ctx.Provider>);
  return { onUse, onCopy };
}

describe("screen size and type (HA-57)", () => {
  it("takes another panel, or a round glass of its own size", () => {
    const { onUse } = open([]);
    fireEvent.click(screen.getByDisplayValue("custom"));
    fireEvent.input(screen.getByLabelText("Width (px)"), { target: { value: "400" } });
    fireEvent.click(screen.getByLabelText("Round"));
    fireEvent.click(screen.getByRole("button", { name: "Use this size" }));
    expect(glassOf(onUse.mock.calls[0][0])).toMatchObject({ w: 400, shape: "round" });
  });

  it("offers a copy while a panel shows the display", () => {
    const { onUse, onCopy } = open(["Hall"]);
    expect(screen.getByRole("note").textContent).toContain("Hall shows this display");
    fireEvent.click(screen.getByDisplayValue("gc9a01"));
    fireEvent.click(screen.getByRole("button", { name: "Make a copy in this size" }));
    expect(onCopy).toHaveBeenCalledWith("gc9a01");
    expect(onUse).not.toHaveBeenCalled();
  });
});
