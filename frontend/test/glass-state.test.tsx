import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import type { Api, Design } from "../src/api/types";
import { WAIT, forgetDownloads } from "../src/editor/PanelPreview";
import { fakeHass, nativeApi } from "./fixtures";

/* What the glass says from the editor's first paint to the renderer's first picture, and when there is none:
 * the wasm's bytes as they come, starting the panel, each failure with a Retry key, and a 1x glass when the 2x one fails. */

const WASM = new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0]);
const kitchen: Design = {
  id: "k1", name: "Kitchen", board: "dlc35010r", area_id: "kitchen", rev: 1,
  pages: [{ title: "Kitchen", tiles: [{ entity: "light.kitchen_ceiling" }, { entity: "switch.coffee" }] }], panels: [],
};
function Harness({ api }: { api: Api }) {
  const [path, setPath] = useState("/design/k1");
  return <DisplaysApp hass={fakeHass()} api={api} narrow={false} path={path} navigate={(p) => setPath(p)} />;
}
const glass = () => document.querySelector(".glass .pstate");
const said = () => glass()?.textContent ?? "";
const canvas = () => document.querySelector(".glass canvas.render") as HTMLCanvasElement;
const ok = () => new Response(WASM, { headers: { "content-length": String(WASM.length) } });
const bundle = async () => import(/* @vite-ignore */ `file://${process.cwd()}/test/fake-bundle/panel.js`);
/** fetch, answered per file: `render.wasm`, `render-2x.wasm`. */
const serve = (by: (file: string) => Promise<Response>) =>
  vi.spyOn(globalThis, "fetch").mockImplementation(async (u) => by(String(u).slice(String(u).lastIndexOf("/") + 1)));
const saved = { ...WAIT };
let dpr = 1;

beforeEach(() => {
  forgetDownloads();
  dpr = globalThis.devicePixelRatio;
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({ putImageData() {} } as any);
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.spyOn(console, "warn").mockImplementation(() => {});
});
afterEach(async () => {
  cleanup();
  vi.restoreAllMocks();
  Object.assign(WAIT, saved);
  (globalThis as any).devicePixelRatio = dpr;
  const b = await bundle();
  b.faults.frame = null;
  b.faults.refuse = false;
});

describe("the glass before its first picture", () => {
  it("says it is loading the renderer, with the bytes come so far, then starts the panel and shows it", async () => {
    let push!: (b: Uint8Array) => void, end!: () => void;
    const body = new ReadableStream<Uint8Array>({ start(c) { push = (b) => c.enqueue(b); end = () => c.close(); } });
    vi.spyOn(WebAssembly, "compile").mockResolvedValue({} as WebAssembly.Module); // 600 kB of zeros is no wasm
    serve(async (f) => (f === "render.wasm" ? new Response(body, { headers: { "content-length": "2400000" } }) : new Response(null, { status: 404 })));
    render(<Harness api={nativeApi({ designs: [kitchen] })} />);
    await waitFor(() => expect(said()).toContain("Loading the panel renderer…"));
    expect(glass()!.getAttribute("role")).toBe("status");
    push(new Uint8Array(600_000));
    await waitFor(() => expect(said()).toContain("600 kB of 2.4 MB"));
    expect((glass()!.querySelector("progress") as HTMLProgressElement).value).toBe(600_000);
    end();
    await waitFor(() => expect(document.querySelectorAll(".glass .tile.hit")).toHaveLength(2));
    expect(glass()).toBeNull();
  });

  it("counts the bytes without a total when HA sends the wasm gzipped", async () => {
    let push!: (b: Uint8Array) => void;
    const body = new ReadableStream<Uint8Array>({ start(c) { push = (b) => c.enqueue(b); } });
    serve(async () => new Response(body, { headers: { "content-length": "395000", "content-encoding": "gzip" } }));
    render(<Harness api={nativeApi({ designs: [kitchen] })} />);
    await waitFor(() => expect(said()).toContain("Loading the panel renderer…"));
    push(new Uint8Array(700_000));
    await waitFor(() => expect(said()).toContain("700 kB"));
    expect(said()).not.toContain(" of ");
    expect(glass()!.querySelector("progress")).toBeNull();
  });

  it("says the panel is starting once the renderer is in hand", async () => {
    serve(async () => ok());
    const api = nativeApi({ designs: [kitchen] });
    let compiled!: () => void;
    const compile = api.compile;
    api.compile = (d, b, o) => new Promise((r) => { compiled = () => r(compile(d, b, o)); });
    render(<Harness api={api} />);
    await waitFor(() => expect(said()).toBe("Starting the panel…"));
    compiled();
    await waitFor(() => expect(glass()).toBeNull());
  });
});

