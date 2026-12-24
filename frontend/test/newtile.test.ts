// @vitest-environment node
/* The tile an entity gets when the setup adds it or the palette drops it (tiles.ts newTile): wiring.py `kind_for` at its
 * default size, from the compiler's own table (data.json "wiring"), so it is never a tile the compiler's check flags
 * (audit §3: HA demo's Ecobee, a range thermostat, got setpoint keys it can't set and the home card said "1 broken binding").
 * tests/fixtures/new_tiles.json holds both choosers, this one and tests/test_wiring.py's, to the same cases. */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import type { Board } from "../src/api/types";
import { D } from "../src/compile/data";
import type { HassEntityState } from "../src/hass";
import { domainOf, features, newTile, offersOf, unmetInputs, type KindInput } from "../src/model/tiles";
import { kindOf } from "../src/model/wiring";
import { designOf, draft, initialChoice } from "../src/setup/model";
import { fakeHass } from "./fixtures";

const cases: (HassEntityState & { tile: string | null; size: string })[] =
  JSON.parse(readFileSync(join(__dirname, "../../tests/fixtures/new_tiles.json"), "utf8")).cases;
const inputs = D.wiring.INPUTS as Record<string, KindInput[]>;
const unmet = (st: HassEntityState) => {
  const t = newTile(st.entity_id, st);
  return unmetInputs(inputs[kindOf(t)] ?? [], t.size!, domainOf(st.entity_id), offersOf(st), t.features);
};

describe("a new tile is one its entity fills (wiring.py kind_for, HA-5)", () => {
  it.each(cases.map((c) => [c.entity_id, c] as const))("%s", (_id, c) => {
    const t = newTile(c.entity_id, c);
    expect([t.tile ?? null, t.size]).toEqual([c.tile, c.size]);
    expect(unmet(c)).toEqual([]);
  });

  it("gives a range thermostat no setpoint to show, and no Shows options its tile doesn't have", () => {
    const ecobee = cases.find((c) => c.entity_id === "climate.ecobee")!;
    expect(offersOf(ecobee).map((o) => o.part)).not.toContain("setpoint");
    expect(features(ecobee)).toEqual([]);
    expect(features(cases.find((c) => c.entity_id === "climate.heatpump")!)).toEqual([]);
  });

  it("keeps an unavailable entity's own tile: what it offers is unknown until it is back", () => {
    expect(newTile("climate.ecobee", { entity_id: "climate.ecobee", state: "unavailable", attributes: {} })).toEqual({ entity: "climate.ecobee", size: "2x1" });
  });

  it("the setup finishes with no tile the compiler flags, whatever is added", () => {
    const hass = fakeHass();
    const ids = Object.keys(hass.states);
    const c = { ...initialChoice({ name: "Home", board: "dlc35010r", area_id: null }, { id: "dlc35010r" } as Board), picked: ids };
    const d = designOf(c, draft(c), hass, { id: "dlc35010r" } as Board);
    const tiles = d.pages.flatMap((p) => p.tiles);
    expect(tiles).toHaveLength(ids.length);
    for (const t of tiles) expect([t.entity, unmet(hass.states[t.entity!])]).toEqual([t.entity, []]);
    expect(tiles.find((t) => t.entity === "climate.ecobee")).toEqual({ entity: "climate.ecobee", tile: "sensor", size: "1x1" });
  });
});
