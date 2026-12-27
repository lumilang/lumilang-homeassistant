// What a drawn card is told it does wrong (HA-117): the check of ../custom_components/lumilang/frontend/card.js.
import { faultsOf } from "../../custom_components/lumilang/frontend/card.js";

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
