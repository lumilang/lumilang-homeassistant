import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ConnectCheck, ConnectMapping, Panel } from "../src/api/types";
import { App } from "../src/context";
import { groupOf, inOrder, pageNames, pageShown, pagesOf, placesOf, stateShowing, tagged, toldApart, wayTo } from "../src/home/connectPlaces";
import { controlLabel, shownValue, valueChoices } from "../src/home/ConnectPickers";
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

function mount(panel: Panel = PANEL) {
  const first: ConnectMapping = { values: { lamp_level: { entity_id: "light.bedroom", attribute: "brightness", scale: [0, 255, 0, 100], step: 1 } }, controls: { lamp: "light.bedroom.toggle" } };
  const api: any = {
    connectCheck: vi.fn(async (input: any) => answer(input.mapping ?? first)),
    connectScreen: vi.fn(async () => ({ file: "screen.lumi.json", shown: true, online: true, problem: null, buttons: [], unmapped: [] })),
  };
  const ctx: any = { api, t: translator("en"), toast, hass: HASS, boards: [] };
  render(<App.Provider value={ctx}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[panel]} onClose={closed} /></App.Provider>);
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

  it("says that a design followed from the studio is followed no longer once connected (HA-100)", async () => {
    mount({ ...PANEL, connect: { waiting: 1, follows: true } });
    await screen.findByRole("button", { name: "Allow and show" });
    expect(screen.getByText(/keeps this version and follows no longer/)).toBeTruthy();
    cleanup();
    mount();
    await screen.findByRole("button", { name: "Allow and show" });
    expect(screen.queryByText(/follows no longer/)).toBeNull();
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

  it("follows a device in use, also one that never stops speaking, and matches nothing again for it", async () => {
    const mapping: ConnectMapping = { values: { lamp_level: "light.bedroom" }, controls: {} };
    const api: any = { connectCheck: vi.fn(async () => answer(mapping)), connectLive: vi.fn(async () => ({ values: { lamp_level: 7 } })), connectScreen: vi.fn() };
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
    for (let i = 0; i < 12; i++) { rerender(view(String(i))); await new Promise((r) => setTimeout(r, 120)); }
    expect(api.connectLive).toHaveBeenCalled();
    expect(api.connectLive.mock.calls.length).toBeLessThan(4);
    expect(api.connectCheck.mock.calls.length).toBe(before);
    await waitFor(() => expect(document.querySelector('[data-row="lamp_level"] .val')!.textContent).toContain("7"));
  });

  it("says how a device's number is fitted", () => {
    expect(fitText("light.x")).toBe("");
    expect(fitText({ entity_id: "climate.x", attribute: "temperature", unit: "°F" })).toBe("°F");
    expect(fitText({ control: "light.x.brightness", scale: [0, 255, 0, 100] })).toBe("0–255 → 0–100");
  });
});

