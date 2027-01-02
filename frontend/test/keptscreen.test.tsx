import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Panel } from "../src/api/types";
import { App } from "../src/context";
import { ChangeDesign, PanelRow } from "../src/home/PanelRow";
import { DisplaysApp } from "../src/App";
import { fakeHass, nativeApi } from "./fixtures";
import { translator } from "../src/i18n";
import { FALLBACK_BOARDS } from "../src/model/boards";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const PANEL: Panel = { panel_id: "p1", name: "Hall", status: "online", board: null, design_id: null, file: "blinds.lumi.json" };
const DESIGNS: any[] = [{ id: "d1", name: "Kitchen", pages: [{ tiles: [{ entity: "light.hall" }, { tile: "clock" }] }], panels: [] }];

function mount(panel: Panel, extra: Record<string, unknown> = {}, boards: unknown[] = []) {
  const api: any = {
    listScreens: vi.fn(async () => [{ file: "blinds.lumi.json", origin: "assistant" }, { file: "dial.lumi.json", origin: "store" }]),
    assignScreen: vi.fn(async () => [panel]),
    assign: vi.fn(async () => [panel]),
    unassign: vi.fn(async () => [panel]),
    subscribeThemes: vi.fn(async () => () => {}),
    ...extra,
  };
  const ctx: any = { api, t: translator("en"), toast: vi.fn(), boards, hass: { language: "en", states: { "light.hall": { attributes: { friendly_name: "Hall light" } } }, areas: { hall: { area_id: "hall", name: "Hall" } }, callWS: vi.fn(async () => ({})) } };
  const onClose = vi.fn();
  render(<App.Provider value={ctx}><ChangeDesign panel={panel} designs={DESIGNS} onClose={onClose} /><PanelRow p={panel} designs={DESIGNS} onChange={() => {}} /></App.Provider>);
  return { api, ctx, onClose };
}

const option = (name: RegExp) => screen.findByRole("option", { name });

describe("Change design offers the kept screens (HA-82)", () => {
  it("lists a screen kept from an assistant beside the designs, marks the one shown and names it on the row", async () => {
    mount(PANEL);
    expect((await option(/blinds.*Kept from your assistant/)).getAttribute("aria-selected")).toBe("true");
    expect((await option(/dial.*Installed from the store/)).getAttribute("aria-selected")).toBe("false");
    expect((await option(/Its room/)).getAttribute("aria-selected")).toBe("false");
    expect(screen.getByText("Shows blinds")).toBeTruthy();
  });

  it("puts it on the panel with one press, and says why when it can't", async () => {
    const { api, onClose } = mount({ ...PANEL, file: null });
    fireEvent.click(await option(/blinds/));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(api.assignScreen).toHaveBeenCalledWith("blinds.lumi.json", ["p1"], true);
    cleanup();
    const bad = mount({ ...PANEL, file: null }, { assignScreen: vi.fn(async () => { throw new Error("too large"); }) });
    fireEvent.click(await option(/blinds/));
    // The panel's reason stays in the dialog, which stays open (HA-121).
    expect((await screen.findByRole("alert")).textContent).toContain("Hall did not take it: too large");
    expect(bad.onClose).not.toHaveBeenCalled();
  });
});

