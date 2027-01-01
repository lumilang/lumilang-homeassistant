/* value.ts is values.py: each expected string is what the integration's helper returns for the same call. */
import { describe, expect, it } from "vitest";
import { check, cmp, docKeys, keysIn, pick, read, renameKeys } from "../src/compile/value";

describe("a value string, as the integration writes it", () => {
  it("reads a key", () => {
    expect(read("a.b")).toBe("{a.b}");
    expect(() => read("i")).toThrow();
    expect(() => read("a b")).toThrow();
  });

  it("is a compare or a pick", () => {
    expect([check("t.sel", "==", 2), check("a + b", ">", 1), check("state", "==", "on"), check("m", "==", -9)])
      .toEqual(["{t.sel == 2}", "{(a + b) > 1}", "{state == 'on'}", "{m == -9}"]);
    expect([pick("a == 1", "x", "y"), pick(cmp("m", "==", 3), "hot"), pick("a ? 1 : 0", "z")])
      .toEqual(["{a == 1 ? 'x' : 'y'}", "{m == 3 ? 'hot' : ''}", "{(a ? 1 : 0) ? 'z' : ''}"]);
  });

  it("names every key a value reads", () => {
    expect(keysIn("hello {a.b} and {x > 1 ? 'q{z}' : fixed(y, 2)} g {g.time.hour} {i} {sensor.outdoor_temperature}{max(p, 2)}"))
      .toEqual(["a.b", "x", "z", "y", "sensor.outdoor_temperature", "p"]);
    expect(keysIn("no braces")).toEqual([]);
  });

  it("renames the keys a value reads, and finds a document's, bare `$` ones too", () => {
    const to = (k: string) => ({ "sensor.a": "temp" } as Record<string, string>)[k];
    expect(renameKeys("{sensor.a} of {fixed(sensor.a, 1)} {other} sensor.a", to)).toBe("{temp} of {fixed(temp, 1)} {other} sensor.a");
    expect(docKeys({ root: { text: "{sensor.a} {b}", src: JSON.parse('{"$": "c"}'), list: ["{d == 1 ? 'x' : ''}"] } }).sort()).toEqual(["b", "c", "d", "sensor.a"]);
  });
});
