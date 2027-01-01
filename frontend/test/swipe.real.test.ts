// The browser panel's pointer handler over the vendored renderer and its own tree: a drag on a control stays the
// control's, any other sideways drag turns the page (HA-60).
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import text from "../../custom_components/lumilang/frontend/text.json";
import { readPress, type Press } from "../src/editor/PanelPreview";

// Under node_modules: Vite loads the bundle from there as it is.
const dir = mkdtempSync(join(__dirname, "../node_modules/.swipe-"));
let startPanel: any, heard: any, wasm: WebAssembly.Module;

beforeAll(async () => {
  execFileSync("tar", ["-xzf", join(__dirname, "../../custom_components/lumilang/vendor/virtual-panel.tgz"), "-C", dir]);
  ({ startPanel } = await import(/* @vite-ignore */ join(dir, "panel.js")));
  wasm = await WebAssembly.compile(readFileSync(join(dir, "render.wasm")));
  customElements.define("home-assistant", class extends HTMLElement {});
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify(text)));
  ({ heard } = (await import("../../custom_components/lumilang/frontend/lumilang.js" as string)) as any);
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

async function glass(doc: object = DOC) {
  const said: { v: string; from?: string; value?: number }[] = [];
  const hear = (leaf: string, body: string) => { if (leaf.endsWith("lumilang/emit")) said.push(JSON.parse(body)); };
  const panel = await startPanel({ module: wasm, id: "x", display: { w: 480, h: 480, dpi: 170, shape: "rect", color: 16 },
    transport: { connect: async () => {}, close() {}, publish: hear } });
  panel.receive("lumilang/doc", JSON.stringify(doc));
  const card: any = document.createElement("lumilang-card");
  let t = 0;
  // A frame as the card's own loop drives it: drawn, then asked whose a press is.
  const frames = async (n: number, ms = 30) => { for (let i = 0; i < n; i++) { await panel.frame((t += ms) && ms); card._framed(ms); } };
  card._panel = panel;
  card._session = { screen: { doc, page: 0 }, id: "x", conn: { sendMessagePromise: async (m: any) => hear(m.leaf, m.payload) } };
  await frames(3);
  const canvas: HTMLCanvasElement = card._canvas;
  [canvas.width, canvas.height] = [480, 480];
  canvas.getBoundingClientRect = () => ({ left: 0, top: 0, width: 480, height: 480 }) as DOMRect;
  canvas.setPointerCapture = () => {};
  const send = (type: string, x: number, y: number) =>
    void canvas.dispatchEvent(new PointerEvent(type, { clientX: x, clientY: y, buttons: type === "pointerup" ? 0 : 1 }));
  const drag = async (x0: number, x1: number, y: number, { steps = 8, ms = 16, between = 1 } = {}) => {
    send("pointerdown", x0, y);
    await frames(between, ms);
    for (let i = 1; i <= steps; i++) { send("pointermove", x0 + ((x1 - x0) * i) / steps, y); await frames(between, ms); }
    send("pointerup", x1, y);
    await frames(8);
  };
  const node = (id: string) => panel.tree().find((r: any) => r.name === id);
  const middle = (id: string) => { const n = node(id); return { x: n.x + n.w / 2, y: n.y + n.h / 2 }; };
  return { panel, session: card._session, said, drag, node, middle, send, frames };
}

const verbs = (said: { v: string }[]) => said.map((e) => e.v);
const held = (g: { said: { v: string; value?: number }[] }) => {
  expect(verbs(g.said)).not.toContain("page.next");
  expect(g.said.length).toBeGreaterThan(0);
  for (const e of g.said) expect(e.value, JSON.stringify(g.said)).toBeGreaterThan(20);
};

/** One control under 30 mm of bare glass, so a press above its box is on no other node. */
const alone = (control: object) => ({ ...DOC, root: { type: "col", id: "root", width: "fill", height: "fill", children: [
  { type: "col", id: "gap", width: "fill", height: "30mm" }, control] } });

