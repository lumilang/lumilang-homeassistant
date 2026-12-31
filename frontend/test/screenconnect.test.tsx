import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ConnectCheck, ConnectMapping, Panel } from "../src/api/types";
import { App } from "../src/context";
import { inOrder, placesOf, tagged } from "../src/home/connectPlaces";
import { controlLabel } from "../src/home/ConnectPickers";
import { ConnectSheet, fitText } from "../src/home/ConnectSheet";
import { ChangeDesign } from "../src/home/PanelRow";
import { translator } from "../src/i18n";

afterEach(cleanup);

const PANEL: Panel = { panel_id: "disp-b2", name: "Bedroom", status: "online", board: null, connect: { waiting: 1 } };
const HASS = { states: {
  "light.bedroom": { entity_id: "light.bedroom", state: "on", attributes: { friendly_name: "Bedroom light", brightness: 128 } },
  "lock.front": { entity_id: "lock.front", state: "locked", attributes: { friendly_name: "Front door" } },
} };

function answer(mapping: ConnectMapping): ConnectCheck {
  return {
    needs: [
      { key: "lamp_level", direction: "in", domain: "light", attribute: "brightness", range: [0, 100], required: false, safety: false, picked: "lamp_level" in mapping.values,
        candidates: [{ entity_id: "light.bedroom", name: "Bedroom light", area: null, state: "on", unit: null, score: 9, why: ["domain"] }] },
      { key: "door", direction: "in", domain: "lock", required: false, safety: true, picked: false, candidates: [] },
    ],
    buttons: [{ key: "lamp", direction: "out", domain: "light", control: "toggle", candidates: [{ entity_id: "light.bedroom", name: "Bedroom light", state: "on", safety: false, controls: ["light.bedroom.toggle"] }] }],
    mapping, values: { lamp_level: 50 }, findings: [], document: { root: {} }, source: "needs", state: {}, text: "{}",
  };
}

/** Opens the line of a value or button, by its key. */
const line = async (key: string) => { const row = await waitFor(() => { const el = document.querySelector(`[data-row="${key}"]`); expect(el).toBeTruthy(); return el!; }); fireEvent.click(row.querySelector("button")!); return row; };

const toast = vi.fn(), closed = vi.fn();

function mount() {
  const first: ConnectMapping = { values: { lamp_level: { entity_id: "light.bedroom", attribute: "brightness", scale: [0, 255, 0, 100], step: 1 } }, controls: { lamp: "light.bedroom.toggle" } };
  const api: any = {
    connectCheck: vi.fn(async (input: any) => answer(input.mapping ?? first)),
    connectScreen: vi.fn(async () => ({ file: "screen.lumi.json", shown: true, online: true, problem: null, buttons: [], unmapped: [] })),
  };
  const ctx: any = { api, t: translator("en"), toast, hass: HASS, boards: [] };
  render(<App.Provider value={ctx}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={closed} /></App.Provider>);
  return api;
}

