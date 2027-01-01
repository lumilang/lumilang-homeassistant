import { describe, expect, it } from "vitest";
import type { Design, Page, Panel } from "../src/api/types";
import { FALLBACK_BOARDS, boardById, boardOfPanel, productBoards, shownOn } from "../src/model/boards";
import * as ops from "../src/model/design";
import {
  EDGE_ZONE, TILE_PAD, designPageOf, flatIndex, freeCells, fromFlat, gridFor, insertAt, localCompile, movedUp, nameLines, pagesOf, sizeFits, tileBox,
} from "../src/model/layout";
import { resizeFate } from "../src/model/resize";
import { defaultKind, defaultSize, features, offer } from "../src/model/tiles";
import { D } from "../src/compile/data";
import { fakeHass } from "./fixtures";

const B = (id: string) => boardById(FALLBACK_BOARDS, id);
const design = (tiles: Design["pages"][0]["tiles"], board = "dlc35010r"): Design => ({ id: "d", name: "Kitchen", board, rev: 1, pages: [{ title: "Kitchen", tiles }], panels: [] });

describe("grid (spec.py's)", () => {
  it("gives the boards editor.md's table says", () => {
    const g24 = gridFor(B("esp32_2432s024"), undefined, undefined, false), g35 = gridFor(B("dlc35010r"), undefined, undefined, false), g7 = gridFor(B("esp32_8048s070c"), undefined, undefined, false), round = gridFor(B("gc9a01"), undefined, undefined, false);
    // The header and the dots sit in bands that take no row (HA-50): the 3.5" holds three.
    expect([g24.columns, g24.rows]).toEqual([1, 2]);
    expect([g35.columns, g35.rows]).toEqual([2, 3]);
    expect([g7.columns, g7.rows]).toEqual([4, 6]);
    expect(gridFor(B("dlc35010r"), "none", undefined, false).rows).toBe(3);
    expect(round.focus).toBe(true);
  });
  it("wraps a name to two lines only where one row holds them (spec.py `_two_lines`)", () => {
    expect(nameLines(1, gridFor(B("esp32_8048s070c"), undefined, undefined, false))).toBe(1); // 9 mm at 133 dpi: 47 px, short of 50
    expect(nameLines(2, gridFor(B("esp32_8048s070c"), undefined, undefined, false))).toBe(2);
    expect(nameLines(1, gridFor(B("dlc35010r"), undefined, undefined, false))).toBe(2);
    expect(nameLines(1, gridFor(B("esp32_2432s024"), undefined, undefined, false))).toBe(2);
  });
  it("keeps every tile inside the glass", () => {
    for (const b of FALLBACK_BOARDS) {
      const g = gridFor(b, undefined, undefined, false);
      if (g.focus) continue;
      const box = tileBox(g, { col: g.columns - 1, row: g.rows - 1, span: 1, rows: 1 });
      expect(box.x + box.w).toBeLessThanOrEqual(g.wMm - g.padMm + 1e-6);
      expect(box.y + box.h).toBeLessThanOrEqual(g.hMm - g.padMm + 1e-6);
    }
  });
});

