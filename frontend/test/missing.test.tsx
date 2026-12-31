/* What a wish needs and the assistant may not see: drawn with placeholders, exposed only by the person's click. */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { App as Ctx, type AppCtx } from "../src/context";
import { AiSheet, readDraft } from "../src/editor/AiSheet";
import { translator } from "../src/i18n";
import { fillPlaceholder } from "../src/model/design";
import { waitsFor } from "../src/model/placeholder";
import { newTile } from "../src/model/tiles";
import { mayReplace } from "../src/model/wiring";

afterEach(cleanup);
const t = translator("en");
const states: any = { "sensor.printer_state": { entity_id: "sensor.printer_state", state: "printing", attributes: { friendly_name: "Printer state" } } };
const DRAWN = JSON.stringify({ pages: [{ tiles: ["sensor.printer_state", { missing: "camera", name: "Camera" }, { missing: "button", name: "Up" }] }] });
const FULL = JSON.stringify({ tiles: ["sensor.printer_state"] });
const match = (entity: string, name: string, more = {}) => ({ entity, name, device: "Printer", guards: false, tick: true, ...more });
const FOUND = { matches: [match("camera.printer", "Printer camera"), match("lock.printer", "Printer lock", { guards: true, tick: false })], absent: [{ kind: "button", device: "Printer", disabled: false }] };

function open(answers: string[], found: any = FOUND, expose: () => unknown = () => null) {
  const sent: any[] = [], drafts: any[] = [];
  const hass: any = { language: "en", states, entities: {}, devices: {}, areas: {}, callWS: async (m: any) => {
    sent.push(m);
    if (m.type === "conversation/agent/list") return { agents: [{ id: "conversation.a", name: "A" }] };
    if (m.type === "lumilang/draft/devices") return { devices: [{ entity: "sensor.printer_state", name: "Printer state" }] };
    if (m.type === "conversation/process") return { response: { speech: { plain: { speech: answers.shift() } } } };
    if (m.type === "lumilang/draft/missing") return found;
    if (m.type === "homeassistant/expose_entity") return expose();
    throw { code: "unknown_command", message: "Unknown command." };
  } };
  render(<Ctx.Provider value={{ hass, t, api: {} } as unknown as AppCtx}><AiSheet name="Printer" board={{ w: 480, h: 320 } as any} onDraft={(p) => drafts.push(p)} onClose={() => {}} /></Ctx.Provider>);
  const of = (type: string) => sent.filter((m) => m.type === type);
  const wish = async () => {
    fireEvent.input(await screen.findByLabelText("What should it show?"), { target: { value: "printer with camera and arrow keys" } });
    const go = screen.getByRole("button", { name: "Draft it" }) as HTMLButtonElement;
    await waitFor(() => expect(go.disabled).toBe(false));
    fireEvent.click(go);
  };
  return { of, drafts, wish };
}

