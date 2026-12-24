/* value.ts is values.py: each expected string is what the integration's helper returns for the same call. */
import { describe, expect, it } from "vitest";
import { calc, chain, check, cmp, docKeys, keysIn, loneKey, pick, read, renameKeys } from "../src/compile/value";

describe("a value string, as the integration writes it", () => {
  it("reads a key, with its decimals and digits", () => {
    expect([read("a.b", 0.5), read("n", undefined, 3), read("x", 0.25, 2), read("x", 1), read("x", 0.001)])
      .toEqual(["{fixed(a.b, 1)}", "{pad(n, 3)}", "{pad(fixed(x, 2), 2)}", "{fixed(x, 0)}", "{fixed(x, 3)}"]);
    expect(() => read("i")).toThrow();
    expect(() => read("a b")).toThrow();
  });

  it("is an expression, a compare, a pick or a chain", () => {
    expect([calc("a + 1"), calc("a", 0.1)]).toEqual(["{a + 1}", "{fixed(a, 1)}"]);
    expect(() => calc("a == 'x'")).toThrow();
    expect([check("t.sel", "==", 2), check("a + b", ">", 1), check("state", "==", "on"), check("m", "==", -9)])
      .toEqual(["{t.sel == 2}", "{(a + b) > 1}", "{state == 'on'}", "{m == -9}"]);
    expect([pick("a == 1", "x", "y"), pick(cmp("m", "==", 3), "hot"), pick("a ? 1 : 0", "z")])
      .toEqual(["{a == 1 ? 'x' : 'y'}", "{m == 3 ? 'hot' : ''}", "{(a ? 1 : 0) ? 'z' : ''}"]);
    expect(pick(cmp("tone", ">", 4), chain("tone", ["a", "b"], 5), chain("tone", ["c"], 1)))
      .toBe("{tone > 4 ? (tone == 5 ? 'a' : (tone == 6 ? 'b' : '')) : (tone == 1 ? 'c' : '')}");
    expect([chain("k", ["a", "b", "c"]).text, chain("k", []).text]).toEqual(["k == 1 ? 'a' : (k == 2 ? 'b' : (k == 3 ? 'c' : ''))", "''"]);
  });

  it("names the key a lone read is, and every key a value reads", () => {
    expect(["{icon}", "{i}", "{a b}", "x", "{g.uptime}"].map(loneKey)).toEqual(["icon", null, null, null, null]);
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
