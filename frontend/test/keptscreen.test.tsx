import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Panel } from "../src/api/types";
import { App } from "../src/context";
import { ChangeDesign, PanelRow } from "../src/home/PanelRow";
import { translator } from "../src/i18n";

afterEach(cleanup);

const PANEL: Panel = { panel_id: "p1", name: "Hall", status: "online", board: null, design_id: null, file: "blinds.lumi.json" };
const DESIGNS: any[] = [{ id: "d1", name: "Kitchen" }];

function mount(panel: Panel, extra: Record<string, unknown> = {}) {
  const api: any = {
    listScreens: vi.fn(async () => [{ file: "blinds.lumi.json", origin: "assistant" }, { file: "dial.lumi.json", origin: "store" }]),
    assignScreen: vi.fn(async () => [panel]),
    assign: vi.fn(async () => [panel]),
    unassign: vi.fn(async () => [panel]),
    ...extra,
  };
  const ctx: any = { api, t: translator("en"), toast: vi.fn(), hass: { language: "en" } };
  const onClose = vi.fn();
  render(<App.Provider value={ctx}><ChangeDesign panel={panel} designs={DESIGNS} onClose={onClose} /><PanelRow p={panel} designs={DESIGNS} onChange={() => {}} /></App.Provider>);
  return { api, ctx, onClose };
}

const option = (name: RegExp) => screen.findByRole("option", { name });

describe("Change design offers the kept screens (HA-82)", () => {
  it("lists a screen kept from an assistant beside the designs, marks the one shown and names it on the row", async () => {
    mount(PANEL);
    expect((await option(/blinds.*Kept from your assistant/)).getAttribute("aria-selected")).toBe("true");
    expect((await option(/dial.*Installed from the store/)).getAttribute("aria-selected")).toBe("false");
    expect((await option(/Its room/)).getAttribute("aria-selected")).toBe("false");
    expect(screen.getByText("Shows blinds")).toBeTruthy();
  });

  it("puts it on the panel with one press, and says why when it can't", async () => {
    const { api, onClose } = mount({ ...PANEL, file: null });
    fireEvent.click(await option(/blinds/));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(api.assignScreen).toHaveBeenCalledWith("blinds.lumi.json", ["p1"]);
    cleanup();
    const bad = mount({ ...PANEL, file: null }, { assignScreen: vi.fn(async () => { throw new Error("too large"); }) });
    fireEvent.click(await option(/blinds/));
    await waitFor(() => expect(bad.ctx.toast).toHaveBeenCalledWith(expect.stringContaining("too large")));
    expect(bad.onClose).not.toHaveBeenCalled();
  });
});
