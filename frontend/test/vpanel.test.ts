// lumilang.js's live view as a page, and this browser as a panel: their frame, strings and exits (docs/ux).
import "../../custom_components/lumilang/frontend/picture_links.js"; // lumilang.js loads it by its address, which the test runner finds only once it knows the file
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import text from "../../custom_components/lumilang/frontend/text.json";

const BUNDLE = `file://${__dirname}/fake-bundle/`;
let fitScale: (w: number, h: number, aw: number, ah: number) => number;
let glassFor: (...a: any[]) => any;
let relay: (...a: any[]) => any;
let sizeOf: (w: number, h: number) => { w: number; h: number };

beforeAll(async () => {
  customElements.define("home-assistant", class extends HTMLElement {});
  vi.stubGlobal("fetch", async (url: URL | string) =>
    String(url).endsWith("text.json") ? new Response(JSON.stringify(text)) : new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
  HTMLCanvasElement.prototype.getContext = (() => ({
    createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }),
    putImageData() {},
  })) as any;
  const mod: any = await import("../../custom_components/lumilang/frontend/lumilang.js" as string);
  fitScale = mod.fitScale;
  glassFor = mod.glassFor;
  sizeOf = mod.sizeOf;
  relay = mod.relay;
  await vi.waitFor(() => expect(customElements.get("lumilang-card")).toBeTruthy());
});

afterEach(() => {
  document.body.innerHTML = "";
  localStorage.clear();
  history.replaceState(null, "", "/");
});

describe("fitScale", () => {
  it("keeps whole-number zoom where it wastes little room", () => {
    expect(fitScale(320, 240, 700, 500)).toBe(2); // 2.08
    expect(fitScale(320, 240, 358, 700)).toBe(1); // 1.12
    expect(fitScale(320, 240, 1000, 900)).toBe(3);
  });
  it("fits exactly where whole numbers would leave the screen small", () => {
    expect(fitScale(320, 240, 608, 700)).toBeCloseTo(1.9); // 1/1.9 = 0.53
  });
  it("shrinks a screen larger than the room", () => {
    expect(fitScale(800, 480, 358, 700)).toBeCloseTo(0.4475);
  });
});

const info = { url: BUNDLE, fw: "0.1.2", board_fw: "0.1.2+dev", name: "Kitchen panel", device_id: "dev1", display: { w: 8, h: 4, dpi: 96, shape: "rect" } };
const GPU_BUNDLE = `file://${__dirname}/fake-bundle-gpu/`;

function page(config: Record<string, unknown> | null, user = { is_admin: true }, bundle = BUNDLE, carried = bundle !== BUNDLE,
  callApi: ((method: string, path: string, body?: any) => Promise<any>) | undefined = undefined) {
  let events: ((ev: unknown) => void) | null = null;
  const hass = {
    language: "en", user, callApi,
    callWS: async (msg: any) => (msg.type.endsWith("/bundle") ? { ...info, url: bundle, drawing_modes: carried } : null),
    connection: { subscribeMessage: async (cb: (ev: unknown) => void) => { events = cb; return async () => {}; }, addEventListener() {}, removeEventListener() {} },
  };
  const el = document.createElement(config ? "lumilang-card" : "lumilang-panel") as any;
  if (config) el.setConfig(config);
  document.body.append(el);
  el.hass = hass;
  const root = el.shadowRoot as ShadowRoot;
  return { el, root, q: (s: string) => root.querySelector(s) as HTMLElement, send: (ev: unknown) => events!(ev), connected: () => vi.waitFor(() => expect(events).toBeTruthy()) };
}