describe("local layout", () => {
  const hass = fakeHass();
  it("puts each tile in the first free cell it fits, and continues a page past its grid", () => {
    const d = design([{ entity: "light.kitchen_ceiling" }, { entity: "sensor.hallway_temp", size: "2x1" }, { entity: "switch.coffee" }, { entity: "light.kitchen_counter" }, { entity: "lock.front_door" }, { entity: "switch.coffee" }, { entity: "light.hall" }]);
    const c = localCompile(d, B("dlc35010r"), hass);
    // 2×3 grid: the 2×1 reading takes the second row, coffee the cell it left on the first; the last two go on page 2.
    expect(c.layout[0].tiles.map((t) => [t.index, t.col, t.row, t.span])).toEqual([[0, 0, 0, 1], [2, 1, 0, 1], [1, 0, 1, 2], [3, 0, 2, 1], [4, 1, 2, 1]]);
    expect(c.pages).toBe(2);
    expect(c.verdict).toBe("split");
    expect(pagesOf(c, d, 0)).toHaveLength(2);
  });
  it("keeps a tile in the cell it was given, spanning its rows there (HA-50)", () => {
    const d = design([{ entity: "light.kitchen_ceiling", at: [1, 2] }, { entity: "switch.coffee", at: [1, 2] }, { entity: "light.hall", at: [5, 9] }]);
    const c = localCompile(d, B("dlc35010r"), hass);
    // The first keeps its cell; the second's is taken, the third's off the grid: the first free cells.
    expect(c.layout[0].tiles.map((t) => [t.index, t.col, t.row])).toEqual([[1, 0, 0], [2, 1, 0], [0, 1, 2]]);
  });
  it("pages the kitchen as spec.py does: 2×1 tiles one row on two columns, no page left fillable", () => {
    // Blind, Ceiling, Coffee machine, Cooker hood, Counter strip, Kitchen heating: 9 cells on a 2×3 grid.
    const kitchen = ["cover.kitchen_blind", "light.kitchen_ceiling", "switch.coffee", "fan.kitchen_hood", "light.kitchen_counter", "climate.kitchen"];
    const hood = { ...hass, states: { ...hass.states, "fan.kitchen_hood": { ...hass.states["fan.kitchen_hood"], attributes: { friendly_name: "Cooker hood", percentage: 40 } } } };
    const c = localCompile(design(kitchen.map((entity) => ({ entity }))), B("dlc35010r"), hood as any);
    const cells = c.layout.map((p) => p.tiles.reduce((n, t) => n + t.span * t.rows, 0));
    expect(cells).toEqual([6, 3]); // three rows: page 1 full, page 2 the counter and the heating
    expect(c.layout[0].tiles.map((t) => t.index)).toEqual([0, 1, 2, 3]);
    expect(c.layout.flatMap((p) => p.tiles).every((t) => t.rows === 1)).toBe(true);
    // The 7" keeps the two-row tiles, all on its 4×6 grid.
    expect(localCompile(design(kitchen.map((entity) => ({ entity }))), B("esp32_8048s070c"), hood as any).pages).toBe(1);
  });
  it("shows one tile at a time on a round face, and warns what it narrows", () => {
    const d = design([{ entity: "climate.kitchen" }, { entity: "light.kitchen_ceiling" }], "gc9a01");
    const c = localCompile(d, B("gc9a01"), hass);
    expect(c.verdict).toBe("focus");
    expect(c.pages).toBe(2);
    expect(c.findings).toContainEqual(expect.objectContaining({ code: "narrowed", index: 0, severity: "warning" }));
  });
  it("opens a start design with no warning: its one tile fills the glass at the size the design gave it (HA-240)", () => {
    const board = { ...B("dlc35010r"), id: "c480", w: 480, h: 480, dpi: 160 };
    const d: Design = { ...design([{ entity: "climate.kitchen", size: "2x2" }], "c480"), layout: "focus" };
    const c = localCompile(d, board, hass as any);
    expect(c.findings.filter((f) => f.severity !== "info")).toEqual([]);
  });
  it("finds the design page and continuation a page the glass turned to is", () => {
    const tiles = Array.from({ length: 7 }, () => ({ entity: "switch.coffee" }));
    const d: Design = { ...design(tiles), pages: [{ title: "A", tiles }, { title: "Empty", tiles: [] }, { title: "B", tiles: [{ entity: "light.hall" }] }] };
    const c = localCompile(d, B("dlc35010r"), hass);
    expect(c.pages).toBe(4); // A, A 2, Empty, B
    expect([0, 1, 2, 3].map((n) => designPageOf(c, d, n))).toEqual([{ page: 0, sub: 0 }, { page: 0, sub: 1 }, { page: 1, sub: 0 }, { page: 2, sub: 0 }]);
    expect(designPageOf(c, d, 9)).toBeNull();
  });
  it("lays a split page's first tile down the left of every row, the rest beside it; sections group by domain", () => {
    const d: Design = { ...design([{ entity: "media_player.living_tv" }, { entity: "light.hall" }, { entity: "light.desk" }, { entity: "switch.coffee" }]), layout: "split" };
    const seven = localCompile(d, B("esp32_8048s070c"), hass);
    const [lead, ...rest] = seven.layout[0].tiles;
    expect([lead.col, lead.row, lead.span, lead.lead]).toEqual([0, 0, 2, true]);
    expect(rest.every((t) => t.col >= 2)).toBe(true);
    expect(freeCells(seven.layout[0], 4, 5).every((c) => c.col >= 2)).toBe(true); // nothing goes under the first tile
    expect(localCompile(d, B("esp32_2432s024"), hass).findings).toContainEqual(expect.objectContaining({ code: "layout_fallback", to: "grid", why: "narrow" }));
    const s = localCompile({ ...d, layout: "sections", pages: [{ tiles: [{ entity: "sensor.hallway_temp" }, { entity: "light.hall" }, { entity: "sensor.humidity" }] }] }, B("dlc35010r"), hass);
    expect(s.layout[0].tiles.map((t) => [t.index, t.col, t.row])).toEqual([[0, 0, 0], [2, 1, 0], [1, 0, 1]]);
  });
  it("flags a tile whose entity is gone", () => {
    const c = localCompile(design([{ entity: "light.gone" }]), B("dlc35010r"), hass);
    expect(c.findings).toEqual([expect.objectContaining({ code: "missing_entity", severity: "warning", index: 0 })]);
  });
});