describe("a device the assistant may not see", () => {
  it("is a placeholder that says so, reads nothing and does nothing", () => {
    const { pages, faults } = readDraft(DRAWN, states, [{ entity: "sensor.printer_state", name: "Printer state" }], t);
    const [, camera, up] = pages![0].tiles;
    expect(faults).toEqual([]);
    expect([waitsFor(camera), waitsFor(up)]).toEqual(["camera", "button"]);
    expect(JSON.stringify(camera.node)).toContain("Choose a camera");
    for (const x of [camera, up]) { expect(x.entity ?? x.bindings ?? x.actions).toBeUndefined(); expect(JSON.stringify(x.node)).not.toMatch(/"on"|\{[a-z]+\}/); }
  });

  it("is never the time: that is the panel's own clock", () => {
    const { pages, faults } = readDraft(JSON.stringify({ tiles: [{ clock: true, size: "2x1" }, { missing: "device", name: "Clock" }, { missing: "sensor", name: "Uhrzeit" }, { missing: "sensor", name: "Remaining time" }] }), states, undefined, t);
    expect(faults).toEqual([]);
    expect(pages![0].tiles.map((x) => x.tile === "clock")).toEqual([true, true, true, false]);
    expect(pages![0].tiles[0].size).toBe("2x1");
    expect(waitsFor(pages![0].tiles[3])).toBe("sensor");
  });

  it("is filled by the device the person chooses, in the same cell", () => {
    const up = { ...readDraft(DRAWN, states, undefined, t).pages![0].tiles[2], at: [1, 1] as [number, number] };
    expect(mayReplace(null, up, "button.up")).toBe(true);
    const d = fillPlaceholder({ pages: [{ tiles: [up] }] } as any, { page: 0, i: 0 }, newTile("button.up"));
    expect(d.pages[0].tiles[0]).toMatchObject({ entity: "button.up", at: [1, 1] });
    expect(d.pages[0].tiles[0].node).toBeUndefined();
  });

  it("is listed with nothing exposed before the click, and what guards the home unticked", async () => {
    const { of, drafts, wish } = open([DRAWN, FULL]);
    await wish();
    const box = await screen.findByRole("dialog", { name: "Something is missing" });
    expect(of("lumilang/draft/missing")[0]).toMatchObject({ kinds: ["camera", "button"], used: ["sensor.printer_state"] });
    expect((within(box).getByRole("checkbox", { name: /Printer camera/ }) as HTMLInputElement).checked).toBe(true);
    expect((within(box).getByRole("checkbox", { name: /Printer lock/ }) as HTMLInputElement).checked).toBe(false);
    expect(box.textContent).toContain("Your voice assistant can then see and use them too.");
    expect(box.textContent).toContain("Printer has no buttons to expose in Home Assistant.");
    expect(of("homeassistant/expose_entity")).toEqual([]);
    expect(of("conversation/process").every((m) => !m.text.includes("camera.printer"))).toBe(true);
    fireEvent.click(within(box).getByRole("button", { name: "Expose and draw" }));
    await waitFor(() => expect(drafts).toHaveLength(1));
    expect(of("homeassistant/expose_entity")).toEqual([{ type: "homeassistant/expose_entity", assistants: ["conversation"], entity_ids: ["camera.printer"], should_expose: true }]);
    expect(of("conversation/process")).toHaveLength(2);
    expect(drafts[0][0].tiles).toHaveLength(1);
  });

  it("shares no ticked device before the person confirms, whichever other way the dialog is left", async () => {
    for (const leave of ["Use it as it is", "Close"]) {
      const { of, drafts, wish } = open([DRAWN]);
      await wish();
      const box = await screen.findByRole("dialog", { name: "Something is missing" });
      const tick = within(box).getByRole("checkbox", { name: /Printer camera/ }) as HTMLInputElement;
      expect(tick.checked).toBe(true);
      fireEvent.click(tick);
      fireEvent.click(tick);
      expect(tick.checked).toBe(true);
      expect(of("homeassistant/expose_entity")).toEqual([]);
      fireEvent.click(within(box).getByRole("button", { name: leave }));
      await waitFor(() => expect(drafts).toHaveLength(1));
      expect(of("homeassistant/expose_entity")).toEqual([]);
      cleanup();
    }
  });

  it("only says what is missing where nothing fits: no list and no button to expose", async () => {
    const { drafts, wish } = open([DRAWN], { matches: [], absent: FOUND.absent });
    await wish();
    const box = await screen.findByRole("dialog", { name: "Something is missing" });
    expect(box.textContent).toContain("Printer has no buttons to expose in Home Assistant.");
    expect(within(box).queryAllByRole("checkbox")).toEqual([]);
    expect(within(box).queryByRole("button", { name: "Expose and draw" })).toBeNull();
    fireEvent.click(within(box).getByRole("button", { name: "Use it as it is" }));
    await waitFor(() => expect(drafts).toHaveLength(1));
  });

  it("leaves the design with its placeholders when the person goes on without", async () => {
    const { of, drafts, wish } = open([DRAWN]);
    await wish();
    fireEvent.click(await screen.findByRole("button", { name: "Use it as it is" }));
    await waitFor(() => expect(drafts).toHaveLength(1));
    expect(drafts[0][0].tiles).toHaveLength(3);
    expect(of("homeassistant/expose_entity")).toEqual([]);
  });

  it("keeps the first design when the second question brings none", async () => {
    const { drafts, wish } = open([DRAWN, "No."]);
    await wish();
    fireEvent.click(await screen.findByRole("button", { name: "Expose and draw" }));
    await screen.findByText(/did not become a design/);
    fireEvent.click(screen.getByRole("button", { name: "Use it as it is" }));
    await waitFor(() => expect(drafts[0][0].tiles).toHaveLength(3));
  });

  it("says when Home Assistant refuses to expose them, and asks nothing more", async () => {
    const { of, drafts, wish } = open([DRAWN], FOUND, () => { throw { code: "unauthorized", message: "Unauthorized" }; });
    await wish();
    fireEvent.click(await screen.findByRole("button", { name: "Expose and draw" }));
    expect(await screen.findByText(/could not be exposed/)).toBeTruthy();
    expect(of("conversation/process")).toHaveLength(1);
    expect(drafts).toEqual([]);
  });

  it("offers the list after an answer in words, without quoting it", async () => {
    const { wish } = open(["Sadly your secret printer has no camera."]);
    await wish();
    const box = await screen.findByRole("dialog", { name: "Something is missing" });
    expect(box.textContent).toContain("There is no design yet.");
    expect(box.textContent).not.toContain("Sadly");
  });
});