describe("the live view page", () => {
  it("has a header with the panel's name and status, a way back and a device page link", async () => {
    const m = page({ mirror: "disp-b2", page: true });
    await m.connected();
    m.send({ status: { online: false, since: "2026-10-02T06:00:00Z", screen: true, source: "broker" } });
    expect(m.el.getAttribute("view")).toBe("live");
    expect(m.q(".bar").hidden).toBe(false);
    expect(m.q("h1").textContent).toBe("Kitchen panel");
    expect(m.q(".st").textContent).toContain("Offline since");
    expect(m.q(".back").getAttribute("aria-label")).toBe("Back");
    expect((m.q(".dev") as HTMLAnchorElement).getAttribute("href")).toBe("/config/devices/device/dev1");
  });

  it("keeps the renderer and firmware detail behind the info button, not in the notes", async () => {
    const m = page({ mirror: "disp-b2", page: true });
    await m.connected();
    m.send({ status: { online: true, screen: true, source: "broker", app: "other" } });
    expect(m.q(".note").textContent).toBe("");
    expect(m.q(".detail").hidden).toBe(true);
    m.q(".info").click();
    expect(m.q(".detail").hidden).toBe(false);
    expect(m.q(".detail").textContent).toContain("firmware 0.1.2+dev");
  });

  it("puts a card's notes under the glass, never over its clock and first row (HA-240)", async () => {
    const m = page({ mirror: "disp-b2" });
    await m.connected();
    m.send({ status: { online: false, since: "2026-10-02T06:00:00Z", screen: true, source: "broker", theme: null } });
    const css = m.root.querySelector("style")!.textContent!;
    const rule = css.match(/\n\s*\.note \{([^}]*)\}/)![1];
    expect(rule).not.toMatch(/position:\s*(absolute|fixed)/);
    const kids = [...m.root.children].filter((c) => c.tagName !== "STYLE");
    expect(kids.indexOf(m.q(".note"))).toBeGreaterThan(kids.indexOf(m.q(".stage")));   // after the glass in the flow
  });

  it("is still a bare card on a dashboard", async () => {
    const m = page({ mirror: "disp-b2" });
    await m.connected();
    expect(m.el.hasAttribute("view")).toBe(false);
    expect(m.q(".bar").hidden).toBe(true);
  });
});

describe("a browser panel's screen size (HA-154, HA-155)", () => {
  const window_ = { w: 300, h: 200, dpi: 96, shape: "rect" };
  const kept = { w: 1280, h: 800, dpi: 96, shape: "rect", color: "rgb565" };

  it("is the stored one, a device's own screen turned as the device is held, else the window", () => {
    expect(glassFor(null, false, window_, false)).toBe(window_);
    expect(glassFor(kept, true, window_, false)).toEqual({ w: 1280, h: 800, dpi: 96, shape: "rect" });
    expect(glassFor(kept, true, window_, true)).toMatchObject({ w: 800, h: 1280 });
    expect(glassFor(kept, false, window_, true)).toMatchObject({ w: 1280, h: 800 });
    expect(sizeOf(3840, 2160)).toEqual({ w: 2400, h: 1350 });
  });

  function asking(extra: Record<string, unknown>) {
    const sent: any[] = [];
    const answer = async (msg: any) => {
      if (msg.type.endsWith("/bundle")) return { ...info, ...extra };
      if (msg.type === "lumilang/panels/list") return { panels: [{ name: "Hall panel", sized: true, virtual: false, display: { w: 480, h: 320, dpi: 165, shape: "rect", color: "rgb565", nodes: 200 } }] };
      sent.push(msg);
      return null;
    };
    const el = document.createElement("lumilang-panel") as any;
    document.body.append(el);
    el.hass = { language: "en", user: { is_admin: true }, callWS: answer, connection: { subscribeMessage: async () => async () => {}, addEventListener() {}, removeEventListener() {} } };
    const q = (s: string) => el.shadowRoot.querySelector(s) as HTMLElement;
    return { el, q, sent };
  }

  it("is asked of a new panel, this device's full screen first, and what is picked is stored", async () => {
    localStorage.setItem("lumilang_panel_id", "v12345678");
    const m = asking({ ask_size: true, size: null });
    await vi.waitFor(() => expect(m.q(".size").hidden).toBe(false));
    const labels = [...m.el.shadowRoot.querySelectorAll(".size label")].map((l: any) => l.textContent);
    expect(labels[0]).toBe(`Full screen of this device · ${screen.width} × ${screen.height}`);
    expect((m.el.shadowRoot.querySelector('.size input[value="screen"]') as HTMLInputElement).checked).toBe(true);
    expect(labels.join()).toContain("Hall panel · 480 × 320");
    expect(labels.join()).toContain("Follow this window");
    (m.q(".size .acts .btn:not(.text)") as HTMLElement).click();
    await vi.waitFor(() => expect(m.sent).toContainEqual({ type: "lumilang/virtual/size", panel_id: "v12345678", size: { ...sizeOf(screen.width, screen.height), turns: true } }));
  });

  it("copies one of the person's panels, and an old panel is never asked", async () => {
    localStorage.setItem("lumilang_panel_id", "v12345678");
    const m = asking({ ask_size: false, size: null });
    await vi.waitFor(() => expect(m.q(".kebab").hidden).toBe(false));
    await new Promise((r) => setTimeout(r, 50));
    expect(m.q(".size").hidden).toBe(true);
    m.q(".kebab").click();
    ([...m.el.shadowRoot.querySelectorAll(".menu button")] as HTMLElement[]).find((b) => b.textContent === "Screen size…")!.click();
    await vi.waitFor(() => expect(m.q(".size").hidden).toBe(false));
    (m.el.shadowRoot.querySelector('.size input[value="panel"]') as HTMLInputElement).checked = true;
    (m.q(".size .acts .btn:not(.text)") as HTMLElement).click();
    await vi.waitFor(() => expect(m.sent[0]?.size).toEqual({ w: 480, h: 320, dpi: 165, shape: "rect", color: "rgb565", nodes: 200 }));
  });
});

