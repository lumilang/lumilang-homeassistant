import { describe, expect, it } from "vitest";
import { mockApi } from "../src/api/mock";
import { wsApi } from "../src/api/ws";

describe("the mock the page is tested on", () => {
  it("invents no call the real client lacks", () => {
    const real = Object.keys(wsApi(() => { throw new Error("unused"); }));
    expect(real.length).toBeGreaterThan(40);
    expect(Object.keys(mockApi({})).filter((name) => !real.includes(name))).toEqual([]);
  });
});
