import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../src/context";
import { translator } from "../src/i18n";
import { Leaks } from "../src/store/Leaks";

afterEach(cleanup);
const t = translator("en");
const show = (leaks: Parameters<typeof Leaks>[0]["leaks"]) => {
  const onReplace = vi.fn();
  render(<App.Provider value={{ t } as any}><Leaks leaks={leaks} onReplace={onReplace} /></App.Provider>);
  return onReplace;
};

describe("what keeps a screen from being shared", () => {
  it("says which text where, offers a replacement and takes all suggestions at once", () => {
    const onReplace = show([
      { path: "main.lumi.json#/root/children/0/text", why: "name", value: "Anna's lamp", field: "text", node: "label", id: "t" },
      { path: "main.lumi.json#/root/children/1/id", why: "name", value: "anna", field: "id", node: "button", id: "anna" },
      { path: "bindings.json#/ports/0/name_hint", why: "name", value: "Anna", field: "name_hint" },
    ]);
    expect(screen.getByText("In the label “t”, text:")).toBeTruthy();
    expect(screen.getByText("“Anna's lamp” is a name from your home.")).toBeTruthy();
    expect(screen.getByText("Change it in the table above.")).toBeTruthy();
    const inputs = screen.getAllByRole("textbox") as HTMLInputElement[];
    expect(inputs.map((i) => i.value)).toEqual(["Name", "item_2"]);
    fireEvent.input(inputs[0], { target: { value: "Lamp" } });
    fireEvent.click(screen.getByText("Replace all with the suggestions"));
    expect(onReplace).toHaveBeenCalledWith({ "main.lumi.json#/root/children/0/text": "Lamp", "main.lumi.json#/root/children/1/id": "item_2" });
  });

  it("suggests nothing for an address: the person writes it", () => {
    show([{ path: "main.lumi.json#/root/children/0/text", why: "host", value: "http://hub.local", field: "text", node: "label", id: "t" }]);
    expect((screen.getByRole("textbox") as HTMLInputElement).value).toBe("");
    expect((screen.getByText("Replace") as HTMLButtonElement).disabled).toBe(true);
  });
});
