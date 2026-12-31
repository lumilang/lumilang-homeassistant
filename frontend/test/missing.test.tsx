/* What a wish needs and the assistant may not see: what it names goes along, the rest is a placeholder to fill.  @req HA-292 HA-294 */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { App as Ctx, type AppCtx } from "../src/context";
import { AiSheet, made, readDraft } from "../src/editor/AiSheet";
import { MissingSheet } from "../src/editor/MissingSheet";
import { translator } from "../src/i18n";
import { fillPlaceholder } from "../src/model/design";
import { placeholder, waitsFor } from "../src/model/placeholder";
import { newTile } from "../src/model/tiles";
import { mayReplace } from "../src/model/wiring";

afterEach(cleanup);
const t = translator("en");
const states: any = { "sensor.printer_state": { entity_id: "sensor.printer_state", state: "printing", attributes: { friendly_name: "Printer state" } } };
const DRAWN = JSON.stringify({ pages: [{ tiles: ["sensor.printer_state", { missing: "camera", name: "Camera" }, { missing: "button", name: "Up" }] }] });
const match = (entity: string, name: string, more = {}) => ({ entity, name, device: "Printer", guards: false, tick: true, ...more });
const FOUND = { matches: [match("camera.printer", "Printer camera"), match("lock.printer", "Printer lock", { guards: true, tick: false })], absent: [{ kind: "button", device: "Printer", disabled: false }] };

function open(answers: string[], devices: any[], more = 0, present?: any[]) {
  const sent: any[] = [], drafts: any[] = [], toasts: string[] = [];
  const hass: any = { language: "en", states, entities: {}, devices: {}, areas: {}, callWS: async (m: any) => {
    sent.push(m);
    if (m.type === "conversation/agent/list") return { agents: [{ id: "conversation.a", name: "A" }] };
    if (m.type === "lumilang/draft/devices") return { devices, more };
    if (m.type === "conversation/process") return { response: { speech: { plain: { speech: answers.shift() } } } };
    throw { code: "unknown_command", message: "Unknown command." };
  } };
  render(<Ctx.Provider value={{ hass, t, api: {}, toast: (x: string) => toasts.push(x) } as unknown as AppCtx}><AiSheet name="Printer" board={{ w: 480, h: 320 } as any} filled={!!present} present={present} onDraft={(p) => drafts.push(p)} onClose={() => {}} /></Ctx.Provider>);
  const of = (type: string) => sent.filter((m) => m.type === type);
  const wish = async () => {
    fireEvent.input(await screen.findByLabelText("What should it show?"), { target: { value: "printer with camera and arrow keys" } });
    if (present) fireEvent.click(screen.getByRole("radio", { name: /Replace/ }));
    const go = screen.getByRole("button", { name: "Draft it" }) as HTMLButtonElement;
    await waitFor(() => expect(go.disabled).toBe(false));
    fireEvent.click(go);
  };
  return { of, sent, drafts, toasts, wish };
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

  it("asks nothing in between: the design is there after one request, with its placeholders, and nothing is exposed", async () => {
    const { of, sent, drafts, wish } = open([DRAWN], [{ entity: "sensor.printer_state", name: "Printer state" }]);
    await wish();
    await waitFor(() => expect(drafts).toHaveLength(1));
    expect(drafts[0][0].tiles).toHaveLength(3);
    expect(screen.queryByText("Something is missing")).toBeNull();
    expect(of("conversation/process")).toHaveLength(1);
    expect(sent.some((m) => /expose|missing/.test(m.type))).toBe(false);
  });

  it("says at the field what goes to the AI, and how many did not", async () => {
    const { drafts, toasts, wish } = open([DRAWN], [{ entity: "sensor.printer_state", name: "Printer state" }], 7);
    expect(await screen.findByText(/Your AI learns which devices match, exposed or not/)).toBeTruthy();
    await wish();
    await waitFor(() => expect(drafts).toHaveLength(1));
    expect(toasts).toEqual([expect.stringMatching(/^7 more devices/)]);
  });

  it("keeps a device the design has already when the next wish does not name it", async () => {
    const { of, drafts, wish } = open(['{"tiles": ["sensor.printer_state"]}'], [{ entity: "light.other", name: "Other" }], 0, [{ tiles: [{ entity: "sensor.printer_state" }] }]);
    await wish();
    await waitFor(() => expect(drafts).toHaveLength(1));
    expect(drafts[0][0].tiles[0].entity).toBe("sensor.printer_state");
    expect(of("conversation/process")).toHaveLength(1);
  });

  it("does not quote an answer in words", async () => {
    const { wish } = open(["Sadly your secret printer has no camera."], [{ entity: "sensor.printer_state", name: "Printer state" }]);
    await wish();
    expect(await screen.findByText(/did not become a design/)).toBeTruthy();
    expect(document.body.textContent).not.toContain("Sadly");
  });
});