describe("tile rules (tiles.py's)", () => {
  const hass = fakeHass();
  it("picks the kind and size the compile will", () => {
    expect(defaultKind("light")).toBe("light");
    expect(defaultKind("switch")).toBe("toggle");
    expect(defaultKind("scene")).toBe("button");
    expect(defaultSize("climate")).toBe("2x1");
    expect(defaultSize("cover", hass.states["cover.kitchen_blind"])).toBe("2x1");
    expect(defaultSize("fan", hass.states["fan.kitchen_hood"])).toBe("2x1");
    expect(defaultSize("light")).toBe("1x1");
  });
  it("offers features from the entity's attributes", () => {
    expect(features(hass.states["light.kitchen_ceiling"]).map((f) => f.key)).toEqual(["brightness", "color"]);
    expect(features(hass.states["switch.coffee"])).toEqual([]);
  });
  it("ties a light's colour to its brightness row, as the panel draws it", () => {
    const st = { entity_id: "light.bed", state: "on", attributes: { supported_color_modes: ["hs", "color_temp"] } };
    expect(features(st).map((f) => [f.key, f.requires ?? null])).toEqual([["brightness", null], ["color", "brightness"]]);
  });
  it("offers only parts the server's spec takes, so every choice saves", () => {
    const takes = new Set(D.spec.FEATURES as string[]);
    for (const st of Object.values(hass.states)) for (const f of features(st)) expect(takes, `${st.entity_id}: ${f.key}`).toContain(f.key);
    // A tile whose parts follow its size alone offers none: ticking one would change nothing on the panel.
    for (const id of ["cover.kitchen_blind", "fan.kitchen_hood", "climate.kitchen", "media_player.living_tv"]) expect(features(hass.states[id]), id).toEqual([]);
  });
  it("makes a calendar an agenda from the picker, and offers it as a feature", () => {
    const calendar = { entity_id: "calendar.family", state: "off", attributes: {} };
    expect(defaultSize("sensor", calendar)).toBe("2x2");
    expect(defaultSize("sensor", hass.states["sensor.hallway_temp"])).toBe("1x1");
    expect(features(calendar).map((f) => f.key)).toEqual(["agenda"]);
    expect(features({ entity_id: "person.anna", state: "home", attributes: {} }).map((f) => f.key)).toEqual(["presence"]);
    expect(features({ entity_id: "sun.sun", state: "above_horizon", attributes: {} }).map((f) => f.key)).toEqual(["arc"]);
    expect(features({ entity_id: "todo.shopping", state: "2", attributes: {} }).map((f) => f.key)).toEqual(["list"]);
  });
  it("says of a camera and of the weather what they show, not a reading", () => {  // @req HA-240
    expect(offer({ entity_id: "camera.hof", state: "idle", attributes: {} } as never)).toEqual({ key: "offer.camera" });
    expect(offer({ entity_id: "weather.home", state: "sunny", attributes: {} } as never)).toEqual({ key: "offer.weather" });
  });

  it("offers a vacuum's and a lawn mower's state card", () => {
    expect(features({ entity_id: "vacuum.robot", state: "docked", attributes: { supported_features: 8192 | 16 } }).map((f) => f.key)).toEqual(["robot"]);
    expect(features({ entity_id: "lawn_mower.mower", state: "mowing", attributes: {} }).map((f) => f.key)).toEqual(["robot"]);
  });
  it("offers an alarm panel's state card", () => {
    expect(features({ entity_id: "alarm_control_panel.home", state: "disarmed", attributes: {} }).map((f) => f.key)).toEqual(["status"]);
  });
});

