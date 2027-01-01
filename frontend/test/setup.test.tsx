/* A new design's setup (docs/ux/journey.md §2, display-fleet HA-48): S1-S7. */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import { ApiError, type Api, type Panel } from "../src/api/types";
import { OFFERED } from "../src/api/types";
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

const docs = () => (bundle.received["setup-previews"] ?? []).filter((leaf: string) => leaf === "lumilang/doc").length;
const radios = (group: string) => within(screen.getByRole("radiogroup", { name: group })).getAllByRole("radio");
const checked = (group: string) => within(screen.getByRole("radiogroup", { name: group })).getByRole("radio", { checked: true });

/** From the home through the board step (on `board`, in `room`) to the layout and style step. */
async function toLook(api: Api, opts: { grid?: boolean; board?: string; room?: string; name?: string; hass?: any } = {}) {
  const r = render(<Harness api={api} hass={opts.hass ?? fakeHass()} />);
  fireEvent.click(await screen.findByRole("button", { name: /Add a design/ }));
  if (opts.board) fireEvent.click(document.querySelector(`[data-board="${opts.board}"]`)!);
  if (opts.room) fireEvent.change(screen.getByLabelText("Room"), { target: { value: opts.room } });
  if (opts.name) fireEvent.input(screen.getByLabelText("Name"), { target: { value: opts.name } });
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  await screen.findByRole("radiogroup", { name: "Layout" });
  return r;
}
const allDrawn = () => waitFor(() => expect(document.querySelectorAll('.thumbs [data-drawn="true"]').length).toBe(document.querySelectorAll(".thumbs .shotwrap").length), { timeout: 5000 });

