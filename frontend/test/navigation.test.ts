// The browser panel across Home Assistant's page changes: a card created again takes over the panel its predecessor parked (WEB-17).
import "../../custom_components/lumilang/frontend/picture_links.js"; // lumilang.js loads it by its address, which the test runner finds only once it knows the file
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import text from "../../custom_components/lumilang/frontend/text.json";

const BUNDLE = `file://${__dirname}/fake-bundle/`;
const PARK_MS = 5 * 60 * 1000;
const wasmBytes = new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0]);
const fetched: string[] = [];
const drawn = vi.fn();
let compiles = 0;
let panelModule: { started: { id: string }[]; closed: { id: string }[]; received: Record<string, string[]> };

beforeAll(async () => {
  customElements.define("home-assistant", class extends HTMLElement {});
  vi.stubGlobal("fetch", async (url: URL | string) => {
    fetched.push(String(url));
    return String(url).includes("text.json") ? new Response(JSON.stringify(text)) : new Response(wasmBytes);
  });
  const compile = WebAssembly.compile;
  vi.spyOn(WebAssembly, "compile").mockImplementation((bytes) => { compiles++; return compile(bytes); });
  HTMLCanvasElement.prototype.getContext = (() => ({
    createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }),
    putImageData() {},
    drawImage: drawn,
  })) as any;
  await import("../../custom_components/lumilang/frontend/lumilang.js" as string);
  panelModule = await import(/* @vite-ignore */ `${BUNDLE}panel.js`);
  await vi.waitFor(() => expect(customElements.get("lumilang-card")).toBeTruthy());
});

afterEach(() => {
  vi.useRealTimers();
  Object.defineProperty(document, "hidden", { value: false, configurable: true });
  document.body.innerHTML = "";
  drawn.mockClear();
});

const info = { url: BUNDLE, fw: "0.1.2", name: "Kitchen", display: { w: 8, h: 4, dpi: 96, shape: "rect" } };
let subscribed = 0;
let reconnected: (() => void)[] = [];
let end: (ev: unknown) => void = () => {};
const hass = {
  language: "en", user: { is_admin: true },
  callWS: async () => info,
  connection: {
    subscribeMessage: async (callback: (ev: unknown) => void) => {
      subscribed++;
      end = callback;
      queueMicrotask(() => callback({ leaf: "dn/lumilang/doc", payload: "{}" }));
      return async () => {};
    },
    addEventListener: (_: string, listener: () => void) => { reconnected.push(listener); },
    removeEventListener: (_: string, listener: () => void) => { reconnected = reconnected.filter((l) => l !== listener); },
  },
};

/** A card of `panel` laid out `width` wide, once it shows a frame. */
async function card(panel = "kiosk", width = 300) {
  const el = document.createElement("lumilang-card") as any;
  el.getBoundingClientRect = () => ({ width });
  el.setConfig({ panel_id: panel });
  el.hass = hass;
  document.body.append(el);
  await vi.waitFor(() => expect(el.shadowRoot.querySelector("canvas").hidden).toBe(false));
  return el;
}

const count = (list: { id: string }[], id: string) => list.filter((one) => one.id === id).length;

describe("a card created again", () => {
  it("fetches and compiles the renderer once", async () => {
    const before = compiles;
    (await card("pan-a")).remove();
    await card("pan-a");
    expect(fetched.filter((url) => url.endsWith("render.wasm"))).toHaveLength(1);
    expect(compiles - before).toBe(1);
  });

  it("takes over the parked panel: no second renderer, no second subscription, the last frame at once", async () => {
    const first = await card("pan-b");
    const [booted, subscriptions] = [panelModule.started.length, subscribed];
    first.remove();
    expect(count(panelModule.closed, "pan-b")).toBe(0);
    drawn.mockClear();
    const second = await card("pan-b");
    expect(panelModule.started.length).toBe(booted);
    expect(subscribed).toBe(subscriptions);
    expect(drawn).toHaveBeenCalledTimes(1);   // the parked frame, until the renderer draws something new
    second.remove();
  });

  it("is sent what arrives while parked once, and nothing again when it takes over", async () => {
    const first = await card("pan-c");
    first.remove();
    end({ leaf: "dn/lumilang/state", payload: "{}" });
    const before = panelModule.received["pan-c"].length;
    (await card("pan-c")).remove();
    expect(panelModule.received["pan-c"].length).toBe(before);
    expect(panelModule.received["pan-c"].filter((leaf) => leaf === "lumilang/doc")).toHaveLength(1);
  });

  it("releases a press its predecessor left held", async () => {
    const { touches } = await import(/* @vite-ignore */ `${BUNDLE}panel.js`);
    const first = await card("pan-d");
    const canvas = first.shadowRoot.querySelector("canvas") as HTMLCanvasElement;
    canvas.setPointerCapture = () => {};
    canvas.getBoundingClientRect = () => ({ left: 0, top: 0, width: canvas.width, height: canvas.height }) as DOMRect;
    canvas.dispatchEvent(Object.assign(new Event("pointerdown"), { clientX: 2, clientY: 1, pointerId: 1 }));
    touches.length = 0;
    first.remove();
    expect(touches).toEqual([[2, 1, false]]);
  });

  it("boots its own renderer for another size, and closes the parked one of that panel", async () => {
    (await card("pan-e", 300)).remove();
    const booted = panelModule.started.length;
    await card("pan-e", 500);
    expect(panelModule.started.length).toBe(booted + 1);
    expect(count(panelModule.closed, "pan-e")).toBe(1);
  });
});

describe("a parked panel", () => {
  it("is closed after its lifetime, and the next card boots a new one", async () => {
    vi.useFakeTimers();
    (await card("pan-g")).remove();
    vi.advanceTimersByTime(PARK_MS - 1);
    expect(count(panelModule.closed, "pan-g")).toBe(0);
    vi.advanceTimersByTime(1);
    expect(count(panelModule.closed, "pan-g")).toBe(1);
    vi.useRealTimers();
    const booted = panelModule.started.length;
    await card("pan-g");
    expect(panelModule.started.length).toBe(booted + 1);
  });

  it("is dropped, not closed, when Home Assistant ends it or its connection comes back", async () => {
    (await card("pan-h")).remove();
    end({ end: "replaced" });
    (await card("pan-i")).remove();
    reconnected.forEach((listener) => listener());
    const booted = panelModule.started.length;
    await card("pan-h");
    await card("pan-i");
    expect(panelModule.started.length).toBe(booted + 2);
    expect(count(panelModule.closed, "pan-h") + count(panelModule.closed, "pan-i")).toBe(0);
  });

  it("is closed when the tab is hidden, as a visible card's is", async () => {
    (await card("pan-j")).remove();
    Object.defineProperty(document, "hidden", { value: true, configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
    expect(count(panelModule.closed, "pan-j")).toBe(1);
  });

  it("is closed, not parked, when a card goes while the tab is hidden", async () => {
    const el = await card("pan-k");
    Object.defineProperty(document, "hidden", { value: true, configurable: true });
    el.remove();
    expect(count(panelModule.closed, "pan-k")).toBe(1);
  });
});
