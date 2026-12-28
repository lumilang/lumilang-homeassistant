import { describe, expect, it } from "vitest";
import { mount, placeOf } from "../src/codeeditor/index";

describe("the code editor", () => {
  it("places a finding of Home Assistant's on the key its path names, else the line or the start", () => {
    const text = '{\n  "root": {\n    "children": [{"id": "a"}]\n  }\n}';
    expect(text.slice(...Object.values(placeOf(text, "#/root/children/0/id")) as [number, number])).toBe('"id"');
    expect(text.slice(...Object.values(placeOf(text, "#/root/children/0/gone")) as [number, number])).toBe('{"id": "a"}');
    expect(placeOf(text, "line 3, column 5").from).toBe(text.indexOf('"children"'));
    expect(placeOf(text, "")).toEqual({ from: 0, to: 1 });
  });

  it("opens on a document and takes a new text", () => {
    const parent = document.body.appendChild(document.createElement("div"));
    let got = "";
    const h = mount({ parent, text: "{}", label: "Document", kind: "document", state: () => ({}), onChange: (s) => { got = s; } });
    h.set('{"lumilang": 1}');
    expect(got).toBe('{"lumilang": 1}');
    expect(parent.querySelector('[aria-label="Document"]')).toBeTruthy();
    h.destroy();
  });
});
