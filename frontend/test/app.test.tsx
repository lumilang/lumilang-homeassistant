import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import { mockApi } from "../src/api/mock";
import type { Api, Design, FoundPanel, Panel } from "../src/api/types";
import { fakeHass, nativeApi } from "./fixtures";
import { FALLBACK_BOARDS, glassOf as glassOfId } from "../src/model/boards";
import { gridFor, localCompile } from "../src/model/layout";
import { glassOf } from "../src/editor/PanelPreview";
import { writeDraft } from "../src/editor/Editor";
import { known, vouch } from "../src/editor/tryKnown";
import { App, leave } from "../src/context";
import { translator } from "../src/i18n";

function Harness({ api, hass, start = "" }: { api: Api; hass: any; start?: string }) {
  const [path, setPath] = useState(start);
  return <DisplaysApp hass={hass} api={api} narrow={false} path={path} navigate={(p) => setPath(p)} />;
}

const kitchen: Design = {
  id: "k1", name: "Kitchen", board: "dlc35010r", area_id: "kitchen", rev: 1,
  pages: [{ title: "Kitchen", tiles: [{ entity: "light.kitchen_ceiling" }, { entity: "switch.coffee" }] }], panels: [],
};
const panel: Panel = { panel_id: "p1", name: "Kitchen panel", status: "online", board: "dlc35010r", design_id: null };

const tiles = () => [...document.querySelectorAll(".glass .tile.hit")] as HTMLElement[];
/** The renderer has drawn `n` tiles (the editor draws none itself): they are hit targets where it put them. */
const drawn = async (n: number) => {
  await waitFor(() => expect(tiles()).toHaveLength(n), { timeout: 10000 });
  await act(async () => {}); // the canvas's own effects (its hit testing) have run for what is on the glass
};
const entities = (api: Api) => api.getDesign("k1").then((d) => d.pages[0].tiles.map((t) => t.entity));