describe("Connect a screen to this home's devices (HA-145)", () => {
  it("lists each button and allows exactly the listed ones with the press that shows the screen", async () => {
    const api = mount();
    const go = await screen.findByRole("button", { name: "Allow and show" });
    expect(screen.getByText("1 button will control your devices · Bedroom")).toBeTruthy();
    expect(api.connectCheck.mock.calls[0][0]).toMatchObject({ panel_id: "disp-b2", propose: true });
    await line("lamp_level");
    expect(screen.getByText("Fitted to the screen: 0–255 → 0–100 · The screen shows 50")).toBeTruthy();
    await line("door");
    expect(screen.getByText(/never chosen for you/)).toBeTruthy(); // the lock is the person's own pick
    fireEvent.click(go);
    await waitFor(() => expect(api.connectScreen).toHaveBeenCalled());
    const sent = api.connectScreen.mock.calls[0][0];
    expect(sent.allow).toEqual(["lamp"]);
    expect(Object.keys(sent.mapping.controls)).toEqual(["lamp"]);
    await waitFor(() => expect(toast).toHaveBeenCalledWith("Shown on Bedroom as screen.lumi.json."));
    expect(closed).toHaveBeenCalled();
  });

  it("a button that is disconnected is neither allowed nor proposed again", async () => {
    const api = mount();
    await screen.findByRole("button", { name: "Allow and show" });
    await line("lamp");
    fireEvent.click(screen.getByRole("button", { name: "Disconnect" }));
    const go = await screen.findByRole("button", { name: "Show on Bedroom" });
    await waitFor(() => expect(api.connectCheck.mock.calls.at(-1)[0].propose).toBe(false));
    fireEvent.click(go);
    await waitFor(() => expect(api.connectScreen).toHaveBeenCalled());
    expect(api.connectScreen.mock.calls[0][0]).toMatchObject({ allow: [], mapping: { controls: {} } });
  });

  it("takes a screen file like pasted text, and says how many needs Home Assistant connected by itself (HA-145)", async () => {
    const first: ConnectMapping = { values: { lamp_level: "light.bedroom" }, controls: {} };
    const api: any = { connectCheck: vi.fn(async (input: any) => answer(input.mapping ?? first)), connectScreen: vi.fn() };
    const ctx: any = { api, t: translator("en"), toast: vi.fn(), hass: HASS, boards: [] };
    render(<App.Provider value={ctx}><ConnectSheet source={null} panels={[PANEL]} onClose={() => {}} /></App.Provider>);
    const doc = '{"root": {"text": "{state.lamp_level}"}}';
    const input = screen.getByLabelText(/Or choose a design file/) as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File([doc], "lamp.lumi.json", { type: "application/json" })] } });
    await waitFor(() => expect(api.connectCheck).toHaveBeenCalled());
    expect(api.connectCheck.mock.calls[0][0]).toMatchObject({ document: doc, propose: true });
    expect(await screen.findByText("1 of 3 connected by themselves")).toBeTruthy();
    // A file over the size a paste takes is refused with its name; nothing is asked of Home Assistant.
    api.connectCheck.mockClear();
    const big = new File(["x"], "huge.lumi.json");
    Object.defineProperty(big, "size", { value: 10 * 1024 * 1024 });
    fireEvent.change(input, { target: { files: [big] } });
    expect(await screen.findByText(/huge.lumi.json is 10240 KB; the most read is 2048 KB/)).toBeTruthy();
  });

  it("the filter box stays while it is typed in, the button list searches every device, and a level is read", async () => {
    const lights = Object.fromEntries(Array.from({ length: 30 }, (_, i) => [`light.l${i}`, { entity_id: `light.l${i}`, state: "on", attributes: { friendly_name: `Lamp ${i}`, supported_color_modes: ["brightness"] } }]));
    const hass = { states: { ...lights, "switch.coffee": { entity_id: "switch.coffee", state: "off", attributes: { friendly_name: "Coffee" } } } };
    const many = (mapping: ConnectMapping): ConnectCheck => ({
      ...answer(mapping),
      needs: [{ key: "lamp_level", direction: "in", domain: "*", required: false, safety: false, picked: true, candidates: [], near: "Dim" }],
      buttons: [{ key: "coffee.toggle", direction: "out", domain: "*", type: "button", text: "Coffee", candidates: [...Object.keys(lights), "switch.coffee"].map((e) => ({ entity_id: e, name: (hass.states as any)[e].attributes.friendly_name, state: "off", safety: false, controls: [`${e}.toggle`] })) }],
    });
    const api: any = { connectCheck: vi.fn(async (input: any) => many(input.mapping ?? { values: { lamp_level: "light.l3" }, controls: {} })), connectScreen: vi.fn() };
    const ctx: any = { api, t: translator("en"), toast: vi.fn(), hass, boards: [] };
    render(<App.Provider value={ctx}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={() => {}} /></App.Provider>);
    await line("coffee.toggle");
    const search = screen.getByRole("searchbox", { name: "Search for “Coffee” button" });
    fireEvent.input(search, { target: { value: "lamp" } });
    expect(screen.getByText("30 matches")).toBeTruthy();
    fireEvent.input(search, { target: { value: "coffee tog" } });
    expect(screen.getByRole("searchbox", { name: "Search for “Coffee” button" })).toBe(search);
    expect([...document.querySelectorAll(".cpick-row")].map((o) => o.textContent)).toEqual(["Coffee · Toggle"]);
    await line("lamp_level");
    fireEvent.change(screen.getByRole("combobox", { name: "What “Dim” reads" }), { target: { value: "brightness" } });
    await waitFor(() => expect(api.connectCheck.mock.calls.at(-1)[0].mapping.values.lamp_level).toEqual({ entity_id: "light.l3", attribute: "brightness" }));
  });

  it("a screen file no panel shows can be connected again from Change design; a store design cannot (HA-145)", async () => {
    const onConnect = vi.fn();
    const api: any = { listScreens: vi.fn(async () => [{ file: "night.lumi.json", origin: "file" }, { file: "shop.lumi.json", origin: "store" }]), subscribeThemes: vi.fn(async () => () => {}) };
    const ctx: any = { api, t: translator("en"), toast: vi.fn(), hass: { ...HASS, areas: {} }, boards: [] };
    render(<App.Provider value={ctx}><ChangeDesign panel={{ ...PANEL, file: null } as any} designs={[]} onClose={() => {}} onConnect={onConnect} /></App.Provider>);
    fireEvent.click(await screen.findByRole("button", { name: "Connect night" }));
    expect(onConnect).toHaveBeenCalledWith("night.lumi.json");
    expect(screen.queryByRole("button", { name: "Connect shop" })).toBeNull();
  });

  it("names every control, a choice's too, and one the catalogue lacks by its own words", () => {
    const t = translator("en");
    expect(controlLabel(t, "option.eco_mode")).toBe("Option: eco mode");
    expect(controlLabel(t, "new_thing")).toBe("new thing");
  });

  it("names a kept control in words while its device offers nothing", async () => {
    const kept = { ...answer({ values: {}, controls: { lamp: "light.bedroom.toggle" } }), needs: [], buttons: [{ key: "lamp", direction: "out" as const, domain: "light", candidates: [] }] };
    const ctx: any = { api: { connectCheck: vi.fn(async () => kept), connectScreen: vi.fn() }, t: translator("en"), toast, hass: HASS, boards: [] };
    render(<App.Provider value={ctx}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={closed} /></App.Provider>);
    expect(await screen.findByText("Bedroom light · Toggle")).toBeTruthy();
  });

  it("a share of a full amount can be told how much is full", async () => {
    const spec = { entity_id: "sensor.spool", scale: [0, 100, 0, 1000], step: 1 };
    const of = (mapping: ConnectMapping) => ({ ...answer(mapping), buttons: [], values: { fil: 710 }, needs: [{ key: "fil", direction: "in" as const, domain: "*", unit: "g", required: false, safety: false, picked: true, candidates: [], near: "Filament left" }] });
    const api: any = { connectCheck: vi.fn(async (input: any) => of(input.mapping ?? { values: { fil: spec }, controls: {} })), connectScreen: vi.fn() };
    const hass = { states: { "sensor.spool": { entity_id: "sensor.spool", state: "71", attributes: { friendly_name: "Spool", unit_of_measurement: "%" } } } };
    const ctx: any = { api, t: translator("en"), toast, hass, boards: [] };
    render(<App.Provider value={ctx}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={closed} /></App.Provider>);
    await line("fil");
    expect(document.querySelector(".cshare")!.textContent!.replace(/\s+/g, " ")).toBe("71 % of g = 710 g");
    fireEvent.change(screen.getByRole("spinbutton", { name: "Full amount" }), { target: { value: "750" } });
    await waitFor(() => expect(api.connectCheck.mock.calls.at(-1)[0].mapping.values.fil.scale).toEqual([0, 100, 0, 750]));
  });

  it("checks again when a device in use changes, so the preview follows it", async () => {
    const mapping: ConnectMapping = { values: { lamp_level: "light.bedroom" }, controls: {} };
    const api: any = { connectCheck: vi.fn(async () => answer(mapping)), connectScreen: vi.fn() };
    const view = (state: string) => {
      const hass = { states: { "light.bedroom": { entity_id: "light.bedroom", state, attributes: {} } } };
      const ctx: any = { api, t: translator("en"), toast: vi.fn(), hass, boards: [] };
      return <App.Provider value={ctx}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={vi.fn()} /></App.Provider>;
    };
    const { rerender } = render(view("on"));
    await screen.findByRole("button", { name: "Show on Bedroom" });
    await new Promise((r) => setTimeout(r, 700));
    const before = api.connectCheck.mock.calls.length;
    rerender(view("on"));
    await new Promise((r) => setTimeout(r, 700));
    expect(api.connectCheck.mock.calls.length).toBe(before);
    rerender(view("off"));
    await waitFor(() => expect(api.connectCheck.mock.calls.length).toBeGreaterThan(before), { timeout: 2000 });
  });

  it("says how a device's number is fitted", () => {
    expect(fitText("light.x")).toBe("");
    expect(fitText({ entity_id: "climate.x", attribute: "temperature", unit: "°F" })).toBe("°F");
    expect(fitText({ control: "light.x.brightness", scale: [0, 255, 0, 100] })).toBe("0–255 → 0–100");
  });
});