describe("edits and undo", () => {
  it("moves by insertion index, before the move", () => {
    const d = design(["a.1", "a.2", "a.3", "a.4"].map((e) => ({ entity: e })));
    const moved = ops.moveTile(d, { page: 0, i: 0 }, { page: 0, i: 3 });
    expect(moved.pages[0].tiles.map((t) => t.entity)).toEqual(["a.2", "a.3", "a.1", "a.4"]);
    const back = ops.moveTile(moved, { page: 0, i: 2 }, { page: 0, i: 0 });
    expect(back.pages[0].tiles.map((t) => t.entity)).toEqual(["a.1", "a.2", "a.3", "a.4"]);
  });
  it("undo returns each of the last 100 steps byte for byte", () => {
    const h = new ops.History(100);
    let d = design([]);
    const steps: string[] = [ops.serialize(d)];
    for (let i = 0; i < 120; i++) {
      h.push(d);
      d = i % 3 === 0 ? ops.addTile(d, 0, 0, { entity: `light.l${i}` }) : i % 3 === 1 ? ops.resizeTile(d, { page: 0, i: 0 }, "2x1") : ops.patchDesign(d, { name: `n${i}` });
      steps.push(ops.serialize(d));
    }
    for (let k = 1; k <= 100; k++) {
      d = ops.withContent(d, h.undo(d)!);
      expect(ops.serialize(d)).toBe(steps[steps.length - 1 - k]);
    }
    expect(h.undo(d)).toBeNull();
    for (let k = 99; k >= 0; k--) d = ops.withContent(d, h.redo(d)!);
    expect(ops.serialize(d)).toBe(steps[steps.length - 1]);
  });
  it("undo leaves the server's rev and panels alone", () => {
    const h = new ops.History();
    const before = design([{ entity: "a.1" }]);
    h.push(before);
    const edited = ops.addTile(before, 0, 1, { entity: "a.2" });
    const savedByServer = { ...edited, rev: 7, panels: ["p1"] };
    const back = ops.withContent(savedByServer, h.undo(savedByServer)!);
    expect(back.pages[0].tiles).toEqual([{ entity: "a.1" }]);
    expect([back.rev, back.panels]).toEqual([7, ["p1"]]);
  });
  it("mirrors tiles.py's row heights", () => {
    const hass = fakeHass();
    const c = localCompile(design([{ entity: "climate.kitchen" }, { entity: "light.kitchen_ceiling", size: "2x1" }, { entity: "switch.coffee" }]), B("esp32_8048s070c"), hass);
    const rows = Object.fromEntries(c.layout[0].tiles.map((t) => [t.entity, t.rows]));
    expect(rows).toEqual({ "climate.kitchen": 2, "light.kitchen_ceiling": 2, "switch.coffee": 1 });
  });
  it("maps flat indexes both ways across pages", () => {
    const d: Design = { ...design([{ entity: "a.1" }, { entity: "a.2" }]), pages: [{ tiles: [{ entity: "a.1" }, { entity: "a.2" }] }, { tiles: [{ entity: "b.1" }] }] };
    expect(flatIndex(d, 1, 0)).toBe(2);
    expect(fromFlat(d, 2)).toEqual({ page: 1, i: 0 });
    expect(fromFlat(d, 3)).toBeNull();
  });
});

