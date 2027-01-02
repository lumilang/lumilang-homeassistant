/** Design history, files and drafts (display-fleet-ha #247): every save a version, restorable; export, import and
 * copy a layout from the Displays page; unsaved edits kept in this browser across a reload. */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import { mockApi } from "../src/api/mock";
import type { Api, Design } from "../src/api/types";
import { readDraft, stashKey } from "../src/editor/Editor";
import { fileName, nameOfFile } from "../src/home/DesignFiles";
import { fakeHass, nativeApi } from "./fixtures";

function Harness({ api, start = "" }: { api: Api; start?: string }) {
  const [path, setPath] = useState(start);
  return <DisplaysApp hass={fakeHass()} api={api} narrow={false} path={path} navigate={(p) => setPath(p)} />;
}

const kitchen: Design = {
  id: "k1", name: "Kitchen", board: "dlc35010r", area_id: "kitchen", rev: 1,
  pages: [{ title: "Kitchen", tiles: [{ entity: "light.kitchen_ceiling" }, { entity: "switch.coffee" }] }], panels: [],
};
const hall: Design = { ...kitchen, id: "h1", name: "Hall", area_id: null, pages: [{ tiles: [{ entity: "switch.coffee" }] }] };

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({ createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }), putImageData() {} } as any);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("history", () => {
  it("says in words what each version changed against the one before", async () => {  // @req HA-312
    const api = nativeApi({ designs: [kitchen] });
    const v = { saved: "2027-01-01T04:40:00Z", name: "Kitchen", pages: 1, tiles: 5 };
    api.history = async () => ({ kept: 3, saves: 3, dropped: 0, max: 100, versions: [
      { ...v, rev: 3, changes: [{ what: "moved", n: 2, name: "Lamp" }, { what: "layout" }] }, { ...v, rev: 2, changes: [{ what: "renamed", n: 1, name: "Lamp" }] }, { ...v, rev: 1 }] });
    render(<Harness api={api} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("button", { name: "More actions" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "History" }));
    await screen.findByText(/2 tiles moved, Layout changed/);
    expect(screen.getByText(/Tile Lamp renamed/)).toBeTruthy();
    expect(screen.getAllByText(/1 page, 5 tiles/)).toHaveLength(1);
  });

  it("the mock keeps the last 100 saves and says how many it dropped, as versions.py does", async () => {
    const api = mockApi({ designs: [kitchen] });
    let d = await api.getDesign("k1");
    for (let i = 0; i < 103; i++) d = (await api.updateDesign("k1", d.rev, { ...d, name: `Kitchen ${i}` })).design;
    const h = await api.history!("k1");
    expect([h.kept, h.saves, h.dropped, h.versions[0].rev]).toEqual([100, 104, 4, 104]);
    await expect(api.restoreVersion!("k1", 1, d.rev)).rejects.toThrow();
  });

  it("lists every save and restores one as a new version, after asking", async () => {
    const api = nativeApi({ designs: [kitchen] });
    let d = await api.getDesign("k1");
    d = (await api.updateDesign("k1", d.rev, { ...d, pages: [{ tiles: [] }] })).design;
    render(<Harness api={api} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("button", { name: "More actions" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "History" }));
    const dlg = await screen.findByRole("dialog", { name: "History of “Kitchen”" });
    await within(dlg).findByText("Version 2");
    expect(within(dlg).getByText("Current")).toBeTruthy();
    expect(within(dlg).getByText(/2 tiles/)).toBeTruthy();
    fireEvent.click(within(dlg).getByRole("button", { name: "Restore" }));
    const ask = await screen.findByRole("dialog", { name: "Restore version 1?" });
    expect(ask.textContent).toContain("saved as a new version");
    fireEvent.click(within(ask).getByRole("button", { name: "Restore" }));
    await screen.findByText("Version 1 restored, saved as version 3.");
    const now = await api.getDesign("k1");
    expect([now.rev, now.pages[0].tiles.length]).toEqual([3, 2]);
    expect(screen.queryByRole("dialog", { name: /History/ })).toBeNull();
  });

  it("Undo after a restore brings back the web addresses the tiles were held to (HA-287)", async () => {
    const api = nativeApi({ designs: [kitchen] });
    const d = await api.getDesign("k1");
    await api.updateDesign("k1", d.rev, { ...d, pages: [{ tiles: [] }], pictures: [] });
    render(<Harness api={api} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("button", { name: "More actions" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "History" }));
    const dlg = await screen.findByRole("dialog", { name: "History of “Kitchen”" });
    fireEvent.click(await within(dlg).findByRole("button", { name: "Restore" }));
    fireEvent.click(within(await screen.findByRole("dialog", { name: "Restore version 1?" })).getByRole("button", { name: "Restore" }));
    await screen.findByText("Version 1 restored, saved as version 3.");
    expect((await api.getDesign("k1")).pictures).toBeNull();
    const saved = vi.spyOn(api, "updateDesign");
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    fireEvent.click(await screen.findByRole("button", { name: /Save/ }));
    await waitFor(() => expect(saved).toHaveBeenCalled());
    expect(saved.mock.calls[0][2].pictures).toEqual([]);
  });

  it("an older integration without history shows no History button", async () => {
    const { history: _h, ...api } = nativeApi({ designs: [kitchen] });
    render(<Harness api={api as Api} start="/design/k1" />);
    await screen.findByLabelText("Rename design");
    expect(screen.queryByRole("button", { name: "History" })).toBeNull();
  });
});

