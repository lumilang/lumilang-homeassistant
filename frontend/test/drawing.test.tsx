/* A drawing in the editor (@req HA-171): a name, sizes it is not cut in, removal, the devices it uses; no entity questions. */
import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Compiled, Design } from "../src/api/types";
import { App as Ctx, type AppCtx } from "../src/context";
import { Inspector } from "../src/editor/Inspector";
import { translator } from "../src/i18n";
import { devicesOf } from "../src/model/drawing";
import { FALLBACK_BOARDS, boardById } from "../src/model/boards";
import { fakeHass } from "./fixtures";

afterEach(cleanup);

const tile = {
  tile: "lumilang", node: { type: "col", children: [] },
  bindings: { level: { template: "{{ state_attr('light.kitchen_ceiling', 'brightness') | int }}" } },
  actions: { go: [{ action: "light.toggle", target: { entity_id: "light.kitchen_ceiling" } }] },
};
const design: Design = { id: "d", name: "n", board: "dlc35010r", rev: 1, panels: [], pages: [{ tiles: [tile] }] } as unknown as Design;
const compiled = {
  pages: 1, findings: [], rows_fit: 3, drawn: { "0": { rows: 2, span: 2 } },
  layout: [{ page: 0, tiles: [{ index: 0, page: 0, page_index: 0, tid: "t0", col: 0, row: 0, span: 2, rows: 2, size: "1x1", shown_size: "2x2" }] }],
} as unknown as Compiled;

function open() {
  const onTile = vi.fn(), onRemove = vi.fn(), hass = fakeHass({ language: "en" });
  render(<Ctx.Provider value={{ t: translator("en"), hass, boards: FALLBACK_BOARDS } as unknown as AppCtx}>
    <Inspector design={design} board={boardById(FALLBACK_BOARDS, "dlc35010r")} compiled={compiled} panels={[]} selected={{ index: 0, tile }}
      onTile={onTile} onChangeEntity={() => {}} onRemove={onRemove} onDesign={() => {}} page={0} onPageLayout={() => {}} onPanels={() => {}} />
  </Ctx.Provider>);
  return { onTile, onRemove };
}

describe("a drawing's inspector (HA-171)", () => {
  it("names and removes it, and never asks for an entity", () => {
    const { onTile, onRemove } = open();
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Lamp dial" } });
    expect(onTile).toHaveBeenLastCalledWith({ name: "Lamp dial" });
    fireEvent.click(screen.getByRole("button", { name: "Remove tile" }));
    expect(onRemove).toHaveBeenCalled();
    expect(screen.queryByText(/missing|lumilang/i)).toBeNull();
  });

  it("turns off the sizes that would cut it, and says why", () => {
    const { onTile } = open();
    expect(screen.getByRole("button", { name: "1 row" })).toHaveProperty("disabled", true);
    expect(screen.getByRole("button", { name: "1 column" })).toHaveProperty("disabled", true);
    expect(screen.getByText("Under 2 rows this drawing would be cut off on this panel.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "3 rows" }));
    expect(onTile).toHaveBeenLastCalledWith({ rows: 3 });
  });

  it("lists the devices it shows and controls", () => {
    open();
    expect(screen.getByText("shows and controls it")).toBeTruthy();
    expect(devicesOf(tile, {})).toEqual([]);
  });
});
