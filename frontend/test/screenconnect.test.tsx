import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ConnectCheck, ConnectMapping, Panel } from "../src/api/types";
import { App } from "../src/context";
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

function mount() {
  const first: ConnectMapping = { values: { lamp_level: { entity_id: "light.bedroom", attribute: "brightness", scale: [0, 255, 0, 100], step: 1 } }, controls: { lamp: "light.bedroom.toggle" } };
  const api: any = {
    connectCheck: vi.fn(async (input: any) => answer(input.mapping ?? first)),
    connectScreen: vi.fn(async () => ({ file: "screen.lumi.json", shown: true, online: true, problem: null, buttons: [], unmapped: [] })),
  };
  const ctx: any = { api, t: translator("en"), toast: vi.fn(), hass: HASS, boards: [] };
  render(<App.Provider value={ctx}><ConnectSheet source={{ panel_id: "disp-b2" }} panels={[PANEL]} onClose={() => {}} /></App.Provider>);
  return api;
}

describe("Connect a screen to this home's devices (HA-145)", () => {
  it("lists each button and allows exactly the listed ones with the press that shows the screen", async () => {
    const api = mount();
    const go = await screen.findByRole("button", { name: "Allow this button and show on Bedroom" });
    expect(api.connectCheck.mock.calls[0][0]).toMatchObject({ panel_id: "disp-b2", propose: true });
    expect(screen.getByText("Fitted to the screen: 0–255 → 0–100 · The screen shows 50")).toBeTruthy();
    expect(screen.getByText(/never chosen for you/)).toBeTruthy(); // the lock is the person's own pick
    fireEvent.click(go);
    await waitFor(() => expect(api.connectScreen).toHaveBeenCalled());
    const sent = api.connectScreen.mock.calls[0][0];
    expect(sent.allow).toEqual(["lamp"]);
    expect(Object.keys(sent.mapping.controls)).toEqual(["lamp"]);
    expect(await screen.findByText("Shown on Bedroom as screen.lumi.json.")).toBeTruthy();
  });

  it("a button set to Not allowed is neither allowed nor proposed again", async () => {
    const api = mount();
    await screen.findByRole("button", { name: "Allow this button and show on Bedroom" });
    fireEvent.change(screen.getByRole("combobox", { name: "lamp" }), { target: { value: "" } });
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
    const input = screen.getByLabelText(/Or choose a screen file/) as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File([doc], "lamp.lumi.json", { type: "application/json" })] } });
    await waitFor(() => expect(api.connectCheck).toHaveBeenCalled());
    expect(api.connectCheck.mock.calls[0][0]).toMatchObject({ document: doc, propose: true });
    expect(await screen.findByText("1 of 2 connected by themselves")).toBeTruthy();
    // A file over the size a paste takes is refused with its name; nothing is asked of Home Assistant.
    api.connectCheck.mockClear();
    const big = new File(["x"], "huge.lumi.json");
    Object.defineProperty(big, "size", { value: 10 * 1024 * 1024 });
    fireEvent.change(input, { target: { files: [big] } });
    expect(await screen.findByText(/huge.lumi.json is too large/)).toBeTruthy();
  });

  it("a screen file no panel shows can be connected again from Change design; a store design cannot (HA-145)", async () => {
    const onConnect = vi.fn();
    const api: any = { listScreens: vi.fn(async () => [{ file: "night.lumi.json", origin: "file" }, { file: "shop.lumi.json", origin: "store" }]), subscribeThemes: vi.fn(async () => () => {}) };
    const ctx: any = { api, t: translator("en"), toast: vi.fn(), hass: { ...HASS, areas: {} }, boards: [] };
    render(<App.Provider value={ctx}><ChangeDesign panel={{ ...PANEL, file: null } as any} designs={[]} onClose={() => {}} onConnect={onConnect} /></App.Provider>);
    fireEvent.click(await screen.findByRole("button", { name: "Connect: night" }));
    expect(onConnect).toHaveBeenCalledWith("night.lumi.json");
    expect(screen.queryByRole("button", { name: "Connect: shop" })).toBeNull();
  });

  it("says how a device's number is fitted", () => {
    expect(fitText("light.x")).toBe("");
    expect(fitText({ entity_id: "climate.x", attribute: "temperature", unit: "°F" })).toBe("°F");
    expect(fitText({ control: "light.x.brightness", scale: [0, 255, 0, 100] })).toBe("0–255 → 0–100");
  });
});