describe("drafts", () => {
  it("an edit is kept in this browser as it is made, so a reload offers it back with its time", async () => {
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("listitem", { name: /Counter strip/ }));
    // Written before anything closes: a reload runs no cleanup.
    await waitFor(() => expect(readDraft("k1")?.content.pages[0].tiles).toHaveLength(3), { timeout: 2000 });
    expect(readDraft("k1")!.rev).toBe(1);
    cleanup();
    render(<Harness api={api} start="/design/k1" />);
    const banner = await screen.findByText(/You have unsaved changes from .+, kept in this browser/);
    expect(banner).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Restore" }));
    fireEvent.click(await screen.findByRole("button", { name: /Save/ }));
    await waitFor(async () => expect((await api.getDesign("k1")).pages[0].tiles).toHaveLength(3));
    await waitFor(() => expect(localStorage.getItem(stashKey("k1"))).toBeNull(), { timeout: 2000 });
  });

  it("a draft made before a later save says so; Discard drops it", async () => {
    const api = nativeApi({ designs: [kitchen] });
    const d = await api.getDesign("k1");
    localStorage.setItem(stashKey("k1"), JSON.stringify({ rev: 1, at: Date.now(), content: { name: "Kitchen", board: d.board, pages: [{ tiles: [] }] } }));
    await api.updateDesign("k1", 1, { ...d, name: "Kitchen wall" });
    render(<Harness api={api} start="/design/k1" />);
    await screen.findByText(/made before this design was last saved/);
    fireEvent.click(screen.getByRole("button", { name: "Discard" }));
    await waitFor(() => expect(localStorage.getItem(stashKey("k1"))).toBeNull());
    expect(screen.queryByText(/made before this display/)).toBeNull();
  });

  it("blocked storage loses nothing else: the editor opens and saves", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("blocked"); });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("blocked"); });
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("listitem", { name: /Counter strip/ }));
    fireEvent.click(screen.getByRole("button", { name: /Save/ }));
    await waitFor(async () => expect((await api.getDesign("k1")).rev).toBe(2));
  });
});

describe("files and copies on the Designs page", () => {
  it("names files after the display and displays after the file", () => {
    expect(fileName("Kitchen / wall", "k1")).toBe("Kitchen _ wall.yaml");
    expect(fileName("  ", "k1")).toBe("k1.yaml");
    expect(nameOfFile("Hall.yml")).toBe("Hall");
  });

  it("exports a display as its screen file and says the file's name", async () => {
    const created = vi.fn(() => "blob:x");
    Object.assign(URL, { createObjectURL: created, revokeObjectURL: () => {} });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<Harness api={mockApi({ designs: [kitchen] })} />);
    await screen.findByRole("button", { name: "Open Kitchen" });
    fireEvent.click(screen.getByRole("button", { name: "More actions for Kitchen" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Export to file" }));
    await screen.findByText("“Kitchen” exported as Kitchen.yaml.");
    expect(created).toHaveBeenCalledTimes(1);
    expect(click).toHaveBeenCalledTimes(1);
  });

  it("imports a file as a new display, and a refused one says why in the dialog", async () => {
    const api = mockApi({ designs: [kitchen] });
    render(<Harness api={api} />);
    fireEvent.click(await screen.findByRole("button", { name: "Import from file" }));
    const dlg = await screen.findByRole("dialog", { name: "Import a design from a file" });
    const input = within(dlg).getByLabelText("File") as HTMLInputElement;
    const bad = new File(["{nope"], "Broken.yaml", { type: "application/yaml" });
    Object.defineProperty(input, "files", { value: [bad], configurable: true });
    fireEvent.change(input);
    fireEvent.click(within(dlg).getByRole("button", { name: "Import" }));
    expect((await within(dlg).findByRole("alert")).textContent).toContain("Broken.yaml could not be imported");
    const good = new File([JSON.stringify({ tiles: [{ entity: "switch.coffee" }] })], "Porch.yaml");
    Object.defineProperty(input, "files", { value: [good], configurable: true });
    fireEvent.change(input);
    expect((within(dlg).getByLabelText("Name of the new design") as HTMLInputElement).value).toBe("Porch");
    fireEvent.click(within(dlg).getByRole("button", { name: "Import" }));
    await screen.findByText("Imported “Porch”.");
    expect((await api.listDesigns()).map((d) => d.name)).toContain("Porch");
  });

  it("copies another display's layout into one, keeping its name, and the toast undoes it", async () => {
    const api = mockApi({ designs: [kitchen, hall] });
    render(<Harness api={api} />);
    await screen.findByRole("button", { name: "Open Kitchen" });
    fireEvent.click(screen.getByRole("button", { name: "More actions for Kitchen" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Copy layout from…" }));
    const dlg = await screen.findByRole("dialog", { name: "Copy a layout into “Kitchen”" });
    expect((within(dlg).getByLabelText("Copy from") as HTMLSelectElement).value).toBe("h1");
    fireEvent.click(within(dlg).getByRole("button", { name: "Replace layout" }));
    await screen.findByText("“Kitchen” now has the layout of “Hall”.");
    let k = await api.getDesign("k1");
    expect([k.name, k.rev, k.pages[0].tiles.length]).toEqual(["Kitchen", 2, 1]);
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(async () => { k = await api.getDesign("k1"); expect([k.rev, k.pages[0].tiles.length]).toEqual([3, 2]); });
  });
});