describe("the setup's layout and style (S1-S3)", () => {
  it("offers every layout but one tile at a time, with a line on what it is for, the one that fits every screen and Home Assistant's look chosen", async () => {
    await toLook(nativeApi(), { room: "kitchen" });
    expect(screen.getByText("Step 2 of 3: Layout and style")).toBeTruthy();
    expect(radios("Layout").map((r) => r.dataset.value)).toEqual(OFFERED);
    expect(radios("Layout").some((r) => r.dataset.value === "focus")).toBe(false);
    expect(checked("Layout").dataset.value).toBe("flow");
    expect(checked("Layout").textContent).toContain("Scrolls when there is more than fits.");
    expect(radios("Style").map((r) => r.dataset.value)).toEqual(["ha", "ha_light", "ha_dark", "panel"]);
    expect(checked("Style").dataset.value).toBe("ha");
  });

  it("offers the person's own themes as styles, and saves the one chosen", async () => {
    const api = nativeApi({ themes: [{ id: "harbour", name: "Harbour", pin: null, variants: { dark: { seed: "#03a9f4", direction: "lumen", overrides: {}, message: { seed: "#03a9f4", mode: "dark" } } } }] });
    await toLook(api);
    const own = radios("Style").find((r) => r.dataset.value === "custom:harbour")!;
    expect(own.textContent).toContain("Harbour");
    expect(own.textContent).toContain("One of your own themes.");
    fireEvent.click(own);
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Finish" }));
    await waitFor(() => expect(screen.getByTestId("path").textContent).toMatch(/^\/design\//));
    expect((await api.listDesigns())[0].theme).toBe("custom:harbour");
  });

  it("starts a round board on the grid, which it shows a tile at a time, and says what each other layout shows there", async () => {
    await toLook(nativeApi(), { board: "gc9a01" });
    expect(checked("Layout").dataset.value).toBe("grid");
    const scroll = radios("Layout").find((r) => r.dataset.value === "scroll")!;
    expect(scroll.textContent).toContain("Shown as One tile at a time");
  });

  it("draws every card on the board through one renderer, and draws nothing again on a second open", async () => {
    await toLook(nativeApi(), { room: "kitchen" });
    await allDrawn();
    expect(bundle.started.filter((s: { id: string }) => s.id === "setup-previews")).toHaveLength(1);
    const first = docs();
    expect(first).toBeGreaterThan(0); // a document each that differs: equal screens are drawn once
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    fireEvent.click(await screen.findByRole("button", { name: "Next" }));
    await screen.findByRole("radiogroup", { name: "Layout" });
    await allDrawn();
    expect(docs()).toBe(first); // every drawing kept: the same documents, nothing sent again
  });

  it("draws a card only once it is in view", async () => {
    onScreen = (el) => !el.closest('[data-value="sections"], [data-value="panel"]');
    await toLook(nativeApi(), { room: "kitchen" });
    await waitFor(() => expect(document.querySelector('[data-value="grid"] [data-drawn="true"]')).toBeTruthy());
    await act(async () => { await new Promise((r) => setTimeout(r, 50)); });
    expect(document.querySelector('[data-value="sections"] [data-drawn]')!.getAttribute("data-drawn")).toBe("false");
    expect(document.querySelector('[data-value="panel"] [data-drawn]')!.getAttribute("data-drawn")).toBe("false");
  });

  it("Back returns to the board step with its answers", async () => {
    await toLook(nativeApi(), { board: "esp32_8048s070c", room: "hallway", name: "Hall" });
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect((await screen.findByRole("radio", { checked: true })).dataset.board).toBe("esp32_8048s070c");
    expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe("Hall");
    expect((screen.getByLabelText("Room") as HTMLSelectElement).value).toBe("hallway");
  });
});

describe("the setup's style follows Home Assistant's light or dark mode (S2, S3)", () => {
  const recommended = (id: string) => within(radios("Style").find((r) => r.dataset.value === id)!).queryByText("Recommended");

  it("preselects Dark while HA is dark, and saves it", async () => {
    const api = nativeApi();
    await toLook(api, { room: "kitchen", hass: fakeHass({ themes: { darkMode: true } }) });
    expect(checked("Style").dataset.value).toBe("ha_dark");
    expect(recommended("ha_dark")).toBeTruthy();
    expect(recommended("ha")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Finish" }));
    await waitFor(() => expect(screen.getByTestId("path").textContent).toMatch(/^\/design\//));
    expect((await api.listDesigns())[0].theme).toBe("ha_dark");
  });

  it("preselects Light while HA is light; Skip keeps it", async () => {
    const api = nativeApi();
    await toLook(api, { hass: fakeHass({ themes: { darkMode: false } }) });
    expect(checked("Style").dataset.value).toBe("ha_light");
    expect(recommended("ha_light")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Skip" }));
    fireEvent.click(await screen.findByRole("button", { name: "Finish" }));
    await waitFor(() => expect(screen.getByTestId("path").textContent).toMatch(/^\/design\//));
    expect((await api.listDesigns())[0].theme).toBe("ha_light");
  });

  it("follows HA switching mode until a style is picked, then keeps the one picked", async () => {
    const api = nativeApi();
    const { rerender } = await toLook(api, { hass: fakeHass({ themes: { darkMode: false } }) });
    expect(checked("Style").dataset.value).toBe("ha_light");
    rerender(<Harness api={api} hass={fakeHass({ themes: { darkMode: true } })} />);
    await waitFor(() => expect(checked("Style").dataset.value).toBe("ha_dark"));
    expect(recommended("ha_dark")).toBeTruthy();
    fireEvent.click(radios("Style").find((r) => r.dataset.value === "panel")!);
    rerender(<Harness api={api} hass={fakeHass({ themes: { darkMode: false } })} />);
    await new Promise((r) => setTimeout(r, 20));
    expect(checked("Style").dataset.value).toBe("panel");
    expect(recommended("ha_light")).toBeTruthy();
  });
});

describe("finishing the setup (S7)", () => {
  it("Finish saves the layout and style chosen and opens the editor", async () => {
    const api = nativeApi();
    await toLook(api, { room: "kitchen" });
    fireEvent.click(radios("Layout").find((r) => r.dataset.value === "scroll")!);
    fireEvent.click(radios("Style").find((r) => r.dataset.value === "ha_dark")!);
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Finish" }));
    await waitFor(() => expect(screen.getByTestId("path").textContent).toMatch(/^\/design\//));
    const [d] = await api.listDesigns();
    expect([d.name, d.board, d.area_id, d.layout, d.theme]).toEqual(["Kitchen", "dlc35010r", "kitchen", "scroll", "ha_dark"]);
  });

  it("Skip keeps the defaults: a design that chooses nothing", async () => {
    const api = nativeApi();
    await toLook(api, { board: "gc9a01" });
    fireEvent.click(radios("Layout").find((r) => r.dataset.value === "grid")!);
    fireEvent.click(screen.getByRole("button", { name: "Skip" }));
    expect(await screen.findByText("Step 3 of 3: Devices")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Finish" }));
    await waitFor(() => expect(screen.getByTestId("path").textContent).toMatch(/^\/design\//));
    const [d] = await api.listDesigns();
    expect(d.layout).toBeUndefined();
    expect(d.theme ?? "ha").toBe("ha");
  });

  it("closing the setup creates nothing", async () => {
    const api = nativeApi();
    await toLook(api);
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("radiogroup", { name: "Layout" })).toBeNull());
    expect(await api.listDesigns()).toEqual([]);
  });

  it("says so where the renderer can't be had, and still finishes", async () => {
    const api = nativeApi();
    api.previewBundle = async () => { throw new Error("HA is offline"); };
    await toLook(api);
    expect(await screen.findByText("The panel's renderer isn't available, so there is no preview: HA is offline")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Finish" }));
    await waitFor(() => expect(screen.getByTestId("path").textContent).toMatch(/^\/design\//));
  });
});

/** On to the devices step from the layout and style step. */
async function toDevices(api: Api, opts: Parameters<typeof toLook>[1] = {}) {
  await toLook(api, opts);
  if (opts.grid) fireEvent.click(radios("Layout").find((r) => r.dataset.value === "grid")!);
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  await screen.findByText("Step 3 of 3: Devices");
}
const fill = () => document.querySelector(".pv .fill")!.textContent;
const card = (entity: string) => document.querySelector(`.dcard[data-entity="${entity}"]`) as HTMLElement;
const add = (name: string) => fireEvent.click(screen.getByRole("button", { name: `Add ${name}` }));
const finished = async (api: Api) => {
  fireEvent.click(screen.getByRole("button", { name: "Finish" }));
  await waitFor(() => expect(screen.getByTestId("path").textContent).toMatch(/^\/design\//), { timeout: 10000 });
  return (await api.listDesigns())[0];
};

describe("the setup's devices (S4-S6)", () => {
  it("lists the devices by room, the design's own first, then by kind, each drawn as its tile", async () => {
    await toDevices(nativeApi(), { room: "hallway" });
    const rooms = [...document.querySelectorAll(".setup-dev section.grp")].map((g) => g.getAttribute("aria-label"));
    expect(rooms).toEqual(["Suggested tiles", "Hallway", "Kitchen", "Living room", "Everything else"]);
    const kitchen = screen.getByRole("region", { name: "Kitchen" });
    expect([...kitchen.querySelectorAll(".kind h4")].map((h) => h.textContent)).toEqual(["Lights", "Switches", "Climate", "Blinds and covers"]);
    await waitFor(() => expect(card("light.kitchen_ceiling").querySelector(".dt")!.getAttribute("data-drawn")).toBe("true"));
    expect(bundle.started.filter((s: { id: string }) => s.id === "setup-previews")).toHaveLength(1); // the same renderer as the step before
  });

  it("never offers a panel's own entities, by search or Add all, whether LumiLang's or on a panel's device", async () => {
    const base = fakeHass();
    const st = (entity_id: string, state: string, friendly_name: string) => ({ entity_id, state, attributes: { friendly_name } });
    const hass = fakeHass({
      states: { ...base.states, "button.kitchen_panel_revert": st("button.kitchen_panel_revert", "unknown", "Kitchen panel Revert last AI change"),
        "sensor.kitchen_panel_screen": st("sensor.kitchen_panel_screen", "ha_kitchen", "Kitchen panel Screen") } as any,
      entities: { ...base.entities, "button.kitchen_panel_revert": { entity_id: "button.kitchen_panel_revert", area_id: "kitchen", device_id: "panel", platform: "lumilang" },
        "sensor.kitchen_panel_screen": { entity_id: "sensor.kitchen_panel_screen", area_id: "kitchen", device_id: "panel", platform: "mqtt" } } as any,
    });
    const api = nativeApi();
    await toDevices(api, { room: "kitchen", hass });
    expect(card("button.kitchen_panel_revert")).toBeNull();
    expect(card("sensor.kitchen_panel_screen")).toBeNull();
    fireEvent.input(screen.getByLabelText("Search devices, scripts, scenes"), { target: { value: "kitchen panel" } });
    expect(document.querySelectorAll(".dcard").length).toBe(0);
    fireEvent.input(screen.getByLabelText("Search devices, scripts, scenes"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Add all of Kitchen" }));
    expect((await finished(api)).pages.flatMap((p) => p.tiles).map((x) => x.entity)).not.toContain("button.kitchen_panel_revert");
  });

  it("a search leaves only what matches, by name, room or id", async () => {
    await toDevices(nativeApi());
    fireEvent.input(screen.getByLabelText("Search devices, scripts, scenes"), { target: { value: "coffee" } });
    expect([...document.querySelectorAll(".dcard")].map((c) => c.getAttribute("data-entity"))).toEqual(["switch.coffee"]);
    fireEvent.input(screen.getByLabelText("Search devices, scripts, scenes"), { target: { value: "living" } });
    expect([...document.querySelectorAll(".dcard")].map((c) => c.getAttribute("data-entity")).sort()).toEqual(["climate.ecobee", "light.living_floor", "media_player.living_tv"]);
    fireEvent.input(screen.getByLabelText("Search devices, scripts, scenes"), { target: { value: "zzz" } });
    expect(screen.getByText("Nothing matches “zzz”.")).toBeTruthy();
  });

  it("puts two small rooms on one page, a device with no room with the first, and removes them again", async () => {
    const api = nativeApi();
    await toDevices(api, { room: "kitchen", grid: true });
    add("Ceiling");
    add("Floor lamp");
    add("Good morning");
    add("Coffee machine");
    expect(card("light.kitchen_ceiling").classList.contains("on")).toBe(true);
    expect(screen.queryByRole("tablist")).toBeNull(); // no page tabs (HA-59)
    expect(within(screen.getByRole("list", { name: "On this page" })).getAllByRole("listitem")).toHaveLength(4);
    fireEvent.click(within(screen.getByRole("list", { name: "On this page" })).getByRole("button", { name: "Remove Coffee machine" }));
    expect(card("switch.coffee").classList.contains("on")).toBe(false);
    const d = await finished(api);
    expect(d.pages.map((p) => [p.title, p.tiles.map((x) => x.entity)])).toEqual([
      ["Kitchen · Living room", ["light.kitchen_ceiling", "script.good_morning", "light.living_floor"]],
    ]);
  });

  it("adds widgets in order without placing them, and the preview is swiped, not tabbed (HA-59)", async () => {
    await toDevices(nativeApi(), { room: "kitchen", grid: true });
    for (const n of ["Ceiling", "Counter strip", "Coffee machine", "Good morning", "Blind", "Movie night"]) add(n);
    const dlg = screen.getByRole("dialog");
    expect(dlg.querySelectorAll('[draggable="true"], .cell, .handle, .ghost').length).toBe(0);
    expect(screen.getByText("Screen 2 of 2 · Kitchen")).toBeTruthy();
    const glass = document.querySelector(".pvglass")!;
    fireEvent.pointerDown(glass, { clientX: 200 });
    fireEvent.pointerUp(glass, { clientX: 260 }); // a swipe to the right: the screen before
    expect(screen.getByText("Screen 1 of 2 · Kitchen")).toBeTruthy();
    fireEvent.pointerDown(glass, { clientX: 200 });
    fireEvent.pointerUp(glass, { clientX: 190 }); // too short to be a swipe
    expect(screen.getByText("Screen 1 of 2 · Kitchen")).toBeTruthy();
  });

  it("Add all puts a whole room on its page; again takes it off", async () => {
    await toDevices(nativeApi(), { room: "hallway" });
    fireEvent.click(screen.getByRole("button", { name: "Add all of Hallway" }));
    expect(within(screen.getByRole("list", { name: "On this page" })).getAllByRole("listitem")).toHaveLength(3);
    fireEvent.click(screen.getByRole("button", { name: "Remove all of Hallway" }));
    expect(screen.getByText("Nothing added yet. The screen stays empty until you add devices, here or in the editor.")).toBeTruthy();
  });

  it("says when a screen is full and that the next device continues on the next screen (3.5\" grid, 6 a screen)", async () => {
    await toDevices(nativeApi(), { room: "kitchen", grid: true });
    for (const n of ["Ceiling", "Counter strip", "Coffee machine", "Good morning"]) add(n);
    expect(fill()).toBe("Kitchen: 4 devices on one screen.");
    add("Blind"); // two cells wide: the third row
    expect(fill()).toContain("Screen 1 of Kitchen is full: the next device starts screen 2.");
    add("Movie night");
    const status = fill()!;
    expect(status).toContain("Kitchen: 6 devices on 2 screens; swipe to the next.");
    expect(status).toContain("Movie night goes on screen 2 of Kitchen, because screen 1 is full.");
    expect(screen.getByText("Screen 2 of 2 · Kitchen")).toBeTruthy(); // the preview follows the device added
  });

  it("draws a card only while it is in view, and the preview of the page added to", async () => {
    onScreen = (el) => !el.closest?.('[data-entity="sensor.hallway_temp"]');
    await toDevices(nativeApi(), { room: "kitchen" });
    await waitFor(() => expect(card("light.kitchen_ceiling").querySelector(".dt")!.getAttribute("data-drawn")).toBe("true"));
    await act(async () => { await new Promise((r) => setTimeout(r, 50)); });
    expect(card("sensor.hallway_temp").querySelector(".dt")!.getAttribute("data-drawn")).toBe("false");
    add("Ceiling");
    await waitFor(() => expect(document.querySelector('.pv [data-drawn]')!.getAttribute("data-drawn")).toBe("true"));
  });

  it("says what the devices step is for before its glass, which a phone stacks above the catalogue", async () => {
    await toDevices(nativeApi(), { room: "kitchen" });
    const lead = screen.getByText(/^Add the devices you want at hand/);
    expect(lead.compareDocumentPosition(document.querySelector(".pv")!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("ends the devices step with Finish alone, and offers the room picked, whole, under an empty glass", async () => {
    const api = nativeApi();
    await toDevices(api, { room: "kitchen" });
    expect(screen.queryByRole("button", { name: "Skip" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Add the devices in Kitchen" }));
    expect(card("light.kitchen_ceiling").classList.contains("on")).toBe(true);
    expect(screen.queryByRole("button", { name: "Add the devices in Kitchen" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Finish" }));
    await waitFor(() => expect(screen.getByTestId("path").textContent).toMatch(/^\/design\//));
    expect((await api.listDesigns())[0].pages[0].tiles.length).toBeGreaterThan(0);
  });

  it("Back keeps the devices added, and the layout cards draw them", async () => {
    await toDevices(nativeApi(), { room: "kitchen" });
    add("Floor lamp");
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await screen.findByRole("radiogroup", { name: "Layout" });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(card("light.living_floor").classList.contains("on")).toBe(true);
  });
});

describe("the setup's one warm renderer (HA-48)", () => {
  it("draws the catalogue a screen of tiles at a time: fewer documents than tiles, each tile cut from its screen", async () => {
    await toLook(nativeApi(), { room: "kitchen" });
    await allDrawn();
    const before = docs();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByText("Step 3 of 3: Devices");
    const tiles = () => [...document.querySelectorAll('.dcard:not([data-entity^="tile:"]) .dt')];
    await waitFor(() => expect(tiles().every((d) => d.getAttribute("data-drawn") === "true")).toBe(true), { timeout: 5000 });
    expect(tiles().length).toBeGreaterThan(6);
    // Two proposed widgets are drawn alone; the devices share screens of up to four tiles (3.5" grid).
    expect(docs() - before).toBeLessThanOrEqual(Math.ceil(tiles().length / 2) + 2);
    expect(bundle.started.filter((s: { id: string }) => s.id === "setup-previews")).toHaveLength(1);
  });

  it("runs one renderer at a time: another board's setup stops the one the Displays page started", async () => {
    render(<Harness api={nativeApi()} hass={fakeHass()} />);
    await screen.findByRole("button", { name: /Add a design/ });
    await waitFor(() => expect(bundle.started.filter((s: { id: string }) => s.id === "setup-previews")).toHaveLength(1));
    const closed = bundle.closed.length; // the renderer an earlier test left running, closed as this page's started
    fireEvent.click(screen.getByRole("button", { name: /Add a design/ }));
    fireEvent.click(document.querySelector('[data-board="esp32_8048s070c"]')!);
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByRole("radiogroup", { name: "Layout" });
    await allDrawn();
    expect(bundle.started.filter((s: { id: string }) => s.id === "setup-previews")).toHaveLength(2);
    expect(bundle.closed.slice(closed)).toEqual([{ id: "setup-previews", density: 2, w: 480 }]);
  });
});

describe("the setup rules of 2026-10-05", () => {
  it("proposes widgets that are no device, and a proposed one goes on the first page", async () => {
    const api = nativeApi();
    await toDevices(api, { room: "kitchen" });
    const suggested = screen.getByRole("region", { name: "Suggested tiles" });
    // No Energy dashboard here: the energy flow is not offered, never as an empty card.
    expect([...suggested.querySelectorAll(".dcard")].map((c) => c.getAttribute("data-entity"))).toEqual(["tile:clock"]);
    add("Ceiling");
    add("Clock");
    expect(within(screen.getByRole("list", { name: "On this page" })).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Ceiling", "Clock"]);
    const d = await finished(api);
    expect(d.pages[0].tiles).toEqual([{ entity: "light.kitchen_ceiling", size: "2x1" }, { tile: "clock" }]);
    expect(d.header).toBe("title"); // the Clock tile shows the time, so the line over the grid does not
  });

  it("offers the energy flow once Home Assistant's Energy dashboard has a source", async () => {
    const api = nativeApi();
    const hass = fakeHass();
    hass.callWS = (async (m: { type: string }) => {
      if (m.type === "energy/get_prefs") return { energy_sources: [{ type: "grid" }] };
      throw { code: "unknown_command", message: "Unknown command." };
    }) as any;
    await toDevices(api, { room: "kitchen", hass });
    const suggested = screen.getByRole("region", { name: "Suggested tiles" });
    await waitFor(() => expect([...suggested.querySelectorAll(".dcard")].map((c) => c.getAttribute("data-entity"))).toEqual(["tile:clock", "tile:energy"]));
    expect(screen.queryByRole("link")).toBeNull(); // no raw link in the wizard
  });

  it("fills the layout cards with a demo home where Home Assistant has too few devices, and adds none of it", async () => {
    const api = nativeApi();
    const hass = fakeHass({ states: { "light.only": { entity_id: "light.only", state: "on", attributes: { friendly_name: "Only lamp" } } } as any, entities: {} as any });
    render(<Harness api={api} hass={hass} />);
    fireEvent.click(await screen.findByRole("button", { name: /Add a design/ }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Drawn with a demo home, as Home Assistant has few devices yet. Add your own in the next step.")).toBeTruthy();
    await allDrawn();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect([...document.querySelectorAll(".dcard")].map((c) => c.getAttribute("data-entity"))).toEqual(["tile:clock", "light.only"]);
    expect((await finished(api)).pages.flatMap((p) => p.tiles)).toEqual([]);
  });

  it("starts the panel's renderer as the Displays page opens, before any setup, and the setup uses that one", async () => {
    render(<Harness api={nativeApi()} hass={fakeHass()} />);
    await screen.findByRole("button", { name: /Add a design/ });
    await waitFor(() => expect(bundle.started.filter((s: { id: string }) => s.id === "setup-previews")).toHaveLength(1));
    fireEvent.click(screen.getByRole("button", { name: /Add a design/ }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByRole("radiogroup", { name: "Layout" });
    await allDrawn();
    expect(bundle.started.filter((s: { id: string }) => s.id === "setup-previews")).toEqual([{ id: "setup-previews", density: 2 }]);
  });
});

/** What the setup's renderer was last sent on `leaf`. */
const lastSent = (leaf: string) => (bundle.payloads["setup-previews"] ?? []).filter(([l]: [string]) => l === leaf).at(-1)?.[1];
const swatch = (name: string) => within(screen.getByRole("radiogroup", { name: "Colours" })).getByRole("radio", { name });
/** Every tile and the page in view drawn in what they show now. */
const allTilesDrawn = () => waitFor(() => {
  const all = [...document.querySelectorAll(".dcard .dt, .pv .shotwrap")];
  expect(all.filter((e) => e.getAttribute("data-drawn") === "false")).toHaveLength(0);
}, { timeout: 5000 });
const themesOf = (api: Api) => new Promise<any[]>((ok) => { void api.subscribeThemes(ok); });

describe("the setup's colours (S8-S9)", () => {
  it("offers the style's own colours, chosen, then a few colours, Light or Dark, and More", async () => {
    await toDevices(nativeApi(), { room: "kitchen" });
    const all = within(screen.getByRole("radiogroup", { name: "Colours" })).getAllByRole("radio");
    expect(all.map((r) => r.getAttribute("aria-label"))).toEqual(["Home Assistant's colours", "Amber", "Blue", "Teal", "Green", "Violet", "Pink"]);
    expect(swatch("Home Assistant's colours").getAttribute("aria-checked")).toBe("true");
    expect(screen.getByRole("button", { name: "More" }).getAttribute("aria-expanded")).toBe("false");
  });

  it("a swatch redraws every tile and the page in its colours through the renderer's theme, compiling nothing again", async () => {
    const api = nativeApi();
    const compile = vi.spyOn(api, "compile");
    await toDevices(api, { room: "kitchen" });
    add("Ceiling");
    await allTilesDrawn();
    fireEvent.click(swatch("Teal"));
    expect(swatch("Teal").getAttribute("aria-checked")).toBe("true");
    await allTilesDrawn();
    expect(JSON.parse(lastSent("lumilang/theme"))).toMatchObject({ seed: "#009688", mode: "light" });
    const docsBefore = docs();
    fireEvent.click(swatch("Violet"));
    await allTilesDrawn();
    const theme = JSON.parse(lastSent("lumilang/theme"));
    expect(theme).toMatchObject({ seed: "#673ab7", mode: "light" });
    expect(theme.colors.accent).toMatch(/^#[0-9a-f]{6}$/);
    // The same documents, only their colours: none is compiled twice (no round trip to HA for a colour).
    const asked = compile.mock.calls.map((c) => JSON.stringify([c[0], c[1], c[2]]));
    expect(asked.length).toBe(new Set(asked).size);
    expect(docs()).toBeGreaterThan(docsBefore); // drawn again in the new colours (equal screens once)
    fireEvent.click(screen.getByRole("button", { name: "Dark" }));
    await allTilesDrawn();
    expect(JSON.parse(lastSent("lumilang/theme"))).toMatchObject({ seed: "#673ab7", mode: "dark" });
    const sent = docs();
    fireEvent.click(swatch("Home Assistant's colours"));
    expect(swatch("Home Assistant's colours").getAttribute("aria-checked")).toBe("true");
    await allTilesDrawn();
    expect(docs()).toBe(sent); // Home Assistant's look as first drawn: kept, nothing drawn again
  });

  it("Light and Dark switch Home Assistant's look where no colour is picked", async () => {
    const api = nativeApi();
    await toDevices(api, { room: "kitchen" });
    fireEvent.click(screen.getByRole("button", { name: "Dark" }));
    expect(screen.getByRole("button", { name: "Dark" }).getAttribute("aria-pressed")).toBe("true");
    const d = await finished(api);
    expect(d.theme).toBe("ha_dark");
    expect(await themesOf(api)).toEqual([]);
  });

  it("More opens the theme's fields beside the tiles, and each change is drawn on them", async () => {
    await toDevices(nativeApi(), { room: "kitchen" });
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    const sheet = screen.getByRole("region", { name: "This design's colours" });
    // The tiles and the page stay: the fields sit in the preview's column, not over the catalogue.
    expect(screen.getByRole("region", { name: "Kitchen" })).toBeTruthy();
    expect(sheet.closest(".pv")).toBeTruthy();
    expect(within(sheet).getByRole("group", { name: "Brightness" })).toBeTruthy();
    expect(within(sheet).getAllByRole("listitem").length).toBeGreaterThan(10); // every colour the panel uses
    fireEvent.change(within(sheet).getByLabelText("Colour", { selector: "#df-th-seed" }), { target: { value: "#123abc" } });
    await allTilesDrawn();
    expect(JSON.parse(lastSent("lumilang/theme")).seed).toBe("#123abc");
    expect(swatch("Home Assistant's colours").getAttribute("aria-checked")).toBe("false");
    fireEvent.click(within(sheet).getByRole("button", { name: "Done" }));
    expect(screen.queryByRole("region", { name: "This design's colours" })).toBeNull();
    expect(JSON.parse(lastSent("lumilang/theme")).seed).toBe("#123abc");
  });

  it("Cancel in More puts back the colours as they were when it opened", async () => {
    const api = nativeApi();
    await toDevices(api, { room: "kitchen" });
    fireEvent.click(swatch("Blue"));
    await allTilesDrawn();
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    const sheet = screen.getByRole("region", { name: "This design's colours" });
    fireEvent.click(within(sheet).getByRole("button", { name: "Light and dark" }));
    fireEvent.change(within(sheet).getByLabelText("Colour", { selector: "#df-th-seed" }), { target: { value: "#aa3300" } });
    await allTilesDrawn();
    expect(JSON.parse(lastSent("lumilang/theme")).seed).toBe("#aa3300");
    const sent = docs();
    fireEvent.click(within(sheet).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("region", { name: "This design's colours" })).toBeNull();
    expect(swatch("Blue").getAttribute("aria-checked")).toBe("true");
    expect(screen.getByRole("button", { name: "Light" }).getAttribute("aria-pressed")).toBe("true"); // one variant again, as before
    await allTilesDrawn();
    expect(docs()).toBe(sent); // blue's drawings were kept: put back without drawing again
    fireEvent.click(screen.getByRole("button", { name: "Finish" }));
    await waitFor(() => expect(screen.getByTestId("path").textContent).toMatch(/^\/design\//));
    expect((await themesOf(api)).map((x) => [Object.keys(x.variants), x.variants.light.seed])).toEqual([[["light"], "#2196f3"]]);
  });

  it("Finish saves the colours as a theme of the design's own, which it wears", async () => {
    const api = nativeApi();
    await toDevices(api, { room: "kitchen" });
    add("Ceiling");
    fireEvent.click(swatch("Teal"));
    fireEvent.click(screen.getByRole("button", { name: "Dark" }));
    const d = await finished(api);
    const [x] = await themesOf(api);
    expect(d.theme).toBe(`custom:${x.id}`);
    expect([x.name, Object.keys(x.variants), x.variants.dark.seed, x.variants.dark.message.mode]).toEqual(["Kitchen", ["dark"], "#009688", "dark"]);
    expect(d.pages[0].tiles).toEqual([{ entity: "light.kitchen_ceiling", size: "2x1" }]);
  });

  it("More's name names the theme, and a name taken gets a number", async () => {
    const api = nativeApi({ themes: [{ id: "k", name: "Evening", pin: null, variants: { dark: { seed: "#03a9f4", direction: "lumen", overrides: {}, message: { seed: "#03a9f4", mode: "dark" } } } }] });
    await toDevices(api, { room: "kitchen" });
    fireEvent.click(swatch("Pink"));
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.input(screen.getByLabelText("Name", { selector: "#df-th-name" }), { target: { value: "Evening" } });
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    const d = await finished(api);
    const made = (await themesOf(api)).find((x) => x.id !== "k")!;
    expect([made.name, d.theme]).toEqual(["Evening 2", `custom:${made.id}`]);
  });

  it("closing the setup after picking a colour creates no theme, and nor does a design that fails", async () => {
    const api = nativeApi();
    await toDevices(api, { room: "kitchen" });
    fireEvent.click(swatch("Green"));
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByText("Step 3 of 3: Devices")).toBeNull());
    expect(await themesOf(api)).toEqual([]);
    expect(await api.listDesigns()).toEqual([]);
  });

  it("a colour picked on the devices step is dropped when another style is chosen", async () => {
    const api = nativeApi();
    await toDevices(api, { room: "kitchen" });
    fireEvent.click(swatch("Green"));
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    fireEvent.click(radios("Style").find((r) => r.dataset.value === "panel")!);
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect((await screen.findByRole("radio", { name: "The panel's own colours" })).getAttribute("aria-checked")).toBe("true");
    expect((await finished(api)).theme).toBe("panel");
    expect(await themesOf(api)).toEqual([]);
  });
});

describe("the cards from the person's store (HA-30)", () => {
  const entry = (n: number) => ({ id: `i${n}`, version: `v${n}`, title: `Design ${n}`, summary: `Line ${n}.`, boards: ["240x240"], tags: [], licensed: true });
  const DOC = { lumilang: 1, id: "d", root: { type: "label", id: "a", text: "x" } };
  const withStore = (store: Api["store"]) => ({ ...nativeApi(), store, storeDocument: vi.fn(async () => ({ document: DOC })) }) as Api;

  it("shows no store section without an address", async () => {
    await toLook(withStore(async () => ({ state: "off", items: [] })));
    expect(screen.queryByText("Designs from your store")).toBeNull();
    expect(radios("Layout").length).toBeGreaterThan(0);
  });

  it("lists the store's designs, draws nine and counts the rest, each fetched once", async () => {
    const api = withStore(async () => ({ state: "ok", items: Array.from({ length: 11 }, (_, i) => entry(i)) }));
    await toLook(api);
    await screen.findByText("Designs from your store");
    expect(document.querySelectorAll("[data-store]").length).toBe(9);
    expect(screen.getAllByText("Suits 240x240").length).toBe(9);
    expect(screen.getByText("2 more in your store.")).toBeTruthy();
    await waitFor(() => expect((api.storeDocument as any).mock.calls.length).toBe(9));
  });

  it("says nothing about the store when Home Assistant itself did not answer", async () => {
    await toLook(withStore(async () => { throw new Error("Connection lost"); }));
    expect(await screen.findByText("Something went wrong: Connection lost")).toBeTruthy();
    expect(screen.queryByText(/Your store|Store offline/)).toBeNull();
  });

  it("says the store is offline and keeps the pinned cards", async () => {
    await toLook(withStore(async () => ({ state: "offline", reason: "unreachable", items: [] })));
    expect(await screen.findByText("Store offline")).toBeTruthy();
    expect(document.querySelectorAll("[data-store]").length).toBe(0);
    expect(document.querySelector('[data-value="weather"]')).toBeTruthy();
  });

  describe("showing a card on a panel (HA-76)", () => {
    const panel = { panel_id: "p1", name: "Kitchen", status: "online", board: null } as Panel;
    const ok = { file: "design-0.lumi.json", sidecar: "design-0.lumi.yaml", folder: "lumilang/screens", panel_id: "p1", pin: { item: "i0", version: "v0", sha256: "a" }, replaced: false, shown: true, problem: null };
    const withInstall = (storeInstall: Api["storeInstall"], items: any[] = [entry(0)]) =>
      ({ ...withStore(async () => ({ state: "ok", items })), listPanels: async () => [panel], storeInstall }) as Api;
    const open = async () => {
      fireEvent.click(await screen.findByRole("button", { name: "Show on panel…" }));
      await screen.findByRole("option", { name: "Kitchen" });
    };

    it("offers an action instead of a preview-only tag, and says the values stay empty", async () => {
      await toLook(withInstall(vi.fn(async () => ok)));
      await open();
      expect(screen.queryByText("Preview only")).toBeNull();
      expect(screen.getByText(/the panel leaves the values empty/)).toBeTruthy();
    });

    it("installs the card's item and version on the chosen panel under its title, then says where", async () => {
      const install = vi.fn(async () => ok);
      await toLook(withInstall(install));
      await open();
      fireEvent.click(screen.getByRole("button", { name: "Show" }));
      expect(await screen.findByText("Shown on Kitchen as design-0.lumi.json.")).toBeTruthy();
      expect(install).toHaveBeenCalledWith({ item: "i0", version: "v0", panelId: "p1", name: "Design 0" });
    });

    it("says Installed with the pinned version, and installs over the same file again", async () => {
      const install = vi.fn(async () => ok);
      await toLook(withInstall(install, [{ ...entry(0), installed: { item: "i0", version: "v0", sha256: "a", label: "v1.2", file: "mine.lumi.json" } }]));
      expect(await screen.findByText("Installed v1.2")).toBeTruthy();
      await open();
      fireEvent.click(screen.getByRole("button", { name: "Show" }));
      await waitFor(() => expect(install).toHaveBeenCalledWith(expect.objectContaining({ name: "mine" })));
    });

    it.each([["Load pictures", true], ["Leave them out", false]])("asks about a design's web addresses: %s", async (key, yes) => {
      const install = vi.fn(async (input: { pictures?: boolean }) => {
        if (input.pictures === undefined) throw new ApiError("pictures", "http://192.168.1.20/a.jpg\nhttps://example.com/b.jpg");
        return ok;
      });
      await toLook(withInstall(install));
      await open();
      fireEvent.click(screen.getByRole("button", { name: "Show" }));
      expect(await screen.findByText("http://192.168.1.20/a.jpg")).toBeTruthy();
      expect(screen.getByText("https://example.com/b.jpg")).toBeTruthy();
      fireEvent.click(screen.getByRole("button", { name: key }));
      expect(await screen.findByText("Shown on Kitchen as design-0.lumi.json.")).toBeTruthy();
      expect(install).toHaveBeenLastCalledWith(expect.objectContaining({ pictures: yes }));
    });

    it("shows the reason an install was refused", async () => {
      const refuse = vi.fn(async () => { throw new ApiError("hash", "hash"); });
      await toLook(withInstall(refuse));
      await open();
      fireEvent.click(screen.getByRole("button", { name: "Show" }));
      expect(await screen.findByText("Not installed: what arrived is not what the store has")).toBeTruthy();
    });

    it("says a screen that was written but not shown, with why", async () => {
      await toLook(withInstall(vi.fn(async () => ({ ...ok, shown: false, problem: "see Repairs" }))));
      await open();
      fireEvent.click(screen.getByRole("button", { name: "Show" }));
      expect(await screen.findByText("Saved as design-0.lumi.json, but not shown: see Repairs")).toBeTruthy();
    });
  });

  it("says an empty store has no designs", async () => {
    await toLook(withStore(async () => ({ state: "ok", items: [] })));
    expect(await screen.findByText("Your store has no designs yet.")).toBeTruthy();
  });
});