describe("What the person decided stays (HA-145)", () => {
  const need = (key: string, more: object = {}) => ({ key, direction: "in" as const, domain: "*", required: false, safety: false, picked: false, candidates: [{ entity_id: `sensor.${key}`, name: key, area: null, state: "1", unit: null, score: 5, why: ["unit"] as any }], ...more });
  const sheet = (values: ConnectMapping["values"], guessed: string[], needs = [need("a"), need("b"), need("c")]) => {
    let n = 0;
    const api: any = { connectCheck: vi.fn(async (input: any) => ({ ...answer(input.mapping ?? { values, controls: {} }), needs, buttons: [], values: {}, guessed: n++ ? [] : guessed, ask_device: false, devices: [{ id: "d1", name: "One", n: 2 }, { id: "d2", name: "Two", n: 2 }] })) };
    render(<App.Provider value={{ api, t: translator("en"), toast, hass: { states: Object.fromEntries(["a", "b", "c"].map((k) => [`sensor.${k}`, { entity_id: `sensor.${k}`, state: "1", attributes: {} }])) }, boards: [] } as any}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={closed} /></App.Provider>);
    return api;
  };

  it("keeps what an earlier connection had when another device is chosen, and leaves out what was disconnected", async () => {
    const api = sheet({ a: "sensor.a", b: "sensor.b", c: "sensor.c" }, ["b", "c"]);
    const row = await line("c");
    fireEvent.click(await waitFor(() => { const b = row.querySelector(".cpick-off"); expect(b).toBeTruthy(); return b!; }));
    expect(document.activeElement).toBe(row.querySelector(".crow-head"));
    fireEvent.click(await screen.findByRole("button", { name: /Two/ }));
    await waitFor(() => expect(api.connectCheck.mock.calls.at(-1)[0].device ?? api.connectCheck.mock.calls.at(-2)[0].device).toBe("d2"));
    const asked = api.connectCheck.mock.calls.map((c: any) => c[0]).find((i: any) => i.device === "d2");
    expect(asked.mapping.values).toEqual({ a: "sensor.a" });
    expect(asked.leave).toEqual(["c"]);
  });

  it("never takes a value that is the person's own choice with the suggestions", async () => {
    sheet({}, [], [need("a"), need("b", { open: "your_choice" })]);
    expect(await screen.findByRole("button", { name: "Use the suggestions (1)" })).toBeTruthy();
  });

  it("keeps a pick made while an answer was under way", async () => {
    let late: (c: ConnectCheck) => void = () => {};
    const needs = [need("a"), need("b")], of = (input: any) => ({ ...answer(input.mapping ?? { values: {}, controls: {} }), needs, buttons: [], values: {} });
    const api: any = { connectCheck: vi.fn(async (input: any) => (input.mapping?.values.a && !input.mapping.values.b ? new Promise<ConnectCheck>((r) => { late = () => r({ ...of(input), mapping: { values: { a: { entity_id: "sensor.a", unit: "h" } }, controls: {} } }); }) : of(input))) };
    render(<App.Provider value={{ api, t: translator("en"), toast, hass: { states: Object.fromEntries(["a", "b"].map((k) => [`sensor.${k}`, { entity_id: `sensor.${k}`, state: "1", attributes: {} }])) }, boards: [] } as any}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={closed} /></App.Provider>);
    const pick = async (k: string) => { const row = await line(k); fireEvent.click(await waitFor(() => { const b = row.querySelector(`[data-choice="sensor.${k}"]`); expect(b).toBeTruthy(); return b!; })); };
    await pick("a");
    await waitFor(() => expect(api.connectCheck.mock.calls.at(-1)[0].mapping?.values.a).toBe("sensor.a"));
    await pick("b");
    late({} as any);
    await waitFor(() => expect(api.connectCheck.mock.calls.at(-1)[0].mapping.values).toEqual({ a: "sensor.a", b: "sensor.b" }));
  });

  it("says how many buttons are not listed, and which link ends", async () => {
    const api: any = { connectCheck: vi.fn(async (input: any) => ({ ...answer(input.mapping ?? { values: {}, controls: {} }), more_buttons: 7, findings: [{ code: "link_ended", level: "warning", detail: "on", was: "Lamp A", now: "" }, { code: "link_changed", level: "warning", detail: "off", was: "Lamp A", now: "Lamp B" }] })) };
    const { findByText } = render(<App.Provider value={{ api, t: translator("en"), toast, hass: { states: {} }, boards: [] } as any}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={closed} /></App.Provider>);
    await findByText(/7 more buttons are not listed/);
    await findByText(/“Lamp A” is on. With this choice it no longer does/);
    await findByText(/it shows “Lamp B” instead/);
  });

  it("reads thousands of labels and long runs of spaces at once", () => {
    const spaces = `{a ==${" ".repeat(60_000)}b c}`, children = Array.from({ length: 4000 }, (_, i) => ({ type: "label", id: `l${i}`, text: i % 2 ? `{v${i}}` : i === 2 ? "Second" : "Other", ...(i ? {} : { hidden: spaces }) }));
    const start = performance.now(), { uses } = tagged({ root: { type: "col", id: "r", children } } as any);
    stateShowing(uses, "l0", {}, null);
    expect(performance.now() - start).toBeLessThan(1500);
    expect(uses.heads.get("l3")).toEqual(["Second"]);
  });

  it("reads a design's own words as words, never as a pattern", () => {
    const evil = { root: { type: "col", id: "r", children: [
      { type: "button", id: "go", text: "Go", on: { tap: { set: { k: "(a+)+$", "x.y": "*" } } } },
      { type: "label", id: "l", text: "{v}", hidden: `{k == '${"a".repeat(40)}!'}` }] } };
    const { document: d, uses } = tagged(evil as any), start = performance.now();
    placesOf(uses, [{ name: "go", type: "button", x: 0, y: 0, w: 50, h: 20 }, { name: "l", type: "label", x: 0, y: 30, w: 50, h: 20, hidden: true }] as any, ["v"], 100, 100);
    expect(d).toBeTruthy();
    expect(performance.now() - start).toBeLessThan(1000);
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
    await waitFor(() => expect(screen.getByRole("note").textContent).toContain("Example values until you connect them: Living room temperature 22"));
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
    expect(places.get("noz")).toMatchObject({ name: "Nozzle", off: [], boxes: [{ x: 10, y: 10, w: 60, h: 40 }] });
  });
  it("says a hidden part is hidden, what shows it, and frames the button leading there", () => {
    const off = places.get("print.stop")!.off[0];
    expect(places.get("print.stop")).toMatchObject({ boxes: [], name: "Yes, stop", off: [{ why: "cond", after: "Stop" }] });
    expect(wayTo(uses, tree, off)).toMatchObject({ x: 10, y: 200, w: 100, h: 40 });
    expect(stateShowing(uses, off.id, { ask: 0 }, null)).toEqual({ ask: 1 });
  });
  it("finds what is drawn inside a drawing, by the engine's box of the drawing", () => {
    const at = places.get("layer")!;
    expect(at.name).toBe("Layer");
    expect(at.boxes[0].x).toBeGreaterThan(200);
  });
  it("names no button of the same window as the way into it", () => {
    const own = tagged({ root: { type: "row", children: [{ type: "button", id: "f1", on: { tap: { set: { sel: 1 } } } }, { type: "button", id: "off", text: "None", on: { tap: { set: { sel: 0 } } } }] },
      layers: [{ hidden: "{sel == 0}", root: { type: "row", children: [{ type: "button", id: "back", text: "Back", on: { tap: { set: { sel: 0 } } } }, { type: "button", id: "go", text: "Print", on: { tap: { emit: "file.print" } } }] } }] } as any);
    const all = [box("off", 0, 40, 90, 30), box("back", 0, 90, 90, 30)];
    expect(placesOf(own.uses, all, ["file.print"], 480, 320).get("file.print")!.off[0]).toMatchObject({ why: "cond", after: undefined });
    expect(wayTo(own.uses, [box("f1", 0, 0, 90, 30), all[0]], { why: "cond", id: "go" })).toMatchObject({ y: 0 });
  });
  it("reads the lines from the top", () => expect(inOrder(keys, places, 320)).toEqual(["noz", "layer", "print.stop"]));
});