beforeEach(() => {
  localStorage.clear(); // the warnings each design has shown (HA-13)
  // happy-dom lays nothing out: give the glass a real box so drags can land on it.
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    if ((this as HTMLElement).classList?.contains("glass")) return { left: 100, top: 100, right: 100 + 74 * 8, bottom: 100 + 49 * 8, width: 74 * 8, height: 49 * 8, x: 100, y: 100, toJSON() {} } as DOMRect;
    return { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0, x: 0, y: 0, toJSON() {} } as DOMRect;
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

/** The editor's glass turned one screen on or back, as Page Down / Page Up on it do (HA-60). */
/** An action of the editor's ⋮ menu (More actions): Compare panel models, the glass, Themes, Install. */
const menu = async (name: string) => {
  fireEvent.click(await screen.findByRole("button", { name: "More actions" }));
  fireEvent.click(await screen.findByRole("menuitem", { name }));
};
const turnGlass = (step: 1 | -1) => fireEvent.keyDown(document.querySelector("section.center")!, { key: step > 0 ? "PageDown" : "PageUp" });
/** The line under the glass saying which screen it shows. */
const pageAt = () => document.querySelector(".pg-at")?.textContent ?? null;

/** From the display step on: Next, then Skip the layout and the widgets (an empty display, opened in the editor). */
async function emptyDisplay() {
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  fireEvent.click(await screen.findByRole("button", { name: "Skip" }));
  fireEvent.click(await screen.findByRole("button", { name: "Finish" }));
}

describe("Displays home", () => {
  it("first run shows only the empty state, and Design a screen opens the board picker on the 3.5\"", async () => {
    render(<Harness api={mockApi()} hass={fakeHass()} />);
    expect(await screen.findByText("A screen for your wall")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Designs", level: 2 })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Add a design/ }));
    const picked = await screen.findByRole("radio", { checked: true });
    expect(picked.textContent).toContain("CrowPanel 3.5");
    // Largest glass first.
    const radios = screen.getAllByRole("radio").map((r) => r.getAttribute("data-board"));
    expect(radios[0]).toBe("esp32_8048s070c");
  });

  it("the first open makes one virtual display, once, and a panel showing it is on its card (HA-55)", async () => {
    const api = mockApi({ firstOpen: true, panels: [{ ...panel, panel_id: "p9", name: "Hall panel", design_id: null }] });
    render(<Harness api={api} hass={fakeHass()} />);
    expect(await screen.findByRole("button", { name: "Open Clock (sample)" })).toBeTruthy();
    expect(screen.queryByText("A screen for your wall")).toBeNull();
    // One list of displays: no Designs/Panels tabs; every panel is listed under Panels, the panels page one link away.
    expect(screen.queryByRole("navigation")).toBeNull();
    expect(screen.getByRole("heading", { name: "Panels" })).toBeTruthy();
    expect(screen.getByText("Hall panel")).toBeTruthy();
    cleanup();
    render(<Harness api={api} hass={fakeHass()} />);
    await screen.findByRole("button", { name: "Open Clock (sample)" });
    expect((await api.listDesigns()).length).toBe(1);
    await api.deleteDesign((await api.listDesigns())[0].id);
    cleanup();
    render(<Harness api={api} hass={fakeHass()} />);
    expect(await screen.findByRole("button", { name: "Add a design" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Open Clock (sample)" })).toBeNull();
    expect(await api.listDesigns()).toEqual([]);
  });

  it("a display name already taken is numbered as it is typed, and the display is made without an error (HA-56)", async () => {
    const api = mockApi({ designs: [{ ...kitchen, id: "k0", name: "Kitchen" }] });
    render(<Harness api={api} hass={fakeHass()} />);
    fireEvent.click(await screen.findByRole("button", { name: /Add a design/ }));
    fireEvent.change(screen.getByLabelText("Room"), { target: { value: "kitchen" } });
    expect((screen.getByLabelText("Name") as HTMLInputElement).placeholder).toBe("Kitchen 2");
    fireEvent.input(screen.getByLabelText("Name"), { target: { value: "kitchen" } });
    expect(screen.getByRole("status").textContent).toBe("Taken: will be saved as “kitchen 2”");
    await emptyDisplay();
    expect(((await screen.findByLabelText("Rename design")) as HTMLInputElement).value).toBe("kitchen 2");
    expect(document.body.textContent).not.toMatch(/already called|exists already|taken/i);
    expect((await api.listDesigns()).map((d) => d.name).sort()).toEqual(["Kitchen", "kitchen 2"]);
  });

  it("a panel's address in Displays opens its page, and every row leads there and to its device page (HA-153, HA-158)", async () => {
    const api = mockApi({ panels: [{ ...panel, device_id: "dev1" }, { ...panel, panel_id: "p2", name: "Hall panel", device_id: "dev2" }] });
    render(<Harness api={api} hass={fakeHass()} start="/panels/p2" />);
    expect(await screen.findByRole("heading", { name: "Hall panel" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Device settings" }).getAttribute("href")).toBe("/config/devices/device/dev2");
    cleanup();
    render(<Harness api={api} hass={fakeHass()} />);
    expect((await screen.findAllByRole("link", { name: "Device settings" })).length).toBe(2);
    fireEvent.click(screen.getByRole("button", { name: "Hall panel" }));
  });

  it("a panel's page writes the device's own entities, its name and room, and its look (HA-158)", async () => {
    const api = mockApi({ panels: [{ ...panel, panel_id: "p2", name: "Hall panel", device_id: "dev2" }] });
    const hass = fakeHass();
    hass.devices = { ...hass.devices, dev2: { id: "dev2", name: "Hall panel" } };
    hass.entities = { ...hass.entities, "number.hall_brightness": { entity_id: "number.hall_brightness", platform: "lumilang", device_id: "dev2", translation_key: "brightness" } } as typeof hass.entities;
    hass.states["number.hall_brightness"] = { entity_id: "number.hall_brightness", state: "40", attributes: { friendly_name: "Hall panel Brightness", min: 0, max: 100 } } as never;
    const sent: any[] = [];
    hass.callWS = (async (m: any) => void sent.push(m)) as typeof hass.callWS;
    render(<Harness api={api} hass={hass} start="/panels/p2" />);
    fireEvent.change(await screen.findByRole("slider", { name: "Brightness" }), { target: { value: "70" } });
    expect(hass.calls).toContainEqual(["number", "set_value", { entity_id: "number.hall_brightness", value: 70 }]);
    const place = screen.getByRole("region", { name: "Name and room" });
    fireEvent.input(within(place).getByLabelText("Name"), { target: { value: "Entrance" } });
    fireEvent.click(within(place).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent).toContainEqual({ type: "config/device_registry/update", device_id: "dev2", name_by_user: "Entrance", area_id: null }));
    const look = await screen.findByRole("region", { name: "Model and look" });
    fireEvent.change(within(look).getByLabelText("Panel model"), { target: { value: "square480" } });
    fireEvent.click(within(look).getByRole("button", { name: "Save" }));
    await waitFor(async () => expect((await api.panelLook!("p2")).model).toBe("square480"));
  });

  it("a panel's page keeps its wake sensors, takes its timers as typed, and offers neither to a panel that cannot (HA-131)", async () => {
    const api = mockApi({ panels: [{ ...panel, panel_id: "p2", name: "Hall panel", device_id: "dev2" }] });
    const hass = fakeHass();
    hass.entities = { ...hass.entities, "number.hall_off": { entity_id: "number.hall_off", platform: "lumilang", device_id: "dev2", translation_key: "off_after" } } as typeof hass.entities;
    hass.states["number.hall_off"] = { entity_id: "number.hall_off", state: "3", attributes: { friendly_name: "Off after", min: 0, max: 1440, mode: "box" } } as never;
    hass.states["binary_sensor.hall"] = { entity_id: "binary_sensor.hall", state: "off", attributes: { friendly_name: "Hall motion", device_class: "motion" } } as never;
    render(<Harness api={api} hass={hass} start="/panels/p2" />);
    fireEvent.change(await screen.findByRole("spinbutton", { name: "Off after" }), { target: { value: "10" } });
    expect(hass.calls).toContainEqual(["number", "set_value", { entity_id: "number.hall_off", value: 10 }]);
    const card = await screen.findByRole("region", { name: "Wake on presence" });
    fireEvent.click(within(card).getByLabelText("Hall motion"));
    fireEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(async () => expect((await api.panelWake!("p2")).sensors).toEqual(["binary_sensor.hall"]));
    cleanup();
    render(<Harness api={{ ...api, panelWake: async () => ({ supported: false, sensors: [], delay: 2 }) }} hass={hass} start="/panels/p2" />);
    await screen.findByRole("region", { name: "Model and look" });
    expect(screen.queryByRole("region", { name: "Wake on presence" })).toBeNull();
  });

  it("Settings keeps what every panel shares, each card on its own (HA-157)", async () => {
    const api = mockApi();
    const hass = fakeHass(), shown = render(<Harness api={api} hass={hass} />);
    fireEvent.click(await screen.findByRole("button", { name: "Settings" }));
    const store = await screen.findByRole("region", { name: "Read a store" });
    fireEvent.input(within(store).getByLabelText("Read a store"), { target: { value: "https://store.example" } });
    shown.rerender(<Harness api={api} hass={{ ...hass, states: { ...hass.states } }} />);   // HA sends a new hass at any change: what is typed stays
    fireEvent.click(within(store).getByRole("button", { name: "Save" }));
    await waitFor(async () => expect((await api.settings!()).store_url).toBe("https://store.example"));
    fireEvent.change(screen.getByLabelText("Also ask for…"), { target: { value: "switch.coffee" } });
    await waitFor(async () => expect((await api.settings!()).ask).toEqual(["switch.coffee"]));
  });

  it("Settings says how Assist gets LumiLang's tools while no assistant uses an agent that has them", async () => {
    const api = mockApi();
    const open = async () => {
      fireEvent.click(await screen.findByRole("button", { name: "Settings" }));
      return screen.findByRole("region", { name: "Design with Assist" });
    };
    const first = render(<Harness api={api} hass={fakeHass()} />);
    const section = await open();
    const note = within(section).getByRole("note");
    expect(note.textContent).toContain("Settings → Voice assistants → Add assistant");
    expect(note.textContent).toContain("Conversation agent");
    first.unmount();
    api.settings = async () => ({ ...(await mockApi().settings!()), assistants: ["Claude"] });   // an assistant already uses such an agent
    render(<Harness api={api} hass={fakeHass()} />);
    expect(within(await open()).queryByRole("note")).toBeNull();
  });

  it("I already have a panel opens the steps that add it", async () => {
    render(<Harness api={mockApi()} hass={fakeHass()} />);
    fireEvent.click(await screen.findByRole("button", { name: /I already have a panel/ }));
    expect(await screen.findByRole("dialog", { name: "Is LumiLang on the panel already?" })).toBeTruthy();
  });

  it("says in words that a tile's tap does nothing or its value never comes (HA-12)", async () => {
    const api = nativeApi({ designs: [kitchen] });
    const compile = api.compile;
    api.compile = async (d, b, o) => {
      const c = await compile(d, b, o);
      return { ...c, findings: [...c.findings, { severity: "warning", code: "dead_control", index: 1, page: 0, message: "t1.tap: nothing answers its verb" }] };
    };
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("button", { name: /1 issue/ }));
    expect(await screen.findByText("Tapping Coffee machine does nothing, because nothing answers it.")).toBeTruthy();
  });

  it("says what a broken binding uses in words, never the tile's internal key", async () => {
    const api = nativeApi({ designs: [kitchen] });
    const compile = api.compile;
    api.compile = async (d, b, o) => {
      const c = await compile(d, b, o);
      return { ...c, findings: [...c.findings,
        { severity: "warning", code: "binding_missing", index: 1, page: 0, binding: "tap", service: "light.blink", message: "tap: there is no action light.blink" },
        { severity: "warning", code: "binding_missing", index: 0, page: 0, binding: "t0.v", entity: "sensor.gone", message: "t0.v: sensor.gone does not exist" },
        { severity: "warning", code: "binding_missing", index: 0, page: 0, binding: "t2.v", entity: "sensor.hall", attribute: "pressure", message: "t2.v: sensor.hall has no attribute pressure" },
        { severity: "warning", code: "binding_override", index: 1, page: 0, binding: "t3.busy", message: "t3.busy: a template is not checked" }] };
    };
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("button", { name: /issues/ }));
    expect(await screen.findByText(/Coffee machine runs light\.blink, which Home Assistant does not have\./)).toBeTruthy();
    expect(screen.getByText(/uses sensor\.gone, which Home Assistant no longer has\./)).toBeTruthy();
    expect(screen.getByText(/reads pressure of sensor\.hall, which Home Assistant does not report\./)).toBeTruthy();
    expect(screen.getByText(/is wired by hand, so only part of it is checked\./)).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/\bt\d+\.(busy|v|tap)\b|is not checked|does not exist/);
  });

  it("the designs list counts a design's tiles that need a fix, and the editor says what each is (HA-11)", async () => {
    const pages = [{ title: "Kitchen", tiles: [{ entity: "light.kitchen_ceiling", size: "2x1" as const }, { entity: "climate.kitchen" }] }];
    const api = nativeApi({ designs: [{ ...kitchen, pages, broken: 2 }] });
    const compile = api.compile;
    api.compile = async (d, b, o) => {
      const c = await compile(d, b, o);
      return { ...c, findings: [...c.findings,
        { severity: "warning", code: "binding_mismatch", index: 0, page: 0, binding: "brightness", message: "light.kitchen_ceiling offers no brightness (number)" },
        { severity: "warning", code: "binding_mismatch", index: 1, page: 0, binding: "setpoint", message: "climate.kitchen offers no setpoint (number)" }] };
    };
    render(<Harness api={api} hass={fakeHass()} />);
    expect(await screen.findByText("2 tiles need a fix")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Open Kitchen/ }));
    fireEvent.click(await screen.findByRole("button", { name: /2 issues/ }));
    // In words, never "no longer" (it may never have) nor the check's own message: what it lacks, and what to do.
    expect(await screen.findByText("Ceiling doesn't offer brightness, so this tile can't show it. Make the tile smaller, or replace it.")).toBeTruthy();
    expect(screen.getByText("Kitchen heating doesn't offer a target temperature, so this tile can't show it. Replace it, or remove the tile.")).toBeTruthy();
  });

  it("starting a design opens its editor with the room's devices first", async () => {
    const api = mockApi();
    render(<Harness api={api} hass={fakeHass()} />);
    fireEvent.click(await screen.findByRole("button", { name: /Add a design/ }));
    fireEvent.change(screen.getByLabelText("Room"), { target: { value: "kitchen" } });
    await emptyDisplay();
    expect(await screen.findByLabelText("Rename design")).toBeTruthy();
    expect((screen.getByLabelText("Rename design") as HTMLInputElement).value).toBe("Kitchen");
    const first = document.querySelector(".grp") as HTMLElement;
    expect(first.textContent).toContain("Kitchen");
    expect(first.dataset.open).toBe("true");
  });

  it("speaks German", async () => {
    render(<Harness api={mockApi()} hass={fakeHass({ language: "de" })} />);
    expect(await screen.findByRole("button", { name: /Design hinzufügen/ })).toBeTruthy();
  });
});

describe("the editor", () => {
  beforeEach(() => {
    // The bundle's files are not fetched (test/fake-bundle stands in), and a canvas has no 2d context in happy-dom.
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({ createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }), putImageData() {} } as any);
  });

  it("draws the glass at 2x on any screen, and takes every figure from a 1x render of the same screen (HA-15)", async () => {
    const bundle = await import(/* @vite-ignore */ `file://${__dirname}/fake-bundle/panel.js`);
    bundle.started.length = 0;
    for (const k of Object.keys(bundle.trees)) delete bundle.trees[k];
    render(<Harness api={nativeApi({ designs: [kitchen] })} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    // The 1x renderer is shown first and measures; the 2x one takes the glass once it has drawn.
    await waitFor(() => expect((document.querySelector(".glass canvas.render") as HTMLCanvasElement).width).toBe(960)); // 480 panel px at 2x
    expect(bundle.started.filter((s: { id: string }) => s.id.startsWith("editor-"))).toEqual([{ id: "editor-measure", density: 1 }, { id: "editor-preview", density: 2 }]);
    expect(bundle.trees["editor-preview"]).toBeUndefined(); // no figure from the 2x render
    expect(bundle.trees["editor-measure"]).toBeGreaterThan(0);
    expect(bundle.colours["editor-preview"]).toBe("rgb565"); // the board's colour format, both renderers
    expect(bundle.colours["editor-measure"]).toBe("rgb565");
  });

  it("draws the glass in the board's colour format: the bundle's, else the board's (e-paper's for nm-epd-420)", () => {
    const epd = { ...FALLBACK_BOARDS[0], id: "nm-epd-420", w: 400, h: 300, dpi: 119, color: "bwr" };
    expect(glassOf({}, epd)).toEqual({ w: 400, h: 300, dpi: 119, shape: "rect", color: "bwr" });
    expect(glassOf({ display: { w: 400, h: 300, dpi: 119, shape: "rect", color: "mono" } }, epd).color).toBe("mono");
    expect(glassOf({ display: { w: 480, h: 320, dpi: 165, shape: "rect" } }, FALLBACK_BOARDS[1]).color).toBe("rgb565");
  });

  it("draws e-paper at whole device pixels, 1x, under a paper look the viewer can turn off and the browser remembers", async () => {
    const bundle = await import(/* @vite-ignore */ `file://${process.cwd()}/test/fake-bundle/panel.js`);
    bundle.started.length = 0;
    const epd = { ...FALLBACK_BOARDS[0], id: "nm-epd-420", name: "NM-EPD-420", w: 400, h: 300, dpi: 119, color: "bwr", kind: "epaper" as const, touch: false };
    const stage = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(1200);
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(900);
    const api = nativeApi({ designs: [{ ...kitchen, board: "nm-epd-420" }], boards: [...FALLBACK_BOARDS, epd] });
    api.previewBundle = async () => ({ url: `file://${process.cwd()}/test/fake-bundle/`, fw: "test", display: { w: 400, h: 300, dpi: 119, shape: "rect" } });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    const glass = () => document.querySelector(".glass") as HTMLElement;
    await waitFor(() => expect([glass()?.style.width, glass()?.style.height]).toEqual(["800px", "600px"])); // 2 px per panel pixel, not the millimetres' 2.5
    await waitFor(() => expect(bundle.colours["editor-measure"]).toBe("bwr")); // this board's renderer, the only one: at 1x
    expect(bundle.started.at(-1)).toEqual({ id: "editor-measure", density: 1 });
    expect((document.querySelector(".glass canvas.render") as HTMLCanvasElement).width).toBe(400); // the panel's own pixels, no 2x faces
    expect(document.querySelector(".glass .paper")).toBeTruthy();
    const toggle = screen.getByLabelText("Paper look") as HTMLInputElement;
    expect(toggle.checked).toBe(true);
    fireEvent.click(toggle);
    expect(document.querySelector(".glass .paper")).toBeNull();
    expect(localStorage.getItem("df-paper-look")).toBe("0");
    stage.mockRestore();
  });

  it("draws each Displays card with the panel's renderer, not an HTML copy of its tiles", async () => {
    const bundle = await import(/* @vite-ignore */ `file://${process.cwd()}/test/fake-bundle/panel.js`);
    bundle.started.length = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
    vi.stubGlobal("IntersectionObserver", class {
      constructor(private cb: (e: { isIntersecting: boolean; target: Element }[]) => void) {}
      observe(el: Element) { queueMicrotask(() => this.cb([{ isIntersecting: true, target: el }])); }
      disconnect() {}
    });
    render(<Harness api={nativeApi({ designs: [kitchen] })} hass={fakeHass()} />);
    const thumb = await waitFor(() => { const el = document.querySelector(".dthumb") as HTMLElement; expect(el).toBeTruthy(); return el; });
    await waitFor(() => expect(thumb.querySelector('.shotwrap[data-drawn="true"] canvas')).toBeTruthy(), { timeout: 5000 });
    expect(thumb.querySelector(".tile")).toBeNull();
    expect(bundle.started.some((s: { id: string }) => s.id === "setup-previews")).toBe(true);
    vi.unstubAllGlobals();
  });

  it("offers no paper look on a glass that is not paper", async () => {
    render(<Harness api={nativeApi({ designs: [kitchen] })} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    expect(document.querySelector(".papertoggle, .glass .paper")).toBeNull();
  });

  it("offers a tile only entities that fit it, unless it is wired by hand, and lists its bindings (HA-5)", async () => {
    const api = nativeApi({ designs: [kitchen] });
    const on = { type: "onoff", part: "on" }, dim = { type: "number", part: "brightness" };
    api.wiring = async () => ({
      inputs: { light: [{ name: "on", type: "onoff", part: null, size: null, domains: ["light"] }, { name: "brightness", type: "number", part: "brightness", size: "2x1", domains: ["light"] }] },
      items: { "light.kitchen_ceiling": { kind: "light", offers: [on, dim] }, "light.kitchen_counter": { kind: "light", offers: [on, dim] }, "light.living_floor": { kind: "light", offers: [on] },
        "switch.coffee": { kind: "toggle", offers: [on] }, "sensor.hallway_temp": { kind: "sensor", offers: [] } },
    });
    const compile = api.compile;
    api.compile = async (d, b, o) => ({ ...(await compile(d, b, o)), wiring: [{ index: 0, page: 0, binding: "on", type: "onoff", status: "ok", entity: "light.kitchen_ceiling" }] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    fireEvent.click(tiles().find((x) => x.getAttribute("aria-label")!.startsWith("Ceiling"))!);
    expect((await screen.findByText(/^On and off:/)).textContent).toBe("On and off: light.kitchen_ceiling");
    const offered = () => within(screen.getByRole("dialog", { name: "Add a device here" })).getAllByRole("option").map((o) => o.textContent ?? "");
    fireEvent.click(screen.getByRole("button", { name: "Change" }));
    await waitFor(() => expect(offered().length).toBeGreaterThan(0));
    expect(offered().every((o) => /Ceiling|Counter strip|Floor lamp/.test(o))).toBe(true);
    fireEvent.keyDown(screen.getByRole("dialog", { name: "Add a device here" }), { key: "Escape" });
    // Wired by hand: anything is offered.
    fireEvent.click(screen.getByLabelText(/Advanced: pick any entity/));
    fireEvent.click(screen.getByRole("button", { name: "Change" }));
    await waitFor(() => expect(offered().some((o) => o.includes("Coffee machine"))).toBe(true));
    fireEvent.click(screen.getAllByRole("option").find((o) => o.textContent!.includes("Coffee machine"))!);
    fireEvent.click(await screen.findByRole("button", { name: /^Save/ }));
    await waitFor(async () => expect((await api.getDesign("k1")).pages[0].tiles[0]).toMatchObject({ entity: "switch.coffee", override: true }));
  }, 15000);

  it("adds the same tile by click, Enter and the empty-cell picker", async () => {
    const api = nativeApi({ designs: [{ ...kitchen, pages: [{ title: "Kitchen", tiles: [] }] }] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    const row = await screen.findByRole("listitem", { name: /Coffee machine/ });
    fireEvent.click(row);
    await drawn(1);
    fireEvent.keyDown(screen.getByRole("listitem", { name: /Coffee machine/ }), { key: "Enter" });
    await drawn(2);
    fireEvent.click(screen.getAllByRole("button", { name: "Add a device here" })[0]);
    await waitFor(() => expect(document.querySelector(".pop")).toBeTruthy());
    const search = within(document.querySelector(".pop") as HTMLElement).getByRole("searchbox");
    fireEvent.input(search, { target: { value: "coffee" } });
    fireEvent.click(within(document.querySelector(".pop") as HTMLElement).getByText("Coffee machine"));
    fireEvent.click(screen.getByRole("button", { name: /Save/ }));
    await waitFor(async () => {
      const d = await api.getDesign("k1");
      // The one added from a "+" cell keeps that cell (HA-50): the first free one, under the first two.
      expect(d.pages.flatMap((p) => p.tiles)).toEqual([{ entity: "switch.coffee", size: "1x1" }, { entity: "switch.coffee", size: "1x1" }, { entity: "switch.coffee", size: "1x1", at: [0, 1] }]);
    });
  });

  it("sets the design's header, and places a selected tile in a free cell with Move here (HA-50)", async () => {
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    fireEvent.change(screen.getByLabelText("Header"), { target: { value: "title" } });
    fireEvent.click(tiles()[0]);
    await waitFor(() => expect(tiles()[0].getAttribute("aria-pressed")).toBe("true"));
    const cells = screen.getAllByRole("button", { name: "Add a device here" });
    fireEvent.click(cells.at(-1)!);
    fireEvent.click(await screen.findByRole("button", { name: /^Move .* here$/ }));
    fireEvent.click(screen.getByRole("button", { name: /Save/ }));
    await waitFor(async () => {
      const d = await api.getDesign("k1");
      expect(d.header).toBe("title");
      expect(d.pages[0].tiles[0].at).toEqual([1, 2]); // the 3.5"'s last free cell: the third row's right
    });
  });

  it("a palette search its filter hides shows every match and says so, never just nothing", async () => {
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await screen.findByRole("listitem", { name: /Kitchen heating/ });
    fireEvent.input(screen.getByRole("searchbox"), { target: { value: "Temperature" } }); // a sensor, under Controllable
    expect(await screen.findByRole("listitem", { name: /^Temperature,/ })).toBeTruthy();
    expect(screen.getByText(/Nothing under “Controllable” matches/)).toBeTruthy();
    fireEvent.input(screen.getByRole("searchbox"), { target: { value: "no such thing" } });
    expect(await screen.findByText(/Nothing matches “no such thing”/)).toBeTruthy();
  });

  it("drags a palette row onto the canvas at the insertion point", async () => {
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    const row = await screen.findByRole("listitem", { name: /Kitchen heating/ });
    await drawn(2);
    // Onto the left half of the first tile, where the renderer drew it (the glass is at 100, 100): before it.
    const [t0] = tiles();
    const x = 100 + parseFloat(t0.style.left) + parseFloat(t0.style.width) * 0.25, y = 100 + parseFloat(t0.style.top) + parseFloat(t0.style.height) / 2;
    await act(async () => {
      fireEvent.pointerDown(row, { pointerId: 1, button: 0, pointerType: "mouse", clientX: 10, clientY: 10 });
      fireEvent.pointerMove(window, { pointerId: 1, clientX: x, clientY: y });
      fireEvent.pointerUp(window, { pointerId: 1, clientX: x, clientY: y });
    });
    fireEvent.click(screen.getByRole("button", { name: /Save/ }));
    await waitFor(async () => expect(await entities(api)).toEqual(["climate.kitchen", "light.kitchen_ceiling", "switch.coffee"]));
  });

  it.each([["the tile beside it", 0, 1, 0.25], ["the tile before it", 1, 0, 0.75]])("a tile dropped on %s takes its place, on either half of it", async (_, from, onto, share) => {
    const api = nativeApi({ designs: [{ ...kitchen, layout: "flow" }] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    const was = await entities(api), at = (i: number, part: number) => {
      const t = tiles()[i].style;
      return { clientX: 100 + parseFloat(t.left) + parseFloat(t.width) * part, clientY: 100 + parseFloat(t.top) + parseFloat(t.height) / 2 };
    };
    const held = tiles()[from], [l, t, width, height] = (["left", "top", "width", "height"] as const).map((k) => parseFloat(held.style[k]));
    vi.spyOn(held, "getBoundingClientRect").mockReturnValue({ left: 100 + l, top: 100 + t, right: 100 + l + width, bottom: 100 + t + height, width, height, x: 100 + l, y: 100 + t, toJSON() {} } as DOMRect);
    const to = at(onto, share);
    await act(async () => {
      fireEvent.pointerDown(tiles()[from], { pointerId: 1, button: 0, pointerType: "mouse", ...at(from, share) });
      fireEvent.pointerMove(window, { pointerId: 1, clientX: 400, clientY: 400 }); // the glass is tiny here: far enough to be a drag
    });
    await act(async () => { fireEvent.pointerMove(window, { pointerId: 1, ...to }); });
    await act(async () => { fireEvent.pointerUp(window, { pointerId: 1, ...to }); });
    fireEvent.click(screen.getByRole("button", { name: /Save/ }));
    await waitFor(async () => expect(await entities(api)).toEqual([...was].reverse()));
  });

  it("an edit that another takes back leaves the save bar where it is, so a click meant for it lands on nothing else", async () => {
    const sized = { ...kitchen, pages: [{ title: "K", tiles: [{ entity: "light.kitchen_ceiling", size: "2x1" as const }] }] };
    render(<Harness api={nativeApi({ designs: [sized] })} hass={fakeHass()} start="/design/k1" />);
    await drawn(1);
    fireEvent.click(tiles()[0]);
    const sizes = () => screen.getAllByRole("button").filter((x) => /^[12]×[12]/.test(x.textContent ?? "") && x.hasAttribute("aria-pressed"));
    const was = sizes().find((x) => x.getAttribute("aria-pressed") === "true")!, other = sizes().find((x) => x !== was)!;
    fireEvent.click(other);
    await screen.findByRole("button", { name: /^Save/ });
    fireEvent.click(was);
    await waitFor(() => expect(document.querySelector(".savebar")?.textContent).toContain("No unsaved changes"));
    expect((screen.getByRole("button", { name: /^Save/ }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("a tile held over the glass says which page it lands on, and the glass stays as it was (HA-61)", async () => {
    const bundle = `file://${__dirname}/fake-bundle/`;
    const { sent } = await import(/* @vite-ignore */ `${bundle}panel.js`);
    const { D } = await import("../src/compile/data");
    const api: Api = { ...mockApi({ designs: [kitchen] }), kind: "ws", compile: vi.fn(() => new Promise<never>(() => {})), previewBundle: async () => ({ url: bundle, fw: "test", display: { w: 480, h: 320, dpi: 165, shape: "rect" } }),
      compiler: async () => ({ texts: D.tiles.TEXTS, translations: {}, temp_unit: "°C", library: null, themes: { themes: {}, default: null, default_dark: null } }) };
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    const docs = () => sent.filter(([l]: [string]) => l === "lumilang/doc").length;
    const before = docs();
    const [t0] = tiles();
    const x = 100 + parseFloat(t0.style.left) + parseFloat(t0.style.width) * 0.25, y = 100 + parseFloat(t0.style.top) + parseFloat(t0.style.height) / 2;
    await act(async () => {
      fireEvent.pointerDown(tiles()[1], { pointerId: 1, button: 0, pointerType: "mouse", clientX: 10, clientY: 10 });
      fireEvent.pointerMove(window, { pointerId: 1, clientX: x, clientY: y });
    });
    expect(document.querySelector(".drop-note")?.textContent).toBe("Goes on page 1");
    // Shaken a few pixels, the note stays; the glass is sent nothing while the tile is held.
    await act(async () => { for (const dx of [2, -2, 3, -3]) fireEvent.pointerMove(window, { pointerId: 1, clientX: x + dx, clientY: y }); });
    expect(document.querySelector(".drop-note")?.textContent).toBe("Goes on page 1");
    expect(docs()).toBe(before);
    await act(async () => { fireEvent.pointerUp(window, { pointerId: 1, clientX: x, clientY: y }); });
    expect(document.querySelector(".drop-note")).toBeNull();
  }, 20000);

  for (const [pointerType, browser] of [["mouse", true], ["touch", true], ["mouse", false]] as const) it(`draws the design at the size a held grip is at, whole, and letting go changes no tile of it (${pointerType}, ${browser ? "the browser's compile" : "the integration's"})`, async () => {
    const bundle = `file://${__dirname}/fake-bundle/`;
    const { sent } = await import(/* @vite-ignore */ `${bundle}panel.js`);
    const { D } = await import("../src/compile/data");
    const { compileDesign } = await import("../src/compile/index");
    const info: any = { texts: D.tiles.TEXTS, translations: {}, temp_unit: "°C", library: null, themes: { themes: {}, default: null, default_dark: null } };
    const hass = fakeHass(), base = mockApi({ designs: [kitchen] });
    const compile = vi.fn(async (d: any, id: any, opts: any = {}) => compileDesign(d, (await base.listBoards()).find((b) => b.id === id)!, info, hass, opts.page ?? 0, opts.glass).compiled);
    const api: Api = { ...base, kind: "ws", compile: compile as any, compiler: browser ? async () => info : undefined, previewBundle: async () => ({ url: bundle, fw: "test", display: { w: 480, h: 320, dpi: 165, shape: "rect" } }) };
    render(<Harness api={api} hass={hass} start="/design/k1" />);
    await drawn(2);
    fireEvent.click(tiles()[0]);
    await waitFor(() => expect(document.querySelector(".tile.sel .handle")).toBeTruthy());
    // What the renderer is sent: the compiled screen, and the marks laid over it.
    const base0 = () => JSON.parse(sent.filter(([l]: [string]) => l === "lumilang/doc").at(-1)[1]).root.children[0];
    const still = () => act(async () => { await new Promise((r) => setTimeout(r, 120)); });
    await still();
    const before = base0(), w = parseFloat(tiles()[0].style.width);
    const to = (x: number, y: number) => act(async () => { fireEvent.pointerMove(window, { pointerId: 3, pointerType, clientX: x, clientY: y }); });
    const hold = () => act(async () => { fireEvent.pointerDown(document.querySelector(".tile.sel .handle")!, { pointerId: 3, button: 0, pointerType, clientX: 300, clientY: 300 }); });
    await hold();
    await to(300 + w, 300);
    await still();
    const wide = base0();
    expect(wide).not.toEqual(before);
    expect(JSON.stringify(wide)).toContain("Ceiling"); // its tiles as they are, not boxes
    expect(JSON.stringify(wide)).toContain("Coffee");
    expect(document.querySelector(".size-note")?.textContent).toContain("2×1");
    // Back and forth: a size worked out once is not worked out again.
    const asked = compile.mock.calls.length;
    await to(300, 300); await still();
    expect(base0()).toEqual(before);
    await to(300 + w, 300); await still();
    expect(compile.mock.calls.length).toBe(asked);
    const from = sent.length;
    await act(async () => { fireEvent.pointerUp(window, { pointerId: 3, pointerType, clientX: 300 + w, clientY: 300 }); });
    await still();
    const docs = sent.slice(from).filter(([l]: [string]) => l === "lumilang/doc").map(([, x]: [string, string]) => JSON.parse(x).root.children[0]);
    expect(docs.length).toBeGreaterThan(0);
    for (const d of docs) expect(d).toEqual(wide); // no other picture between the drag's last and the edit's
    expect(document.querySelector(".size-note")).toBeNull();
    // Escape puts the screen back as it was.
    await hold();
    await to(300 - w, 300);
    await still();
    expect(base0()).not.toEqual(wide);
    await act(async () => { fireEvent.keyDown(window, { key: "Escape" }); });
    await still();
    expect(base0()).toEqual(wide);
  }, 20000);

  it("a grip held while the integration's answer comes, or an edit is undone, never brings the older screen back", async () => {
    const bundle = `file://${__dirname}/fake-bundle/`;
    const { sent } = await import(/* @vite-ignore */ `${bundle}panel.js`);
    const { D } = await import("../src/compile/data");
    const { compileDesign } = await import("../src/compile/index");
    const info: any = { texts: D.tiles.TEXTS, translations: {}, temp_unit: "°C", library: null, themes: { themes: {}, default: null, default_dark: null } };
    const hass = fakeHass(), base = mockApi({ designs: [kitchen] });
    let hold: Promise<void> | null = null;
    const api: Api = { ...base, kind: "ws", previewBundle: async () => ({ url: bundle, fw: "test", display: { w: 480, h: 320, dpi: 165, shape: "rect" } }), compiler: undefined,
      compile: (async (d: any, id: any, opts: any = {}) => { await hold; return compileDesign(d, (await base.listBoards()).find((b) => b.id === id)!, info, hass, opts.page ?? 0, opts.glass).compiled; }) as any };
    render(<Harness api={api} hass={hass} start="/design/k1" />);
    await drawn(2);
    fireEvent.click(tiles()[0]);
    await waitFor(() => expect(document.querySelector(".tile.sel .handle")).toBeTruthy());
    const glass = () => JSON.stringify(JSON.parse(sent.filter(([l]: [string]) => l === "lumilang/doc").at(-1)[1]).root.children[0]);
    const still = () => act(async () => { await new Promise((r) => setTimeout(r, 120)); });
    const grip = (type: "pointerDown" | "pointerUp") => act(async () => { fireEvent[type](type === "pointerDown" ? document.querySelector(".tile.sel .handle")! : window, { pointerId: 3, button: 0, pointerType: "mouse", clientX: 300, clientY: 300 }); });
    await still();
    const narrow = glass();
    let answer!: () => void;
    hold = new Promise((ok) => (answer = ok));
    fireEvent.keyDown(tiles()[0], { key: "ArrowRight", shiftKey: true });
    await still();
    await grip("pointerDown");
    await act(async () => { answer(); });
    await still();
    const wide = glass();
    expect(wide).not.toBe(narrow);
    await grip("pointerUp");
    await still();
    expect(glass()).toBe(wide);
    await grip("pointerDown");
    fireEvent.click(screen.getByTitle("Undo (Ctrl+Z)"));
    await still();
    await grip("pointerUp");
    await still();
    expect(glass()).toBe(narrow);
  }, 20000);

  it("moves a wide tile of a document at every step, past the small ones that fill its line", async () => {
    const tiles_ = [{ entity: "light.kitchen_ceiling", size: "2x1" }, { entity: "switch.coffee" }, { entity: "sensor.hallway_temp" }, { entity: "light.living_floor", size: "2x1" }];
    const api = nativeApi({ designs: [{ ...kitchen, layout: "flow", pages: [{ title: "K", tiles: tiles_ }] } as any] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(4);
    const lamp = () => tiles().findIndex((t) => t.getAttribute("aria-label")!.includes("Ceiling"));
    fireEvent.click(tiles()[0]);
    for (const place of [2, 3]) {
      fireEvent.click(await screen.findByRole("button", { name: "Move later" }));
      await waitFor(() => expect(lamp()).toBe(place));
    }
  });

  it("moves, resizes, removes and undoes from the keyboard alone", async () => {
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    // One Tab stop on the canvas; arrows walk it without moving anything.
    expect(tiles().map((t) => t.tabIndex)).toEqual([0, -1]);
    fireEvent.keyDown(tiles()[0], { key: "ArrowRight" });
    await waitFor(() => expect(tiles().map((t) => t.tabIndex)).toEqual([-1, 0]));
    fireEvent.keyDown(tiles()[1], { key: "ArrowLeft" });
    await waitFor(() => expect(tiles()[0].tabIndex).toBe(0));
    // Enter picks the tile up; then arrows move it a cell, onto free cells only (HA-50).
    fireEvent.keyDown(tiles()[0], { key: "Enter" });
    await waitFor(() => expect(tiles()[0].classList.contains("sel")).toBe(true));
    fireEvent.keyDown(tiles()[0], { key: "ArrowRight" }); // Coffee holds that cell, the same size: they trade
    await waitFor(() => expect(tiles()[0].getAttribute("aria-label")).toContain("Coffee"));
    const named = (n: string) => tiles().find((t) => t.getAttribute("aria-label")!.includes(n))!;
    // Escape puts it down; pick up Coffee instead and widen it (a switch stays one row tall).
    fireEvent.keyDown(named("Ceiling"), { key: "Escape" });
    await waitFor(() => expect(document.querySelector(".tile.sel")).toBeNull());
    fireEvent.keyDown(named("Coffee"), { key: "Enter" });
    await waitFor(() => expect(named("Coffee").classList.contains("sel")).toBe(true));
    fireEvent.keyDown(named("Coffee"), { key: "ArrowRight", shiftKey: true });
    await waitFor(() => expect(named("Coffee").getAttribute("aria-label")).toContain("2×1"));
    fireEvent.keyDown(named("Coffee"), { key: "Delete" });
    await drawn(1);
    fireEvent.click(screen.getByTitle("Undo (Ctrl+Z)"));
    await drawn(2);
    fireEvent.click(screen.getByTitle("Undo (Ctrl+Z)"));
    fireEvent.click(screen.getByTitle("Undo (Ctrl+Z)"));
    // Back to the saved design: nothing to save.
    await waitFor(() => expect(screen.queryByRole("button", { name: /Save/ })).toBeNull());
  });

  it("Page Down sends the picked-up tile to the next page", async () => {
    const api = nativeApi({ designs: [{ ...kitchen, pages: [...kitchen.pages, { title: "More", tiles: [] }] }] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    fireEvent.keyDown(tiles()[0], { key: "Enter" });
    await waitFor(() => expect(tiles()[0].classList.contains("sel")).toBe(true));
    fireEvent.keyDown(tiles()[0], { key: "PageDown" });
    fireEvent.click(await screen.findByRole("button", { name: /Save/ }));
    await waitFor(async () => expect((await api.getDesign("k1")).pages.map((p) => p.tiles.map((t) => t.entity))).toEqual([["switch.coffee"], ["light.kitchen_ceiling"]]));
  });

  it("selects on a click, not when a drag ends on another tile", async () => {
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    // Pressing alone selects nothing.
    fireEvent.pointerDown(tiles()[1], { pointerId: 2, button: 0, pointerType: "mouse", clientX: 50, clientY: 50 });
    expect(document.querySelector(".tile.sel")).toBeNull();
    // A drag, then the click the browser sends where it ended: ignored.
    await act(async () => {
      fireEvent.pointerMove(window, { pointerId: 2, clientX: 4000, clientY: 4000 });
      fireEvent.pointerUp(window, { pointerId: 2, clientX: 4000, clientY: 4000 });
    });
    fireEvent.click(tiles()[0]);
    expect(document.querySelector(".tile.sel")).toBeNull();
    // A plain click selects.
    await new Promise((r) => setTimeout(r, 5));
    fireEvent.click(tiles()[0]);
    await waitFor(() => expect(document.querySelector(".tile.sel")).toBeTruthy());
  });

  it("Show on panels words each panel's status and says when ticking one takes it from another display", async () => {
    const hall: Design = { ...kitchen, id: "h1", name: "Hall", panels: ["p2"] };
    const api = nativeApi({
      designs: [kitchen, hall],
      panels: [panel, { ...panel, panel_id: "p2", name: "Hall panel", status: "attention", design_id: "h1" }],
    });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    expect(await screen.findByText("Online")).toBeTruthy(); // was "Offline" for every status but online
    expect(screen.getByText("Needs attention: see Settings → Repairs · Shows another design now; ticking moves it here")).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox", { name: /Hall panel/ }));
    expect(await screen.findByText("Hall panel now shows this design instead of the one it showed.")).toBeTruthy();
    await waitFor(async () => expect((await api.getDesign("k1")).panels).toEqual(["p2"]));
  });

  it("compiles on the glass the design's panel announces, not the catalogue's, as that panel does", async () => {
    const api = nativeApi({ designs: [kitchen], panels: [{ ...panel, design_id: "k1", display: { w: 480, h: 320, dpi: 168, shape: "rect" } }] });
    const compile = vi.spyOn(api, "compile");
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await waitFor(() => expect(compile).toHaveBeenCalled());
    const boards = compile.mock.calls.map(([, b]) => glassOfId(String(b)));
    expect(boards.every((g) => g?.dpi === 168 && g.w === 480 && g.h === 320)).toBe(true); // the catalogue says 165
  });

  it("says a size in a one-column layout is drawn one column wide, never that the tile's own size is too wide", async () => {
    const api = nativeApi({ designs: [{ ...kitchen, layout: "list", pages: [{ title: "K", tiles: [{ entity: "light.kitchen_ceiling", size: "2x1" }] }] }] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(1);
    fireEvent.click(tiles()[0]);
    expect((await screen.findAllByText("Drawn one column wide here")).length).toBeGreaterThan(0);
    expect(screen.queryByText("Too wide for this panel")).toBeNull();
  });

  it("Show on panels names the repair that makes a panel need attention", async () => {
    const api = nativeApi({
      designs: [kitchen],
      panels: [{ ...panel, panel_id: "p2", name: "Hall panel", status: "attention", attention: [{ issue_id: "theme_walked_p2", key: "theme_walked", placeholders: {} }] }],
    });
    const title = "Theme colours were moved for contrast";
    const hass = { ...fakeHass(), loadBackendTranslation: async () => (key: string) => (key === "component.lumilang.issues.theme_walked.title" ? title : "") };
    render(<Harness api={api} hass={hass} start="/design/k1" />);
    expect(await screen.findByText(`Needs attention: ${title}`)).toBeTruthy();
  });

  it("a widget tile offers no device actions, and removing the last clock says the time at the top is the header (HA-132, HA-143)", async () => {
    const clocked: Design = { ...kitchen, pages: [{ title: "Kitchen", tiles: [{ tile: "clock" }, { entity: "light.kitchen_ceiling" }] }] };
    const api = nativeApi({ designs: [clocked] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    // The header setting stands beside the layout, not under More.
    expect((document.querySelector("#df-d-header") as HTMLSelectElement).closest("details")).toBeNull();
    const clock = () => tiles().find((x) => x.dataset.index === "0")!;
    fireEvent.click(clock());
    await waitFor(() => expect(document.querySelector("#df-tap")).toBeTruthy());
    const opts = (id: string) => [...document.querySelectorAll(`${id} option`)].map((o) => (o as HTMLOptionElement).value);
    expect(opts("#df-tap")).toEqual(["none", "page"]);
    expect(opts("#df-hold")).toEqual(["none", "page"]);
    expect(screen.queryByRole("button", { name: "Change" })).toBeNull();
    expect(screen.queryByText(/Advanced/)).toBeNull();
    fireEvent.keyDown(clock(), { key: "Delete" });
    await drawn(1);
    await screen.findByRole("button", { name: "Hide the time" });
    expect(screen.getByText(/The time at the top is the screen's header/)).toBeTruthy();
    fireEvent.click(screen.getAllByRole("button", { name: "Undo" })[0]);
    await drawn(2);
    expect(screen.queryByRole("button", { name: "Hide the time" })).toBeNull(); // the clock is back: no note
    fireEvent.click(clock());
    await waitFor(() => expect(document.querySelector("#df-tap")).toBeTruthy());
    fireEvent.keyDown(clock(), { key: "Delete" });
    await drawn(1);
    fireEvent.click(await screen.findByRole("button", { name: "Hide the time" }));
    await waitFor(() => expect((document.querySelector("#df-d-header") as HTMLSelectElement).value).toBe("none"));
  });

  it("the + picker offers the widgets above the devices (HA-132)", async () => {
    const { Picker } = await import("../src/editor/Picker");
    const onPick = vi.fn();
    const ctx: any = { t: translator("en"), hass: fakeHass() };
    render(<App.Provider value={ctx}><Picker anchor={new DOMRect(0, 0, 10, 10)} widgets onPick={onPick} onClose={() => {}} /></App.Provider>);
    fireEvent.click(screen.getByText("Clock"));
    expect(onPick).toHaveBeenCalledWith("tile:clock");
  });

  it("a selected tile has a remove control on its corner, undone like the Delete key (HA-122)", async () => {
    const { HitTile, REMOVE_MIN, REMOVE_CLEAR_H } = await import("../src/editor/HitTile");
    const noop = () => {};
    const tile = (w: number, onRemove: () => void, h = w) => (
      <HitTile index={0} box={{ x: 0, y: 0, w, h }} s={1} radius={0} label="Hall" selected tabbable clipped={false}
        onPointerDown={noop} onClick={noop} onKeyDown={noop} onHandleDown={noop} onHover={noop} onRemove={onRemove} removeLabel="Remove Hall" />
    ) as any;
    // A small key (a bedside one) has none: a finger's tap in its middle would be moved onto the control.
    const small = render(tile(REMOVE_MIN - 1, noop));
    expect(small.container.querySelector(".tile-x")).toBeNull();
    small.unmount();
    // A wide tile too low for both 44 px areas has none either: it would cover the resize grip on the bottom right.
    const low = render(tile(REMOVE_MIN, noop, REMOVE_CLEAR_H - 1));
    expect(low.container.querySelector(".tile-x")).toBeNull();
    expect(low.container.querySelector(".handle")).toBeTruthy();
    low.unmount();
    const removed = vi.fn();
    const big = render(tile(REMOVE_MIN, removed, 100)); // a wide, low grid tile keeps it
    const x = big.container.querySelector(".tile-x") as HTMLButtonElement;
    expect(x.getAttribute("aria-label")).toBe("Remove Hall");
    fireEvent.click(x);
    expect(removed).toHaveBeenCalledTimes(1);
    big.unmount();
    // In the editor, removing goes through the same path as Delete: one tile gone, Ctrl+Z brings it back.
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    fireEvent.click(tiles()[0]);
    await waitFor(() => expect(tiles()[0].classList.contains("sel")).toBe(true));
    fireEvent.keyDown(tiles()[0], { key: "Delete" });
    await drawn(1);
    fireEvent.keyDown(document.body, { key: "z", ctrlKey: true });
    await drawn(2);
  });

  it("with the bedside layout, says the big clock is the layout's and names the way out (HA-122)", async () => {
    render(<Harness api={nativeApi({ designs: [{ ...kitchen, layout: "bedside" }] })} hass={fakeHass()} start="/design/k1" />);
    expect(await screen.findByText(/The big clock belongs to this layout/)).toBeTruthy();
  });

  it("Ctrl+Z and Ctrl+Shift+Z work with nothing focused, as after a click on a bare part of the page", async () => {
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    fireEvent.keyDown(tiles()[0], { key: "Enter" });
    await waitFor(() => expect(tiles()[0].classList.contains("sel")).toBe(true));
    fireEvent.keyDown(tiles()[0], { key: "Delete" });
    await drawn(1);
    (document.activeElement as HTMLElement | null)?.blur();
    fireEvent.keyDown(document.body, { key: "z", ctrlKey: true });
    await drawn(2);
    await waitFor(() => expect(screen.queryByRole("button", { name: /Save/ })).toBeNull());
    fireEvent.keyDown(document.body, { key: "Z", ctrlKey: true, shiftKey: true });
    await drawn(1);
  });

  it("an undo after a save doesn't turn the next save into a conflict", async () => {
    const api = nativeApi({ designs: [kitchen], panels: [panel] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("listitem", { name: /Counter strip/ }));
    fireEvent.click(screen.getByRole("button", { name: /Save/ }));
    await waitFor(() => expect(document.querySelector(".savebar .msg")!.textContent).toContain("Saved"));
    fireEvent.click(screen.getByTitle("Undo (Ctrl+Z)"));
    fireEvent.click(await screen.findByRole("button", { name: /Save/ }));
    await waitFor(async () => expect((await api.getDesign("k1")).rev).toBe(3));
    expect(screen.queryByText("Changed in another window")).toBeNull();
    expect(await entities(api)).toEqual(["light.kitchen_ceiling", "switch.coffee"]);
  });

  it("renames a display as it is typed, and saves the new name", async () => {
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    const name = (await screen.findByLabelText("Rename design")) as HTMLInputElement;
    fireEvent.input(name, { target: { value: "Kitchen counter" } });
    expect(name.value).toBe("Kitchen counter"); // the typed text stays while it is typed
    fireEvent.change(name, { target: { value: "Kitchen counter" } });
    fireEvent.click(await screen.findByRole("button", { name: /Save/ }));
    await waitFor(async () => expect((await api.getDesign("k1")).name).toBe("Kitchen counter"));
  });

  it("adds a page from the button beside the screen count, and turns to it", async () => {
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Add page" }));
    await waitFor(() => expect(document.querySelector("section.center")!.getAttribute("data-page")).toBe(String(kitchen.pages.length)));
    expect(screen.getByRole("button", { name: "Previous screen" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Save/ }));
    await waitFor(async () => expect((await api.getDesign("k1")).pages).toHaveLength(kitchen.pages.length + 1));
  });

  it("offers the way to the page a selected page key opens, and going there is no edit", async () => {
    const two = { ...kitchen, pages: [{ title: "One", tiles: [{ tile: "page", page: 2 }] }, { title: "Two", tiles: [{ tile: "page", page: 1 }] }] } as typeof kitchen;
    render(<Harness api={nativeApi({ designs: [two] })} hass={fakeHass()} start="/design/k1" />);
    const shown = () => document.querySelector("section.center")!.getAttribute("data-page");
    await waitFor(() => expect(document.querySelector(".glass .tile.hit")).toBeTruthy());
    expect(screen.queryByRole("button", { name: /^Go to page/ })).toBeNull(); // nothing is selected
    fireEvent.click(document.querySelector(".glass .tile.hit")!);
    fireEvent.click(await screen.findByRole("button", { name: "Go to page 2" }));
    await waitFor(() => expect(shown()).toBe("1"));
    expect((screen.getByRole("button", { name: /Undo/ }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByRole("button", { name: /^Save/ })).toBeNull();
  });

  it("a conflict asks: keep mine overwrites, take theirs loads the other version", async () => {
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("listitem", { name: /Counter strip/ }));
    // Another window saves first.
    await api.updateDesign("k1", 1, { ...kitchen, name: "Kitchen (other)" });
    fireEvent.click(screen.getByRole("button", { name: /Save/ }));
    expect(await screen.findByText("Changed in another window")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Take theirs" }));
    await waitFor(() => expect((screen.getByLabelText("Rename design") as HTMLInputElement).value).toBe("Kitchen (other)"));
    expect(screen.queryByRole("button", { name: /Save/ })).toBeNull();
    // Again, keeping mine.
    fireEvent.click(screen.getByRole("listitem", { name: /Counter strip/ }));
    await api.updateDesign("k1", 2, { ...kitchen, name: "Kitchen (third)" });
    fireEvent.click(screen.getByRole("button", { name: /Save/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Keep mine" }));
    await waitFor(async () => expect(await entities(api)).toEqual(["light.kitchen_ceiling", "switch.coffee", "light.kitchen_counter"]));
  });

  it("the toast's undo puts back that removal, even after another edit", async () => {
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    fireEvent.click(tiles()[0]);
    fireEvent.click(await screen.findByRole("button", { name: "Remove tile" }));
    await waitFor(() => expect(document.querySelector(".toast")).toBeTruthy());
    const undoRemoval = within(document.querySelector(".toast") as HTMLElement).getByRole("button", { name: "Undo" });
    fireEvent.click(screen.getByRole("listitem", { name: /Counter strip/ }));
    fireEvent.click(undoRemoval);
    fireEvent.click(screen.getByRole("button", { name: /Save/ }));
    await waitFor(async () => expect(await entities(api)).toEqual(["light.kitchen_ceiling", "switch.coffee", "light.kitchen_counter"]));
  });

  it("an edit made while saving stays unsaved", async () => {
    const api = nativeApi({ designs: [kitchen], delay: 60 });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("listitem", { name: /Counter strip/ }));
    fireEvent.click(screen.getByRole("button", { name: /Save/ }));
    fireEvent.click(screen.getByRole("listitem", { name: /Coffee machine/ }));
    await waitFor(async () => expect((await api.getDesign("k1")).rev).toBe(2));
    await drawn(4);
    expect(await screen.findByRole("button", { name: /Save/ })).toBeTruthy();
  });

  it("a compile that fails says why, and draws nothing of its own", async () => {
    const base = nativeApi({ designs: [kitchen] });
    const api = { ...base, compile: async () => ({ ok: false, pages: 0, layout: [], findings: [{ severity: "error" as const, code: "compile", message: "boom" }] }) };
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("button", { name: /issue/ }));
    expect(await screen.findByText("This screen doesn't compile: boom")).toBeTruthy();
    expect(tiles()).toHaveLength(0);
  });

  it("names the BundleError when the renderer can't be had, and draws no widgets of its own", async () => {
    const base = mockApi({ designs: [kitchen] });
    const api = { ...base, kind: "ws" as const, previewBundle: async () => { throw new Error("virtual panel 0.1.2 is not published"); } };
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("virtual panel 0.1.2 is not published");
    expect(document.querySelector("canvas.render")).toBeTruthy();
    expect(document.querySelector(".glass .tile .hd")).toBeNull();
  });

  it("Edit layout draws on the panel's renderer, sent the compiled screen, with tiles as hit targets where it drew them", async () => {
    const bundle = `file://${__dirname}/fake-bundle/`;
    const { sent } = await import(/* @vite-ignore */ `${bundle}panel.js`);
    const at = (i: number, col: number) => ({ index: i, page: 0, page_index: i, col, row: 0, span: 1, rows: 1, size: "1x1" as const, shown_size: "1x1" as const });
    const screenOf = { document: { lumilang: 1, id: "ha_kitchen" }, state: { a: 1 }, values: { "t0.on": 1 }, theme: { mode: "dark" }, page: 0 };
    const base = mockApi({ designs: [kitchen] });
    const compile = vi.fn(async () => ({ ok: true, pages: 1, layout: [{ page: 0, title: "Kitchen", tiles: [at(0, 0), at(1, 1)] }], findings: [], screen: screenOf }));
    const api: Api = { ...base, kind: "ws", compile, previewBundle: async () => ({ url: bundle, fw: "test", display: { w: 480, h: 320, dpi: 165, shape: "rect" } }) };
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await waitFor(() => expect(document.querySelectorAll(".glass .tile.hit")).toHaveLength(2), { timeout: 10000 });
    expect(compile).toHaveBeenCalledWith(expect.anything(), "dlc35010r", { page: 0, preview: true, glass: undefined });
    // As a panel is sent a screen: its document, and its state with the bound values.
    expect(sent).toContainEqual(["lumilang/doc", JSON.stringify(screenOf.document)]);
    expect(sent).toContainEqual(["lumilang/state", JSON.stringify({ a: 1, "t0.on": 1 })]);
    // The editor draws none of the tile; its hit target is where the renderer put it (t1 at x 238 px, t0 at 17).
    expect(document.querySelector(".glass .tile .hd")).toBeNull();
    const [t0, t1] = tiles();
    expect(parseFloat(t1.style.left) / parseFloat(t0.style.left)).toBeCloseTo(238 / 17, 1);
    expect(parseFloat(t0.style.width) / parseFloat(t0.style.height)).toBeCloseTo(208 / 78, 1);
    fireEvent.click(t1);
    await waitFor(() => expect(tiles()[1].getAttribute("aria-pressed")).toBe("true"));
    // Light glass is a new compile of the same page, worn light.
    await menu("Preview in light mode");
    await waitFor(() => expect(compile).toHaveBeenLastCalledWith(expect.anything(), "dlc35010r", { page: 0, preview: true, glass: "light" }));
    // The new page after the last (HA-3, HA-60) has no screen of its own: the editor draws it, with its hint.
    turnGlass(1);
    expect(await screen.findByText("A new page: drop a device here, or pick one with +.")).toBeTruthy();
    expect(document.querySelector("canvas.render")).toBeNull();
  });

  it("an edit's compile goes out from its handler, before any timer or paint, and the glass and outlines change together", async () => {
    const bundle = `file://${__dirname}/fake-bundle/`;
    const { sent } = await import(/* @vite-ignore */ `${bundle}panel.js`);
    const at = (i: number, col: number) => ({ index: i, page: 0, page_index: i, col, row: 0, span: 1, rows: 1, size: "1x1" as const, shown_size: "1x1" as const });
    const base = mockApi({ designs: [kitchen] });
    let n = 0;
    const compile = vi.fn(async () => ({ ok: true, pages: 1, layout: [{ page: 0, title: "Kitchen", tiles: [at(0, 0), at(1, 1)] }], findings: [], screen: { document: { lumilang: 1, id: `d${n++}` }, state: {}, page: 0 } }));
    const api: Api = { ...base, kind: "ws", compile, previewBundle: async () => ({ url: bundle, fw: "test", display: { w: 480, h: 320, dpi: 165, shape: "rect" } }) };
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await waitFor(() => expect(document.querySelectorAll(".glass .tile.hit")).toHaveLength(2), { timeout: 10000 });
    fireEvent.click(tiles()[0]);
    await waitFor(() => expect(tiles()[0].getAttribute("aria-pressed")).toBe("true"));
    const before = compile.mock.calls.length;
    vi.useFakeTimers();
    try {
      fireEvent.click(within(document.querySelector(".sizes") as HTMLElement).getByRole("button", { name: /2×1/ }));
      await Promise.resolve();
      // No debounce and no effect after a paint: asked for already, with no timer run and no frame drawn.
      expect(compile.mock.calls.length).toBe(before + 1);
      expect((compile.mock.calls.at(-1) as any)[0].pages[0].tiles[0].size).toBe("2x1");
    } finally {
      vi.useRealTimers();
    }
    // The document goes to the glass in the same task as the outlines (the boxes of that very document).
    const doc = JSON.stringify({ lumilang: 1, id: `d${n - 1}` });
    await waitFor(() => expect(sent.map(([, t]: [string, string]) => t)).toContain(doc));
  });

  it("sends the glass one document per edit, with the marks the edit leaves (HA-1)", async () => {
    const bundle = `file://${__dirname}/fake-bundle/`;
    const { sent } = await import(/* @vite-ignore */ `${bundle}panel.js`);
    const { D } = await import("../src/compile/data");
    const api: Api = { ...mockApi({ designs: [kitchen] }), kind: "ws", compile: vi.fn(() => new Promise<never>(() => {})), previewBundle: async () => ({ url: bundle, fw: "test", display: { w: 480, h: 320, dpi: 165, shape: "rect" } }),
      compiler: async () => ({ texts: D.tiles.TEXTS, translations: {}, temp_unit: "°C", library: null, themes: { themes: {}, default: null, default_dark: null } }) };
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    const docs = () => sent.filter(([l]: [string]) => l === "lumilang/doc").map(([, t]: [string, string]) => t);
    fireEvent.click(tiles()[1]);
    await waitFor(() => expect(tiles()[1].getAttribute("aria-pressed")).toBe("true"));
    await act(() => new Promise((r) => setTimeout(r, 200)));
    const before = docs().length;
    // A removal changes the selection and the tile count the marks hold: one document has both. Clicked outside act(),
    // so the editor renders when Preact schedules it, as in a browser.
    screen.getByRole("button", { name: /Remove tile/ }).dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await drawn(1);
    await act(() => new Promise((r) => setTimeout(r, 200)));
    expect(docs().length - before).toBe(1);
    expect(docs().at(-1)).not.toMatch(/"id":"t1"/);
  });

  it("draws an edit with the browser's own compile, the integration's still on its way", async () => {
    const bundle = `file://${__dirname}/fake-bundle/`;
    const { sent } = await import(/* @vite-ignore */ `${bundle}panel.js`);
    const { D } = await import("../src/compile/data");
    const base = mockApi({ designs: [kitchen] });
    const compile = vi.fn(() => new Promise<never>(() => {})); // the integration never answers
    const api: Api = { ...base, kind: "ws", compile, previewBundle: async () => ({ url: bundle, fw: "test", display: { w: 480, h: 320, dpi: 165, shape: "rect" } }),
      compiler: async () => ({ texts: D.tiles.TEXTS, translations: {}, temp_unit: "°C", library: null, themes: { themes: {}, default: null, default_dark: null } }) };
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await waitFor(() => expect(document.querySelectorAll(".glass .tile.hit")).toHaveLength(2), { timeout: 10000 });
    const docs = () => sent.filter(([l]: [string]) => l === "lumilang/doc").map(([, t]: [string, string]) => JSON.parse(t));
    expect(docs().at(-1).id).toBe("ha_kitchen");
    fireEvent.click(tiles()[0]);
    await waitFor(() => expect(tiles()[0].getAttribute("aria-pressed")).toBe("true"));
    fireEvent.click(within(document.querySelector(".sizes") as HTMLElement).getByRole("button", { name: /2×1/ }));
    // The 2x1 light is a dimmer across both columns, on the glass with no answer from the integration.
    await waitFor(() => expect(JSON.stringify(docs().at(-1))).toMatch(/"type":"dimmer_more_row","id":"t0"/));
    expect(compile).toHaveBeenCalled();
  });

  describe("the editor's compile against the integration's", () => {
    const DRIFT = "LumiLang: the editor's compile differs from the integration's; drawing the integration's";
    const bundle = `file://${__dirname}/fake-bundle/`;
    const open = async (design: Design, compile: Api["compile"]) => {
      const { D } = await import("../src/compile/data");
      const api: Api = { ...mockApi({ designs: [design] }), kind: "ws", compile, previewBundle: async () => ({ url: bundle, fw: "test", display: { w: 480, h: 320, dpi: 165, shape: "rect" } }),
        compiler: async () => ({ texts: D.tiles.TEXTS, translations: {}, temp_unit: "°C", library: null, themes: { themes: {}, default: null, default_dark: null } }) };
      render(<Harness api={api} hass={fakeHass()} start={`/design/${design.id}`} />);
    };
    // The integration's document without `preview` has no look colours, so it is not the browser's (which wears the look).
    const answer = (id: string): Api["compile"] => vi.fn(async () => ({ ok: true, pages: 1, layout: [{ page: 0, title: null, tiles: [] }], findings: [], screen: { document: { lumilang: 1, id }, state: {}, values: {}, page: 0 } })) as any;

    for (const board of ["gc9a01", "dlc35010r"]) {
      it(`an empty page is a screen like any other: asked with a preview, so its cells are the renderer's (${board})`, async () => {
        vi.spyOn(console, "warn").mockImplementation(() => {});
        const compile = answer("integration");
        await open({ id: "e1", name: "Empty", board, rev: 1, panels: [], pages: [{ tiles: [] }] }, compile);
        await waitFor(() => expect(compile).toHaveBeenCalledWith(expect.anything(), board, expect.objectContaining({ page: 0, preview: true })));
        expect(await screen.findByText("Drag devices here, or click a cell.")).toBeTruthy();
      });
    }

    it("a design kept on an older tile library says so, is compiled by the integration only, and moves when asked (HA-10)", async () => {
      const { D } = await import("../src/compile/data");
      const lib = (sha: string, version: string) => ({ version, sha256: sha, components: {}, classes: {} });
      const old: Design = { ...kitchen, library: { version: "1.0.0", sha256: "a".repeat(64) } };
      const base = nativeApi({ designs: [old] });
      const api: Api = { ...base, compiler: async () => ({ texts: D.tiles.TEXTS, translations: {}, temp_unit: "°C", library: lib("b".repeat(64), "2.0.0"), themes: { themes: {}, default: null, default_dark: null } }) };
      const update = vi.spyOn(api, "updateDesign");
      const warnSpy = vi.spyOn(console, "warn").mockImplementation(() => {});
      render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
      await drawn(2);
      fireEvent.click(screen.getByRole("listitem", { name: /Counter strip/ })); // any edit: the notice shows on the next render
      fireEvent.click(await screen.findByRole("button", { name: "Use 2.0.0" }));
      fireEvent.click(await screen.findByRole("button", { name: /^Save/ }));
      await waitFor(() => expect(update).toHaveBeenCalled());
      expect(update.mock.calls.at(-1)![2].library).toBeNull();
      expect(warnSpy.mock.calls.filter(([m]) => m === DRIFT)).toHaveLength(0);
    });

    it("a page the renderer draws is still held to it: a different document warns", async () => {
      const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
      const compile = vi.fn(async () => ({ ok: true, pages: 1, layout: [{ page: 0, title: "Kitchen", tiles: [] }], findings: [], screen: { document: { lumilang: 1, id: "integration" }, state: {}, values: {}, page: 0 } })) as any;
      await open(kitchen, compile);
      await waitFor(() => expect(warn.mock.calls.filter(([m]) => m === DRIFT)).toHaveLength(1));
    });
  });

  for (const board of FALLBACK_BOARDS) {
    it(`offers a trailing new page when the last screen is full, and a pick there starts a page (HA-3, ${board.id})`, async () => {
      const g = gridFor(board, undefined, undefined, false);
      const n = g.focus ? 1 : g.columns * g.rows; // exactly one full screen
      const full: Design = { id: "f1", name: "Full", board: board.id, rev: 1, panels: [], pages: [{ title: "Full", tiles: Array.from({ length: n }, () => ({ entity: "switch.coffee" })) }] };
      const api = nativeApi({ designs: [full] });
      const compile = vi.spyOn(api, "compile");
      render(<Harness api={api} hass={fakeHass()} start="/design/f1" />);
      await waitFor(() => expect(pageAt()).toBe("Full"));
      expect(localCompile(full, board).layout.every((p) => p.tiles.length)).toBe(true);
      turnGlass(1);
      expect(pageAt()).toBe("New page");
      if (!g.focus) expect(await screen.findByText("A new page: drop a device here, or pick one with +.")).toBeTruthy();
      fireEvent.click(screen.getAllByRole("button", { name: "Add a device here" })[0]);
      fireEvent.click(within(await screen.findByRole("dialog", { name: "Add a device here" })).getAllByRole("option")[0]);
      // A real page now, holding the device; the editor shows it.
      await waitFor(() => expect(pageAt()).toBe("Page 2 of 2: Page 2"));
      await drawn(1);
      // What is compiled never holds an empty page: the trailing one exists in the editor only.
      for (const [d] of compile.mock.calls) expect((d as Design).pages.every((p) => p.tiles.length)).toBe(true);
    });
  }

  it("undoing a page while on the trailing new page stays on a page that is there", async () => {
    const one: Design = { id: "r1", name: "Round", board: "gc9a01", rev: 1, panels: [], pages: [{ title: "A", tiles: [{ entity: "switch.coffee" }] }] };
    render(<Harness api={mockApi({ designs: [one] })} hass={fakeHass()} start="/design/r1" />);
    await waitFor(() => expect(pageAt()).toBe("A"));
    turnGlass(1);
    fireEvent.click(screen.getAllByRole("button", { name: "Add a device here" })[0]);
    fireEvent.click(within(await screen.findByRole("dialog", { name: "Add a device here" })).getAllByRole("option")[0]);
    await waitFor(() => expect(pageAt()).toBe("Page 2 of 2: Page 2"));
    turnGlass(1);
    expect(pageAt()).toBe("New page");
    fireEvent.click(screen.getAllByRole("button", { name: "Undo" })[0]);
    await waitFor(() => expect((document.querySelector("section.center") as HTMLElement).dataset.page).toBe("1")); // one page left
    expect(pageAt()).toBe("New page");
  });

  it("keeps the item in view when a tile before it goes: the screen follows it (HA-2)", async () => {
    const ids = ["light.kitchen_ceiling", "light.kitchen_counter", "cover.kitchen_blind", "switch.coffee", "script.good_morning", "fan.kitchen_hood",
      "light.living_floor", "scene.movie_night", "lock.front_door", "alarm_control_panel.home"];
    const ten: Design = { id: "t10", name: "Ten", board: "dlc35010r", rev: 1, panels: [], pages: [{ title: "Ten", tiles: ids.map((entity) => ({ entity, size: "1x1" as const })) }] };
    render(<Harness api={nativeApi({ designs: [ten] })} hass={fakeHass()} start="/design/t10" />);
    await waitFor(() => expect(tiles().length).toBeGreaterThan(1), { timeout: 10000 });
    const shown = () => tiles().map((el) => el.getAttribute("aria-label")!.split(",")[0]);
    // Select a tile of the first screen, go to the second, and remove the selected one from the inspector.
    fireEvent.click(tiles()[1]);
    const first = shown();
    turnGlass(1);
    await waitFor(() => expect(shown().length > 0 && shown()[0] !== first[0]).toBe(true)); // the next screen is drawn: its tiles, not the last one's
    const top = shown()[0];
    fireEvent.click(screen.getByRole("button", { name: /Remove tile/ }));
    // The item that was top-left is still on the screen shown, though it moved up a screen.
    await waitFor(() => expect(shown()).toContain(top));
  });

  it("Try it leaves out the pages with nothing on them, says so, and removes none of the person's (HA-60, HA-240)", async () => {
    const d: Design = { ...kitchen, pages: [{ title: "Kitchen", tiles: [{ entity: "light.kitchen_ceiling", hold: { page: 3 } }] }, { title: "Spare", tiles: [] }, { title: "Hall", tiles: [{ entity: "lock.front_door" }] }] };
    render(<Harness api={mockApi({ designs: [d] })} hass={fakeHass()} start="/design/k1" />);
    await waitFor(() => expect(pageAt()).toBe("Page 1 of 3: Kitchen"));
    fireEvent.click(screen.getByRole("button", { name: "Try it" }));
    expect(await screen.findByText(/The empty page is left out\./)).toBeTruthy();
    expect(screen.queryByText("An empty page was removed.")).toBeNull();
    // The keys go over the pages the glass has: from the first to the third, and there is none after it.
    expect(screen.queryByRole("button", { name: "Previous screen" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Next screen" }));
    await waitFor(() => expect(pageAt()).toBe("Page 3 of 3: Hall"));
    expect(screen.queryByRole("button", { name: "Next screen" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Previous screen" }));
    await waitFor(() => expect(pageAt()).toBe("Page 1 of 3: Kitchen"));
    fireEvent.click(screen.getByRole("button", { name: "Edit layout" }));
    await waitFor(() => expect((document.querySelector("section.center") as HTMLElement).dataset.pages).toBe("3"));
    expect(screen.queryByRole("region", { name: "Unsaved changes" })).toBeNull();   // nothing was changed
  });

  it("keeps the places of the glass and the keys under it: the save bar's room, and one strip for the add keys, Try it's note and the AI's answer (HA-240)", async () => {
    render(<Harness api={nativeApi({ designs: [kitchen] })} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    expect(document.querySelector("section.center.clean")).toBeTruthy();   // the save bar's room is kept in the stage while it is away
    expect(document.querySelector(".addslot")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Add page" }));
    await waitFor(() => expect(document.querySelector(".savebar")).toBeTruthy());
    expect(document.querySelector("section.center.clean")).toBeNull();
    expect(document.querySelectorAll(".savebar").length).toBe(1);
  });

  it("names, retitles and deletes the page shown in the inspector, not on a tab (HA-60)", async () => {
    const d: Design = { ...kitchen, pages: [{ title: "Kitchen", tiles: [{ entity: "light.kitchen_ceiling" }] }, { title: "Hall", tiles: [{ entity: "lock.front_door" }] }] };
    render(<Harness api={mockApi({ designs: [d] })} hass={fakeHass()} start="/design/k1" />);
    await waitFor(() => expect(pageAt()).toBe("Page 1 of 2: Kitchen"));
    turnGlass(1);
    const head = screen.getByRole("heading", { name: "This page (2 of 2)" });
    expect(head.closest("details")).toBeNull();  // not folded away: people looked for Delete and did not find it
    fireEvent.click(screen.getByRole("button", { name: "Page 2 of 2: Hall. Page settings" }));
    expect(screen.getByRole("tab", { name: "Tile" }).getAttribute("aria-selected")).toBe("true");  // on a phone
    await waitFor(() => expect(document.activeElement).toBe(head));
    fireEvent.change(screen.getByLabelText("Title of page 2"), { target: { value: "Hallway" } });
    await waitFor(() => expect(pageAt()).toBe("Page 2 of 2: Hallway"));
    fireEvent.click(screen.getByRole("button", { name: "Delete this page" }));
    await waitFor(() => expect(pageAt()).toBe("Kitchen"));
    expect(screen.getByText("“Hallway” was deleted.")).toBeTruthy();
  });

  it("puts what most people set first, the layout and header among it, and folds the rest under More (HA-122, HA-143)", async () => {
    render(<Harness api={nativeApi({ designs: [kitchen], panels: [panel] })} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    const more = document.querySelector("details.more") as HTMLDetailsElement;
    expect(more.open).toBe(false);
    const labels = (root: Element) => [...root.querySelectorAll(".fld > label")].map((l) => l.textContent);
    const all = labels(document.querySelector("details.more")!.parentElement!);
    expect(all.slice(0, 5)).toEqual(["Theme", "Layout", "Header", "Page title", "Layout of this page"]); // the header shows the time (HA-143)
    expect(labels(more)).toEqual(["Tile style"]);
  });

  it("shows no trailing page while the last screen has room", async () => {
    render(<Harness api={nativeApi({ designs: [kitchen] })} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    // No tabs at all (HA-60): the line under the glass says where it is.
    expect(document.querySelector(".center [role=tab], .center [role=tablist]")).toBeNull();
    expect(pageAt()).toBe("Kitchen");
  });

  it("keeps unsaved changes when the editor closes without asking, and offers them back", async () => {
    sessionStorage.clear();
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("listitem", { name: /Counter strip/ }));
    cleanup(); // HA's sidebar went elsewhere
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Restore" }));
    await drawn(3);
  });

  it("a restored draft with a tile the person did not vouch for asks again in Try it (HA-34)", async () => {
    const api = nativeApi({ designs: [kitchen] }), hass = fakeHass(), before = await api.getDesign("k1");
    hass.user = { id: "u1", is_admin: true } as any;
    localStorage.setItem("df-try-devices:u1", "on");
    vouch(hass, before);
    const content = { ...before, pages: [...before.pages, { tiles: [{ entity: "switch.foreign" }] }] };
    writeDraft("k1", { rev: before.rev, at: 1, content } as any);
    render(<Harness api={api} hass={hass} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Restore" }));
    fireEvent.click(await screen.findByRole("button", { name: "Save" }));
    await waitFor(async () => expect((await api.getDesign("k1")).pages).toHaveLength(before.pages.length + 1));
    expect(known(hass, await api.getDesign("k1"))).toBe(false);
  });

  it("unsubscribes a subscription that resolves after the page is gone", async () => {
    const base = mockApi({ designs: [kitchen] });
    const off = vi.fn();
    let resolve!: (u: () => void) => void;
    const api = { ...base, subscribeFleet: () => new Promise<() => void>((r) => (resolve = r)) };
    render(<Harness api={api} hass={fakeHass()} />);
    cleanup();
    resolve(off);
    await new Promise((r) => setTimeout(r, 0));
    expect(off).toHaveBeenCalled();
  });

  it("changing the device keeps size, name and actions", async () => {
    const api = nativeApi({ designs: [{ ...kitchen, pages: [{ title: "K", tiles: [{ entity: "light.kitchen_ceiling", size: "2x1", name: "Top", tap: "none" }] }] }] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(1);
    fireEvent.click(tiles()[0]);
    fireEvent.click(await screen.findByRole("button", { name: "Change" }));
    fireEvent.click(within(document.querySelector(".pop") as HTMLElement).getByText("Counter strip"));
    fireEvent.click(screen.getByRole("button", { name: /Save/ }));
    await waitFor(async () => expect((await api.getDesign("k1")).pages[0].tiles[0]).toEqual({ entity: "light.kitchen_counter", size: "2x1", name: "Top", tap: "none" }));
  });

  it("asks before leaving with unsaved changes, and not when nothing changed", async () => {
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Displays" }));
    expect(await screen.findByRole("button", { name: "Open Kitchen" })).toBeTruthy();
    expect(screen.queryByText("Leave without saving?")).toBeNull();
    cleanup();
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("listitem", { name: /Counter strip/ }));
    fireEvent.click(screen.getByRole("button", { name: "Displays" }));
    expect(await screen.findByText("Leave without saving?")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Keep editing" }));
    await waitFor(() => expect(screen.queryByText("Leave without saving?")).toBeNull());
    expect(screen.getByLabelText("Rename design")).toBeTruthy();
  });

  it("asks before leaving when the edit is a field that commits as the back button takes the focus", async () => {
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    const title = document.getElementById("df-p-title") as HTMLInputElement;
    // One press, no render between: the field commits on blur, then the click lands (raw events, outside act).
    title.value = "Not saved";
    title.dispatchEvent(new Event("change", { bubbles: true }));
    screen.getByRole("button", { name: "Displays" }).click();
    expect(await screen.findByText("Leave without saving?")).toBeTruthy();
  });

  it("leaves no guard behind when a save resolves after the editor was left", async () => {
    const api = nativeApi({ designs: [kitchen] });
    let resolve!: () => void;
    const update = api.updateDesign.bind(api);
    api.updateDesign = (...args) => new Promise((done) => { resolve = () => done(update(...args)); });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    const title = () => document.getElementById("df-p-title") as HTMLInputElement;
    fireEvent.change(title(), { target: { value: "Saved" } });
    fireEvent.click(await screen.findByRole("button", { name: "Save" }));
    await waitFor(() => expect(resolve).toBeTypeOf("function"));
    fireEvent.change(title(), { target: { value: "Not saved" } }); // an edit while the save is on its way
    fireEvent.click(screen.getByRole("button", { name: "Displays" }));
    fireEvent.click(await screen.findByRole("button", { name: "Leave" }));
    await waitFor(() => expect(document.getElementById("df-p-title")).toBeNull());
    await act(async () => { resolve(); await new Promise((r) => setTimeout(r, 50)); });
    expect(leave.guard).toBeNull(); // else every later way out asks about a display no longer open
  });

  it("warns when the model saved differs from every panel's own screen, draws either, and one tap saves the panel's", async () => {
    const shown = { ...panel, design_id: "k1", display: { w: 480, h: 320, dpi: 165, shape: "rect" } };
    const api = nativeApi({ designs: [{ ...kitchen, board: "amoled_143", panels: ["p1"] }], panels: [shown] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(1); // the round model it was made for shows one to a screen
    const [made, there] = (await screen.findAllByRole("group", { name: "See it as on" }))[0].querySelectorAll("button");
    expect([made.getAttribute("aria-pressed"), there.textContent]).toEqual(["true", "Kitchen panel"]);
    fireEvent.click(there);
    await drawn(2); // the panel's 480 × 320 glass shows two, and looking changes nothing
    expect(document.querySelector(".savebar")).toBeNull();
    const checks = await screen.findByRole("button", { name: /1 issue/ });
    fireEvent.click(checks);
    const listed = () => [...document.querySelectorAll(".findings .finding")].map((f) => f.textContent ?? "");
    expect(listed().some((f) => /^Kitchen panel has a 480 × 320 px screen, but this design is planned for the/.test(f))).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Use the screen size of Kitchen panel" }));
    fireEvent.click(await screen.findByRole("button", { name: /Save/ }));
    await waitFor(async () => expect((await api.getDesign("k1")).board).toBe("dlc35010r"));
    await waitFor(() => expect(listed().some((f) => f.includes("480 × 320 px screen"))).toBe(false));
  });

  it("names the panels a save updates, and flags a missing entity", async () => {
    const hass = fakeHass();
    const api = nativeApi({ designs: [{ ...kitchen, panels: ["p1"], pages: [{ title: "K", tiles: [{ entity: "light.gone" }] }] }], panels: [{ ...panel, design_id: "k1" }], hass: () => hass });
    render(<Harness api={api} hass={hass} start="/design/k1" />);
    // The badge is the renderer's (marks.ts); the tile's target says what is wrong.
    await waitFor(() => expect(document.querySelector(".glass .tile.hit[title]")).toBeTruthy(), { timeout: 10000 });
    fireEvent.click(screen.getByRole("listitem", { name: /Counter strip/ }));
    // HA-13: a warning never stops a save or a deploy; the button counts it and its tooltip lists it.
    const save = await screen.findByRole("button", { name: "Save · updates Kitchen panel" });
    expect(save.getAttribute("title")).toContain("light.gone is no longer in Home Assistant");
    expect(save.querySelector(".wcount")?.textContent).toBe("1");
    fireEvent.click(save);
    await waitFor(async () => expect((await api.getDesign("k1")).pages[0].tiles.map((x) => x.entity)).toEqual(["light.gone", "light.kitchen_counter"]));
    expect(document.querySelector("[role=dialog]")).toBeNull();
  });

  it("raises a warning once as it appears, again only when a new one comes, never as a dialog (HA-13)", async () => {
    const api = nativeApi({ designs: [{ ...kitchen, pages: [{ title: "K", tiles: [{ entity: "light.gone" }] }] }] });
    const { unmount } = render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    const fresh = () => document.querySelector(".alert.fresh")?.textContent ?? "";
    await waitFor(() => expect(fresh()).toContain("New warning: light.gone is no longer"));
    expect(document.querySelector("[role=dialog]")).toBeNull();
    // An edit that keeps the same warning does not raise it again.
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    fireEvent.click(screen.getByRole("listitem", { name: /Counter strip/ }));
    await waitFor(() => expect(screen.getByRole("button", { name: /^Save/ }).querySelector(".wcount")?.textContent).toBe("1"));
    expect(fresh()).toBe("");
    unmount();
    // Reopened: what was shown stays quiet; a new one (a 2×1 tile on the 2.4" glass) is raised.
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await screen.findByRole("button", { name: /1 issue/ });
    await new Promise((ok) => setTimeout(ok, 50));
    expect(fresh()).toBe("");
    // The board is the Screen inspector's, shown while no tile is picked.
    fireEvent.click(document.querySelector("#df-d-board")!);
    fireEvent.click(await screen.findByDisplayValue("esp32_2432s024"));
    fireEvent.click(screen.getByRole("button", { name: "Use this size" }));
    fireEvent.click(screen.getByRole("listitem", { name: /Kitchen heating/ }));
    await waitFor(() => expect(fresh()).toMatch(/^(New warning|\d new warnings)/));
    expect(fresh()).toContain("Kitchen heating");
  });

  it("Try it runs a session of the design on the renderer, and a touch on the glass reaches it", async () => {
    const bundle = `file://${__dirname}/fake-bundle/`;
    const { touches } = await import(/* @vite-ignore */ `${bundle}panel.js`);
    touches.length = 0;
    const api = nativeApi({ designs: [kitchen] });
    const tryIt = vi.spyOn(api, "tryIt");
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    fireEvent.click(screen.getByRole("button", { name: /Try it/ }));
    expect(await screen.findByText(/^Look only: taps switch nothing\./)).toBeTruthy();
    await waitFor(() => expect(tryIt).toHaveBeenCalledWith(expect.objectContaining({ board: "dlc35010r", page: 0 }), expect.anything()));
    // No hit targets and no HTML widgets in a session: the canvas is the panel's.
    await waitFor(() => expect(tiles()).toHaveLength(0));
    const canvas = document.querySelector("canvas.render") as HTMLCanvasElement;
    vi.spyOn(canvas, "getBoundingClientRect").mockReturnValue({ left: 0, top: 0, right: 240, bottom: 160, width: 240, height: 160, x: 0, y: 0, toJSON() {} } as DOMRect);
    canvas.setPointerCapture = () => {};
    await waitFor(() => expect((canvas as any)._panel).toBeTruthy());
    fireEvent.pointerDown(canvas, { pointerId: 1, clientX: 60, clientY: 40 });
    expect(touches).toContainEqual([120, 80, true]);
  });

  it.each([["a control's", ["pressed"], false], ["the page's", [], true]])("Try it takes a sideways drag as %s by what the renderer marks pressed", async (_whose, state, turns) => {
    const bundle = `file://${__dirname}/fake-bundle/`;
    const { touches } = await import(/* @vite-ignore */ `${bundle}panel.js`);
    let say: ((leaf: string, payload: string) => void) | null = null;
    const emit = vi.fn(async (_leaf: string, _payload: string) => {});
    const api = { ...nativeApi({ designs: [kitchen] }), tryIt: async (_i: unknown, onMessage: (l: string, p: string) => void) => { say = onMessage; return { stop() {}, emit }; } };
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    fireEvent.click(screen.getByRole("button", { name: /Try it/ }));
    await waitFor(() => expect(say).toBeTruthy());
    const canvas = document.querySelector("canvas.render") as HTMLCanvasElement;
    await waitFor(() => expect((canvas as any)._panel).toBeTruthy());
    // The slider's box is elsewhere: only what the renderer marks says whose the press is.
    const boxes = [{ type: "slider", state, x: 0, y: 200, w: 480, h: 40 }];
    act(() => say!("dn/lumilang/doc", JSON.stringify({ lumilang: 1, id: "d", on: { swipe: { left: { emit: "page.next" } } }, boxes })));
    const rect = { left: 0, top: 0, right: 480, bottom: 320, width: 480, height: 320, x: 0, y: 0, toJSON() {} } as DOMRect;
    for (const el of [canvas, canvas.parentElement!, canvas.parentElement!.parentElement!]) vi.spyOn(el, "getBoundingClientRect").mockReturnValue(rect);
    canvas.setPointerCapture = () => {};
    touches.length = 0;
    const at = { pointerId: 1, isPrimary: true, button: 0, buttons: 1, pointerType: "touch", clientY: 100 };
    fireEvent.pointerDown(canvas, { ...at, clientX: 400 });
    fireEvent.pointerMove(canvas, { ...at, clientX: 100 });
    fireEvent.pointerUp(canvas, { ...at, clientX: 100, buttons: 0 }); // over before any frame has read the press
    await new Promise((r) => setTimeout(r, 300));
    expect(touches.some(([x]: number[]) => x === -1000)).toBe(turns);
    expect(touches.at(-1)![2]).toBe(false);
    expect(emit.mock.calls.some(([, payload]) => payload.includes("page.next"))).toBe(turns);
  });

  it("Try it names what a tap would run instead of running it", async () => {
    const hass = fakeHass();
    const callService = vi.fn();
    hass.callService = callService;
    let say: ((leaf: string, payload: string) => void) | null = null;
    const api = { ...nativeApi({ designs: [kitchen] }), tryIt: async (_i: unknown, onMessage: (l: string, p: string) => void) => { say = onMessage; return { stop() {}, emit: async () => {} }; } };
    render(<Harness api={api} hass={hass} start="/design/k1" />);
    await drawn(2);
    fireEvent.click(screen.getByRole("button", { name: /Try it/ }));
    await waitFor(() => expect(say).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "Look only" }));
    act(() => say!("would_run", JSON.stringify(["light.toggle · Ceiling"])));
    expect(await screen.findByText("This tap would switch Ceiling.")).toBeTruthy();
    expect(callService).not.toHaveBeenCalled();
  });

  it("the live preview is off until asked for, asks before taking a panel in use, and streams edits", async () => {
    localStorage.clear();
    const calls: any[] = [], updates: any[] = [];
    let say: ((e: any) => void) | null = null;
    const base = nativeApi({ designs: [kitchen], panels: [panel] });
    const api = {
      ...base,
      livePreview: async (input: any, onEvent: (e: any) => void) => {
        calls.push(input);
        if (!input.force) throw Object.assign(new Error("tap:20"), { code: "in_use" });
        say = onEvent;
        return { update: async (d: any) => void updates.push(d), stop() {} };
      },
    };
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    const toggle = await screen.findByRole("button", { name: "Preview on Kitchen panel" });
    expect(toggle.getAttribute("aria-pressed")).toBe("false");
    expect(calls).toEqual([]);
    fireEvent.click(toggle);
    const ask = await screen.findByRole("dialog", { name: "Is someone using Kitchen panel?" });
    expect(within(ask).getByText("Someone tapped Kitchen panel 20 seconds ago. The preview replaces its screen until you stop it.")).toBeTruthy();
    fireEvent.click(within(ask).getByRole("button", { name: "That is me: preview anyway" }));
    await screen.findByRole("button", { name: "Stop the preview on Kitchen panel" });
    expect(calls.map((c) => [c.panel_id, !!c.force, !!c.mine])).toEqual([["p1", false, false], ["p1", true, true]]); // "that is me" is remembered
    fireEvent.click(tiles()[0]);
    fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "Top" } });
    expect(updates).toEqual([]); // 300 ms after the last edit, not at once
    await waitFor(() => expect(updates.at(-1)?.pages[0].tiles[0].name).toBe("Top"));
    act(() => say!({ ended: "replaced" }));
    expect(await screen.findByText("Another editor took over the preview on Kitchen panel.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Preview on Kitchen panel" })).toBeTruthy();
  });

  it("offers online panels first and by default, says which are offline, and refuses a preview on one in words", async () => {
    const calls: any[] = [];
    const away: Panel = { ...panel, panel_id: "p0", name: "Attic panel", status: "offline", design_id: "k1", last_seen: new Date(Date.now() - 3.6e6).toISOString() };
    const base = nativeApi({ designs: [kitchen], panels: [away, panel] });
    const api = { ...base, livePreview: async (input: any) => { calls.push(input); return { update: async () => {}, stop() {} }; } };
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    // The design's own panel is offline: the picker starts on the online one, and says which is which.
    const pick = (await screen.findByLabelText("Panel for the preview")) as HTMLSelectElement;
    expect([...pick.options].map((o) => o.textContent)).toEqual(["Kitchen panel · Online", "Attic panel · Offline"]);
    expect(pick.value).toBe("p1");
    fireEvent.change(pick, { target: { value: "p0" } });
    fireEvent.click(await screen.findByRole("button", { name: "Preview on Attic panel" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/^Attic panel is not online \(Offline · last heard .+\), so a preview can't reach it/);
    expect(calls).toEqual([]);
    expect(screen.queryByRole("button", { name: /Stop the preview/ })).toBeNull();
  });

  it("the preview on a panel wears the glass the editor shows, and follows a change of it", async () => {
    localStorage.clear();
    const calls: any[] = [], updates: any[] = [];
    const base = nativeApi({ designs: [kitchen], panels: [panel] });
    const api = {
      ...base,
      livePreview: async (input: any) => {
        calls.push(input);
        return { update: async (_d: any, _p: number, glass?: string) => void updates.push(glass), stop() {} };
      },
    };
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    await menu("Preview in light mode");
    fireEvent.click(await screen.findByRole("button", { name: "Preview on Kitchen panel" }));
    await screen.findByRole("button", { name: "Stop the preview on Kitchen panel" });
    expect(calls[0].glass).toBe("light");
    await menu("Preview in dark mode");
    await waitFor(() => expect(updates.at(-1)).toBe("dark"));
  });

  it("the preview moves to another panel where it was, and the one it leaves is let go", async () => {
    localStorage.clear();
    const calls: any[] = [];
    let stopped = 0;
    const base = nativeApi({ designs: [kitchen], panels: [panel, { ...panel, panel_id: "p2", name: "Hall panel" }] });
    const api = {
      ...base,
      livePreview: async (input: any) => {
        calls.push(input);
        return { update: async () => {}, stop: () => void stopped++ };
      },
    };
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(2);
    fireEvent.click(await screen.findByRole("button", { name: "Preview on Kitchen panel" }));
    await screen.findByRole("button", { name: "Stop the preview on Kitchen panel" });
    fireEvent.change(screen.getByLabelText("Panel for the preview"), { target: { value: "p2" } });
    await waitFor(() => expect(calls.length).toBe(2));
    expect(calls[1].panel_id).toBe("p2");
    expect(calls[1].handoff_from).toBe("p1");
    expect(calls[0].handoff_from).toBeUndefined();
    await waitFor(() => expect(stopped).toBe(1));
  });

  it("compare boards shows each board's verdict in words, and prices for all boards or none", async () => {
    const d = { ...kitchen, pages: [{ title: "K", tiles: ["light.kitchen_ceiling", "switch.coffee", "light.kitchen_counter", "lock.front_door", "switch.coffee", "light.kitchen_ceiling", "switch.coffee"].map((entity) => ({ entity })) }] };
    render(<Harness api={mockApi({ designs: [d] })} hass={fakeHass()} start="/design/k1" />);
    await menu("Compare panel models");
    const sheet = await screen.findByRole("dialog", { name: "Compare panel models" });
    expect(within(sheet).getAllByText("Fits").length).toBeGreaterThan(0);
    expect(within(sheet).getByText("Splits into 2 pages")).toBeTruthy();
    expect(within(sheet).getAllByText("One tile at a time").length).toBe(2);
    // The fallback boards have one price between them: none is shown.
    expect(within(sheet).queryByText("Price")).toBeNull();
  });

  it("choosing a panel model shows no price while only some models have one", async () => {
    render(<Harness api={mockApi()} hass={fakeHass()} start="" />);
    fireEvent.click((await screen.findAllByRole("button", { name: "Add a design" }))[0]);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getAllByRole("radio").length).toBeGreaterThan(3);
    expect(dialog.textContent).not.toMatch(/\$\d/);
  });

  it("says a continuation screen is the page it continues", async () => {
    const d = { ...kitchen, pages: [{ title: "Kitchen", tiles: ["light.kitchen_ceiling", "switch.coffee", "light.kitchen_counter", "lock.front_door", "switch.coffee", "light.kitchen_ceiling", "switch.coffee"].map((entity) => ({ entity })) }] };
    render(<Harness api={mockApi({ designs: [d] })} hass={fakeHass()} start="/design/k1" />);
    await waitFor(() => expect(pageAt()).toBe("Kitchen, screen 1 of 2"));
    turnGlass(1);
    expect(pageAt()).toBe("Kitchen, screen 2 of 2");
  });

  it("turns through as many screens as the design compiles to, then the new page, never round (HA-60)", async () => {
    // The kitchen's six devices and four more: 13 cells on the 3.5"'s 2×3, so three pages.
    const six = ["cover.kitchen_blind", "light.kitchen_ceiling", "switch.coffee", "fan.kitchen_hood", "light.kitchen_counter", "climate.kitchen", "switch.coffee", "switch.coffee", "light.kitchen_counter", "lock.front_door"];
    const hass = fakeHass();
    hass.states["fan.kitchen_hood"] = { ...hass.states["fan.kitchen_hood"], attributes: { friendly_name: "Cooker hood", percentage: 40 } };
    const d = { ...kitchen, pages: [{ title: "Kitchen", tiles: six.map((entity) => ({ entity })) }] };
    render(<Harness api={mockApi({ designs: [d] })} hass={hass} start="/design/k1" />);
    await waitFor(() => expect(pageAt()).toBe("Kitchen, screen 1 of 3"));
    turnGlass(1);
    expect(pageAt()).toBe("Kitchen, screen 2 of 3");
    turnGlass(1);
    expect(pageAt()).toBe("Kitchen, screen 3 of 3");
    turnGlass(1);
    expect(pageAt()).toBe("New page");
    turnGlass(1); // nothing after the new page: the glass stays
    expect(pageAt()).toBe("New page");
    turnGlass(-1);
    expect(pageAt()).toBe("Kitchen, screen 3 of 3");
  });

  it("unticking a light's brightness unticks its colour too, and the screen saves", async () => {
    const api = nativeApi({ designs: [{ ...kitchen, pages: [{ title: "K", tiles: [{ entity: "light.kitchen_ceiling", size: "2x1" }] }] }] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(1);
    fireEvent.click(tiles()[0]);
    const box = async (label: string) => (await screen.findByText(label)).closest("label")!.querySelector("input")!;
    expect([(await box("Brightness")).checked, (await box("Colour and white")).checked]).toEqual([true, true]);
    fireEvent.click(await box("Brightness"));
    expect((await box("Colour and white")).checked).toBe(false);
    fireEvent.click(await box("Colour and white")); // ticking colour brings its brightness row back
    expect((await box("Brightness")).checked).toBe(true);
    fireEvent.click(await box("Brightness"));
    fireEvent.click(screen.getByRole("button", { name: /Save/ }));
    await waitFor(async () => expect((await api.getDesign("k1")).pages[0].tiles[0].features).toEqual([]));
  });

  it("a feature too big for the tile is unticked, and ticking it grows the tile", async () => {
    const api = nativeApi({ designs: [{ ...kitchen, board: "esp32_8048s070c", pages: [{ title: "K", tiles: [{ entity: "sensor.hallway_temp", size: "2x1" }] }] }] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await drawn(1);
    fireEvent.click(tiles()[0]);
    const modes = (await screen.findByText("History")).closest("label")!.querySelector("input")!;
    expect(modes.checked).toBe(false);
    expect(screen.getByText("Needs a 2×2 tile. Tick it to make the tile 2×2.")).toBeTruthy();
    fireEvent.click(modes);
    fireEvent.click(screen.getByRole("button", { name: /Save/ }));
    await waitFor(async () => expect((await api.getDesign("k1")).pages[0].tiles[0].size).toBe("2x2"));
  });

  it("lists waiting, connecting, blocked and gone panels under Displays; Add names it and moves it to the added ones", async () => {
    const found: FoundPanel[] = [
      { panel_id: "disp-a1", board: "dlc35010r", fw: "0.9.1", via: "ha_mqtt", state: "waiting", ignored: false, heard: true, last_seen: new Date().toISOString() },
      { panel_id: "old", board: "esp32_2432s024", via: "ha_mqtt", state: "blocked", reason: "no_remote", ignored: false, heard: true, last_seen: new Date().toISOString() },
      { panel_id: "lab-x", via: "ha_mqtt", state: "waiting", ignored: false, heard: false },
      { panel_id: "lab-y", via: "ha_mqtt", state: "waiting", ignored: true, heard: false },
      { panel_id: "new-c", via: "ha_mqtt", state: "connecting", ignored: false, heard: true, last_seen: new Date().toISOString() },
    ];
    const hass = fakeHass();
    const api = mockApi({ designs: [kitchen], found, hass: () => hass });
    render(<Harness api={api} hass={hass} />);
    expect(await screen.findByRole("button", { name: "Add disp-a1" })).toBeTruthy();
    expect(screen.getByText("Connecting…")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Add lab-x" })).toBeNull();
    expect(screen.getByRole("heading", { name: "Can't be added" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Forget lab-x" })).toBeTruthy();
    expect(screen.getByText(/no lumilang-remote/)).toBeTruthy();
    expect(screen.getByText("Ignored")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Add old" })).toBeNull();
    // Heard before its announce: it waits as connecting, with nothing to press and no error.
    expect(screen.getByText("Connecting…")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Add new-c" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Add disp-a1" }));
    const dialog = await screen.findByRole("dialog", { name: "Add disp-a1" });
    fireEvent.change(within(dialog).getByLabelText("Room"), { target: { value: "kitchen" } });
    expect(within(dialog).getByLabelText("Name").getAttribute("placeholder")).toBe("Kitchen panel");
    expect(dialog.textContent).toContain("The devices of Kitchen become its first screen."); // the panel's room by name (HA-152)
    fireEvent.click(within(dialog).getByRole("button", { name: "Add" }));
    await screen.findByRole("button", { name: "Kitchen panel" });
    expect(screen.queryByRole("button", { name: "Add disp-a1" })).toBeNull();
    expect(screen.getByText("Connecting…")).toBeTruthy();
  });

  it("opens the old /panels address as Designs at its Panels section, with no empty waiting notice (HA-134, HA-162)", async () => {
    const hass = fakeHass();
    const panels: Panel[] = [{ panel_id: "disp-b2", name: "Bedroom", status: "online", board: null }];
    const scrolled = vi.fn();
    Element.prototype.scrollIntoView = scrolled;
    const paths: string[] = [];
    function Old() {
      const [path, setPath] = useState("/panels");
      return <DisplaysApp hass={hass} api={mockApi({ panels, designs: [kitchen], hass: () => hass })} narrow={false} path={path} navigate={(p) => { paths.push(p); setPath(p); }} />;
    }
    render(<Old />);
    expect(await screen.findByRole("button", { name: "Bedroom" })).toBeTruthy();
    expect(paths).toEqual([""]);
    await waitFor(() => expect(scrolled).toHaveBeenCalledOnce());
    expect((scrolled.mock.contexts[0] as Element).textContent).toContain("Panels");
    expect(screen.getByRole("heading", { level: 1, name: "Displays" })).toBeTruthy();
    expect(document.querySelector(".empty-p")).toBeNull();
    expect(screen.queryByRole("button", { name: /Waiting/ })).toBeNull();
  });

  it("an added panel's row opens its device settings and offers Remove while it is not online (HA-162)", async () => {
    const api = mockApi({ designs: [kitchen], panels: [{ ...panel, device_id: "dev1" }, { ...panel, panel_id: "p2", name: "Hall panel", device_id: "dev2", status: "unknown" }] });
    const removePanel = vi.spyOn(api, "removePanel");
    render(<Harness api={api} hass={fakeHass()} />);
    await screen.findByRole("button", { name: "Hall panel" });
    expect(screen.getAllByRole("link", { name: "Device settings" }).map((a) => a.getAttribute("href"))).toEqual(["/config/devices/device/dev1", "/config/devices/device/dev2"]);
    expect(screen.queryByRole("button", { name: "Remove Kitchen panel" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Remove Hall panel" }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(removePanel).toHaveBeenCalledWith("p2"));
  });

  it("offers Design with AI (MCP) once, in the row of actions left of Import, only where the integration connects assistants (HA-167)", async () => {
    render(<Harness api={{ ...mockApi({ designs: [kitchen] }), linkStatus: async () => ({ address: "https://cloud.example/mcp", state: "online", assistants: [] }) as any }} hass={fakeHass()} />);
    const button = await screen.findByRole("button", { name: "Design with AI (MCP)" });
    expect(screen.getAllByRole("button", { name: "Design with AI (MCP)" })).toHaveLength(1);
    expect(button.nextElementSibling?.textContent).toBe("Import from file");
    expect(button.compareDocumentPosition(screen.getByRole("heading", { name: "Designs", level: 2 })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.click(button);
    expect(await screen.findByRole("heading", { name: "Design with AI (MCP)", level: 1 })).toBeTruthy();
    cleanup();
    render(<Harness api={{ ...mockApi({ designs: [kitchen] }), linkStatus: undefined }} hass={fakeHass()} />);
    await screen.findByRole("heading", { name: "Designs", level: 2 });
    expect(screen.queryByRole("button", { name: "Design with AI (MCP)" })).toBeNull();
  });

  it("shows blocked and gone panels under the first run's empty state too (HA-162)", async () => {
    const found: FoundPanel[] = [{ panel_id: "lab-x", via: "ha_mqtt", state: "waiting", ignored: false, heard: false }];
    render(<Harness api={mockApi({ found })} hass={fakeHass()} />);
    expect(await screen.findByText("A screen for your wall")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Forget lab-x" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Diagnostics" })).toBeTruthy();
  });

  it("adds a panel by the code on its glass (SEC-36)", async () => {
    const api = mockApi({ found: [{ panel_id: "new-1", name: null, via: "ws", state: "waiting", ignored: false, heard: true, code: true }] });
    const addPanel = vi.spyOn(api, "addPanel");
    render(<Harness api={api} hass={fakeHass()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Add new-1" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Add new-1" }));
    const add = dialog.getByRole("button", { name: "Add" }) as HTMLButtonElement;
    expect(add.disabled).toBe(true);
    const code = dialog.getByLabelText("Code on the panel") as HTMLInputElement;
    fireEvent.input(code, { target: { value: "111 111" } });
    fireEvent.keyDown(code, { key: "Enter" });
    fireEvent.keyDown(code, { key: "Enter" });
    expect((await dialog.findByRole("alert")).textContent).toContain("The code did not match");
    expect(addPanel).toHaveBeenCalledTimes(1);
    expect(dialog.queryByLabelText("Connection")).toBeNull(); // HTTP alone: nothing to pick
    fireEvent.input(dialog.getByLabelText("Code on the panel"), { target: { value: "123 456" } });
    fireEvent.click(add);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(addPanel).toHaveBeenLastCalledWith({ panel_id: "new-1", name: null, area_id: null, code: "123456" });
  });

  it("takes the code of an added panel that lost its login on its own row, and asks for no name or room", async () => {
    const api = mockApi({ designs: [kitchen], panels: [{ panel_id: "hall", name: "Hall", area_id: null, status: "offline", board: null }], found: [{ panel_id: "hall", name: "Hall", via: "ws", state: "waiting", ignored: false, again: true, heard: true, code: true }] });
    const addPanel = vi.spyOn(api, "addPanel");
    render(<Harness api={api} hass={fakeHass()} />);
    expect(await screen.findByText(/Was disconnected and shows a code/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Add Hall" })).toBeNull(); // one row for one panel
    fireEvent.click(screen.getByRole("button", { name: "Enter the code of Hall" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Connect “Hall” again" }));
    expect(dialog.queryByLabelText("Name")).toBeNull();
    expect(dialog.queryByLabelText("Room")).toBeNull();
    fireEvent.input(dialog.getByLabelText("Code on the panel"), { target: { value: "123 456" } });
    fireEvent.click(dialog.getByRole("button", { name: "Connect" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(addPanel).toHaveBeenLastCalledWith({ panel_id: "hall", code: "123456" });
    expect(screen.queryByText(/Was disconnected and shows a code/)).toBeNull();
  });

  it("adds a panel over HTTPS unless the person picks HTTP, where both exist (SEC-37)", async () => {
    const api = mockApi({ found: [{ panel_id: "new-1", name: null, via: "ws", state: "waiting", ignored: false, heard: true, code: true, both: true }] });
    const addPanel = vi.spyOn(api, "addPanel");
    render(<Harness api={api} hass={fakeHass()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Add new-1" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Add new-1" }));
    const connection = dialog.getByLabelText("Connection") as HTMLSelectElement;
    expect(connection.value).toBe("https");
    fireEvent.change(connection, { target: { value: "http" } });
    fireEvent.input(dialog.getByLabelText("Code on the panel"), { target: { value: "123456" } });
    fireEvent.click(dialog.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(addPanel).toHaveBeenLastCalledWith({ panel_id: "new-1", name: null, area_id: null, code: "123456", connection: "http" }));
  });

  it("forgets every panel not heard from, after asking", async () => {
    const gone = (id: string): FoundPanel => ({ panel_id: id, via: "ha_mqtt", state: "waiting", ignored: false, heard: false });
    render(<Harness api={mockApi({ found: [gone("lab-x"), gone("lab-y")] })} hass={fakeHass()} />);
    fireEvent.click(await screen.findByRole("button", { name: /Forget all \(2\)/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Forget" }));
    await waitFor(() => expect(screen.queryByText("lab-x")).toBeNull());
    await waitFor(() => expect(screen.queryByRole("button", { name: /Forget all/ })).toBeNull());
  });

  it("shows who is signed in and unlinks after asking, then invites to connect again (HA-42, HA-163)", async () => {
    const unlinkAccount = vi.fn(async () => {});
    const api = { ...mockApi(), account: async () => ({ entry_id: "e1", name: "Alex", state: "signed_in" as const }), unlinkAccount };
    render(<Harness api={api} hass={fakeHass()} />);
    expect(await screen.findByText("Signed in as Alex")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Unlink" }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Unlink" }));
    await waitFor(() => expect(screen.queryByText("Signed in as Alex")).toBeNull());
    expect(unlinkAccount).toHaveBeenCalledOnce();
    expect(screen.getByRole("region", { name: "LumiLang account" }).textContent).toContain("Optional, for AI and store");
  });

  it("invites to connect the account with one press, and says who signed in (HA-163)", async () => {
    let linked = false;
    const account = async () => (linked ? { entry_id: "e1", name: "Alex", state: "signed_in" as const } : null);
    const accountSignIn = vi.fn(async () => { linked = true; return { state: "done" as const }; });
    vi.spyOn(window, "open").mockReturnValue(null);
    render(<Harness api={{ ...mockApi(), account, accountSignIn }} hass={fakeHass()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Connect LumiLang account" }));
    expect(await screen.findByText("Signed in as Alex")).toBeTruthy();
    expect(accountSignIn).toHaveBeenCalledOnce();
  });

  it("offers a new sign-in when it has lapsed, and does not call an unconfirmed account signed in (HA-163)", async () => {
    const lapsed = { ...mockApi(), account: async () => ({ entry_id: "e1", name: "Alex", state: "signed_out" as const }), accountSignIn: async () => ({ state: "done" as const }) };
    render(<Harness api={lapsed} hass={fakeHass()} />);
    expect(await screen.findByRole("button", { name: "Sign in again" })).toBeTruthy();
    cleanup();
    render(<Harness api={{ ...mockApi(), account: async () => ({ entry_id: "e1", name: "Alex", state: "unreachable" as const }) }} hass={fakeHass()} />);
    expect(await screen.findByText(/not reachable/)).toBeTruthy();
    expect(screen.queryByText("Signed in as Alex")).toBeNull();
  });

  it("Diagnostics names each check and its fix, from the foot of Displays", async () => {
    const base = mockApi({ panels: [panel] });
    const api = { ...base, diagnostics: async () => ({ ...(await base.diagnostics()), panels: [{ ...panel, screen: false, dn: "unreadable" as const }] }) };
    render(<Harness api={api} hass={fakeHass()} />);
    expect(await screen.findByText(/LumiLang 0\.2\.0/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Diagnostics" }));
    expect(await screen.findByText("Home Assistant's MQTT broker is connected.")).toBeTruthy();
    expect(screen.getByText("The broker doesn't let Home Assistant read disp/p1/dn/# for Kitchen panel.")).toBeTruthy();
    expect(screen.getByText(/Grant Home Assistant's MQTT account read on disp\/\+\/dn\/#/)).toBeTruthy();
    expect(screen.getByText("Home Assistant hasn't sent Kitchen panel a screen.")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Download" }) as HTMLButtonElement).disabled).toBe(false);
    // Each problem carries its one action, and the page says where it is (its back arrow goes to the Panels section).
    expect(screen.getAllByRole("link", { name: "Open live view" })[0].getAttribute("href")).toBe("?mirror=p1");
    expect(screen.getByRole("heading", { level: 1, name: "Diagnostics" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Panels" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Displays" })).toBeTruthy();
  });

  it("Diagnostics deletes what this Home Assistant sent", async () => {
    const base = mockApi({ panels: [panel] });
    let sent = 2;
    const deleteSetupData = vi.fn(async () => {
      const deleted = sent;
      sent = 0;
      return { sent: 0, undeleted: 0, deleted, failed: 0 };
    });
    const api = { ...base, deleteSetupData, diagnostics: async () => ({ ...(await base.diagnostics()), setup_data: { sent, undeleted: 0 } }) };
    render(<Harness api={api} hass={fakeHass()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Diagnostics" }));
    expect(await screen.findByText(/This Home Assistant has sent 2 board identification records/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(screen.getByText(/Deletes the 2 setup records this Home Assistant sent when a board was identified/)).toBeTruthy();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("2 setup records this Home Assistant sent were deleted.")).toBeTruthy();
    expect(deleteSetupData).toHaveBeenCalledOnce();
    expect(screen.getByText("This Home Assistant has sent no board identification records.")).toBeTruthy();
  });

  it("says when an added panel was last heard from, not just offline", async () => {
    const quiet: Panel = { ...panel, status: "unknown", last_seen: "2026-10-01T09:30:00Z" };
    render(<Harness api={mockApi({ panels: [quiet, { ...panel, panel_id: "p2", name: "New", status: "unknown" }] })} hass={fakeHass()} />);
    expect(await screen.findByText(/^Not heard from since /)).toBeTruthy();
    expect(screen.getByText("Not heard from yet")).toBeTruthy();
  });

  it("offers a live view of each panel", async () => {
    render(<Harness api={mockApi({ designs: [kitchen], panels: [panel] })} hass={fakeHass()} />);
    const link = await screen.findByRole("link", { name: "Open live view" });
    expect(link.getAttribute("href")).toBe("?mirror=p1");
  });

  it("names every toolbar button by what it does", async () => {
    render(<Harness api={nativeApi({ designs: [kitchen] })} hass={fakeHass()} start="/design/k1" />);
    await screen.findByLabelText("Rename design");
    for (const b of document.querySelectorAll<HTMLElement>(".top button, .top select, .top input")) {
      expect(b.getAttribute("aria-label"), b.outerHTML.slice(0, 80)).toBeTruthy();
      expect(b.getAttribute("title"), b.outerHTML.slice(0, 80)).toBeTruthy();
    }
    // The rest is one ⋮ away, each named by what it does.
    fireEvent.click(screen.getByRole("button", { name: "More actions" }));
    expect((await screen.findAllByRole("menuitem")).map((m) => m.textContent)).toEqual(["Compare panel models", "Preview in light mode", "Add a saved AI screen as a page", "History", "Themes", "Install a panel"]);
  });

  it("says the glass's size in the bar and changes size and type from there (HA-57)", async () => {
    render(<Harness api={nativeApi({ designs: [kitchen] })} hass={fakeHass()} start="/design/k1" />);
    await screen.findByLabelText("Rename design");
    fireEvent.click(screen.getByRole("button", { name: /^Screen size and type: \d+ × \d+$/ }));
    expect(await screen.findByRole("radiogroup", { name: "Screen size and type" })).toBeTruthy();
  });

  it("chooses a layout for the screen or for one page, and names the ones this board can't show", async () => {
    const api = mockApi({ designs: [kitchen] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await screen.findByLabelText("Rename design");
    const top = document.querySelector<HTMLSelectElement>("#df-d-layout")!;
    expect([...top.options].map((o) => [o.value, o.textContent])).toEqual([["", "Grid, in pages"], ["flow", "One design for every screen size"], ["scroll", "Scrolling grid"], ["carousel", "Carousel"], ["hero", "A large first tile above a grid"], ["list", "A scrolling list"], ["split", "A tall first tile beside a grid"], ["sections", "Sections with headings"], ["bedside", "A bedside clock over round keys"]]);
    fireEvent.change(top, { target: { value: "carousel" } });
    await waitFor(() => expect(document.querySelector<HTMLSelectElement>("#df-d-layout")!.value).toBe("carousel"));
    const page = document.querySelector<HTMLSelectElement>("#df-p-layout")!;
    expect(page.options[0].textContent).toBe("As the screen: Carousel");
    fireEvent.change(page, { target: { value: "list" } });
    await waitFor(() => expect(document.querySelector<HTMLSelectElement>("#df-p-layout")!.value).toBe("list"));
    fireEvent.change(document.querySelector<HTMLSelectElement>("#df-p-layout")!, { target: { value: "" } });
    await waitFor(() => expect(document.querySelector<HTMLSelectElement>("#df-p-layout")!.value).toBe(""));
  });

  it("keeps one tile at a time on a display that chose it, said as no longer offered, and offers it nowhere else (HA-58)", async () => {
    const api = mockApi({ designs: [{ ...kitchen, layout: "focus" }] });
    render(<Harness api={api} hass={fakeHass()} start="/design/k1" />);
    await screen.findByLabelText("Rename design");
    const top = document.querySelector<HTMLSelectElement>("#df-d-layout")!;
    expect(top.value).toBe("focus");
    expect(top.selectedOptions[0].textContent).toBe("One tile at a time (no longer offered)");
    fireEvent.change(top, { target: { value: "hero" } });
    await waitFor(() => expect([...document.querySelector<HTMLSelectElement>("#df-d-layout")!.options].some((o) => o.value === "focus")).toBe(false));
    expect((await api.getDesign("k1")).layout).toBe("focus"); // nothing changes until it is saved
  });

  it("says so in the option and the checks when the glass can't show a layout as asked", async () => {
    render(<Harness api={mockApi({ designs: [{ ...kitchen, board: "gc9a01", layout: "scroll" }] })} hass={fakeHass()} start="/design/k1" />);
    await screen.findByLabelText("Rename design");
    const top = document.querySelector<HTMLSelectElement>("#df-d-layout")!;
    expect(top.selectedOptions[0].textContent).toBe("Scrolling grid (not on this panel)");
    fireEvent.click(document.querySelector(".checks")!);
    expect((await screen.findAllByText("Scrolling grid needs a rectangular screen: this round one shows one tile at a time.")).length).toBeGreaterThan(0);
  });

  it("says in the option that a board without touch shows a carousel as pages", async () => {
    const epd = { ...FALLBACK_BOARDS[0], id: "nm-epd-420", name: "NM-EPD-420", w: 400, h: 300, dpi: 119, color: "bwr", kind: "epaper" as const, touch: false };
    render(<Harness api={mockApi({ designs: [{ ...kitchen, board: "nm-epd-420", layout: "carousel" }], boards: [...FALLBACK_BOARDS, epd] })} hass={fakeHass()} start="/design/k1" />);
    await screen.findByLabelText("Rename design");
    await waitFor(() => expect(document.querySelector<HTMLSelectElement>("#df-d-layout")!.selectedOptions[0].textContent).toBe("Carousel (no touch here: shown as pages)"));
  });

  it("puts a display on a panel from its card, and takes it off again", async () => {
    const api = mockApi({ designs: [kitchen], panels: [panel] });
    render(<Harness api={api} hass={fakeHass()} />);
    fireEvent.click(await screen.findByRole("button", { name: "More actions for Kitchen" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Show on a panel…" }));
    const dlg = await screen.findByRole("dialog");
    fireEvent.click(within(dlg).getByRole("option", { name: /Kitchen panel/ }));
    await waitFor(async () => expect((await api.listPanels())[0].design_id).toBe("k1"));
    await waitFor(() => expect(within(dlg).getByRole("option", { name: /Kitchen panel/ }).getAttribute("aria-selected")).toBe("true"));
    fireEvent.click(within(dlg).getByRole("option", { name: /Kitchen panel/ }));
    await waitFor(async () => expect((await api.listPanels())[0].design_id ?? null).toBe(null));
  });

  it("shows why a delete failed", async () => {
    const base = mockApi({ designs: [kitchen] });
    const api = { ...base, deleteDesign: async () => { throw new Error("Home Assistant is restarting"); } };
    render(<Harness api={api} hass={fakeHass()} />);
    fireEvent.click(await screen.findByRole("button", { name: "More actions for Kitchen" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("Something went wrong: Home Assistant is restarting")).toBeTruthy();
  });
});

describe("a name is changed where it stands (HA-213)", () => {
  const base = fakeHass();
  const printer = fakeHass({
    states: { ...base.states, "sensor.printer_nozzle": { entity_id: "sensor.printer_nozzle", state: "215", attributes: { friendly_name: "Workshop printer Nozzle temperature", unit_of_measurement: "°C" } } as any },
    entities: { ...base.entities, "sensor.printer_nozzle": { entity_id: "sensor.printer_nozzle", device_id: "p" } },
    devices: { p: { id: "p", name: "Workshop printer" } },
  } as any);
  const titled: Design = { ...kitchen, header: "title", pages: [{ title: "Kitchen", tiles: [{ entity: "light.kitchen_ceiling" }, { entity: "sensor.printer_nozzle" }] }] };
  const field = () => document.querySelector("#df-t-name") as HTMLInputElement;
  const open = async () => {
    render(<Harness api={nativeApi({ designs: [titled] })} hass={printer} start="/design/k1" />);
    await drawn(2);
  };
  const select = async (i: number) => {
    fireEvent.click(tiles()[i]);
    await waitFor(() => expect(tiles()[i].classList.contains("sel")).toBe(true));
  };
  const typeIn = (text: string, key: string) => {
    const input = document.querySelector(".inline-name") as HTMLInputElement;
    expect(input).toBeTruthy();
    fireEvent.input(input, { target: { value: text } });
    fireEvent.keyDown(input, { key });
  };

  it("F2 on the selected tile edits its name there: Enter keeps it, and the side panel shows it", async () => {
    await open();
    await select(0);
    expect(document.querySelector(".inline-name")).toBeNull();
    fireEvent.keyDown(tiles()[0], { key: "F2" });
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeTruthy());
    typeIn("Ceiling light", "Enter");
    await waitFor(() => expect(field().value).toBe("Ceiling light"));
    expect(document.querySelector(".inline-name")).toBeNull();
  }, 30000);

  it("Escape throws the edit away, and an empty field goes back to the generated name", async () => {
    await open();
    await select(0);
    fireEvent.keyDown(tiles()[0], { key: "F2" });
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeTruthy());
    typeIn("Nope", "Escape");
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeNull());
    expect(field().value).toBe("");
    fireEvent.input(field(), { target: { value: "Mine" } });
    fireEvent.change(field(), { target: { value: "Mine" } });
    await waitFor(() => expect(field().value).toBe("Mine"));
    fireEvent.keyDown(tiles()[0], { key: "F2" });
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeTruthy());
    typeIn("", "Enter");
    await waitFor(() => expect(field().value).toBe(""));
  }, 30000);

  it("the keyboard reaches it: F2 on a tile edits its name", async () => {
    await open();
    fireEvent.keyDown(tiles()[1], { key: "F2" });
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeTruthy());
    expect((document.querySelector(".inline-name") as HTMLInputElement).value).toBe("Workshop printer Nozzle temperature");
    typeIn("Hot end", "Enter");
    await waitFor(() => expect(field().value).toBe("Hot end"));
  }, 30000);

  it("keeping the generated name unchanged makes no typed name of it", async () => {
    await open();
    await select(1);
    fireEvent.keyDown(tiles()[1], { key: "F2" });
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeTruthy());
    fireEvent.keyDown(document.querySelector(".inline-name")!, { key: "Enter" });
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeNull());
    expect(field().value).toBe("");
  }, 30000);

  it("the page title has a pencil on the header's band and is edited there", async () => {
    await open();
    fireEvent.keyDown(tiles()[0], { key: "F2" });
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeTruthy());
    fireEvent.keyDown(document.querySelector(".inline-name")!, { key: "Escape" });
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeNull());
    await waitFor(() => expect(document.querySelector(".band-pen")).toBeTruthy());
    fireEvent.click(document.querySelector(".band-pen")!); // behind the title's text
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeTruthy());
    expect((document.querySelector(".inline-name") as HTMLInputElement).value).toBe("Kitchen");
    typeIn("Hob corner", "Enter");
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeNull());
    fireEvent.click(document.querySelector(".band-pen")!);
    await waitFor(() => expect((document.querySelector(".inline-name") as HTMLInputElement)?.value).toBe("Hob corner"));
  }, 30000);

  it("the side panel offers the short and the full name, one tap each, where they differ", async () => {
    await open();
    await select(1);
    const group = await screen.findByRole("group", { name: "Names to choose" });
    fireEvent.click(within(group).getByRole("button", { name: /Short name: Nozzle temperature/ }));
    await waitFor(() => expect(field().value).toBe("Nozzle temperature"));
    fireEvent.click(within(group).getByRole("button", { name: /Full name: Workshop printer Nozzle temperature/ }));
    await waitFor(() => expect(field().value).toBe("Workshop printer Nozzle temperature"));
    await select(0);
    expect(screen.queryByRole("group", { name: "Names to choose" })).toBeNull(); // "Ceiling": no short name
  }, 30000);

  it("a tile just added says its name can be changed, and nothing opens by itself", async () => {
    const { HitTile } = await import("../src/editor/HitTile");
    const noop = () => {};
    const view = render(<HitTile index={0} box={{ x: 0, y: 0, w: 200, h: 100 }} s={1} radius={0} label="Hall" selected tabbable
      onPointerDown={noop} onClick={noop} onKeyDown={noop} onHandleDown={noop} onHover={noop} onRename={noop} renameLabel="Rename Hall" offered="Rename" />);
    expect(view.container.querySelector(".tile-pen.offer")?.textContent).toBe("Rename");
    view.unmount();
    await open();
    expect(document.querySelector(".inline-name")).toBeNull();
  }, 30000);

  it("the selected tile's name is marked as editable where the renderer drew it, and a click on it edits there", async () => {
    await open();
    expect(document.querySelector(".name-hit:not(.title)")).toBeNull(); // nothing is marked until a tile is selected
    await select(0);
    await waitFor(() => expect(document.querySelector(".name-hit:not(.title)")).toBeTruthy());
    const mark = document.querySelector(".name-hit:not(.title)") as HTMLElement;
    expect(mark.querySelector("span")).toBeTruthy(); // the dotted line
    fireEvent.click(mark);
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeTruthy());
    const input = document.querySelector(".inline-name") as HTMLInputElement;
    expect(input.value).toBe("Ceiling"); // the text that stands there, to be changed
    expect(input.style.width).not.toBe(""); // where the name stands, over the tile
  }, 30000);

  it("a name typed equal to the generated one stays a typed name", async () => {
    await open();
    await select(1);
    fireEvent.keyDown(tiles()[1], { key: "F2" });
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeTruthy());
    typeIn("Hot end", "Enter");
    await waitFor(() => expect(field().value).toBe("Hot end"));
    fireEvent.keyDown(tiles()[1], { key: "F2" });
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeTruthy());
    typeIn("Workshop printer Nozzle temperature", "Enter"); // the generated name, chosen on purpose: it must not change when that one does
    await waitFor(() => expect(field().value).toBe("Workshop printer Nozzle temperature"));
  }, 30000);

  it("the offer to rename belongs to the tile that was added, also after it moved", async () => {
    await open();
    fireEvent.click(screen.getAllByRole("button", { name: "Add a device here" })[0]);
    await waitFor(() => expect(document.querySelector(".pop")).toBeTruthy());
    fireEvent.input(within(document.querySelector(".pop") as HTMLElement).getByRole("searchbox"), { target: { value: "hood" } });
    fireEvent.click(within(document.querySelector(".pop") as HTMLElement).getByText("Cooker hood"));
    await drawn(3);
    const offered = () => [...document.querySelectorAll("[data-offered]")].map((t) => t.getAttribute("aria-label") ?? "");
    await waitFor(() => expect(offered()).toHaveLength(1));
    expect(offered()[0]).toContain("Cooker hood");
    const added = tiles().find((t) => t.getAttribute("aria-label")!.includes("Cooker hood"))!;
    fireEvent.keyDown(added, { key: "Enter" }); // picked up by the keyboard
    fireEvent.keyDown(added, { key: "ArrowUp" }); // and put in the first cell: every flat index changes
    await waitFor(() => expect(tiles().findIndex((t) => t.getAttribute("aria-label")!.includes("Cooker hood"))).toBe(0));
    expect(offered()).toHaveLength(1);
    expect(offered()[0]).toContain("Cooker hood");
    // Another tile selected: the offer is over.
    fireEvent.click(tiles()[1]);
    await waitFor(() => expect(offered()).toHaveLength(0));
  }, 30000);

  const addHood = async (count: number) => {
    fireEvent.click(screen.getAllByRole("button", { name: "Add a device here" })[0]);
    await waitFor(() => expect(document.querySelector(".pop")).toBeTruthy());
    fireEvent.input(within(document.querySelector(".pop") as HTMLElement).getByRole("searchbox"), { target: { value: "hood" } });
    fireEvent.click(within(document.querySelector(".pop") as HTMLElement).getByText("Cooker hood"));
    await drawn(count);
  };
  /** The tiles whose rename control says so in words: only a selected tile has the control (HitTile). */
  const saying = () => tiles().filter((t) => t.hasAttribute("data-offered") && t.classList.contains("sel"));

  it("the offer is the added tile's alone, also where another tile shows the same device", async () => {
    await open();
    await addHood(3);
    await addHood(4);
    await waitFor(() => expect(saying()).toHaveLength(1));
    const other = tiles().find((t) => t.getAttribute("aria-label")!.includes("Cooker hood") && !t.classList.contains("sel"))!, at = other.dataset.index;
    fireEvent.click(other); // the one that was there before
    await waitFor(() => expect(document.querySelector(`.tile[data-index="${at}"]`)!.classList.contains("sel")).toBe(true));
    expect(saying()).toHaveLength(0);
  }, 30000);

  it("after a reorder no other tile is offered a rename: not the one that now has the added tile's place", async () => {
    await open();
    await addHood(3);
    await waitFor(() => expect(saying()).toHaveLength(1));
    const at = saying()[0].dataset.index;
    expect(at).toBe("2"); // the last of three
    const first = document.querySelector('.tile[data-index="0"]')!;
    fireEvent.keyDown(first, { key: "Enter" }); // the first tile is picked up
    fireEvent.keyDown(document.querySelector('.tile[data-index="0"]')!, { key: "PageDown" }); // and put on a page behind: now it is the last of three
    await waitFor(() => expect(document.querySelector(`.tile.sel[data-index="${at}"]`)?.getAttribute("aria-label")).toContain("Ceiling"));
    expect(saying()).toHaveLength(0);
  }, 30000);

  it("a reorder taken back leaves no other tile offered a rename", async () => {
    await open();
    fireEvent.keyDown(tiles()[0], { key: "Enter" });
    fireEvent.keyDown(tiles()[0], { key: "PageDown" }); // the first tile to a page behind: the printer's is the first now
    await drawn(1);
    turnGlass(-1);
    await waitFor(() => expect(tiles()[0]?.getAttribute("aria-label")).toContain("Nozzle"));
    await addHood(2);
    await waitFor(() => expect(saying()).toHaveLength(1));
    const at = saying()[0].dataset.index;
    const undo = () => fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    undo(); // the added tile
    await drawn(1);
    undo(); // and the reorder: the place of the added tile is the printer's again
    await waitFor(() => expect(document.querySelector(`.tile[data-index="${at}"]`)?.getAttribute("aria-label")).toContain("Nozzle"));
    expect(saying().map((t) => t.getAttribute("aria-label"))).toEqual([]);
  }, 30000);

  it("a long name is kept whole, leaving the field keeps it, and one undo brings the name before it back", async () => {
    await open();
    await select(1);
    const long = "The temperature of the nozzle of the printer that stands on the left bench of the workshop next to the window";
    expect(long.length).toBeGreaterThan(80);
    fireEvent.keyDown(tiles()[1], { key: "F2" });
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeTruthy());
    const input = document.querySelector(".inline-name") as HTMLInputElement;
    expect(input.maxLength).toBe(-1); // a longer name is never cut without a word
    fireEvent.input(input, { target: { value: long } });
    fireEvent.blur(input);
    await waitFor(() => expect(field().value).toBe(long));
    fireEvent.click(screen.getByRole("button", { name: /^Undo/ }));
    await waitFor(() => expect(field().value).toBe(""));
  }, 30000);

  it("an undo with the field open ends it first: the name is taken back from its own tile, no other tile gets it", async () => {
    await open();
    await select(0);
    fireEvent.keyDown(tiles()[0], { key: "Delete" });
    await drawn(1);
    fireEvent.keyDown(tiles()[0], { key: "F2" });
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeTruthy());
    fireEvent.input(document.querySelector(".inline-name")!, { target: { value: "Espresso" } });
    const undo = () => fireEvent.click(screen.getAllByRole("button", { name: /^Undo/ })[0]); // no blur: the test's click leaves the focus
    undo();
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeNull());
    expect(tiles()).toHaveLength(1);
    expect(tiles()[0].getAttribute("aria-label")).not.toContain("Espresso");
    undo();
    await drawn(2);
    expect(tiles().map((t) => t.getAttribute("aria-label")).join()).not.toContain("Espresso");
  }, 30000);

  it("a field left as it was makes no typed name, also when the device was renamed meanwhile", async () => {
    const api = nativeApi({ designs: [{ ...titled }] });
    const view = render(<Harness api={api} hass={printer} start="/design/k1" />);
    await drawn(2);
    await select(1);
    fireEvent.keyDown(tiles()[1], { key: "F2" });
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeTruthy());
    const nozzle = printer.states["sensor.printer_nozzle"];
    const renamed = { ...printer, states: { ...printer.states, "sensor.printer_nozzle": { ...nozzle, attributes: { ...nozzle.attributes, friendly_name: "Workshop printer Hot end" } } } };
    await act(async () => { view.rerender(<Harness api={api} hass={renamed} start="/design/k1" />); await new Promise((r) => setTimeout(r, 600)); });
    fireEvent.keyDown(document.querySelector(".inline-name")!, { key: "Enter" });
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeNull());
    expect(field().value).toBe("");
  }, 30000);

  it("a name the AI gave a tile is a tile name the person renames with the same field", async () => {
    const { readDraft } = await import("../src/editor/AiSheet");
    const answer = JSON.stringify({ pages: [{ title: "Kitchen", tiles: [{ entity: "light.kitchen_ceiling", name: "Ceiling" }, { entity: "sensor.printer_nozzle", name: "Nozzle" }] }] });
    const drafted = readDraft(answer, printer.states, [{ entity: "light.kitchen_ceiling", name: "Ceiling" }, { entity: "sensor.printer_nozzle", name: "Workshop printer Nozzle temperature" }]).pages!;
    expect(drafted[0].tiles.map((t) => t.name)).toEqual(["Ceiling", "Nozzle"]);
    render(<Harness api={nativeApi({ designs: [{ ...titled, pages: drafted }] })} hass={printer} start="/design/k1" />);
    await drawn(2);
    await select(1);
    fireEvent.keyDown(tiles()[1], { key: "F2" });
    await waitFor(() => expect(document.querySelector(".inline-name")).toBeTruthy());
    expect((document.querySelector(".inline-name") as HTMLInputElement).value).toBe("Nozzle");
    typeIn("Hot end", "Enter");
    await waitFor(() => expect(field().value).toBe("Hot end"));
  }, 30000);
});
