/* HA-299: a new design for a panel starts from what is on it, with that panel chosen and in its colours. */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import type { Api, Panel, Shown } from "../src/api/types";
import { forgetShots } from "../src/setup/Snapshots";
import { fakeHass, nativeApi } from "./fixtures";

function Harness({ api, hass, start = "" }: { api: Api; hass: any; start?: string }) {
  const [path, setPath] = useState(start);
  return <><DisplaysApp hass={hass} api={api} narrow={false} path={path} navigate={(p) => setPath(p)} /><output data-testid="path">{path}</output></>;
}

let bundle: any;
/** Elements the stub observer reports on screen: every one unless a test narrows it. */
let onScreen: (el: Element) => boolean = () => true;
beforeEach(async () => {
  bundle = await import(/* @vite-ignore */ `file://${__dirname}/fake-bundle/panel.js`);
  bundle.sent.length = 0;
  bundle.started.length = 0;
  bundle.closed.length = 0;
  for (const k of Object.keys(bundle.received)) delete bundle.received[k];
  for (const k of Object.keys(bundle.payloads)) delete bundle.payloads[k];
  forgetShots();
  onScreen = () => true;
  vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
  vi.stubGlobal("IntersectionObserver", class {
    constructor(private cb: (e: { isIntersecting: boolean; target: Element }[]) => void) {}
    observe(el: Element) { queueMicrotask(() => this.cb([{ isIntersecting: onScreen(el), target: el }])); }
    unobserve() {}
    disconnect() {}
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });


const PANEL: Panel = { panel_id: "p1", device_id: "dev1", name: "Wall", area_id: "kitchen", status: "online", board: "dlc35010r", design_id: null, display: { w: 480, h: 320, dpi: 165, shape: "rect" } as any };
const ROOM: Shown = { theme: "ha_dark", look: "standard", pages: [{ title: "Kitchen", tiles: [{ entity: "light.kitchen_ceiling" }, { entity: "switch.coffee" }, { entity: "cover.kitchen_blind" }] }] };
const OWN: Shown = { theme: "ha_dark", layout: "list", pages: [
  { title: "Work", tiles: [{ entity: "light.kitchen_ceiling", size: "2x2", name: "Main" }, { tile: "clock" }, { tile: "page", page: 1 }] },
  { title: "Evening", tiles: [{ entity: "light.living_floor", size: "2x1" }] },
] };

/** From the panel's row to the devices of a new design for it, in a browser that is light. */
async function change(shows: Shown | undefined, panel: Panel = PANEL) {
  const api = nativeApi({ panels: [panel] });
  const look = await api.panelLook!(panel.panel_id);
  api.panelLook = async () => ({ ...look, shows });
  const assign = vi.spyOn(api, "assign");
  render(<Harness api={api} hass={fakeHass({ themes: { darkMode: false } } as any)} />);
  fireEvent.click(await screen.findByRole("button", { name: "Change design" }));
  fireEvent.click(await screen.findByRole("option", { name: /Pick devices for it/ }));
  return { api, assign };
}
const pressed = (name: string) => screen.getByRole("button", { name }).getAttribute("aria-pressed");
const finish = async (api: Api) => {
  fireEvent.click(screen.getByRole("button", { name: "Finish" }));
  await waitFor(() => expect(screen.getByTestId("path").textContent).toMatch(/^\/design\//), { timeout: 10000 });
  return (await api.listDesigns())[0];
};

describe("a new design for a panel starts from what is on it (HA-299)", () => {
  it.each([[1280, 1.5, 480, 320], [1440, 1, 800, 480], [1024, 1, 1280, 800]])("keeps the search and the devices beside the panel's picture, however wide the panel is (%i px, x%f, %i x %i)", async (width, dpr, w, h) => {
    vi.stubGlobal("innerWidth", width);
    vi.stubGlobal("devicePixelRatio", dpr);
    await change(ROOM, { ...PANEL, display: { ...PANEL.display, w, h } as any });
    await screen.findByRole("dialog", { name: "Devices for Wall" });
    const step = document.querySelector<HTMLElement>(".setup-dev")!;
    expect(step.className).toBe("setup-dev"); // no class puts the picture above them
    const room = Math.min(1120, width - 32) - 48, beside = parseFloat(step.style.getPropertyValue("--pvw"));
    expect(beside).toBeLessThan(room / 2);
    expect(parseFloat(step.querySelector<HTMLElement>(".pvglass > *")!.style.width)).toBeLessThanOrEqual(beside);
  });

  it("opens the devices with the room's ticked and the panel's colours, asking for nothing before", async () => {
    const { api, assign } = await change(ROOM);
    expect(await screen.findByRole("dialog", { name: "Devices for Wall" })).toBeTruthy();
    for (const name of ["Ceiling", "Coffee machine", "Blind"]) expect(within(document.querySelector(".wide")! as HTMLElement).getAllByRole("button", { name: `Remove ${name}` }).length).toBeGreaterThan(0);
    expect([pressed("Dark"), pressed("Light")]).toEqual(["true", "false"]);
    expect(assign).not.toHaveBeenCalled();
    const d = await finish(api);
    expect([d.name, d.board, d.area_id, d.theme]).toEqual(["Kitchen", "dlc35010r", "kitchen", "ha_dark"]);
    expect(d.pages).toEqual(ROOM.pages);
    expect(assign).toHaveBeenCalledWith(d.id, ["p1"]);
  });

  it("keeps the design's pages, sizes and order, but for what is added and removed", async () => {
    const { api } = await change(OWN);
    await screen.findByRole("dialog", { name: "Devices for Wall" });
    fireEvent.click(screen.getAllByRole("button", { name: "Remove Ceiling" })[0]);
    fireEvent.click(screen.getByRole("button", { name: "Add Living room TV" }));
    fireEvent.click(screen.getByRole("button", { name: "Add Front door" }));
    const d = await finish(api);
    expect(d.layout).toBe("list");
    expect(d.pages.map((p) => [p.title, p.tiles.map((x) => x.entity ?? x.tile)])).toEqual([
      ["Work", ["clock", "page"]], ["Evening", ["light.living_floor", "media_player.living_tv"]], ["Hallway", ["lock.front_door"]],
    ]);
    expect(d.pages[1].tiles[0]).toEqual(OWN.pages[1].tiles[0]);
  });

  it("keeps an emptied page where a tile opens a page by its place", async () => {
    const { api } = await change(OWN);
    await screen.findByRole("dialog", { name: "Devices for Wall" });
    fireEvent.click(screen.getAllByRole("button", { name: "Remove Floor lamp" })[0]);
    expect((await finish(api)).pages.map((p) => p.tiles.length)).toEqual([3, 0]);
  });

  it.each([[[]], [["https://pictures.example/a.png"]]])("takes along which addresses its pictures may use: %j (HA-287)", async (pictures) => {
    const { api } = await change({ ...ROOM, pictures });
    await screen.findByRole("dialog", { name: "Devices for Wall" });
    expect((await finish(api)).pictures).toEqual(pictures);
  });

  it("counts no steps, explains nothing at length, and goes back to the choice of designs", async () => {
    await change(ROOM);
    await screen.findByRole("dialog", { name: "Devices for Wall" });
    expect(screen.queryByText(/^Step \d/)).toBeNull();
    expect(screen.queryByText(/^Add the devices you want/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByRole("option", { name: /Pick devices for it/ })).toBeTruthy();
    expect(screen.queryByRole("dialog", { name: "Devices for Wall" })).toBeNull();
    expect(screen.queryByRole("radiogroup", { name: "Layout" })).toBeNull();
  });

  it("closing it leaves the panel and the list as they were", async () => {
    const { api, assign } = await change(ROOM);
    await screen.findByRole("dialog", { name: "Devices for Wall" });
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Devices for Wall" })).toBeNull());
    expect(assign).not.toHaveBeenCalled();
    expect(await api.listDesigns()).toEqual([]);
  });

  it("asks for the size first where the panel's is not known", async () => {
    await change(ROOM, { ...PANEL, display: undefined, board: null });
    expect(await screen.findByRole("button", { name: "Next" })).toBeTruthy();
    expect(screen.queryByRole("dialog", { name: "Devices for Wall" })).toBeNull();
  });
});