describe("what the home has beside the answer", () => {
  const cam = { "camera.printer": { entity_id: "camera.printer", state: "idle", attributes: { friendly_name: "Printer camera" } } } as any;
  const sensors = [{ tiles: [{ tile: "sensor", entity: "sensor.printer_state" }] }] as any;

  it("puts the one camera there is on a page when the AI refused or left it out", () => {
    for (const pages of [null, sensors]) {
      const last = made(pages, { camera: ["camera.printer"] }, cam, t)!.at(-1)!;
      expect(last.tiles.at(-1)!.entity).toBe("camera.printer");
    }
  });

  it("lets the person choose where several fit or none does", () => {
    for (const fits of [["camera.printer", "camera.yard"], []]) {
      expect(waitsFor(made(null, { camera: fits }, cam, t)![0].tiles[0])).toBe("camera");
    }
  });

  it("fills the one gap and leaves the rest of the answer alone", () => {
    const gap = [{ tiles: [...sensors[0].tiles, placeholder("camera", "", t)] }] as any;
    const got = made(gap, { camera: ["camera.printer"] }, cam, t)!;
    expect(got).toHaveLength(1);
    expect(got[0].tiles.map((x) => x.entity)).toEqual(["sensor.printer_state", "camera.printer"]);
    expect(made(sensors, {}, cam, t)).toEqual(sensors);
    expect(made(null, {}, cam, t)).toBeNull();
  });
});

describe("the list for a drawn screen", () => {
  const list = (found: any, said?: string) => {
    const done: any[] = [];
    render(<Ctx.Provider value={{ hass: { language: "en", states, entities: {}, devices: {}, areas: {} }, t, api: {} } as unknown as AppCtx}><MissingSheet found={found} drawn said={said} onDone={(ids) => done.push(ids)} /></Ctx.Provider>);
    return { done, box: screen.getByRole("dialog", { name: "Something is missing" }) };
  };

  it("has what guards the home unticked, and gives only what is ticked, on the button alone", () => {
    const { done, box } = list(FOUND);
    expect((within(box).getByRole("checkbox", { name: /Printer camera/ }) as HTMLInputElement).checked).toBe(true);
    expect((within(box).getByRole("checkbox", { name: /Printer lock/ }) as HTMLInputElement).checked).toBe(false);
    expect(box.textContent).toContain("Your voice assistant can then see and use them too.");
    fireEvent.click(within(box).getByRole("button", { name: "Use it as it is" }));
    fireEvent.click(within(box).getByRole("button", { name: "Close" }));
    fireEvent.click(within(box).getByRole("button", { name: "Expose and draw" }));
    expect(done).toEqual([null, null, ["camera.printer"]]);
  });

  it("only says what is missing where nothing fits", () => {
    const { box } = list({ matches: [], absent: FOUND.absent });
    expect(box.textContent).toContain("Printer has no buttons to expose in Home Assistant.");
    expect(within(box).queryAllByRole("checkbox")).toEqual([]);
    expect(within(box).queryByRole("button", { name: "Expose and draw" })).toBeNull();
  });
});
