/* How a camera's or a player's picture sits, chosen on its tile (@req HA-170): the image element's `fit` and `object-position`. */
import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Compiled, Design, Tile } from "../src/api/types";
import { App as Ctx, type AppCtx } from "../src/context";
import { Inspector } from "../src/editor/Inspector";
import { translator } from "../src/i18n";
import { FALLBACK_BOARDS, boardById } from "../src/model/boards";
import { fakeHass } from "./fixtures";

afterEach(cleanup);

const compiled = {
  pages: 1, findings: [], rows_fit: 3, drawn: { "0": { rows: 2, span: 2 } },
  layout: [{ page: 0, tiles: [{ index: 0, page: 0, page_index: 0, tid: "t0", col: 0, row: 0, span: 2, rows: 2, size: "2x2", shown_size: "2x2" }] }],
} as unknown as Compiled;

function open(tile: Tile, lang = "en") {
  const onTile = vi.fn(), hass = fakeHass({ language: lang });
  const design = { id: "d", name: "n", board: "dlc35010r", rev: 1, panels: [], pages: [{ tiles: [tile] }] } as unknown as Design;
  render(<Ctx.Provider value={{ t: translator(lang), hass, boards: FALLBACK_BOARDS } as unknown as AppCtx}>
    <Inspector design={design} board={boardById(FALLBACK_BOARDS, "dlc35010r")} compiled={compiled} panels={[]} selected={{ index: 0, tile }}
      onTile={onTile} onChangeEntity={() => {}} onRemove={() => {}} onDesign={() => {}} page={0} pageNo={(at) => at + 1} shown={{ n: 1, of: 1 }} onPanels={() => {}} />
  </Ctx.Provider>);
  return onTile;
}

const select = (label: string) => screen.getByLabelText(label) as HTMLSelectElement;
const words = (s: HTMLSelectElement) => [...s.options].map((o) => [o.value, o.textContent]);

describe("a picture's inspector (HA-170)", () => {
  it("offers fill, whole and stretch, and the part kept while the edges are cut", () => {
    const onTile = open({ entity: "camera.front_door" });
    expect(words(select("Picture"))).toEqual([["cover", "Fill the tile (cut the edges)"], ["contain", "Show the whole picture"], ["fill", "Stretch"]]);
    expect(words(select("Part that stays visible")).map((o) => o[0])).toEqual(["center", "top", "bottom", "left", "right"]);
    fireEvent.change(select("Part that stays visible"), { target: { value: "top" } });
    expect(onTile).toHaveBeenLastCalledWith({ "object-position": "top" });
    fireEvent.change(select("Picture"), { target: { value: "contain" } });
    expect(onTile).toHaveBeenLastCalledWith({ fit: "contain", "object-position": undefined });
  });

  it("asks for no part where nothing is cut, and writes nothing for the default", () => {
    const onTile = open({ entity: "media_player.living_tv", fit: "fill" });
    expect(screen.queryByLabelText("Part that stays visible")).toBeNull();
    fireEvent.change(select("Picture"), { target: { value: "cover" } });
    expect(onTile).toHaveBeenLastCalledWith({ fit: undefined });
  });

  it("speaks German, and is not on a lamp", () => {
    open({ entity: "camera.front_door" }, "de");
    expect(select("Bild").selectedOptions[0].textContent).toBe("Ausfüllen (Ränder abschneiden)");
    cleanup();
    open({ entity: "light.kitchen_ceiling" });
    expect(screen.queryByLabelText("Picture")).toBeNull();
  });
});
