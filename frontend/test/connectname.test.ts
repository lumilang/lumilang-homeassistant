/* @req HA-145: the name of the part a line points at stands where it covers least of the screen. */
import { describe, expect, it } from "vitest";
import { namePlace } from "../src/home/ConnectParts";

const size = { w: 100, h: 30 }, ring = { x: 600, y: 200, w: 180, h: 30 };
const place = (taken: { x: number; y: number; w: number; h: number }[], r = ring) => namePlace(r, size, 800, 480, taken, 8);

describe("the name of a lit part", () => {
  it("stands above it, at its outer end", () => expect(place([])).toEqual({ x: 680, y: 162, ...size }));
  it("goes below where a value stands above, and beside where both are taken", () => {
    const above = { x: 600, y: 150, w: 180, h: 45 }, below = { x: 600, y: 235, w: 180, h: 45 };
    expect(place([above])).toEqual({ x: 680, y: 238, ...size });
    expect(place([above, below])).toEqual({ x: 492, y: 200, ...size });
  });
  it("stays inside the glass, and is left out where there is no room off the part", () => {
    expect(place([], { ...ring, y: 0 })!.y).toBe(38);
    expect(place([], { x: 0, y: 0, w: 800, h: 480 })).toBeNull();
  });
});