describe("What the preview does not show now (HA-145)", () => {
  const label = (text: string, more: object = {}) => ({ type: "label", text, ...more });
  const doc: any = { lumilang: 1, root: { type: "box", children: [
    { type: "button", id: "tab2", text: "Files", on: { tap: { set: { page: 1 } } } },
    { type: "column", id: "p0", hidden: "{page != 0}", scroll: "y", children: [label("{a}", { id: "a1" }), label("{b}", { id: "b1" }), label("{c}", { id: "c1", hidden: "{a > 5 || !on}" })] },
    { type: "column", id: "p1", hidden: "{page != 1}", children: [label("{a}", { id: "a2" }), { type: "button", id: "go", text: "Print", on: { tap: "file.print" } }] },
    { type: "box", id: "bar", width: "{calc}%" },
  ] }, layers: [{ id: "ask", hidden: "{sure == 0}", root: { type: "button", id: "yes", text: "Yes", on: { tap: { emit: "print.stop" } } } }] };
  const { uses } = tagged(doc), pages = pagesOf(uses);
  const at = (name: string, y: number, depth: number, more: object = {}) => ({ name, x: 0, y, w: 100, h: 40, depth, ...more });
  const first = [at("tab2", 0, 1), at("p0", 40, 1, { h: 200, scroll: "y" }), at("a1", 40, 2), at("b1", 400, 2)];
  const keys = ["a", "b", "c", "file.print", "print.stop", "nowhere"];
  const places = placesOf(uses, first, keys, 100, 240);

  it("tells further down, another page, hidden by a condition and not drawn apart", () => {
    expect(pages).toEqual({ key: "page", at: [0, 1] });
    expect(places.get("b")!.off).toMatchObject([{ why: "scroll", dir: "down" }]);
    expect(places.get("file.print")!.off).toMatchObject([{ why: "page", page: 1 }]);
    expect(places.get("c")!.off).toMatchObject([{ why: "cond" }]);
    expect(places.get("print.stop")!.off).toMatchObject([{ why: "cond" }]);
    expect(places.get("nowhere")).toMatchObject({ boxes: [], off: [] });
  });
  it("frames a value used twice where it shows and counts the other place", () =>
    expect(places.get("a")).toMatchObject({ boxes: [{ y: 40 }], off: [{ why: "page", page: 1 }] }));
  it("follows a scroll and a turned page", () => {
    const down = [first[0], first[1], { ...first[2], y: -300 }, { ...first[3], y: 60 }];
    expect(placesOf(uses, down, keys, 100, 240).get("b")).toMatchObject({ boxes: [{ y: 60 }], off: [] });
    expect(placesOf(uses, down, keys, 100, 240).get("a")!.off[0]).toMatchObject({ why: "scroll", dir: "up" });
    const second = [first[0], at("p1", 40, 1), at("a2", 40, 2), at("go", 90, 2)];
    expect(pageShown(uses, second, pages)).toBe(1);
    expect(placesOf(uses, second, keys, 100, 240).get("file.print")!.boxes).toHaveLength(1);
  });
  it("frames nothing under an open popup", () => {
    const open = placesOf(uses, [...first, at("yes", 60, 1)], keys, 100, 240);
    expect(open.get("print.stop")!.boxes).toHaveLength(1);
    expect(open.get("a")).toMatchObject({ boxes: [], off: [{ why: "under" }, { why: "page" }] });
  });
  it("derives the state that shows a hidden part, or none where it cannot", () => {
    expect(stateShowing(uses, "c1", { a: 9 }, pages)).toEqual({ a: 5, on: 1 });
    const odd = tagged({ root: { type: "label", id: "x", text: "{v}", hidden: "{a > 1 && b < 2}" } } as any);
    expect(stateShowing(odd.uses, "x", {}, null)).toBeNull();
  });
});