describe("this browser as a panel", () => {
  it("does not speak of a live view while a picture waits and nothing is on the glass yet (HA-170)", async () => {
    history.replaceState(null, "", "/lumilang");
    const m = page(null);
    m.el._canvas.hidden = true;
    const before = m.el._say.textContent;
    m.el._showStatus(m.el._gen);
    expect(m.el._say.textContent).toBe(before);
  });

  it("explains what will happen before it starts, with Cancel back to Displays", async () => {
    const m = page(null);
    await vi.waitFor(() => expect(m.q(".intro").hidden).toBe(false));
    expect(m.el.getAttribute("view")).toBe("intro");
    expect(m.q(".intro").textContent).toContain("becomes a panel in Home Assistant");
    expect([...m.root.querySelectorAll(".intro button")].map((b) => b.textContent)).toEqual(["Cancel", "Use this browser as a panel"]);
    const changed = vi.fn();
    window.addEventListener("location-changed", changed);
    (m.root.querySelector(".intro .btn.text") as HTMLElement).click();
    expect(location.pathname).toBe("/lumilang");
    expect(changed).toHaveBeenCalled();
    window.removeEventListener("location-changed", changed);
  });

  it("offers Exit panel mode, which forgets the remembered panel and goes to Displays", async () => {
    localStorage.setItem("lumilang_panel_id", "v12345678");
    const m = page(null);
    await m.connected();
    expect(m.el.getAttribute("view")).toBe("panel");
    m.q(".kebab").click();
    const items = [...m.root.querySelectorAll(".menu button")].map((b) => b.textContent);
    expect(items).toEqual(["Open device page", "Open Displays", "Screen size…", "Exit panel mode"]);
    (m.root.querySelectorAll(".menu button")[3] as HTMLElement).click();
    expect(localStorage.getItem("lumilang_panel_id")).toBeNull();
    expect(location.pathname).toBe("/lumilang");
  });

  it("remembers the panel an address names only once Home Assistant has taken it (HA-240)", async () => {
    const hassFor = (subscribeMessage: any) => ({
      language: "en", user: { is_admin: true },
      callWS: async (msg: any) => (msg.type.endsWith("/bundle") ? { ...info, url: BUNDLE } : null),
      connection: { subscribeMessage, addEventListener() {}, removeEventListener() {} },
    });
    const open = (hass: any) => { const el = document.createElement("lumilang-panel") as any; document.body.append(el); el.hass = hass; return el; };
    history.replaceState(null, "", "/lumilang?panel=p-emu-002");
    const el = open(hassFor(async () => { throw Object.assign(new Error("p-emu-002 is a physical panel's id"), { code: "refused" }); }));
    await vi.waitFor(() => expect(el.shadowRoot.querySelector(".say").textContent).toContain("physical panel"));
    expect(localStorage.getItem("lumilang_panel_id")).toBeNull();
    document.body.innerHTML = "";
    history.replaceState(null, "", "/lumilang?panel=v12345678");
    let taken = false;
    open(hassFor(async () => { taken = true; return async () => {}; }));
    await vi.waitFor(() => expect(taken).toBe(true));
    await vi.waitFor(() => expect(localStorage.getItem("lumilang_panel_id")).toBe("v12345678"));
  });

  it("tells a browser whose panel was removed, and forgets it", async () => {
    localStorage.setItem("lumilang_panel_id", "v12345678");
    const m = page(null);
    await m.connected();
    m.send({ end: "removed" });
    expect(m.q(".say").textContent).toContain("was removed in Home Assistant");
    expect(localStorage.getItem("lumilang_panel_id")).toBeNull();
  });

  it("asks for a panel of its own past the panels waiting on the broker", async () => {
    const asked: [string, any][] = [];
    const callApi = async (_method: string, path: string, body?: any) => {
      asked.push([path, body]);
      if (body?.handler) return { flow_id: "f1", type: "form", step_id: "pick" };  // it opens on panels waiting
      if (body?.panel_id === "other") return { flow_id: "f1", type: "menu", step_id: "user" };
      if (body?.next_step_id !== "virtual") throw { body: { message: "extra keys not allowed" } };  // as the step says
      return { type: "create_entry", description_placeholders: { link: "/lumilang?panel=v12345678" } };
    };
    const m = page(null, { is_admin: true }, BUNDLE, false, callApi);
    await vi.waitFor(() => expect(m.q(".intro").hidden).toBe(false));
    (m.root.querySelectorAll(".intro button")[1] as HTMLElement).click();
    await vi.waitFor(() => expect(location.search).toBe("?panel=v12345678"));
    expect(asked.map(([, body]) => body)).toEqual([
      { handler: "lumilang" }, { panel_id: "other" }, { next_step_id: "virtual" },
    ]);
  });

  it("says how much a page may hold: Home Assistant took it for the smallest board (HA-306)", () => {
    const sent: any[] = [];
    relay({ sendMessagePromise: async (m: any) => { sent.push(m); } }, "v12345678", "lumilang/virtual/connect", {})
      .publish("announce", JSON.stringify({ v: 1, display: { w: 1280, h: 800 } }), { retain: true });
    expect(JSON.parse(sent[0].payload)).toEqual({ v: 1, display: { w: 1280, h: 800, nodes: 200 } });
  });

  it("says what failed in words, and offers a user who may not add a panel no button that fails (HA-306)", async () => {
    const m = page(null, { is_admin: true }, BUNDLE, false, async () => { throw { error: "Response error: 401", status_code: 401, body: "401: Unauthorized" }; });
    await vi.waitFor(() => expect(m.q(".intro").hidden).toBe(false));
    ([...m.root.querySelectorAll(".intro button")].at(-1) as HTMLElement).click();
    await vi.waitFor(() => expect(m.q(".intro .alert")).toBeTruthy());
    expect(m.q(".intro .alert").textContent).toContain("Response error: 401");
    expect(m.q(".intro .alert").textContent).not.toContain("[object");
    document.body.innerHTML = "";
    const kiosk = page(null, { is_admin: false });
    await vi.waitFor(() => expect(kiosk.q(".intro").hidden).toBe(false));
    expect(kiosk.q(".intro").textContent).toContain("Only an administrator");
    expect(kiosk.root.querySelectorAll(".intro button")).toHaveLength(0);
  });

  describe("in full screen (HA-306)", () => {
    const on = (key: string, value: unknown) => Object.defineProperty(document, key, { configurable: true, value });
    afterEach(() => { for (const k of ["fullscreenEnabled", "fullscreenElement"]) delete (document as any)[k]; delete (navigator as any).wakeLock; });

    it("goes there and back from the menu, at any time", async () => {
      localStorage.setItem("lumilang_panel_id", "v12345678");
      on("fullscreenEnabled", true);
      const m = page(null, { is_admin: false });
      await m.connected();
      const items = () => { m.q(".kebab").click(); return [...m.root.querySelectorAll(".menu button")] as HTMLElement[]; };
      const went = (m.el.requestFullscreen = vi.fn(async () => {}));
      items().find((b) => b.textContent === "Full screen")!.click();
      expect(went).toHaveBeenCalledOnce();
      on("fullscreenElement", m.el);
      expect(items().map((b) => b.textContent)).toContain("Leave full screen");
    });

    it("keeps the device's screen on, and lets it go when the panel leaves", async () => {
      localStorage.setItem("lumilang_panel_id", "v12345678");
      const release = vi.fn(async () => {}), request = vi.fn(async () => ({ release }));
      Object.defineProperty(navigator, "wakeLock", { configurable: true, value: { request } });
      const m = page(null);
      await m.connected();
      let full = false;
      const matches = m.el.matches.bind(m.el);
      m.el.matches = (s: string) => (s === ":fullscreen" ? full : matches(s));
      document.dispatchEvent(new Event("fullscreenchange"));
      expect(request).not.toHaveBeenCalled();
      full = true;
      document.dispatchEvent(new Event("fullscreenchange"));
      await vi.waitFor(() => expect(request).toHaveBeenCalledExactlyOnceWith("screen"));
      full = false;
      document.dispatchEvent(new Event("fullscreenchange"));
      await vi.waitFor(() => expect(release).toHaveBeenCalledOnce());
    });
  });

  it("gives a kiosk's user no way to Displays, only out of panel mode", async () => {
    localStorage.setItem("lumilang_panel_id", "v12345678");
    const m = page(null, { is_admin: false });
    await m.connected();
    m.q(".kebab").click();
    expect([...m.root.querySelectorAll(".menu button")].map((b) => b.textContent)).toEqual(["Screen size…", "Exit panel mode"]);
  });
});

