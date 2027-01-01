// lumilang.js's live view (`mirror`): it says which state holds and offers the next step (docs/user-journeys.md §6).
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

const ROOT = join(__dirname, "../"); // the frontend folder, wherever vitest runs from
const HERE = join(ROOT, "../custom_components/lumilang/frontend");
const BUNDLE = `file://${ROOT}test/fake-bundle/`;

beforeAll(async () => {
  customElements.define("home-assistant", class extends HTMLElement {});
  const text = readFileSync(join(HERE, "text.json"), "utf8");
  vi.stubGlobal("fetch", async (url: URL | string) => {
    const u = String(url);
    if (u.endsWith("text.json")) return new Response(text);
    return new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])); // the smallest wasm module
  });
  HTMLCanvasElement.prototype.getContext = (() => ({
    createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }),
    putImageData() {},
    drawImage() {},
  })) as any;
  await import("../../custom_components/lumilang/frontend/lumilang.js" as string);
  await vi.waitFor(() => expect(customElements.get("lumilang-card")).toBeTruthy());
});

afterEach(() => { document.body.innerHTML = ""; });

function mirror(bundle: () => Promise<unknown>) {
  let events: ((ev: unknown) => void) | null = null;
  const calls: any[] = [];
  const hass = {
    language: "en",
    callWS: async (msg: any) => {
      calls.push(msg);
      return msg.type.endsWith("/bundle") ? bundle() : null;
    },
    connection: {
      subscribeMessage: async (cb: (ev: unknown) => void) => { events = cb; return async () => {}; },
      addEventListener() {}, removeEventListener() {},
    },
  };
  const card = document.createElement("lumilang-card") as any;
  card.setConfig({ mirror: "disp-b2" });
  document.body.append(card);
  card.hass = hass;
  const root = card.shadowRoot as ShadowRoot;
  return {
    calls, root,
    say: () => root.querySelector(".say")!.textContent ?? "",
    note: () => root.querySelector(".note")!.textContent ?? "",
    send: (ev: unknown) => events!(ev),
    connected: () => vi.waitFor(() => expect(events).toBeTruthy()),
  };
}

const info = { url: BUNDLE, fw: "0.1.2", board_fw: null, display: { w: 8, h: 4, dpi: 96, shape: "rect" } };

describe("the live view", () => {
  it("with no screen sent yet says so and sends one", async () => {
    const m = mirror(async () => info);
    await m.connected();
    m.send({ status: { online: true, screen: false, source: "broker" } });
    expect(m.say()).toContain("hasn't sent this panel a screen yet");
    (m.root.querySelector(".say button") as HTMLButtonElement).click();
    await vi.waitFor(() => expect(m.calls.map((c) => c.type)).toContain("lumilang/panels/resend"));
  });

  it("shows a round panel round, and any other whole", async () => { // @req HA-99
    const round = { ...info, display: { w: 8, h: 8, dpi: 96, shape: "round" } };
    for (const [is, radius] of [[round, "50%"], [info, ""]] as const) {
      const m = mirror(async () => is);
      await m.connected();
      expect(m.root.querySelector("canvas")!.style.borderRadius).toBe(radius);
    }
  });

  it("says a panel is offline, and since when", async () => {
    const m = mirror(async () => info);
    await m.connected();
    m.send({ status: { online: false, since: "2026-10-02T06:00:00Z", screen: true, source: "broker" } });
    expect(m.say()).toContain("offline since");
  });

  it("names a panel that isn't added and links to Panels", async () => {
    const m = mirror(async () => { throw { code: "not_added", message: "disp-b2 is not added" }; });
    await vi.waitFor(() => expect(m.say()).toContain("not added to Home Assistant"));
    expect([...m.root.querySelectorAll(".say button")].map((b) => b.textContent)).toEqual(["Open Displays → Panels", "Retry"]);
  });

  it("over the glass, says the broker didn't serve dn/ and the renderer isn't the board's own", async () => {
    const m = mirror(async () => ({ ...info, board_fw: "0.0.9" }));
    await m.connected();
    m.send({ status: { online: true, screen: true, source: "integration" } });
    m.send({ leaf: "dn/lumilang/doc", payload: "{}" });
    await vi.waitFor(() => expect(m.note()).toContain("doesn't let Home Assistant read disp/disp-b2/dn/#"));
    expect(m.note()).toContain("firmware 0.0.9 isn't published");
  });

  it("says the colours may differ when the panel has not said whether it is light or dark", async () => {
    const m = mirror(async () => info);
    await m.connected();
    m.send({ status: { online: true, screen: true, source: "broker", theme: null } });
    m.send({ leaf: "dn/lumilang/doc", payload: "{}" });
    await vi.waitFor(() => expect(m.note()).toContain("doesn't say whether it is light or dark"));
    m.send({ status: { online: true, screen: true, source: "broker", theme: "hearth-light" } });
    await vi.waitFor(() => expect(m.note()).not.toContain("light or dark"));
  });
});
