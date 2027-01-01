/* Adding a display (display-fleet HA-57, HA-58): which glass, with previews or a size of one's own; a name that may be
 * left out; promoted store designs and AI before the layouts. */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import { mockApi } from "../src/api/mock";
import type { Api } from "../src/api/types";
import { boardById, boardsIn, boardsOut, customId, glassOf } from "../src/model/boards";
import { draftOf } from "../src/editor/AiSheet";
import { forgetShots } from "../src/setup/Snapshots";
import { fakeHass, nativeApi } from "./fixtures";

function Harness({ api, hass }: { api: Api; hass: any }) {
  const [path, setPath] = useState("");
  return <><DisplaysApp hass={hass} api={api} narrow={false} path={path} navigate={(p) => setPath(p)} /><output data-testid="path">{path}</output></>;
}

beforeEach(() => {
  forgetShots();
  vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
  vi.stubGlobal("IntersectionObserver", class {
    constructor(private cb: (e: { isIntersecting: boolean; target: Element }[]) => void) {}
    observe(el: Element) { queueMicrotask(() => this.cb([{ isIntersecting: true, target: el }])); }
    unobserve() {}
    disconnect() {}
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const group = (name: string) => within(screen.getByRole("radiogroup", { name }));

async function open(api: Api, hass = fakeHass()) {
  render(<Harness api={api} hass={hass} />);
  fireEvent.click(await screen.findByRole("button", { name: /Add a design/ }));
  return screen.findByRole("dialog", { name: "Which panel will show it?" });
}

describe("which display (HA-57)", () => {
  it("draws the same sample screen on every glass, side by side at one thumbnail width, and Custom last", async () => {
    await open(nativeApi());
    const cards = group("Which panel will show it?").getAllByRole("radio");
    expect(cards.at(-1)!.dataset.board).toBe("custom");
    const glass = cards.slice(0, -1).map((c) => c.querySelector(".glass") as HTMLElement);
    // Each drawn by the panel's renderer, never an HTML copy of a tile.
    await waitFor(() => expect(glass.every((g) => g && g.querySelector('.shotwrap[data-drawn="true"] canvas'))).toBe(true), { timeout: 15000 });
    expect(glass.some((g) => g.querySelector(".tile"))).toBe(false);
    // A thumbnail each, about 200 px wide whatever the board's pixels (the 7" is 800 wide, the 3.5" 480): every choice
    // is in view side by side, and none is drawn larger than its own pixels.
    const w = (id: string) => parseFloat((cards.find((c) => c.dataset.board === id)!.querySelector(".glass") as HTMLElement).style.width);
    expect(w("esp32_8048s070c")).toBeLessThanOrEqual(200);
    expect(w("dlc35010r")).toBeLessThanOrEqual(200);
    expect(w("esp32_8048s070c")).toBeGreaterThan(150);
    expect(w("dlc35010r")).toBeGreaterThan(150);
  }, 20000);

  it("sends the samples' demo devices along: Home Assistant has none of them, and would say each is missing", async () => {
    const api = nativeApi(), compile = vi.spyOn(api, "compile");
    await open(api);
    await waitFor(() => expect(compile.mock.calls.some(([d]) => d.id === "sample")).toBe(true), { timeout: 5000 });
    for (const [d, , opts] of compile.mock.calls.filter(([d]) => d.id === "sample")) {
      for (const tile of d.pages[0].tiles) expect((opts?.sample?.states as Record<string, { state: string }>)[tile.entity!]?.state).toBeTruthy();
    }
  });

  it("draws the samples in the look a new display starts in: light while Home Assistant is light", async () => {
    const api = nativeApi();
    const compile = vi.spyOn(api, "compile");
    await open(api, fakeHass({ themes: { darkMode: false } }));
    await waitFor(() => expect(compile.mock.calls.some(([d]) => d.id === "sample")).toBe(true), { timeout: 5000 });
    expect(compile.mock.calls.filter(([d]) => d.id === "sample").every(([d]) => d.theme === "ha_light")).toBe(true);
  });

  it("goes on without a name, and a custom glass is made with its size and dpi", async () => {
    const api = nativeApi();
    await open(api);
    fireEvent.click(document.querySelector('[data-board="custom"]')!);
    fireEvent.input(screen.getByLabelText("Width (px)"), { target: { value: "1024" } });
    fireEvent.input(screen.getByLabelText("Height (px)"), { target: { value: "600" } });
    fireEvent.input(screen.getByLabelText("Pixels per inch (dpi)"), { target: { value: "170" } });
    expect(document.querySelector('[data-board="custom"]')!.textContent).toContain("15.3 × 9.0 cm");
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Skip" }));
    fireEvent.click(await screen.findByRole("button", { name: "Finish" }));
    await waitFor(async () => expect((await api.listDesigns()).length).toBe(1));
    const [d] = await api.listDesigns();
    expect(d.name).toBe("7.0″ design");
    expect(glassOf(d.board)).toEqual({ w: 1024, h: 600, dpi: 170, shape: "rect" });
    expect(boardById([], d.board)).toMatchObject({ w: 1024, h: 600, dpi: 170, touch: true });
  });

  it("offers the user's own panels first, picks the one showing nothing, and puts the display on it at Finish", async () => {
    const panels = [
      { panel_id: "hall", name: "Hall panel", status: "online" as const, board: "esp32_8048s070c", design_id: null },
      { panel_id: "desk", name: "Desk panel", status: "online" as const, board: "dlc35010r", design_id: null, virtual: true },
    ];
    const api = nativeApi({ panels });
    await open(api);
    const own = group("Your panels").getAllByRole("radio") as HTMLInputElement[];
    expect(own).toHaveLength(1); // a browser panel is not a panel one sets up a display for
    expect(own[0].checked).toBe(true);
    expect(screen.getByText("Online · Shows no design yet")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Skip" }));
    fireEvent.click(await screen.findByRole("button", { name: "Finish" }));
    await waitFor(async () => expect((await api.listDesigns()).find((d) => d.panels.includes("hall"))).toBeTruthy());
    const d = (await api.listDesigns()).find((x) => x.panels.includes("hall"))!;
    expect(d.board).toBe("esp32_8048s070c"); // laid out for the panel picked, not the recommended model
  });

  it("lays the display out on the glass a panel announces when the catalogue lacks its board", async () => {
    const panels = [{ panel_id: "sq", name: "Square panel", status: "online" as const, board: "made_up_480", design_id: null,
      display: { w: 480, h: 480, dpi: 200, shape: "rect" } }];
    const api = nativeApi({ panels });
    await open(api);
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Skip" }));
    fireEvent.click(await screen.findByRole("button", { name: "Finish" }));
    await waitFor(async () => expect((await api.listDesigns()).find((d) => d.panels.includes("sq"))).toBeTruthy());
    const d = (await api.listDesigns()).find((x) => x.panels.includes("sq"))!;
    expect(glassOf(d.board)).toEqual({ w: 480, h: 480, dpi: 200, shape: "rect" }); // not the recommended 480 × 320
  });

  it("Change design on a panel opens Add a design for it, with its room, and the result goes on that panel", async () => {
    const api = nativeApi({ panels: [{ panel_id: "hall", name: "Hall panel", status: "online", board: "esp32_8048s070c", design_id: null, area_id: "kitchen" }] });
    render(<Harness api={api} hass={fakeHass()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Change design" }));
    fireEvent.click(await screen.findByRole("option", { name: /Pick devices for it/ }));
    await screen.findByRole("dialog", { name: "Which panel will show it?" });
    expect((group("Your panels").getByRole("radio") as HTMLInputElement).checked).toBe(true);
    expect((screen.getByLabelText("Room") as HTMLSelectElement).value).toBe("kitchen");
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Skip" }));
    fireEvent.click(await screen.findByRole("button", { name: "Finish" }));
    await waitFor(async () => expect((await api.listDesigns()).some((d) => d.panels.includes("hall"))).toBe(true));
  });

  it("plans for a model, on no panel, when a model is picked instead", async () => {
    const api = nativeApi({ panels: [{ panel_id: "hall", name: "Hall panel", status: "online", board: "esp32_8048s070c", design_id: null }] });
    await open(api);
    fireEvent.click(document.querySelector('[data-board="dlc35010r"]')!);
    expect((group("Your panels").getByRole("radio") as HTMLInputElement).checked).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Skip" }));
    fireEvent.click(await screen.findByRole("button", { name: "Finish" }));
    await waitFor(async () => expect((await api.listDesigns()).some((d) => d.board === "dlc35010r")).toBe(true));
    expect((await api.listDesigns()).every((d) => !d.panels.includes("hall"))).toBe(true);
  });

  it("holds a glass as an id in the editor and as itself in Home Assistant, field for field", () => {
    const stored = { design: { board: { w: 640, h: 400, dpi: 160, shape: "rect", touch: false, color: "epaper", caps: ["while"] } }, other: { board: "dlc35010r" } };
    const held = boardsIn(stored);
    expect(held.other.board).toBe("dlc35010r");
    expect(glassOf(held.design.board as unknown as string)).toEqual(stored.design.board);
    expect(boardsOut(held)).toEqual(stored);
    expect(customId({ dpi: 1, h: 2, w: 3 })).toBe(customId({ w: 3, h: 2, dpi: 1 }));
  });
});

describe("start from (HA-58)", () => {
  it("promotes the designs Home Assistant can fill, then those it cannot yet, then AI, before the layouts", async () => {
    await open(nativeApi());
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    const starts = group("Start from").getAllByRole("radio");
    // Nothing that cannot be made yet is shown: the 3D house waits for the store.
    expect(starts.map((r) => r.dataset.value)).toEqual(["thermostat", "alarm", "media", "energy", "bedside", "weather", "ai"]);
    expect(screen.queryByText("Coming with the store")).toBeNull();
    fireEvent.click(starts[5]);
    expect(starts[5].getAttribute("aria-checked")).toBe("false");
    expect(screen.getByRole("radiogroup", { name: "Layout" })).toBeTruthy();
  });

  it("the weather design is drawn from a demo and not offered until Home Assistant has a weather entity", async () => {
    await open(nativeApi());
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    const weather = group("Start from").getByRole("radio", { name: "Weather" });
    expect(weather.getAttribute("aria-disabled")).toBe("true");
    expect(weather.textContent).toContain("Needs a weather entity");
    fireEvent.click(weather);
    expect(weather.getAttribute("aria-checked")).toBe("false");
  });

  it("the weather design is the house's weather entity on a page of its own, one tile to the glass", async () => {
    const api = nativeApi();
    const hass = fakeHass();
    hass.states["weather.home"] = { entity_id: "weather.home", state: "sunny", attributes: { friendly_name: "Home", temperature: 18 } } as any;
    await open(api, hass);
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    const weather = group("Start from").getByRole("radio", { name: "Weather" });
    expect(weather.getAttribute("aria-disabled")).toBeNull();
    expect(weather.textContent).toContain("From the store");
    fireEvent.click(weather);
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Finish" }));
    await waitFor(async () => expect((await api.listDesigns())[0]?.rev).toBe(2));
    const [d] = await api.listDesigns();
    expect(d.layout).toBe("flow");
    expect(d.pages[0].tiles).toEqual([{ entity: "weather.home", size: "2x2" }]);
  });

  it("a promoted design makes its own pages, then the devices added", async () => {
    const api = nativeApi();
    await open(api);
    fireEvent.change(screen.getByLabelText("Room"), { target: { value: "kitchen" } });
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(group("Start from").getByRole("radio", { name: "Bedside" }));
    expect(group("Layout").queryByRole("radio", { checked: true })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Finish" }));
    await waitFor(async () => expect((await api.listDesigns())[0]?.rev).toBe(2));
    const [d] = await api.listDesigns();
    expect(d.layout).toBe("flow");
    expect(d.pages[0].tiles.map((x) => x.entity ?? `${x.tile} ${x.size}`)).toEqual(["clock 2x2", "light.kitchen_ceiling", "light.kitchen_counter", "switch.coffee"]);
  });

  it("AI makes the display at once and opens the editor asking the person's own assistant, which drafts it", async () => {
    const asked: any[] = [];
    const hass = fakeHass({
      callWS: async (m: any): Promise<any> => {
        asked.push(m);
        if (m.type === "conversation/agent/list") return { agents: [{ id: "conversation.home_assistant", name: "Home Assistant" }, { id: "conversation.claude", name: "Claude" }] };
        if (m.type === "lumilang/draft/devices") return { devices: [{ entity: "light.kitchen_ceiling", name: "Ceiling" }] };
        if (m.type === "lumilang/draft/ask") return { response: { speech: { plain: { speech: 'Here: {"pages": [{"title": "Kitchen", "tiles": [{"entity": "light.kitchen_ceiling", "size": "2x1"}, "light.nope"]}]}' } } } };
        throw { code: "unknown_command", message: "Unknown command." };
      },
    });
    const api = nativeApi();
    await open(api, hass);
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(group("Start from").getByRole("radio", { name: "Create your own with AI" }));
    fireEvent.click(screen.getByRole("button", { name: "Finish" }));
    const sheet = await screen.findByRole("dialog", { name: "Ask AI" });
    expect(asked.some((m) => m.type === "lumilang/draft/ask")).toBe(false);
    fireEvent.input(within(sheet).getByLabelText("What should it show?"), { target: { value: "the kitchen lights" } });
    // The key is off until the assistants are listed.
    await waitFor(() => expect((within(sheet).getByRole("button", { name: "Draft it" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(within(sheet).getByRole("button", { name: "Draft it" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Ask AI" })).toBeNull());
    const process = asked.find((m) => m.type === "lumilang/draft/ask");
    expect(process.agent_id).toBe("conversation.claude");
    expect(process.text).toContain("the kitchen lights");
    // The draft is an unsaved edit: Ceiling is on page 1, the unknown entity is not.
    expect(await screen.findByRole("region", { name: "Unsaved changes" })).toBeTruthy();
    await waitFor(() => expect((document.querySelector("section.center") as HTMLElement).dataset.tiles).toBe("0"));
  });

  it("says how to add an assistant where there is none, and the display stays", async () => {
    const hass = fakeHass({ callWS: async (m: any): Promise<any> => (m.type === "conversation/agent/list" ? { agents: [{ id: "conversation.home_assistant", name: "Home Assistant" }] } : null) });
    const api = nativeApi();
    await open(api, hass);
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(group("Start from").getByRole("radio", { name: "Create your own with AI" }));
    fireEvent.click(screen.getByRole("button", { name: "Finish" }));
    expect(await screen.findByText(/Home Assistant has no AI assistant yet/)).toBeTruthy();
    expect((await api.listDesigns()).length).toBe(1);
  });
});

describe("draftOf", () => {
  it("takes the first spec in an answer, keeps only entities Home Assistant has, and drops empty pages", () => {
    const states = { "light.a": { entity_id: "light.a", state: "on", attributes: {} } };
    expect(draftOf('{"tiles": ["light.a", "light.b"]}', states)).toEqual([{ tiles: [{ entity: "light.a", size: "1x1" }] }]);
    expect(draftOf("no json {here", states)).toBeNull();
    expect(draftOf('{"pages": [{"tiles": ["light.b"]}]}', states)).toBeNull();
  });
});

describe("a browser panel among one's own (HA-154)", () => {
  it("is offered once Home Assistant knows its size, with that size", async () => {
    const panel = { status: "online", board: "wasm32", design_id: null, virtual: true } as const;
    const api = mockApi({ panels: [
      { ...panel, panel_id: "v1", name: "Hall tablet", sized: true, display: { w: 1280, h: 800, dpi: 96, shape: "rect" } },
      { ...panel, panel_id: "v2", name: "Never opened", sized: false, display: { w: 320, h: 240, dpi: 167, shape: "rect" } },
    ] });
    await open(api);
    const own = await screen.findByRole("radiogroup", { name: "Your panels" });
    expect(own.textContent).toContain("Hall tablet");
    expect(own.textContent).toContain("Browser, 1280 × 800 px");
    expect(own.textContent).not.toContain("Never opened");
    expect((within(own).getByRole("radio") as HTMLInputElement).checked).toBe(true);
    // Its design is proposed under its name: it said 3.6″, the recommended board's inches, of a computer's screen (HA-306).
    expect((screen.getByLabelText("Name") as HTMLInputElement).placeholder).toBe("Hall tablet");
  });

  it("is named in the note that this browser is one, not by its id (HA-306)", async () => {
    localStorage.setItem("lumilang_panel_id", "v1");
    try {
      const api = mockApi({ panels: [{ panel_id: "v1", name: "Hall tablet", status: "online", board: "wasm32", design_id: null, virtual: true, sized: true }] });
      render(<Harness api={api} hass={fakeHass()} />);
      expect(await screen.findByText(/This browser is the panel “Hall tablet”/)).toBeTruthy();
    } finally { localStorage.removeItem("lumilang_panel_id"); }
  });
});