describe("the GPU drawing modes (display-fleet WEB-109)", () => {
  it("are offered under the live view's glass where the bundle carries them, Pixel-exact first, and a pick restarts the panel", async () => {
    const fake: any = await import(`${GPU_BUNDLE}panel.js` as string);
    const m = page({ mirror: "disp-b2", page: true }, { is_admin: true }, GPU_BUNDLE);
    await m.connected();
    await vi.waitFor(() => expect(m.q(".modes").hidden).toBe(false));
    const buttons = () => [...m.root.querySelectorAll(".modes button")] as HTMLElement[];
    expect(buttons().map((b) => b.textContent)).toEqual(["Accelerated", "Pixel-exact", "Diff"]);
    expect(buttons().find((b) => b.getAttribute("aria-checked") === "true")?.dataset.mode).toBe("exact");
    expect(fake.listed.at(-1)).toBe(false);
    expect(fake.modes.at(-1)).toBe("exact");
    const before = fake.listed.length;
    buttons()[0].click();
    expect(localStorage.getItem("lumilang-draw-mode:ha-live")).toBe("accelerated");
    await vi.waitFor(() => expect(fake.listed.length).toBeGreaterThan(before));
    expect(fake.listed.at(-1)).toBe(true);
    await vi.waitFor(() => expect(fake.modes.at(-1)).toBe("accelerated"));
  });

  it("are choices in this browser's panel menu", async () => {
    localStorage.setItem("lumilang_panel_id", "v12345678");
    const m = page(null, { is_admin: true }, GPU_BUNDLE);
    await m.connected();
    await vi.waitFor(() => expect((m.el as any)._draw).toBeTruthy());
    m.q(".kebab").click();
    const items = [...m.root.querySelectorAll('.menu [role="menuitemradio"]')];
    expect(items.map((b) => b.textContent)).toEqual(["Drawing: Accelerated", "Drawing: Pixel-exact", "Drawing: Diff"]);
    expect(items[1].getAttribute("aria-checked")).toBe("true");
    expect(m.q(".modes").hidden).toBe(true);
  });

  it("asks for no drawing modes of a bundle that Home Assistant says has none", async () => {
    const elsewhere = `${GPU_BUNDLE}./`; // another address for the same files: the page keeps each bundle by its address
    const m = page({ mirror: "disp-b2", page: true }, { is_admin: true }, elsewhere, false);
    await m.connected();
    await vi.waitFor(() => expect((m.el as any)._panel).toBeTruthy());
    expect(m.q(".modes").hidden).toBe(true);
  });

  it("are not offered where the bundle has none", async () => {
    const m = page({ mirror: "disp-b2", page: true });
    await m.connected();
    expect(m.q(".modes").hidden).toBe(true);
  });
});

describe("which added panels offer Remove (Displays → Panels)", () => {
  it("a browser's panel always does, a physical one only while it isn't online", async () => {
    const { removable } = await import("../src/home/PanelRow");
    const p = { panel_id: "x", name: "x", board: null };
    expect(removable({ ...p, status: "online", virtual: true })).toBe(true);
    expect(removable({ ...p, status: "online" })).toBe(false);
    expect(removable({ ...p, status: "offline" })).toBe(true);
    expect(removable({ ...p, status: "unknown" })).toBe(true);
  });
});
