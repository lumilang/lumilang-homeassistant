// What a drawn card is told it does wrong (HA-117): the check of ../custom_components/lumilang/frontend/card.js.
import { askText, faultsOf, pressable } from "../../custom_components/lumilang/frontend/card.js";

const label = (text: string) => ({ text, x: 16, y: 16, w: 200, h: 20, depth: 1, hidden: false });
const said = (text: string) => (faultsOf([label(text)], 460, 184) as { say: string; texts: string[] }[]).map((f) => f.say).join();

test("a text that shows its own expression is a fault, wherever in the text it stands", () => {
  // The engine draws an expression it cannot read as text: one with ten comparisons, or a sixth choice in a row.
  for (const text of ["{wm=='Running'||wm=='running'?'Not done yet':wm}", "Status: {wm=='a'?'b':'c'}", "{fixed(t, 1)", "Now {fixed(t, 1)} °C"])
    expect(said(text)).toContain("shows its own expression");
});

test("what a device says is none, also with a brace in it", () => {
  for (const text of ["Running", "21.5 °C", "Song {live}", "On · 71 %"]) expect(said(text)).toBe("");
});

test("a whole device's own controls are no fault of the AI's, what it drew beside them is", () => {
  // The device's row carries the tap that opens its details, with its icon's and its switch's own places on it.
  const node = (name: string, depth: number, w: number, h = 42) => ({ name, emit: name, x: 16, y: 16, w, h, depth, hidden: false });
  const device = [node("t1.head", 3, 400), node("t1.power", 4, 42), node("t1.lvl", 3, 400, 20)];
  expect(faultsOf([label("Sofa"), ...device], 460, 184)).toEqual([]);
  expect(faultsOf(device, 460, 184)).toEqual([]); // devices alone are a card, too
  expect(faultsOf([], 460, 184)).toHaveLength(1);
  const said = (faultsOf([...device, node("all_off", 3, 30)], 460, 184) as { say: string }[]).map((f) => f.say);
  expect(said).toHaveLength(1);
  expect(said[0]).toContain("at least 42 by 42");
});

// @req HA-270
test("a panel's page is measured on its glass with its own smallest key", () => {
  const key = (w: number, h: number) => ({ name: "go", emit: "go", x: 10, y: 10, w, h, depth: 3, hidden: false });
  const said = (n: object, least?: number) => (faultsOf([label("Sofa"), n], 800, 480, least) as { say: string }[]).map((f) => f.say).join();
  expect(said({ ...key(35, 35), y: 100 }, 35)).toBe("");           // 6.5 mm at 133 dpi
  expect(said({ ...key(35, 35), y: 100 })).toContain("at least 42 by 42");
  expect(said({ ...key(35, 20), y: 100 }, 35)).toContain("at least 35 by 35");
  expect(said({ ...key(35, 35), y: 470 }, 35)).toContain("runs off the glass");
});

// @req HA-311
test("the tile a drawing stands in, which a finger only swipes, is no control over what is in it", () => {
  const at = (name: string, more: object) => ({ name, x: 10, y: 60, w: 100, h: 60, depth: 4, hidden: false, ...more });
  const tree = [at("t0", { clickable: true, x: 0, y: 0, w: 480, h: 290, depth: 3 }), label("Sofa"), at("on", { emit: "on" }), at("off", { emit: "off", x: 120 })];
  expect(faultsOf(tree, 480, 320, 43)).toEqual([]);
  expect(pressable(tree).map((n: { name: string }) => n.name)).toEqual(["on", "off"]);
  expect(faultsOf([...tree, at("more", { clickable: true })], 480, 320, 43)).toHaveLength(1);
});

test("the question of a card being edited says that it is real; in use it stays short", () => {
  const say = (key: string, vars: Record<string, string>) => `${key}(${Object.values(vars ?? {})})`;
  const q = { what: null, name: "Garage", also: [], opens: "open" };
  expect(askText(say, true, q)).toBe("real_open(Garage)");
  expect(askText(say, true, { ...q, also: ["Gate"] })).toBe("real_open(Garage) · ask_also(Gate)");
  expect(askText(say, true, { ...q, opens: null, what: "Toggle" })).toBe("real_other(Garage) · Toggle");
  expect(askText(say, undefined, q)).toBe("");
});