describe("a sideways drag on the real renderer", () => {
  it("stays a slider's and an arc's: their value moves, the page does not turn", async () => {
    for (const id of ["s", "a"]) {
      const g = await glass(), at = g.middle(id);
      if (id === "a") at.y = g.node(id).y + 6; // an arc is held on its ring, at the top
      await g.drag(at.x + 30, at.x - 30, at.y);
      held(g);
    }
  });

  it("is a slider's from just outside its box too, where the renderer gives it the press", async () => {
    const changes = { change: { emit: "set" }, release: { emit: "rel" } };
    const slider = { type: "slider", id: "s", width: "fill", value: 50, on: changes };
    const comp = { components: { dim: { root: { ...slider, height: "4mm" } } } };
    for (const [doc, above] of [
      ...["2mm", "4mm", "6mm", "12mm"].map((height) => [alone({ ...slider, height }), 4] as const),
      [alone({ ...slider, height: "2mm" }), 14], [{ ...alone({ type: "dim", id: "c" }), ...comp }, 8],
    ] as const) {
      const g = await glass(doc), n = g.panel.tree().find((r: any) => r.type === "slider");
      await g.drag(270, 210, n.y - above);
      held(g);
      const short = await glass(doc);
      await short.drag(260, 230, n.y - above, { steps: 2 });
      held(short);
    }
  });

  it("is a vertical slider's from above its top", async () => {
    const g = await glass(alone({ type: "slider", id: "s", width: "4mm", height: "30mm", value: 50, on: { change: { emit: "set" } } }));
    const n = g.node("s");
    await g.drag(n.x + n.w / 2, n.x + n.w / 2 - 60, n.y - 6);
    expect(verbs(g.said)).not.toContain("page.next");
    expect(g.said.length).toBeGreaterThan(0);
  });

  it("waits with a flick that is over before the renderer has read the press", async () => {
    for (const [id, turns] of [["s", false], ["gap", true]] as const) {
      const g = await glass(alone({ type: "slider", id: "s", width: "fill", height: "12mm", value: 50, on: { change: { emit: "set" }, release: { emit: "rel" } } }));
      const at = g.middle(id);
      g.send("pointerdown", at.x + 100, at.y);
      g.send("pointermove", at.x, at.y);
      g.send("pointerup", at.x - 100, at.y);
      expect(g.said).toEqual([]);
      await g.frames(8);
      expect(verbs(g.said).includes("page.next")).toBe(turns);
    }
  });

  it("turns the page over a closed sheet's slider: what is not there holds nothing", async () => {
    const g = await glass(alone({ type: "col", id: "shut", width: "fill", height: 0, children: [{ type: "slider", id: "s", width: "fill", height: "12mm", value: 50 }] }));
    const n = g.node("s");
    await g.drag(400, 100, n.y + n.h / 2);
    expect(verbs(g.said)).toEqual(["page.next"]);
  });

  it("turns the page from a button or bare glass, and presses nothing", async () => {
    for (const y of [undefined, 470]) {
      const g = await glass(), at = g.middle("b");
      await g.drag(400, 100, y ?? at.y);
      expect(verbs(g.said)).toEqual(["page.next"]);
    }
  });

  it("is told apart by the same reading in the editor's Try it", async () => {
    const g = await glass(alone({ type: "slider", id: "s", width: "fill", height: "4mm", value: 50 }));
    for (const [y, control] of [[g.node("s").y - 6, true], [40, false]] as const) {
      const press: Press = { read: 0 };
      g.panel.touch(200, y, true);
      for (let i = 0; i < 6; i++) { await g.panel.frame(16); readPress(press, g.panel.tree(), 16); }
      expect(press.control).toBe(control);
      g.panel.touch(200, y, false);
      await g.panel.frame(40);
    }
  });

  describe("the page a browser panel shows", () => {
    const button = (id: string, k: number) => ({ type: "button", id, width: "fill", height: "30mm", hidden: `{floor(page) != ${k}}`, text: "{lamp}", on: { tap: { emit: id } } });
    /** One design by its id, with as many pages as `names`. */
    const pages = (...names: string[]) => {
      const last = names.length - 1, turn = (to: string) => ({ set: { page: `{${to}}` }, emit: "page.show" });
      return { lumilang: 1, id: "d", on: { swipe: { left: turn(`floor(page) >= ${last} ? 0 : floor(page) + 1`), right: turn(`floor(page) <= 0 ? ${last} : floor(page) - 1`) } },
        root: { type: "col", id: "root", width: "fill", height: "fill", children: names.map(button) } };
    };
    async function shown(doc: object) {
      const g = await glass(doc);
      const sends = async (leaf: string, v: object) => {
        for (const [l, text] of heard(g.session, leaf, JSON.stringify(v))) g.panel.receive(l, text);
        await g.frames(4);
      };
      let lamp = 0, page = 0;
      /** The page HA sends, with every value: the one it sent last, as it keeps it. */
      const state = (to = page) => sends("lumilang/state", { page: (page = to), lamp });
      const tap = async () => {
        g.said.length = 0;
        g.send("pointerdown", 240, 60);
        g.send("pointerup", 240, 60);
        await g.frames(4);
        await sends("lumilang/patch", { lamp: ++lamp });
        await state();
        return verbs(g.said);
      };
      await sends("lumilang/doc", doc);
      await state();
      return { tap, state, turned: (to: number) => sends("lumilang/patch", { page: to }), swipe: () => g.drag(400, 100, 60), show: async (next: object) => { await sends("lumilang/doc", next); await state(0); } };
    }

    it("stays through a tap and the values it changes, until Home Assistant turns it", async () => {
      const g = await shown(pages("one", "two"));
      for (const on of ["two", "one", "two"]) {
        await g.swipe();
        expect([await g.tap(), await g.tap()]).toEqual([[on], [on]]);
      }
      await g.state(0.01);
      expect([await g.tap(), await g.tap()]).toEqual([["one"], ["one"]]);
    });

    it("stays on the page the board of a live view turned to, while Home Assistant repeats its own", async () => {
      const g = await shown(pages("one", "two"));
      await g.turned(1);
      expect([await g.tap(), await g.tap()]).toEqual([["two"], ["two"]]);
      await g.turned(0);
      expect([await g.tap(), await g.tap()]).toEqual([["one"], ["one"]]);
    });

    it.each([
      ["fewer pages than the one swiped to", ["one", "two"], "one"],
      ["as many pages and other content", ["a", "b", "c"], "a"],
      ["the same content", ["one", "two", "three"], "three"],
    ])("a design sent again under its id with %s", async (_, names, on) => {
      const g = await shown(pages("one", "two", "three"));
      await g.swipe();
      await g.swipe();
      expect(await g.tap()).toEqual(["three"]);
      await g.show(pages(...names));
      expect([await g.tap(), await g.tap()]).toEqual([[on], [on]]);
      await g.state(1); // an automation
      expect(await g.tap()).toEqual([names[1]]);
    });
  });
});