describe("Use the suggestions (R106)", () => {
  it("takes only a suggestion of the same unit or class, never a safety value or a name alone", async () => {
    const need = (key: string, why: string[], safety = false) => ({ key, direction: "in" as const, domain: "*", required: false, safety, picked: false,
      candidates: [{ entity_id: `sensor.${key}`, name: key, area: null, state: "1", unit: null, score: 5, why: why as any }] });
    const api: any = { connectCheck: vi.fn(async (input: any) => ({ ...answer(input.mapping ?? { values: {}, controls: {} }), buttons: [], values: {},
      needs: [need("humidity", ["unit"]), need("power", ["name"]), need("door", ["device_class"], true)] })) };
    const ctx: any = { api, t: translator("en"), toast, hass: HASS, boards: [] };
    render(<App.Provider value={ctx}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={closed} /></App.Provider>);
    expect(await screen.findByText("3 values open")).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: "Use the suggestions (1)" }));
    await waitFor(() => expect(api.connectCheck.mock.calls.at(-1)[0].mapping.values).toEqual({ humidity: "sensor.humidity" }));
  });
});

describe("The preview before anything is connected (HA-166)", () => {
  const unbound: ConnectCheck = {
    needs: [{ key: "t", direction: "in", domain: "*", required: false, safety: false, picked: false, candidates: [], near: "Living room", degrees: true, control: "arc" }],
    buttons: [], mapping: { values: {}, controls: {} }, values: {}, samples: { t: 22 }, findings: [], document: { root: {} }, source: "document", state: {}, text: "{}",
  };

  it("says the sample values as samples and names the value by the screen's words", async () => {
    const api: any = { connectCheck: vi.fn(async () => unbound), connectScreen: vi.fn() };
    const ctx: any = { api, t: translator("en"), toast: vi.fn(), hass: HASS, boards: [] };
    render(<App.Provider value={ctx}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={() => {}} /></App.Provider>);
    expect(await screen.findByText("Preview with sample values")).toBeTruthy();
    expect(screen.getByRole("note").textContent).toContain("Living room temperature 22");
    expect(screen.getByText("Living room temperature", { selector: "b" })).toBeTruthy();
    await line("t");
    expect(screen.getByText("The preview shows a made-up 22.")).toBeTruthy();
    expect(screen.queryByText("T", { selector: "b" })).toBeNull();
  });
});