describe("the glass when the renderer can't be had", () => {
  it("says the download failed, with a Retry key that loads it again", async () => {
    let up = false;
    const f = serve(async (file) => { if (!up) throw new TypeError("Failed to fetch"); return file === "render.wasm" ? ok() : new Response(null, { status: 404 }); });
    render(<Harness api={nativeApi({ designs: [kitchen] })} />);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("The panel renderer didn't download.");
    expect(alert.textContent).toContain("render.wasm: Failed to fetch");
    expect(console.error).toHaveBeenCalled();
    up = true;
    const tried = () => f.mock.calls.filter(([u]) => String(u).endsWith("/render.wasm")).length;
    const before = tried();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(document.querySelectorAll(".glass .tile.hit")).toHaveLength(2));
    expect(glass()).toBeNull();
    expect(tried()).toBe(before + 1);
  });

  it("says it timed out when the download brings nothing", async () => {
    WAIT.stallMs = 60;
    serve(async () => new Response(new ReadableStream({ start() {} }), { headers: { "content-length": "1000000" } }));
    render(<Harness api={nativeApi({ designs: [kitchen] })} />);
    expect((await screen.findByRole("alert")).textContent).toContain("The panel renderer took too long.");
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  });

  it("says Home Assistant couldn't provide it, in HA's own words", async () => {
    const api = { ...nativeApi({ designs: [kitchen] }), previewBundle: async () => { throw new Error("virtual panel 0.1.2 is not published"); } };
    render(<Harness api={api} />);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Home Assistant couldn't provide the panel renderer.");
    expect(alert.textContent).toContain("virtual panel 0.1.2 is not published");
  });

  it("says the renderer crashed when its frames keep failing", async () => {
    serve(async () => ok());
    (await bundle()).faults.frame = "unreachable executed";
    render(<Harness api={nativeApi({ designs: [kitchen] })} />);
    const alert = await screen.findByRole("alert", {}, { timeout: 3000 });
    expect(alert.textContent).toContain("The panel renderer crashed.");
    expect(alert.textContent).toContain("unreachable executed");
  });

  it("says the panel refused the document when the first one is refused", async () => {
    serve(async () => ok());
    (await bundle()).faults.refuse = true;
    render(<Harness api={nativeApi({ designs: [kitchen] })} />);
    expect((await screen.findByRole("alert", {}, { timeout: 3000 })).textContent).toContain("The panel refused the document.");
  });

  it("says Home Assistant ended a Try it session that reports an error", async () => {
    serve(async () => ok());
    const api = nativeApi({ designs: [kitchen] });
    api.tryIt = async (_input, onMessage) => { setTimeout(() => onMessage("error", "the design no longer compiles"), 10); return { stop() {}, emit: async () => {} }; };
    render(<Harness api={api} />);
    fireEvent.click(await screen.findByRole("button", { name: /Try it/ }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Home Assistant ended the live session.");
    expect(alert.textContent).toContain("the design no longer compiles");
  });
});

describe("the 2x glass (HA-15)", () => {
  it("shows the 1x picture, and says so, when the 2x renderer fails", async () => {
    (globalThis as any).devicePixelRatio = 2;
    serve(async (f) => { if (f === "render-2x.wasm") throw new TypeError("Failed to fetch"); return ok(); });
    render(<Harness api={nativeApi({ designs: [kitchen] })} />);
    await waitFor(() => expect(document.querySelectorAll(".glass .tile.hit")).toHaveLength(2));
    await waitFor(() => expect(screen.getByRole("note").textContent).toBe("Drawn at standard sharpness."));
    expect(canvas().width).toBe(480);
    expect(glass()).toBeNull();
    expect(console.warn).toHaveBeenCalledWith(expect.stringContaining("the panel's renderer"), expect.stringContaining("1x"), expect.anything());
  });

  it("draws at 1x with no note over the tiles when the bundle has no 2x renderer (404), as the shipped one has none", async () => {
    (globalThis as any).devicePixelRatio = 1;
    serve(async (f) => (f === "render-2x.wasm" ? new Response(null, { status: 404 }) : ok()));
    render(<Harness api={nativeApi({ designs: [kitchen] })} />);
    await waitFor(() => expect(document.querySelectorAll(".glass .tile.hit")).toHaveLength(2));
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByRole("note")).toBeNull();
    expect(canvas().width).toBe(480);
  });

  it("draws at 2x on a 1x screen too", async () => {
    (globalThis as any).devicePixelRatio = 1;
    serve(async () => ok());
    render(<Harness api={nativeApi({ designs: [kitchen] })} />);
    await waitFor(() => expect(canvas().width).toBe(960));
    expect(screen.queryByRole("note")).toBeNull();
  });

  it("never asks for render-2x.wasm when the bundle says it has none, so no page logs a 404", async () => {
    (globalThis as any).devicePixelRatio = 2;
    const f = serve(async () => ok());
    const api = { ...nativeApi({ designs: [kitchen] }), previewBundle: async () => ({ ...(await nativeApi({}).previewBundle("x")), x2: false }) };
    render(<DisplaysApp hass={fakeHass()} api={api} narrow={false} path="" navigate={() => {}} />);
    await waitFor(() => expect(f.mock.calls.map(([u]) => String(u).replace(/.*\//, ""))).toEqual(["render.wasm"]));
    cleanup();
    render(<Harness api={api} />);
    await waitFor(() => expect(document.querySelectorAll(".glass .tile.hit")).toHaveLength(2));
    expect(f.mock.calls.map(([u]) => String(u))).not.toContainEqual(expect.stringContaining("render-2x.wasm"));
    expect(canvas().width).toBe(480);
    expect(screen.queryByRole("note")).toBeNull(); // the norm, not a fault: nothing to say
  });

  it("is fetched when the Displays page opens, before any glass is shown", async () => {
    const f = serve(async () => ok());
    render(<DisplaysApp hass={fakeHass()} api={nativeApi({ designs: [kitchen] })} narrow={false} path="" navigate={() => {}} />);
    await waitFor(() => expect(f.mock.calls.map(([u]) => String(u).replace(/.*\//, ""))).toEqual(["render.wasm", "render-2x.wasm"]));
    expect(document.querySelector("canvas.render")).toBeNull(); // the home: thumbnails, no renderer
  });

  it("shows the 1x picture before the 2x renderer has arrived, then the 2x one", async () => {
    (globalThis as any).devicePixelRatio = 2;
    let sharp!: () => void;
    serve((f) => (f === "render-2x.wasm" ? new Promise((r) => { sharp = () => r(ok()); }) : Promise.resolve(ok())));
    render(<Harness api={nativeApi({ designs: [kitchen] })} />);
    await waitFor(() => expect(document.querySelectorAll(".glass .tile.hit")).toHaveLength(2));
    expect(glass()).toBeNull();
    expect(canvas().width).toBe(480);
    sharp();
    await waitFor(() => expect(canvas().width).toBe(960));
    expect(screen.queryByRole("note")).toBeNull();
  });
});
