import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../src/context";
import { translator } from "../src/i18n";
import { Texts } from "../src/store/Texts";

afterEach(cleanup);

describe("what is in a screen that is about to be shared (HA-30)", () => {
  it("lists every text with a field, marks what cannot leave and sends what was typed", () => {
    const onReplace = vi.fn();
    const address = { path: "main.lumi.json#/root/children/1/text", why: "host", value: "http://hub.local", field: "text", node: "label", id: "w" };
    render(<App.Provider value={{ t: translator("en") } as any}><Texts onReplace={onReplace} leaks={[address, { path: "bindings.json#/ports/0/name_hint", why: "email", field: "name_hint" }]}
      texts={[address, { path: "main.lumi.json#/root/children/0/text", value: "Anna's lamp", field: "text", node: "label", id: "t" }]} /></App.Provider>);
    expect(screen.getByText("2 entries have to be changed before sharing.")).toBeTruthy();
    expect(screen.getByText("Value 1 of the table, name_hint")).toBeTruthy();
    const inputs = screen.getAllByRole("textbox") as HTMLInputElement[];
    expect(inputs.map((i) => i.value)).toEqual(["http://hub.local", "Anna's lamp"]);
    expect(inputs.map((i) => i.getAttribute("aria-invalid"))).toEqual(["true", null]);
    fireEvent.change(inputs[1], { target: { value: "Lamp" } });
    expect(onReplace).toHaveBeenCalledWith({ "main.lumi.json#/root/children/0/text": "Lamp" });
  });
});
