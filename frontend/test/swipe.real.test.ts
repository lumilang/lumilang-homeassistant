// The browser panel's pointer handler over the vendored renderer and its own tree: a drag on a control stays the
// control's, any other sideways drag turns the page (HA-60).
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import text from "../../custom_components/lumilang/frontend/text.json";
import { ownsDrag } from "../src/editor/PanelPreview";

// Under node_modules: Vite loads the bundle from there as it is.
const dir = mkdtempSync(join(__dirname, "../node_modules/.swipe-"));
let startPanel: any, wasm: WebAssembly.Module;

beforeAll(async () => {
  execFileSync("tar", ["-xzf", join(__dirname, "../../custom_components/lumilang/vendor/virtual-panel.tgz"), "-C", dir]);
  ({ startPanel } = await import(/* @vite-ignore */ join(dir, "panel.js")));
  wasm = await WebAssembly.compile(readFileSync(join(dir, "render.wasm")));
  customElements.define("home-assistant", class extends HTMLElement {});
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify(text)));
  await import("../../custom_components/lumilang/frontend/lumilang.js" as string);
  await vi.waitFor(() => expect(customElements.get("lumilang-card")).toBeTruthy());
});

afterAll(() => rmSync(dir, { recursive: true, force: true }));

const changes = { change: { emit: "set" }, release: { emit: "rel" } };
const DOC = {
  lumilang: 1, id: "d", on: { swipe: { left: { emit: "page.next" }, right: { emit: "page.prev" } } },
  root: { type: "col", id: "root", width: "fill", height: "fill", gap: "2mm", children: [
    { type: "slider", id: "s", width: "fill", height: "12mm", value: 50, on: changes },
    { type: "arc", id: "a", width: "30mm", height: "30mm", value: 50, on: changes },
    { type: "button", id: "b", width: "fill", height: "15mm", text: "Go", on: { tap: { emit: "go" } } },
  ] },
};

async function glass() {
  const said: { v: string; from?: string; value?: number }[] = [];
  const hear = (leaf: string, body: string) => { if (leaf.endsWith("lumilang/emit")) said.push(JSON.parse(body)); };
  const panel = await startPanel({ module: wasm, id: "x", display: { w: 480, h: 480, dpi: 170, shape: "rect", color: 16 },
    transport: { connect: async () => {}, close() {}, publish: hear } });
  panel.receive("lumilang/doc", JSON.stringify(DOC));
  let t = 0;
  const frames = async (n: number) => { for (let i = 0; i < n; i++) await panel.frame((t += 30) && 30); };
  await frames(3);
  const card: any = document.createElement("lumilang-card");
  card._panel = panel;
  card._session = { screen: { doc: DOC, page: 0 }, id: "x", conn: { sendMessagePromise: async (m: any) => hear(m.leaf, m.payload) } };
  const canvas: HTMLCanvasElement = card._canvas;
  [canvas.width, canvas.height] = [480, 480];
  canvas.getBoundingClientRect = () => ({ left: 0, top: 0, width: 480, height: 480 }) as DOMRect;
  canvas.setPointerCapture = () => {};
  const pointer = async (type: string, x: number, y: number) => {
    canvas.dispatchEvent(new PointerEvent(type, { clientX: x, clientY: y, buttons: type === "pointerup" ? 0 : 1 }));
    await frames(2);
  };
  const drag = async (x0: number, x1: number, y: number) => {
    await pointer("pointerdown", x0, y);
    for (let i = 1; i <= 8; i++) await pointer("pointermove", x0 + ((x1 - x0) * i) / 8, y);
    await pointer("pointerup", x1, y);
    await frames(6);
  };
  const middle = (id: string) => { const n = panel.tree().find((r: any) => r.name === id); return { x: n.x + n.w / 2, y: n.y + n.h / 2 }; };
  return { panel, said, drag, middle };
}

describe("a sideways drag on the real renderer", () => {
  it("stays a slider's and an arc's: their value moves, the page does not turn", async () => {
    for (const id of ["s", "a"]) {
      const g = await glass(), at = g.middle(id);
      if (id === "a") at.y = g.panel.tree().find((r: any) => r.name === id).y + 6; // an arc is held on its ring, at the top
      expect(ownsDrag(g.panel.tree(), at.x, at.y)).toBe(true);
      await g.drag(at.x + 30, at.x - 30, at.y);
      expect(g.said.map((e) => e.v)).not.toContain("page.next");
      expect(g.said.length).toBeGreaterThan(0);
      for (const e of g.said) expect(e.value, JSON.stringify(g.said)).toBeGreaterThan(20);
    }
  });

  it("turns the page from a button or bare glass, and presses nothing", async () => {
    for (const y of [undefined, 470]) {
      const g = await glass(), at = g.middle("b");
      await g.drag(400, 100, y ?? at.y);
      expect(g.said.map((e) => e.v)).toEqual(["page.next"]);
    }
  });
});
