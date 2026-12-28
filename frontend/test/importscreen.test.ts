// "Import from file" sends a screen to Connect a screen and keeps a display's YAML for itself (HA-145).
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { h } from "preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../src/context";
import { ImportDialog, isScreen } from "../src/home/DesignFiles";
import { translator } from "../src/i18n";

afterEach(cleanup);

describe("what an imported file is", () => {
  it("knows a screen by its name or what it holds, and a display file otherwise", () => {
    expect(isScreen("lounge.lumi.json", "not even JSON")).toBe(true);
    expect(isScreen("lounge.json", '{"lumilang":1,"root":{}}')).toBe(true);
    expect(isScreen("lounge.xml", "<screen/>")).toBe(true);
    expect(isScreen("hall.yaml", "pages: []")).toBe(false);
    expect(isScreen("hall.json", '{"pages":[]}')).toBe(false);
  });

  it("hands a screen on to Connect a screen and imports no display from it", async () => {
    const api: any = { importDesign: vi.fn() }, onScreen = vi.fn(), text = '{"lumilang":1,"root":{}}';
    render(h(App.Provider, { value: { api, t: translator("en") } as any }, h(ImportDialog, { onClose: vi.fn(), onDone: vi.fn(), onScreen })));
    const file = new File([text], "lounge.lumi.json");
    fireEvent.change(document.querySelector("#df-imp-file")!, { target: { files: [file] } });
    expect(screen.queryByLabelText("Name of the new display")).toBeNull();
    fireEvent.click(await screen.findByRole("button", { name: "Import" }));
    await waitFor(() => expect(onScreen).toHaveBeenCalledWith(text));
    expect(api.importDesign).not.toHaveBeenCalled();
  });
});
