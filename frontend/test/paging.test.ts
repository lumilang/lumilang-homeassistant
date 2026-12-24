// @vitest-environment node
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import type { Board, Design } from "../src/api/types";
import type { Hass } from "../src/hass";
import { localCompile } from "../src/model/layout";

/* The backend's paging, written by tests/test_paging_fixtures.py: the editor's own layout must agree with it. */
const fixture = JSON.parse(readFileSync(join(__dirname, "..", "..", "tests", "fixtures", "paging_cases.json"), "utf-8"));

const board = (id: string): Board => ({ id, name: id, ...fixture.boards[id] });
const hass = { states: fixture.states, entities: {}, devices: {}, areas: {}, language: "en" } as unknown as Hass;

describe("the editor pages as spec.py does (shared fixtures)", () => {
  for (const c of fixture.cases) {
    it(c.name, () => {
      const pages = c.pages.map((p: { title?: string; layout?: string; tiles: unknown[] }) => ({
        title: p.title,
        ...(p.layout ? { layout: p.layout } : {}),
        tiles: p.tiles.map((t) => (typeof t === "string" ? { entity: t } : t)),
      }));
      const design: Design = { id: "d", name: "D", board: c.board, rev: 1, pages, panels: [], ...(c.layout ? { layout: c.layout } : {}) } as Design;
      const got = localCompile(design, board(c.board), hass);
      expect(got.layout.map((p) => p.tiles.map((t) => t.index))).toEqual(c.expect.pages);
      const rows = Object.fromEntries(got.layout.flatMap((p) => p.tiles.map((t) => [String(t.index), t.rows])));
      expect(rows).toEqual(c.expect.rows);
      const short = got.layout.flatMap((p) => p.tiles.filter((t) => t.short).map((t) => t.index)).sort((a, b) => a - b);
      expect(short).toEqual(c.expect.short);
      expect(got.dots ?? null).toEqual(c.expect.dots);
    });
  }
});
