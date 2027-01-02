/* The designs the layout step promotes (display-fleet HA-58): pinned copies shipped with the integration until the
 * store's read API is served (HA-30), so picking one fetches nothing. A design that needs an entity HA does not have is
 * shown, marked, and not offered; one HA cannot make at all is not listed (the 3D house waits for HA-9 and HA-30).
 * @req HA-58 */
import type { Page, Tile } from "../api/types";
import type { Hass } from "../hass";
import { areaOf, ours } from "../hass";
import { newTile } from "../model/tiles";

export interface Featured {
  id: string;
  /** The design's pages, from the room's devices where the design uses some (the first `n` lights for the bedside). */
  pages: (hass: Hass, area: string | null, ids: string[]) => Page[];
  /** An entity of this domain is what the design shows: without one in Home Assistant it is drawn from a demo, marked, and not offered. */
  needs?: string;
  /** Moving pictures and sound: last on a board that is e-paper. */
  lively?: boolean;
}

/** The house's own first entity of `domain` (never a panel's). */
export const entityOf = (hass: Hass, domain: string): string | undefined => Object.keys(hass.states).find((id) => id.startsWith(`${domain}.`) && !ours(hass, id));

export const readyFor = (f: Featured, hass: Hass): boolean => (!f.needs || !!entityOf(hass, f.needs));

/** One entity's tile to the whole glass, on a colour board as on e-paper. */
const alone = (id: string, domain: string, extra: Partial<Tile> = {}): Featured =>
  ({ id, needs: domain, pages: (hass) => [{ fill: true, tiles: [{ entity: entityOf(hass, domain)!, size: "2x2", ...extra }] }] });

const lightsOf = (hass: Hass, area: string | null, ids: string[], n: number) => {
  const lights = ids.filter((id) => (id.startsWith("light.") || id.startsWith("switch.")) && !ours(hass, id));
  const mine = area ? lights.filter((id) => areaOf(hass, id) === area) : [];
  return (mine.length ? mine : lights).slice(0, n);
};

export const ALL_FEATURED: Featured[] = [
  alone("weather", "weather"),
  alone("thermostat", "climate"),
  alone("alarm", "alarm_control_panel", { features: ["status"] }),
  { ...alone("media", "media_player"), lively: true },
  { id: "energy", pages: () => [{ fill: true, tiles: [{ tile: "energy" }, { tile: "clock" }] }] },
  {
    id: "bedside",
    pages: (hass, area, ids) => [{ keys: true, tiles: [{ tile: "clock", size: "2x2" }, ...lightsOf(hass, area, ids, 3).map((id): Tile => ({ ...newTile(id, hass.states[id]), size: "1x1" }))] }],
  },
];

/** The cards for a board in the order they are shown: what Home Assistant can fill first, a moving picture after the rest on paper. */
export const featuredFor = (hass: Hass, paper: boolean): Featured[] =>
  ALL_FEATURED.map((f, i) => ({ f, i, k: (readyFor(f, hass) ? 0 : 2) + (paper && f.lively ? 1 : 0) })).sort((x, y) => x.k - y.k || x.i - y.i).map((x) => x.f);

/** The layout step's other start: the editor with its AI sheet open (HA-58). */
export const AI = "ai";
