import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ConnectCheck, ConnectMapping, Panel } from "../src/api/types";
import { App } from "../src/context";
import { ButtonPicker, controlLabel } from "../src/home/ConnectPickers";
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
    expect(screen.getByText("Fitted to the screen: 0–255 → 0–100 · The screen shows 50")).toBeTruthy();
    expect(screen.getByText(/never chosen for you/)).toBeTruthy(); // the lock is the person's own pick
    fireEvent.click(go);
    await waitFor(() => expect(api.connectScreen).toHaveBeenCalled());
    const sent = api.connectScreen.mock.calls[0][0];
    expect(sent.allow).toEqual(["lamp"]);
    expect(Object.keys(sent.mapping.controls)).toEqual(["lamp"]);
    await waitFor(() => expect(toast).toHaveBeenCalledWith("Shown on Bedroom as screen.lumi.json."));
    expect(closed).toHaveBeenCalled();
  });

  it("offers the action a button names in words, and allows it only once it is taken (HA-144)", async () => {
    const api = mount();
    const given = api.connectCheck.getMockImplementation()!;
    api.connectCheck.mockImplementation(async (input: any) => {
      const a: any = await given(input);
      const controls = input.mapping?.controls ?? {};
      return { ...a, buttons: a.buttons.map((b: any) => ({ ...b, suggested: "light.bedroom.toggle" })), mapping: { ...a.mapping, controls } };
    });
    cleanup();
    render(<App.Provider value={{ api, t: translator("en"), toast, hass: HASS, boards: [] } as any}><ConnectSheet source={{ file: "screen.lumi.json", panel_id: "disp-b2" }} panels={[PANEL]} onClose={closed} /></App.Provider>);
    const offer = await screen.findByRole("button", { name: /^Suggestion: use Bedroom light/ });
    expect(screen.getByRole("button", { name: "Show on Bedroom" })).toBeTruthy(); // nothing is allowed yet
    fireEvent.click(offer);
    fireEvent.click(await screen.findByRole("button", { name: "Allow and show" }));
    await waitFor(() => expect(api.connectScreen).toHaveBeenCalled());
    expect(api.connectScreen.mock.calls[0][0].allow).toEqual(["lamp"]);
  });

  it("fills in the ordinary suggestions with one press, never one that can do harm, and allows nothing by that (HA-144)", async () => {
    const row = (key: string, careful: boolean): any => ({ key, direction: "out", domain: "*", text: key, candidates: [], suggested: `button.${key}.press`, careful });
    const buttons = [row("pause", false), row("home", false), row("stop", true)];
    const api: any = { connectCheck: vi.fn(async (input: any) => ({ ...answer(input.mapping ?? { values: {}, controls: {} }), buttons })), connectScreen: vi.fn(async () => ({ file: "x.lumi.json", shown: true, online: true })) };
    render(<App.Provider value={{ api, t: translator("en"), toast, hass: HASS, boards: [] } as any}><ConnectSheet source={{ file: "screen.lumi.json", panel_id: "disp-b2" }} panels={[PANEL]} onClose={closed} /></App.Provider>);
    expect(await screen.findByText(/1 button can stop, open or reset something/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Take all suggestions (2)" }));
    expect(api.connectScreen).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByRole("button", { name: "Allow and show" }));
    await waitFor(() => expect(api.connectScreen).toHaveBeenCalled());
    expect(api.connectScreen.mock.calls[0][0].allow.sort()).toEqual(["home", "pause"]);
  });

  it("a button set to Not allowed is neither allowed nor proposed again", async () => {
    const api = mount();
    await screen.findByRole("button", { name: "Allow and show" });
    fireEvent.change(screen.getByRole("combobox", { name: "Lamp" }), { target: { value: "" } });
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
    expect(await screen.findByText("1 of 2 connected by themselves")).toBeTruthy();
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
    const value = await screen.findByRole("searchbox", { name: "Search name or room" });
    fireEvent.input(value, { target: { value: "coffee" } });
    expect(screen.getByRole("searchbox", { name: "Search name or room" })).toBe(value);
    const button = screen.getByRole("combobox", { name: "“Coffee” button" }) as HTMLSelectElement;
    expect(button.options.length).toBe(32);
    fireEvent.input(screen.getByRole("searchbox", { name: "Filter the devices for “Coffee” button" }), { target: { value: "coffee tog" } });
    expect([...button.options].map((o) => o.textContent)).toEqual(["Not allowed", "Coffee · Toggle (switch.coffee)"]);
    fireEvent.change(screen.getByRole("combobox", { name: "What “Dim” reads" }), { target: { value: "brightness" } });
    await waitFor(() => expect(api.connectCheck.mock.calls.at(-1)[0].mapping.values.lamp_level).toEqual({ entity_id: "light.l3", attribute: "brightness" }));
  });

  it("a screen file no panel shows can be connected again from Change design; a store design cannot (HA-145)", async () => {
    const onConnect = vi.fn();
    const api: any = { listScreens: vi.fn(async () => [{ file: "night.lumi.json", origin: "file", code: true }, { file: "shop.lumi.json", origin: "store" }]), subscribeThemes: vi.fn(async () => () => {}) };
    const ctx: any = { api, t: translator("en"), toast: vi.fn(), hass: { ...HASS, areas: {} }, boards: [] };
    render(<App.Provider value={ctx}><ChangeDesign panel={{ ...PANEL, file: null } as any} designs={[]} onClose={() => {}} onConnect={onConnect} /></App.Provider>);
    fireEvent.click(await screen.findByRole("button", { name: "Connect night" }));
    expect(onConnect).toHaveBeenCalledWith("night.lumi.json");
    expect(screen.getAllByText("This file contains code.")).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Connect shop" })).toBeNull();
  });

  it("names every control, a choice's too, and one the catalogue lacks by its own words", () => {
    const t = translator("en");
    expect(controlLabel(t, "option.eco_mode")).toBe("Option: eco mode");
    expect(controlLabel(t, "new_thing")).toBe("new thing");
  });

  it("names a kept control in words while its device offers nothing", () => {
    const ctx: any = { t: translator("en"), hass: HASS };
    const button: any = { key: "lamp", direction: "out", domain: "light", candidates: [] };
    render(<App.Provider value={ctx}><ButtonPicker button={button} value="light.bedroom.toggle" label="Lamp" onChange={vi.fn()} /></App.Provider>);
    expect(screen.getByRole("option", { name: "Bedroom light · Toggle (light.bedroom)" })).toBeTruthy();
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
    expect(await screen.findByText("Not connected yet: Humidity, Power, Door")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Use the suggestions (1)" }));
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
    expect(screen.getByText("The preview shows a made-up 22.")).toBeTruthy();
    expect(screen.getByText("Not connected yet: Living room temperature")).toBeTruthy();
    expect(screen.queryByText("T", { selector: "b" })).toBeNull();
  });
});
