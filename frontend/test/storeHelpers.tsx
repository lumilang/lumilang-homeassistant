import { render } from "@testing-library/preact";
import { vi } from "vitest";
import type { ComponentChildren } from "preact";
import { mockApi } from "../src/api/mock";
import type { Api } from "../src/api/types";
import { App } from "../src/context";
import { translator } from "../src/i18n";
import { FALLBACK_BOARDS } from "../src/model/boards";
import { fakeHass } from "./fixtures";

/** The test house with what a store design reads: a weather entity, temperature and humidity sensors. */
export function storeHass() {
  const hass = fakeHass();
  const add = (entity_id: string, state: string, attributes: Record<string, unknown>) => { hass.states[entity_id] = { entity_id, state, attributes }; };
  add("weather.home", "sunny", { friendly_name: "Home" });
  add("sensor.outdoor_temperature", "13.8", { friendly_name: "Outdoor temperature", unit_of_measurement: "°C", device_class: "temperature" });
  add("sensor.living_humidity", "52", { friendly_name: "Living room humidity", unit_of_measurement: "%", device_class: "humidity" });
  return hass;
}

export const KITCHEN = { panel_id: "p1", name: "Kitchen panel", area_id: "kitchen", status: "online", board: "dlc35010r", design_id: null } as any;

export function mountWith(node: ComponentChildren, opts: { account?: boolean; api?: Partial<Api>; entries?: any[]; panels?: any[]; shop?: Record<string, unknown> } = {}) {
  const hass = storeHass();
  const entries = opts.entries ?? [];
  const api: Api = { ...mockApi({ hass: () => hass, panels: opts.panels ?? [KITCHEN],
    shop: { account: opts.account, entries: () => entries, addEntry: (e) => entries.unshift(e), ...opts.shop } }), ...opts.api };
  if (opts.api?.account) api.account = opts.api.account;
  else if (opts.account !== false) api.account = async () => ({ entry_id: "a", name: "T", state: "signed_in", base: "https://store.example" });
  else api.account = async () => null;
  const ctx: any = { api, t: translator("en"), hass, boards: FALLBACK_BOARDS, navigate: vi.fn(), toast: vi.fn(), confirm: vi.fn(async () => true) };
  render(<App.Provider value={ctx}>{node}</App.Provider>);
  return { api, ctx, hass, entries };
}