describe("boards", () => {
  it("lists product boards largest first, with the 3.5\" recommended", () => {
    const ids = productBoards(FALLBACK_BOARDS).map((b) => b.id);
    expect(ids[0]).toBe("esp32_8048s070c");
    expect(ids.indexOf("dlc35010r")).toBeLessThan(ids.indexOf("esp32_2432s024"));
  });
});

describe("the board as the design's panel announces it", () => {
  const panel = (design_id: string | null, w: number, caps: string[]): Panel =>
    ({ panel_id: "p", name: "P", status: "online", board: "dlc35010r", design_id, display: { w, h: 320, caps } }) as Panel;
  it("takes the caps of the panel showing the design, so the glass draws its icons and colours", () => {
    expect(shownOn(B("dlc35010r"), [panel("d1", 480, ["theme", "mdi"])], "d1").caps).toEqual(["mdi", "theme"]);
  });
  it("keeps the catalogue board for another design's panel, or none", () => {
    expect(shownOn(B("dlc35010r"), [panel("d2", 480, ["mdi"])], "d1").caps ?? []).toEqual([]);
    expect(shownOn(B("dlc35010r"), [], "d1")).toBe(B("dlc35010r"));
  });
  it("draws on the glass the design's panel announces, not the catalogue's", () => {
    const at = (dpi: number, w = 480): Panel => ({ ...panel("d1", w, []), display: { w, h: 320, dpi } }) as Panel;
    expect(shownOn(B("dlc35010r"), [at(165)], "d1")).toBe(B("dlc35010r")); // the same glass: the catalogue board itself
    const own = shownOn(B("dlc35010r"), [at(168)], "d1");
    expect([own.w, own.h, own.dpi, own.shape, own.touch, own.nodes]).toEqual([480, 320, 168, "rect", true, 200]);
    expect(own.mm).toBeUndefined(); // millimetres follow its dpi, not the catalogue's
    expect([shownOn(B("dlc35010r"), [at(165, 800)], "d1").w, shownOn(B("dlc35010r"), [at(165, 800)], "d1", at(165, 800).panel_id).w]).toEqual([480, 800]);
  });
  it("names a panel's own board only where that is the glass it announces, else a glass of what it announces", () => {
    expect(boardOfPanel(panel("d1", 480, []), FALLBACK_BOARDS)).toBe("dlc35010r");
    // Mounted upright: its board says 480 × 320, it announces 320 × 320, so "use its glass" must not pick the board.
    expect(boardOfPanel(panel("d1", 320, []), FALLBACK_BOARDS)).not.toBe("dlc35010r");
  });
});