describe("Change design says what each choice is (HA-121)", () => {
  it("names the room, and what a design holds", async () => {
    mount({ ...PANEL, file: null, area_id: "hall", device_id: "dev1" });
    expect(await option(/The devices of Hall/)).toBeTruthy();
    expect(await option(/Kitchen.*Shows: Hall light, Clock/)).toBeTruthy();
  });

  it("counts a design's pages as Home Assistant lays it out on that panel, as its picture shows them", async () => {
    vi.stubGlobal("IntersectionObserver", undefined); // its picture is in view
    const board = FALLBACK_BOARDS[0], compile = vi.fn(async () => ({ pages: 5, layout: [], findings: [], screen: null }));
    mount({ ...PANEL, file: null, board: board.id }, { compile }, [board]);
    expect(await option(/Kitchen.*5 pages: Hall light, Clock/)).toBeTruthy();
  });

  it("asks for a room where the panel has none, sets it on its device, then shows the room", async () => {
    const { api, ctx, onClose } = mount({ ...PANEL, file: null, area_id: null, device_id: "dev1" });
    expect(await screen.findByText(/Hall has no room yet/)).toBeTruthy();
    const show = screen.getByRole("button", { name: "Show" }) as HTMLButtonElement;
    expect(show.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Room"), { target: { value: "hall" } });
    fireEvent.click(show);
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(ctx.hass.callWS).toHaveBeenCalledWith({ type: "config/device_registry/update", device_id: "dev1", area_id: "hall" });
    expect(api.unassign).toHaveBeenCalledWith(["p1"], true);
  });

  it("a panel that stays silent: closes with a notice that it was sent but not confirmed", async () => {
    const { NoReport } = await import("../src/api/types");
    const { ctx, onClose } = mount({ ...PANEL, file: null }, { assign: vi.fn(async () => { throw new NoReport("timeout"); }) });
    fireEvent.click(await option(/Kitchen/));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(ctx.toast).toHaveBeenCalledWith(expect.stringContaining("has not confirmed"));
  });
});

describe("what a choice says, and what an answer means (HA-121)", () => {
  it("counts tiles past three and pages, and calls an empty design empty", async () => {
    const { contents } = await import("../src/home/PanelRow");
    const t = translator("en"), hass = { states: {} };
    const tiles = (n: number) => Array.from({ length: n }, (_, i) => ({ entity: `light.l${i}` }));
    expect(contents({ pages: [{ tiles: tiles(5) }] } as any, t, hass)).toBe("Shows: light.l0, light.l1, light.l2 and 2 more");
    expect(contents({ pages: [{ tiles: tiles(1) }, { tiles: [{ tile: "energy" }] }] } as any, t, hass)).toBe("2 pages: light.l0, Energy flow");
    expect(contents({ pages: [{ tiles: tiles(1) }] } as any, t, hass, 3)).toBe("3 pages: light.l0"); // on that panel
    expect(contents({ pages: [{ tiles: [{ tile: "lumilang", bindings: { level: "{{ state_attr('light.l0', 'brightness') }}" }, actions: { on: { entity: "light.l0" } } }] }] } as any, t, { states: { "light.l0": { attributes: { friendly_name: "Ceiling" } } } })).toBe("Shows: Ceiling");
    expect(contents({ pages: [{ tiles: [{ tile: "lumilang" }] }] } as any, t, hass)).toBe("Shows: Drawing");
    expect(contents({ pages: [{ tiles: [] }] } as any, t, hass)).toBe("Empty: no tiles yet");
  });

  it("an error or refusal throws its reason, a timeout is NoReport, no wait and a sleeper pass", async () => {
    const { settled, NoReport } = await import("../src/api/types");
    const panels: any[] = [PANEL];
    expect(settled(panels, { p1: null })).toBe(panels);
    expect(settled(panels, { p1: { t: "built" } })).toBe(panels);
    expect(settled(panels, { p1: { delivery: "pending" } })).toBe(panels);
    expect(() => settled(panels, { p1: { t: "refused", why: "too large" } })).toThrow("too large");
    expect(() => settled(panels, { p1: { t: "error", why: "no room" } })).toThrow("no room");
    expect(() => settled(panels, { p1: { t: "timeout", why: "no render report" } })).toThrow(NoReport);
  });

  it("waits for an answer only from a panel that is on", async () => {
    const { api } = mount({ ...PANEL, file: null, status: "offline" });
    fireEvent.click(await option(/Kitchen/));
    await waitFor(() => expect(api.assign).toHaveBeenCalledWith("d1", ["p1"], false));
  });
});

describe("a kept screen is listed under Displays (HA-82)", () => {
  it("has a card with its name, where it came from and the panel showing it", async () => {
    const api = Object.assign(nativeApi({ panels: [{ ...PANEL }] }), { listScreens: vi.fn(async () => [{ file: "blinds.lumi.json", origin: "assistant" as const }]) });
    render(<DisplaysApp hass={fakeHass()} api={api} narrow={false} path="" navigate={() => {}} />);
    const card = await screen.findByRole("button", { name: "Open blinds" });
    expect(card.textContent).toContain("Kept from your assistant");
    expect(card.textContent).toContain("Hall");
  });
});

describe("Keep confirms an assistant's screen (HA-147)", () => {
  it("is offered only while the screen is unconfirmed, and names the screen the person was shown", async () => {
    const keepScreen = vi.fn(async () => {});
    mount({ ...PANEL, file: null }, { keepScreen });
    expect(screen.queryByRole("button", { name: "Keep" })).toBeNull();
    cleanup();
    mount({ ...PANEL, file: null, unconfirmed: "abc" }, { keepScreen });
    expect(screen.getByText(/don't start your automations until you keep it/)).toBeTruthy();
    expect(keepScreen).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Keep" }));
    await waitFor(() => expect(keepScreen).toHaveBeenCalledWith("p1", "abc"));
  });
});

describe("what a panel row says it shows (HA-240)", () => {
  it("does not say a panel with no design and no room shows its room", () => {
    mount({ ...PANEL, file: null, screen: "room", area_id: null });
    expect(screen.getAllByText("Shows no design yet").length).toBeGreaterThan(0);
    expect(screen.queryByText("Shows its room")).toBeNull();
  });
  it("names the room where it has one", () => {
    mount({ ...PANEL, file: null, screen: "room", area_id: "hall" });
    expect(screen.getAllByText("Shows the devices of Hall").length).toBeGreaterThan(0);
  });
});