describe("The list by page (HA-145)", () => {
  const label = (text: string, more: object = {}) => ({ type: "label", text, ...more });
  const row = (title: string, key: string) => ({ type: "row", children: [label(title), label(`{${key}}`), { type: "button", id: `${key}_up`, text: "+", on: { tap: { emit: `${key}.up` } } }, label("Target"), label(`{${key}_set} °C`)] });
  const doc: any = { lumilang: 1, root: { type: "box", children: [
    { type: "row", children: ["Print", "Heat"].map((text, page) => ({ type: "button", id: `tab${page}`, text, on: { tap: { set: { page } } } })) },
    { type: "column", id: "p0", hidden: "{page != 0}", children: [label("Layer {layer} of {layers}"), label("{file}")] },
    { type: "column", id: "p1", hidden: "{page != 1}", children: [row("Nozzle", "noz"), row("Bed", "bed")] },
  ] }, layers: [{ id: "ask", hidden: "{sure == 0}", root: { type: "button", id: "yes", text: "Yes", on: { tap: { emit: "print.stop" } } } }] };
  const { uses } = tagged(doc), pages = pagesOf(uses)!;

  it("puts each line on its page, a window's apart, and calls a page as its tab does", () => {
    expect(["layer", "noz", "bed.up", "print.stop", "nowhere"].map((k) => groupOf(uses, k, pages))).toEqual([0, 1, 1, "popup", "none"]);
    expect([...pageNames(uses, doc, pages)]).toEqual([[0, "Print"], [1, "Heat"]]);
  });
  it("tells lines alike apart by what stands before them, never by an invented name", () => {
    const words = { head: (title: string, head: string) => `${title} · ${head}`, row: (title: string, n: number) => `${title}, ${n}`, nth: (title: string, n: number, of: number) => `${title} (${n} of ${of})` };
    const told = toldApart(uses, new Map([["noz.up", "+"], ["bed.up", "+"], ["layer", "Layer"]]), words);
    expect([...told.values()]).toEqual(["+ · Nozzle", "+ · Bed", "Layer"]);
    expect(uses.said.get("layers")).toMatchObject({ word: "Layer total" });
  });
  it("opens the page shown and folds the others with their count; a camera has no choice of what is read", async () => {
    const need = (key: string, domain = "*") => ({ key, direction: "in" as const, domain, required: false, safety: false, picked: false, candidates: [] });
    const api: any = { connectCheck: vi.fn(async () => ({ ...answer({ values: { file: { entity_id: "camera.k2", attribute: "entity_picture" } }, controls: {} }), document: doc, buttons: [], values: {}, needs: [need("layer"), need("layers"), need("file", "camera"), need("noz"), need("bed")] })), connectPictures: vi.fn(async () => () => {}) };
    const ctx: any = { api, t: translator("en"), toast, hass: HASS, boards: [] };
    render(<App.Provider value={ctx}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={closed} /></App.Provider>);
    const first = await screen.findByRole("button", { name: /Page 1: Print/ }), second = screen.getByRole("button", { name: /Page 2: Heat/ });
    expect(first.textContent).toContain("2 open"); expect(second.textContent).toContain("2 open");
    expect([first, second].map((b) => b.getAttribute("aria-expanded"))).toEqual(["true", "false"]);
    expect(document.querySelector('[data-row="noz"]')).toBeNull();
    fireEvent.click(second);
    await waitFor(() => expect(document.querySelector('[data-row="noz"]')).toBeTruthy());
    expect(document.querySelector('[data-row="noz"]')!.textContent).not.toContain("page 2");
    await line("file");
    expect(screen.queryByText("Reads")).toBeNull();
  });
  it("does not present a measured value for a target: it says that none was found and leaves it to the search", async () => {
    const measured = { entity_id: "sensor.noz", name: "Nozzle", area: null, state: "219", unit: "°C", score: 5, why: ["unit"] as any, unlike: true };
    const hass: any = { ...HASS, states: { ...HASS.states, "sensor.noz": { entity_id: "sensor.noz", state: "219", attributes: { friendly_name: "Nozzle actual", unit_of_measurement: "°C" } } } };
    const api: any = { connectCheck: vi.fn(async () => ({ ...answer({ values: {}, controls: {} }), document: doc, buttons: [], values: {}, needs: [{ key: "layer", direction: "in" as const, domain: "*", required: false, safety: false, picked: false, lacks: "target", candidates: [measured] }] })), connectPictures: vi.fn(async () => () => {}) };
    render(<App.Provider value={{ api, t: translator("en"), toast, hass, boards: [] } as any}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={closed} /></App.Provider>);
    await line("layer");
    expect(screen.getByText(/No target value was found/)).toBeTruthy();
    expect(document.querySelector('[data-choice="sensor.noz"]')).toBeNull();
    expect(screen.queryByText(/Use the suggestions/)).toBeNull();
    fireEvent.input(screen.getByRole("searchbox"), { target: { value: "actual" } });
    await waitFor(() => expect(document.querySelector('[data-choice="sensor.noz"]')).toBeTruthy());
  });

  it("lists every other device under the likely ones, by name, before anything is typed", async () => {
    const lights = Object.fromEntries(Array.from({ length: 260 }, (_, i) => [`light.l${i}`, { entity_id: `light.l${i}`, state: "on", attributes: { friendly_name: `Lamp ${String(i).padStart(3, "0")}` } }]));
    const of = (n: number) => (mapping: ConnectMapping): ConnectCheck => ({ ...answer(mapping), needs: [],
      buttons: [{ key: "lamp", direction: "out", domain: "light", candidates: Object.keys(lights).slice(0, n).reverse().map((e) => ({ entity_id: e, name: (lights as any)[e].attributes.friendly_name, state: "on", safety: false, controls: [`${e}.toggle`], ...(e === "light.l7" ? { score: 3 } : {}) })) }] });
    for (const n of [12, 260]) {
      const api: any = { connectCheck: vi.fn(async (input: any) => of(n)(input.mapping ?? { values: {}, controls: {} })), connectScreen: vi.fn() };
      render(<App.Provider value={{ api, t: translator("en"), toast, hass: { states: lights }, boards: [] } as any}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={closed} /></App.Provider>);
      const row = await line("lamp"), all = () => [...row.querySelectorAll(".cpick-list.all [data-choice]")].map((e) => e.getAttribute("data-choice"));
      expect(screen.getByRole("group", { name: "Suggested" }).textContent).toContain("Lamp 007");
      expect(all()).toHaveLength(Math.min(n - 1, 200));
      expect(all().slice(0, 2)).toEqual(["light.l0.toggle", "light.l1.toggle"]);
      expect(!!screen.queryByText("59 more: type a name to find one.")).toBe(n === 260);
      fireEvent.input(screen.getByRole("searchbox"), { target: { value: "lamp 003" } });
      expect(row.querySelector(".cpick-list.all")).toBeNull();
      cleanup();
    }
  });

  it("lists for a value with a unit only what can give one, and never what is of another kind", () => {
    const st = (id: string, unit?: string, more = {}) => ({ entity_id: id, state: "20", attributes: { friendly_name: id, unit_of_measurement: unit, ...more } });
    const hass: any = { states: Object.fromEntries([st("sensor.a", "°F"), st("sensor.b", "%"), st("sensor.actual", "°C"), st("climate.c", undefined, { temperature: 21 }), st("sun.sun")].map((s) => [s.entity_id, s])) };
    const need: any = { key: "t", direction: "in", domain: "*", unit: "°C", required: false, safety: false, picked: false, candidates: [{ entity_id: "sensor.actual", unlike: true, state: "20" }] };
    expect(valueChoices(translator("en"), hass, need).filter((c) => !c.unlike).map((c) => c.id)).toEqual(["climate.c", "sensor.a"]);
    expect(valueChoices(translator("en"), hass, need)).toHaveLength(5);
  });

  it("writes a value with the language's decimal mark, and says of a device that is away that it is", () => {
    expect([shownValue("219.40", "de"), shownValue(1234.5, "de"), shownValue("38", "de"), shownValue("1.2.3", "de"), shownValue(21.5, "en")]).toEqual(["219,40", "1234,5", "38", "1.2.3", "21.5"]);
    const st = (id: string, state: string) => ({ entity_id: id, state, attributes: { friendly_name: id, unit_of_measurement: "°C" } });
    const hass: any = { language: "de", states: { "sensor.a": st("sensor.a", "unavailable"), "sensor.b": st("sensor.b", "21.3") } };
    const need: any = { key: "t", direction: "in", domain: "*", unit: "°C", candidates: [] };
    expect(valueChoices(translator("de"), hass, need).map((c) => c.now!())).toEqual(["nicht erreichbar", "21,3 °C"]);
  });

  it("says a camera's state in Home Assistant's own words", async () => {  // @req HA-145
    const cam = { entity_id: "camera.hof", state: "streaming", attributes: { friendly_name: "Hof" } };
    const hass: any = { language: "de", states: { "camera.hof": cam }, formatEntityState: (s: any) => ({ streaming: "Überträgt" } as any)[s.state] };
    expect(valueChoices(translator("de"), hass, { key: "pic", direction: "in", domain: "camera", candidates: [] } as any)[0].now!()).toBe("Überträgt");
    // And on the line once it is connected; a word of the screen's own stays as it is.
    for (const [shows, said] of [["streaming", "Überträgt"], ["Läuft", "Läuft"]]) {
      const api: any = { connectCheck: vi.fn(async () => ({ ...answer({ values: { pic: "camera.hof" }, controls: {} }), values: { pic: shows }, buttons: [], needs: [{ key: "pic", direction: "in", domain: "*", required: false, safety: false, picked: true, near: "Hof", candidates: [] }] })), connectScreen: vi.fn() };
      render(<App.Provider value={{ api, t: translator("de"), toast, hass, boards: [] } as any}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={closed} /></App.Provider>);
      await waitFor(() => expect(document.querySelector('[data-row="pic"] .val')!.textContent).toBe(said));
      cleanup();
    }
  });

  it("suggests the id of a file as words for its name", async () => {  // @req HA-145
    const api: any = { connectCheck: vi.fn(async (input: any) => ({ ...answer(input.mapping ?? { values: {}, controls: {} }), document: { id: "living-room", root: { type: "col" } } })), connectScreen: vi.fn(async () => ({ file: "living-room.lumi.json", shown: true, online: true, problem: null, buttons: [], unmapped: [] })) };
    render(<App.Provider value={{ api, t: translator("en"), toast, hass: HASS, boards: [] } as any}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={closed} /></App.Provider>);
    await screen.findByPlaceholderText("Living room");
  });

  it("a value with a source of its own counts as filled, says so, and gives way only to a device that is picked", async () => {
    const own = (mapping: ConnectMapping): ConnectCheck => ({ ...answer(mapping), values: { door: "Shut" }, buttons: [],
      needs: [{ key: "door", direction: "in", domain: "lock", required: false, safety: false, picked: "door" in mapping.values, near: "Door", ...("door" in mapping.values ? {} : { own_source: true }), candidates: [] }] });
    const api: any = { connectCheck: vi.fn(async (input: any) => own(input.mapping ?? { values: {}, controls: {} })), connectScreen: vi.fn() };
    render(<App.Provider value={{ api, t: translator("en"), toast, hass: HASS, boards: [] } as any}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={closed} /></App.Provider>);
    const row = await line("door");
    expect(row.querySelector(".from")!.textContent).toBe("Own source");
    expect(screen.queryByText("1 value open")).toBeNull();
    expect(row.textContent).toContain("Shut");
    fireEvent.input(screen.getByRole("searchbox"), { target: { value: "front" } });
    fireEvent.click(document.querySelector('[data-choice="lock.front"]')!);
    await waitFor(() => expect(row.querySelector(".from")!.textContent).toBe("Front door"));
  });
});