describe("paging in the editor (#61 review)", () => {
  const laidPage = (tiles: Array<[number, number, number]>) => ({
    page: 0,
    tiles: tiles.map(([index, col, row]) => ({ index, page_index: index, col, row, span: 1, rows: 1, size: "1x1" as const, shown_size: "1x1" as const })),
  });
  it("marks a tile pulled forward: an earlier tile sits on a later screen", () => {
    // Screen 1 holds 0, 1, 2 and 4 (4 moved up into the gap); 3 is on screen 2.
    const c = { pages: 2, findings: [], layout: [laidPage([[0, 0, 0], [1, 1, 0], [2, 0, 1], [4, 1, 1]]), { ...laidPage([[3, 0, 0]]), page: 1 }] };
    expect([...movedUp(c)]).toEqual([4]);
    expect(movedUp({ ...c, layout: [laidPage([[0, 0, 0], [1, 1, 0]]), { ...laidPage([[2, 0, 0]]), page: 1 }] }).size).toBe(0);
  });
  it("puts a tile clicked into a free cell after the last tile before it, in design order", () => {
    // A page of five tiles. Screen 2 shows 3, then a free cell; a later tile 4 moved up to screen 1.
    const screen2 = { page: 1, tiles: [{ index: 3, page_index: 3, col: 0, row: 0, span: 2, rows: 1, size: "2x1" as const, shown_size: "2x1" as const }] };
    expect(insertAt(screen2, 0, 5, { col: 0, row: 1 })).toBe(4); // after 3, not after "one tile on this screen"
    const screen1 = laidPage([[0, 0, 0], [1, 1, 0], [4, 0, 1]]);
    expect(insertAt(screen1, 0, 5, { col: 1, row: 1 })).toBe(5); // after 4, the last shown before the cell
    expect(insertAt(screen1, 0, 5, { col: 0, row: 0 })).toBe(0);
    expect(insertAt({ page: 0, tiles: [] }, 0, 5, { col: 0, row: 0 })).toBe(5); // an empty screen: at the end
  });
  it("says why a size is off: too wide, or taller than the board shows", () => {
    const g35 = gridFor(B("dlc35010r"), undefined, undefined, false), g24 = gridFor(B("esp32_2432s024"), undefined, undefined, false);
    const c = { pages: 1, layout: [], findings: [], rows_fit: 2, tall: { "0": { "2x2": 3 } } };
    expect(sizeFits(c, g35, 0, "2x2")).toEqual({ ok: false, why: "tall", rows: 3, fit: 2 });
    expect(sizeFits(c, g35, 0, "2x1")).toEqual({ ok: true });
    expect(sizeFits(c, g24, 0, "2x1")).toEqual({ ok: false, why: "wide" });
  });
  it("keeps a touch glass's tiles past its edge swipe zone", () => {
    for (const b of FALLBACK_BOARDS.filter((x) => x.touch && x.shape === "rect")) expect(gridFor(b, undefined, undefined, false).padMm + TILE_PAD).toBeGreaterThanOrEqual(EDGE_ZONE);
  });
});

describe("resize fate", () => {
  const hass = fakeHass();
  const d = design([{ entity: "light.kitchen_ceiling" }, { entity: "switch.coffee" }, { entity: "light.kitchen_counter" }, { entity: "lock.front_door" }, { entity: "sensor.hallway_temp" }]);
  const board = B("dlc35010r");
  const screen = localCompile(d, board, hass).layout[0];
  it("names the tiles a wider tile pushes on, and the ones it sends to the next screen", () => {
    const f = resizeFate(d, board, hass, { page: 0, i: 0 }, 0, "2x1", screen);
    expect(f.laid.tiles.find((t) => t.index === 0)!.span).toBe(2);
    expect(f.shifted.length + f.away.length).toBeGreaterThan(0);
    expect(f.shifted).not.toContain(0);
    for (const i of f.away) expect(f.laid.tiles.some((t) => t.index === i)).toBe(false);
  });
  it("moves nothing when the size stays", () => {
    const f = resizeFate(d, board, hass, { page: 0, i: 0 }, 0, "1x1", screen);
    expect([f.shifted, f.away]).toEqual([[], []]);
  });
});