describe("Where a value stands on the screen (HA-145)", () => {
  const doc: any = { lumilang: 1, root: { type: "box", children: [
    { type: "label", id: "cap", text: "Nozzle" }, { type: "label", id: "num", text: "{noz} °C" },
    { type: "row", id: "stop", hidden: "{ask==1}", on: { tap: { set: { ask: 1 } } }, children: [{ type: "label", text: "Stop" }] },
    { type: "row", id: "yes", hidden: "{ask==0}", on: { tap: { emit: "print.stop" } }, children: [{ type: "label", text: "Yes, stop" }] },
    { type: "shapes", id: "art", children: [{ type: "label", at: [50, 10], text: "Layer" }, { type: "label", at: [50, 30], text: "{layer}" }] },
  ] } };
  const box = (name: string, x: number, y: number, w: number, h: number) => ({ name, x, y, w, h });
  const tree = [box("cap", 10, 10, 60, 16), box("num", 10, 30, 60, 20), box("stop", 10, 200, 100, 40), box("art", 200, 0, 200, 200)];
  const { uses } = tagged(doc);
  const keys = ["layer", "print.stop", "noz"], places = placesOf(uses, tree, keys, 480, 320);

  it("names a value by the words drawn nearest and lights both", () => {
    expect(places.get("noz")).toMatchObject({ name: "Nozzle", hidden: false, boxes: [{ x: 10, y: 10, w: 60, h: 40 }] });
  });
  it("gives every part a frame, a hidden one that of the button leading to it", () => {
    for (const key of keys) expect(places.get(key)!.boxes.length, key).toBeGreaterThan(0);
    expect(places.get("print.stop")).toMatchObject({ hidden: true, name: "Yes, stop", after: "Stop", boxes: [{ x: 10, y: 200 }] });
  });
  it("finds what is drawn inside a drawing, by the engine's box of the drawing", () => {
    const at = places.get("layer")!;
    expect(at.name).toBe("Layer");
    expect(at.boxes[0].x).toBeGreaterThan(200);
  });
  it("reads the lines from the top", () => expect(inOrder(keys, places, 320)).toEqual(["noz", "layer", "print.stop"]));
});
