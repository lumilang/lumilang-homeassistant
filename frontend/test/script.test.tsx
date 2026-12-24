import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fieldControl } from "../src/compile/tiles";
import { ScriptControl } from "../src/editor/ScriptControl";
import { translator } from "../src/i18n";

const SET_AC = {
  service: "script.set_ac",
  fields: {
    temperature: { name: "Temperature", default: 21, selector: { number: { min: 16, max: 30, step: 0.5 } } },
    mode: { selector: { select: { options: ["cool", "heat"] } } },
    power: { name: "Power", selector: { boolean: {} } },
    note: { selector: { text: {} } },
  },
};
const t = translator("en");

afterEach(cleanup);

describe("a script tile's control (HA-25)", () => {
  it("follows each field's selector, as tiles.py does", () => {
    expect(fieldControl(SET_AC.fields.temperature)).toEqual(["number", { lo: 16, hi: 30, step: 0.5 }]);
    expect(fieldControl(SET_AC.fields.power)).toEqual(["boolean", {}]);
    expect(fieldControl(SET_AC.fields.mode)).toEqual(["select", { options: ["cool", "heat"], labels: ["cool", "heat"] }]);
    expect(fieldControl(SET_AC.fields.note)).toBeNull();
    expect(fieldControl({ selector: { number: { min: 0, max: 10, step: "any" } } })).toEqual(["number", { lo: 0, hi: 10, step: 1 }]);
  });

  it("offers the fields, and picking a number one makes a 1x1 tile the slider's 2x1", () => {
    const onTile = vi.fn();
    render(<ScriptControl tile={{ entity: "script.set_ac", data: { temperature: 20, mode: "cool" } }} script={SET_AC} t={t} onTile={onTile} />);
    const pick = screen.getByLabelText("Control") as HTMLSelectElement;
    const options = [...pick.options].map((o) => [o.value, o.textContent, o.disabled]);
    expect(options).toEqual([
      ["", "Button: runs the script", false],
      ["temperature", "Temperature · slider", false],
      ["mode", "mode · choice", false],
      ["power", "Power · switch", false],
      ["note", "note · no control fits it", true],
    ]);
    fireEvent.change(pick, { target: { value: "temperature" } });
    expect(onTile).toHaveBeenLastCalledWith({ field: "temperature", data: { mode: "cool" }, size: "2x1" });
  });

  it("sets the other fields' constants", () => {
    const onTile = vi.fn();
    render(<ScriptControl tile={{ entity: "script.set_ac", field: "temperature", size: "2x1" }} script={SET_AC} t={t} onTile={onTile} />);
    expect(screen.queryByLabelText("Temperature")).toBeNull(); // the control drives it
    fireEvent.change(screen.getByLabelText("mode"), { target: { value: "heat" } });
    expect(onTile).toHaveBeenLastCalledWith({ data: { mode: "heat" } });
    fireEvent.change(screen.getByLabelText("Power"), { target: { value: "false" } }); // an explicit off, kept
    expect(onTile).toHaveBeenLastCalledWith({ data: { power: false } });
  });

  it("shows nothing for a script without fields", () => {
    const { container } = render(<ScriptControl tile={{ entity: "script.plain" }} script={{ service: "script.plain", fields: {} }} t={t} onTile={() => {}} />);
    expect(container.innerHTML).toBe("");
  });
});