describe("dropEmptyPages (HA-60)", () => {
  const d = (pages: Page[]): Design => ({ id: "x", name: "X", board: "dlc35010r", rev: 1, panels: [], pages });
  const to = (page: number) => [{ action: "lumilang.page", data: { device_id: "{{ device_id }}", page } }];
  it("removes the pages with no tiles and renumbers what points at the pages after them", () => {
    const { design, removed } = ops.dropEmptyPages(d([
      { title: "A", tiles: [{ entity: "light.a", hold: { page: 4 } }, { tile: "page", page: 2 }, { entity: "light.b", tap: to(4) }] },
      { title: "Empty", tiles: [] },
      { title: "Also empty", tiles: [] },
      { title: "D", tiles: [{ entity: "light.d", hold: { page: 1 } }] },
    ]));
    expect(removed).toEqual([1, 2]);
    expect(design.pages.map((p) => p.title)).toEqual(["A", "D"]);
    expect(design.pages[0].tiles[0].hold).toEqual({ page: 2 });
    expect(design.pages[0].tiles[1].page).toBe(1); // it pointed at a page that went: now the one before
    expect(design.pages[0].tiles[2].tap).toEqual(to(2));
    expect(design.pages[1].tiles[0].hold).toEqual({ page: 1 });
  });
  it("keeps one page when every page is empty, and changes nothing without an empty page", () => {
    expect(ops.dropEmptyPages(d([{ title: "A", tiles: [] }, { title: "B", tiles: [] }])).design.pages.map((p) => p.title)).toEqual(["A"]);
    const full = d([{ title: "A", tiles: [{ entity: "light.a" }] }]);
    expect(ops.dropEmptyPages(full)).toEqual({ design: full, removed: [] });
  });
});

describe("the editor's Shows ticks read tiles.py OPTIONAL_PARTS", () => {
  const fx = JSON.parse(require("node:fs").readFileSync(require("node:path").join(__dirname, "../..", "tests/fixtures/browser_compiler.json"), "utf8"));
  const parts = D.tiles.OPTIONAL_PARTS as Record<string, { domains: string[] | null; size: string }>;
  const offered = (fx.states as { entity_id: string; state: string; attributes: Record<string, unknown> }[]).map((st) => [st, features(st as never)] as const);

  it("ticks only parts the table has, at the table's size and for its domains", () => {
    for (const [st, feats] of offered) for (const f of feats) {
      const part = parts[f.key];
      expect(part, `${st.entity_id} ${f.key}`).toBeTruthy();
      expect(f.needs).toBe(part.size);
      if (part.domains) expect(part.domains).toContain(st.entity_id.split(".")[0]);
    }
  });

  it("offers every part of the table for some entity of the fixture", () => {
    const seen = new Set(offered.flatMap(([, feats]) => feats.map((f) => f.key)));
    expect([...Object.keys(parts)].filter((k) => !seen.has(k))).toEqual([]);
  });

  it("keeps the brightness tick of a light that lists no colour modes, as the tile keeps its bar", () => {
    expect(features({ entity_id: "light.old", state: "on", attributes: {} } as never).map((f) => f.key)).toEqual(["brightness"]);
  });
});

describe("what a kept draft changes (HA-136)", () => {
  const saved = ops.content(design([{ entity: "light.a" }, { entity: "switch.b" }]));
  const of = (tiles: Design["pages"][0]["tiles"]) => ops.draftDiff(saved, ops.content(design(tiles)));
  const none = { added: 0, removed: 0, changed: 0, moved: false, settings: false };

  it("counts tiles added, removed and changed, and says where only their order or the settings differ", () => {
    expect(of([{ entity: "light.a" }])).toEqual({ ...none, removed: 1 });
    expect(of([{ entity: "light.a" }, { entity: "switch.b" }, { entity: "switch.b" }])).toEqual({ ...none, added: 1 });
    expect(of([{ entity: "light.a", size: "2x2" }, { entity: "switch.b" }])).toEqual({ ...none, changed: 1 });
    expect(of([{ entity: "switch.b" }, { entity: "light.a" }])).toEqual({ ...none, moved: true });
    expect(ops.draftDiff(saved, { ...saved, name: "Hall" })).toEqual({ ...none, settings: true });
  });
});
