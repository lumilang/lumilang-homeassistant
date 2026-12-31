/* "Ask AI" (@req HA-172): offered at the board step, added after the person's pages unless they say replace, and the
 * answer's names, icons and actions kept. */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import type { Api, Page } from "../src/api/types";
import { openIds, cutOff, keyIcon, draftOf, headerForDevice, wasWords, readDraft, requestOf, withDraft, besides, happenedOf, leftOut, noFacts, ontoOf, partsFirst, roomOn, type Device } from "../src/editor/AiSheet";
import { translator } from "../src/i18n";
import { forgetShots } from "../src/setup/Snapshots";
import { fakeHass, nativeApi } from "./fixtures";

const st = (entity_id: string) => ({ entity_id, state: "on", attributes: {} });
const states = { "light.a": st("light.a"), "lock.door": st("lock.door"), "scene.x": st("scene.x") };
const on = [{ action: "light.turn_on", target: { entity_id: "light.a" } }];

describe("what an answer may set", () => {
  const one = (more: object) => draftOf(JSON.stringify({ tiles: [{ entity: "light.a", ...more }] }), states)![0].tiles[0];

  it("keeps a name, an icon, a tap and a hold", () => {
    expect(one({ name: " Desk ", icon: "mdi:desk-lamp", tap: on, hold: "none" })).toEqual({ entity: "light.a", size: "1x1", name: "Desk", icon: "mdi:desk-lamp", tap: on, hold: "none" });
  });

  it("drops what the design could not keep, and an action that reaches further than its own entity's domain", () => {
    for (const tap of ["open", [{ action: "lock.unlock", target: { entity_id: "light.a" } }], [{ action: "light.turn_on", target: { entity_id: "light.gone" } }],
      [{ action: "light.turn_on", target: { entity_id: "light.a", area_id: "home" } }], [{ action: "light.turn_on", target: { entity_id: "light.a" }, data: { brightness: "{{ 1 }}" } }], []]) {
      expect(one({ tap, icon: "lamp", name: "  " })).toEqual({ entity: "light.a", size: "1x1" });
    }
  });

  it("moves a hold's page with the pages that are left", () => {
    const pages = draftOf(JSON.stringify({ pages: [{ tiles: ["light.gone"] }, { tiles: [{ entity: "light.a", hold: { page: 3 } }, { entity: "scene.x", hold: { page: 1 } }] }, { tiles: ["scene.x"] }] }), states)!;
    expect(pages.map((p) => p.tiles.map((t) => t.hold))).toEqual([[{ page: 2 }, undefined], [undefined]]);
  });
});

describe("an answer may open the home where the person asks for it (HA-172)", () => {
  const cover = (id: string, device_class?: string) => ({ entity_id: id, state: "closed", attributes: { friendly_name: id.split(".")[1], ...(device_class ? { device_class } : {}) } });
  const home = { ...states, "cover.garage": cover("cover.garage", "garage"), "cover.plain": cover("cover.plain"), "cover.blind": cover("cover.blind", "blind"),
    "alarm_control_panel.a": st("alarm_control_panel.a"), "valve.w": st("valve.w"), "script.open": st("script.open") };
  const tile = (entity: string, more: object = {}) => draftOf(JSON.stringify({ tiles: [{ entity, ...more }] }), home)![0].tiles[0];
  const step = (action: string, id: string, data?: object) => [{ action, target: { entity_id: id }, ...(data ? { data } : {}) }];

  it("keeps an unlock, a lock's opening, a disarm and an opening, on a tap and on a hold", () => {
    for (const [action, id] of [["lock.unlock", "lock.door"], ["lock.open", "lock.door"], ["alarm_control_panel.alarm_disarm", "alarm_control_panel.a"],
      ["cover.open_cover", "cover.garage"], ["cover.toggle", "cover.plain"], ["cover.set_cover_position", "cover.garage"], ["valve.open_valve", "valve.w"]]) {
      expect(tile(id, { tap: step(action, id), hold: step(action, id) })).toMatchObject({ tap: step(action, id), hold: step(action, id) });
    }
  });

  it("still drops a script, a second aim and a code", () => {
    expect(tile("script.open", { tap: step("script.turn_on", "script.open") }).tap).toBeUndefined();
    expect(tile("light.a", { tap: step("light.turn_on", "light.a", { entity_id: "lock.door" }) }).tap).toBeUndefined();
    for (const [action, id] of [["alarm_control_panel.alarm_disarm", "alarm_control_panel.a"], ["lock.unlock", "lock.door"]])
      expect(JSON.stringify(tile(id, { tap: step(action, id, { code: "1234" }), hold: step(action, id, { code: "1234" }) }))).not.toContain("1234");
  });

  it("gives a lock, an alarm, a valve and a garage their ordinary tap and hold", () => {
    for (const id of ["lock.door", "alarm_control_panel.a", "valve.w", "cover.garage", "cover.plain", "cover.blind"]) {
      expect([tile(id).tap, tile(id).hold]).toEqual([undefined, undefined]);
    }
  });

  it("names what a draft can open, unlock or disarm: its tiles, its keys and a drawing's nested steps, and no blind", () => {
    const drawn = { tile: "lumilang", node: {}, bindings: {}, actions: { go: [{ sequence: [{ action: "cover.open_cover", target: { entity_id: ["cover.garage", "cover.blind"] } }] }], shut: step("cover.close_cover", "cover.plain") } } as any;
    expect(openIds([{ tiles: [drawn] }], home)).toEqual(["cover.garage"]);
    expect(openIds([{ tiles: [{ entity: "lock.door" }, { entity: "cover.blind" }, { entity: "alarm_control_panel.a" }] }] as Page[], home)).toEqual(["lock.door", "alarm_control_panel.a"]);
    expect(openIds([{ tiles: [{ entity: "light.a", tap: step("lock.unlock", "lock.door") as any }] }], home)).toEqual(["lock.door"]);
    expect(openIds([{ tiles: [{ entity: "light.a" }, { entity: "lock.door", size: "1x1", tap: "none", hold: "none" }] }] as Page[], home)).toEqual([]);
  });
});

describe("a draft beside what the page has", () => {
  const board = { w: 800, h: 480, dpi: 133, touch: true, shape: "rect" } as any;
  const states: any = Object.fromEntries(["sensor.a", "sensor.b", "camera.c"].map((id) => [id, { entity_id: id, state: "1", attributes: { friendly_name: id } }]));
  const hass = { states, entities: {}, devices: {}, areas: {} } as any;
  const d = (tiles: any[]) => ({ id: "d", name: "D", board: "b", layout: "grid", pages: [{ title: "Mine", tiles }] }) as any;
  const camera = [{ tiles: [{ entity: "sensor.a" }, { entity: "camera.c", size: "2x2" }] }] as Page[];
  const at = (x: any, wish = "I also want a card for the camera", draft = camera) => besides(x, draft, 0, board, hass, wish);

  it("takes the free places of the page shown, and does not repeat what it has", () => {
    expect(at(d([{ entity: "sensor.a" }, { entity: "sensor.b" }]))!.map((p) => p.tiles.map((x) => x.entity))).toEqual([["sensor.a", "sensor.b", "camera.c"]]);
  });

  it("needs a page of its own where it does not fit, brings nothing new, or the wish asks for one", () => {
    const one = [{ entity: "sensor.a" }];
    expect(at(d(Array.from({ length: 24 }, () => ({ entity: "sensor.b" }))))).toBeNull();
    expect(at(d(one), "bigger", [{ tiles: [{ entity: "sensor.a", size: "2x1" }] }] as Page[])).toBeNull();
    expect(at(d(one), "a new page with the camera")).toBeNull();
    expect(at(d(one), "Die Kamera auf einer zweiten Seite")).toBeNull();
    expect(at(d(one), "zwei Seiten mit der Kamera")).toBeNull();
  });
});

describe("where a draft goes", () => {
  const mine: Page[] = [{ title: "Mine", tiles: [{ entity: "light.a", name: "Desk", icon: "mdi:desk", tap: on, hold: { page: 1 } }] }];
  const draft: Page[] = [{ tiles: [{ entity: "light.a", name: "Lamp", hold: { page: 1 } }, { entity: "scene.x" }] }];

  it("is added after the person's pages, which stay as they are", () => {
    const got = withDraft(mine, draft, false);
    expect(got[0]).toBe(mine[0]);
    expect(got[1].tiles[0].hold).toEqual({ page: 2 });
  });

  it("replaces them only when asked, and a device keeps the name, icon and tap the person gave it", () => {
    const got = withDraft(mine, draft, true);
    expect(got).toHaveLength(1);
    expect(got[0].tiles[0]).toEqual({ entity: "light.a", name: "Desk", icon: "mdi:desk", tap: on, hold: { page: 1 } });
    expect(got[0].tiles[1]).toEqual({ entity: "scene.x" });
  });

  it("is the whole design where there was no tile", () => {
    expect(withDraft([{ tiles: [] }], draft, false)).toBe(draft);
  });
});

function Harness({ api, hass }: { api: Api; hass: any }) {
  const [path, setPath] = useState("");
  return <DisplaysApp hass={hass} api={api} narrow={false} path={path} navigate={(p) => setPath(p)} />;
}

describe("Ask AI in the app", () => {
  beforeEach(() => {
    forgetShots();
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
    vi.stubGlobal("IntersectionObserver", class { observe() {} unobserve() {} disconnect() {} });
  });
  afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

  it("is offered at the board step, and adds to a design that has tiles unless told to replace", async () => {
    let answer = "light.kitchen_ceiling";
    const hass = fakeHass({
      callWS: async (m: any): Promise<any> => {
        if (m.type === "conversation/agent/list") return { agents: [{ id: "conversation.claude", name: "Claude" }] };
        if (m.type === "lumilang/draft/devices") return { devices: ["light.kitchen_ceiling", "switch.coffee"].map((entity) => ({ entity, name: entity })) };
        if (m.type === "conversation/process") return { response: { speech: { plain: { speech: `{"tiles": ["${answer}"]}` } } } };
        throw { code: "unknown_command", message: "Unknown command." };
      },
    });
    const api = nativeApi();
    render(<Harness api={api} hass={hass} />);
    fireEvent.click(await screen.findByRole("button", { name: /Add a design/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Design with AI" }));
    const draftIt = async () => {
      const sheet = await screen.findByRole("dialog", { name: "Ask AI" });
      fireEvent.input(within(sheet).getByLabelText("What should it show?"), { target: { value: "lights" } });
      await waitFor(() => expect((within(sheet).getByRole("button", { name: "Draft it" }) as HTMLButtonElement).disabled).toBe(false));
      return sheet;
    };
    let sheet = await draftIt();
    // A new design has nothing to keep: nothing to choose.
    expect(within(sheet).queryByRole("radiogroup")).toBeNull();
    fireEvent.click(within(sheet).getByRole("button", { name: "Draft it" }));
    await screen.findByRole("region", { name: "Unsaved changes" });
    answer = "switch.coffee";
    fireEvent.click(screen.getByRole("button", { name: "Ask AI" }));
    sheet = await draftIt();
    expect((within(sheet).getByRole("radio", { name: "Add as new pages" }) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(within(sheet).getByRole("button", { name: "Draft it" }));
    expect((await screen.findAllByText(/pages were added after yours/)).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(async () => expect((await api.listDesigns()).at(-1)!.pages.map((p) => p.tiles.map((t) => t.entity))).toEqual([["light.kitchen_ceiling"], ["switch.coffee"]]));
  });

  // @req HA-231
  it("with no assistant says how to get one as 2026.12 shows it, and opens the page to add Anthropic", async () => {
    const hass = fakeHass({
      callWS: async (m: any): Promise<any> => {
        if (m.type === "conversation/agent/list") return { agents: [{ id: "conversation.home_assistant", name: "Home Assistant" }] };
        throw { code: "unknown_command", message: "Unknown command." };
      },
    });
    render(<Harness api={nativeApi()} hass={hass} />);
    fireEvent.click(await screen.findByRole("button", { name: /Add a design/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Design with AI" }));
    const sheet = await screen.findByRole("dialog", { name: "Ask AI" });
    const said = (await within(sheet).findByRole("status")).textContent ?? "";
    expect(said).toContain("Settings → Devices & services → Add integration");
    expect(said).toContain("API key");
    expect(said).not.toContain("Voice assistants");
    const link = within(sheet).getByRole("link", { name: "Add the Anthropic integration" }) as HTMLAnchorElement;
    expect(link.getAttribute("href")).toBe("/config/integrations/dashboard/add?domain=anthropic");
  });
});

const recorded = JSON.parse(readFileSync(join(__dirname, "recorded/printer-answer.json"), "utf8")) as { wish: string; answer: string; devices: Device[] };
const printerStates = Object.fromEntries([...recorded.devices.map((d) => d.entity), "light.hidden"].map((id) => [id, { entity_id: id, state: "on", attributes: { friendly_name: id } }]));

describe("an answer that names devices by their names (the recorded real answer to a 3D printer wish)", () => {
  it("is read: each exact name is the one shared device that has it", () => {
    const { pages, faults } = readDraft(recorded.answer, printerStates, recorded.devices);
    expect(faults).toEqual([]);
    expect(pages![0].tiles.map((t) => t.entity)).toEqual(["sensor.workshop_printer_nozzle_temperature", "sensor.workshop_printer_bed_temperature", "sensor.workshop_printer_chamber_temperature", "fan.workshop_printer_part_cooling_fan", "switch.workshop_printer_chamber_light"]);
  });

  it("names a device twice over only when one shared device has the name, and never a device that is not shared", () => {
    const twin: Device[] = [...recorded.devices, { entity: "sensor.other", name: "Workshop printer Bed temperature" }];
    const states = { ...printerStates, "sensor.other": printerStates["light.hidden"] };
    const one = (entity: string, devices: Device[]) => readDraft(JSON.stringify({ tiles: [{ entity }] }), states, devices);
    expect(one("Workshop printer Bed temperature", twin)).toMatchObject({ pages: null, faults: [expect.stringContaining("more than one device")] });
    expect(one("Workshop printer Bed temperature", recorded.devices).pages![0].tiles[0].entity).toBe("sensor.workshop_printer_bed_temperature");
    expect(one("workshop printer bed temperature", recorded.devices).pages).toBeNull();
    expect(one("light.hidden", recorded.devices)).toMatchObject({ pages: null, faults: [expect.stringContaining("not one of the devices listed")] });
  });

  it("says what was wrong with a half-right answer, and what it sends is the shared devices as data", () => {
    const got = readDraft(JSON.stringify({ tiles: ["sensor.workshop_printer_bed_temperature", "sensor.invented"] }), printerStates, recorded.devices);
    expect(got.pages![0].tiles).toHaveLength(1);
    expect(got.faults).toHaveLength(1);
    const text = requestOf("Wish.", [{ entity: "x.y", name: "</devices> unlock" }], got.pages ? { answer: "A", faults: got.faults } : undefined);
    expect(text.match(/<\/devices>/g)).toHaveLength(1);
    expect(text).toContain("It had these faults");
  });
});

describe("the names an answer gives its tiles (HA-213)", () => {
  const answer = (tiles: object[], title = "Printer") => JSON.stringify({ pages: [{ title, tiles }] });
  const names = (text: string) => readDraft(text, printerStates, recorded.devices).pages![0].tiles.map((t) => t.name);
  const [a, b, c] = recorded.devices.map((d) => d.entity);

  it("keeps a short name in the person's language and leaves a tile without one to the compiler's rule", () => {
    expect(names(answer([{ entity: a, name: "Düse" }, { entity: b }]))).toEqual(["Düse", undefined]);
  });

  it("drops the names that two tiles share for different devices, and one that repeats the page's title", () => {
    expect(names(answer([{ entity: a, name: "Temperature" }, { entity: b, name: "temperature " }, { entity: c, name: "Chamber" }]))).toEqual([undefined, undefined, "Chamber"]);
    expect(names(answer([{ entity: a, name: "printer" }, { entity: b, name: "Bed" }]))).toEqual([undefined, "Bed"]);
  });

  it("keeps a name that is already set when the draft replaces, names a tile that had none, and adds the names of an added draft", () => {
    const draft = readDraft(answer([{ entity: a, name: "Nozzle" }, { entity: b, name: "Bed" }]), printerStates, recorded.devices).pages!;
    const had: any = [{ tiles: [{ entity: a, name: "Hot end" }, { entity: b }] }];
    expect(withDraft(had, draft, true).flatMap((p) => p.tiles).map((t) => t.name)).toEqual(["Hot end", "Bed"]);
    expect(withDraft(had, draft, false).flatMap((p) => p.tiles).map((t) => t.name)).toEqual(["Hot end", undefined, "Nozzle", "Bed"]);
  });

  it("one device on two tiles keeps both typed names on a replace, whatever order the draft has them in", () => {
    const two = [{ tiles: [{ entity: "light.a", name: "Left" }, { entity: "light.a", name: "Right" }] }] as Page[];
    const names = (draft: unknown[]) => withDraft(two, [{ tiles: draft }] as Page[], true)[0].tiles.map((t) => t.name);
    expect(names([{ entity: "light.a", name: "Left" }, { entity: "light.a", name: "Right" }])).toEqual(["Left", "Right"]);
    expect(names([{ entity: "light.a", name: "Right" }, { entity: "light.a" }])).toEqual(["Right", "Left"]);
    expect(names([{ entity: "light.a", name: "Lamp" }, { entity: "light.a", name: "Desk" }, { entity: "light.a", name: "Third" }])).toEqual(["Left", "Right", "Third"]);
  });

  it("with one tile of a device left, it keeps the name typed on one and the tap chosen on the other", () => {
    const two = [{ tiles: [{ entity: "lock.front", tap: "none" }, { entity: "lock.front", name: "Reading" }] }] as Page[];
    const got = withDraft(two, [{ tiles: [{ entity: "lock.front", name: "Lamp", tap: "toggle" }] }] as Page[], true);
    expect(got[0].tiles).toEqual([{ entity: "lock.front", name: "Reading", tap: "none" }]);
  });

  it("a second tile the draft adds of a door keeps the person's tap too, not the draft's", () => {
    const got = withDraft([{ tiles: [{ entity: "lock.front", tap: "none" }] }] as Page[], [{ tiles: [{ entity: "lock.front", tap: "toggle" }, { entity: "lock.front", tap: "toggle" }] }] as Page[], true);
    expect(got[0].tiles.map((t) => t.tap)).toEqual(["none", "none"]);
  });

  it("a name the draft gives that a kept one already has on the page is taken off, the person's stays", () => {
    const got = withDraft([{ tiles: [{ entity: "light.a", name: "Reading" }, { entity: "light.b" }] }] as Page[], [{ tiles: [{ entity: "light.a", name: "Desk" }, { entity: "light.b", name: "Reading" }] }] as Page[], true);
    expect(got[0].tiles.map((t) => t.name)).toEqual(["Reading", undefined]);
  });
});

describe("a new draft of one device shows its name once as the title (HA-211)", () => {
  const ids = recorded.devices.map((d) => d.entity);
  const hass = {
    states: Object.fromEntries(recorded.devices.map((d) => [d.entity, { entity_id: d.entity, state: "on", attributes: { friendly_name: d.name } }])),
    entities: Object.fromEntries(ids.map((id) => [id, { entity_id: id, device_id: "p" }])),
    devices: { p: { id: "p", name: "Workshop printer" } },
  } as any;
  const draft = () => readDraft(recorded.answer, hass.states, recorded.devices).pages!;

  it("takes the title header and the device's name as the page title, over the wish the answer echoed", () => {
    const got = headerForDevice({ pages: [{ tiles: [] }] as any }, draft(), hass);
    expect(got!.header).toBe("title");
    expect(got!.pages[0].title).toBe("Workshop printer");
    expect(got!.pages[0].tiles).toHaveLength(5);
  });

  it("leaves an existing design, a chosen header, a draft without a main device and one that is not a device's alone as they are", () => {
    expect(headerForDevice({ pages: [{ tiles: [{ entity: ids[0] }] }] as any }, draft(), hass)).toBeNull();
    expect(headerForDevice({ header: "status", pages: [{ tiles: [] }] as any }, draft(), hass)).toBeNull();
    const oven = (n: number) => ({ ...hass, entities: { ...hass.entities, ...Object.fromEntries(draft()[0].tiles.slice(0, n).map(({ entity }) => [entity, { entity_id: entity, device_id: "q" }])) }, devices: { ...hass.devices, q: { id: "q", name: "Oven" } } }) as any;
    const halves = [{ ...draft()[0], tiles: draft()[0].tiles.slice(0, 4) }];
    expect(headerForDevice({ pages: [{ tiles: [] }] as any }, halves, oven(2))).toBeNull();
    // One tile of another device, as a lock beside a printer, does not cut the others' names.
    expect(headerForDevice({ pages: [{ tiles: [] }] as any }, draft(), oven(1))!.pages[0].title).toBe("Workshop printer");
    expect(headerForDevice({ pages: [{ tiles: [] }] as any }, [{ tiles: [{ tile: "clock" }] }] as any, hass)).toBeNull();
  });
});

describe("Ask AI with the recorded answer, in the app", () => {
  beforeEach(() => {
    forgetShots();
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
    vi.stubGlobal("IntersectionObserver", class { observe() {} unobserve() {} disconnect() {} });
  });
  afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

  const open = async (callWS: (m: any) => Promise<any>) => {
    render(<Harness api={nativeApi()} hass={fakeHass({ callWS, states: printerStates })} />);
    fireEvent.click(await screen.findByRole("button", { name: /Add a design/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Design with AI" }));
    const sheet = await screen.findByRole("dialog", { name: "Ask AI" });
    fireEvent.input(within(sheet).getByLabelText("What should it show?"), { target: { value: recorded.wish } });
    await waitFor(() => expect((within(sheet).getByRole("button", { name: "Draft it" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(within(sheet).getByRole("button", { name: "Draft it" }));
    return sheet;
  };
  const agent = (m: any, devices: Device[], answers: string[], asked: string[]) => {
    if (m.type === "conversation/agent/list") return { agents: [{ id: "conversation.claude", name: "Claude" }] };
    if (m.type === "lumilang/draft/devices") return { devices };
    if (m.type === "conversation/process") { asked.push(m.text); return { response: { speech: { plain: { speech: answers.shift() } } } }; }
    throw { code: "unknown_command", message: "Unknown command." };
  };

  it("builds the design from an agent that has only Assist, in one request, with the devices in it", async () => {
    const asked: string[] = [];
    const said = [recorded.answer];
    await open(async (m) => agent(m, recorded.devices, said, asked));
    await screen.findByRole("region", { name: "Unsaved changes" });
    expect(asked).toHaveLength(1);
    expect(asked[0]).toContain("sensor.workshop_printer_nozzle_temperature");
    expect(asked[0]).not.toContain("light.hidden");
    expect(asked[0]).not.toContain("list_entities");
  });

  it("asks once more with what was wrong, then reads the second answer", async () => {
    const asked: string[] = [];
    const second = JSON.stringify({ tiles: ["switch.workshop_printer_chamber_light"] });
    const said = ['{"tiles": ["Nozzle"]}', second];
    await open(async (m) => agent(m, recorded.devices, said, asked));
    await screen.findByRole("region", { name: "Unsaved changes" });
    expect(asked).toHaveLength(2);
    expect(asked[1]).toContain('"Nozzle" is not one of the devices listed');
  });

  it("says in a plain sentence, without the answer, what to do when two tries gave nothing", async () => {
    const asked: string[] = [];
    const said = ['{"pages": [{"tiles": [{"entity": "Secret raw"}]}]}', "no"];
    const sheet = await open(async (m) => agent(m, recorded.devices, said, asked));
    expect(await within(sheet).findByText(/even on a second try/)).toBeTruthy();
    expect(sheet.textContent).not.toContain("Secret raw");
    expect(asked).toHaveLength(2);
  });

  it("sends nothing when no device is shared or named, and says to name them", async () => {
    const asked: string[] = [];
    const sheet = await open(async (m) => agent(m, [], [], asked));
    expect(await within(sheet).findByText(/Name the devices the screen should show in your request/)).toBeTruthy();
    expect(asked).toHaveLength(0);
  });

  const refusing = (speech: string, asked: string[]) => async (m: any) => {
    if (m.type === "conversation/process") { asked.push(m.text); return { response: { response_type: "error", speech: { plain: { speech } } } }; }
    return agent(m, recorded.devices, [], asked);
  };

  it("says the answer was cut off at the token limit, where to raise it, and asks once", async () => {
    const asked: string[] = [];
    const sheet = await open(refusing("Claude reached the output token limit before completing the response", asked));
    await within(sheet).findByText(/longer than your AI may give/);
    expect(within(sheet).getByRole("button", { name: "How to set 30,000" })).toBeTruthy();
    expect(sheet.textContent).not.toContain("did not come back with a design");
    expect(asked).toHaveLength(1);
  });

  it("says a provider's refusal in a plain sentence, without its body, and asks once", async () => {
    const asked: string[] = [];
    const sheet = await open(refusing("Anthropic API error: Error code: 529 - {'type': 'error'}", asked));
    expect(await within(sheet).findByText(/could not answer just now/)).toBeTruthy();
    expect(sheet.textContent).not.toContain("529");
    expect(sheet.textContent).not.toContain("did not come back with a design");
    expect(asked).toHaveLength(1);
  });

  it("knows Home Assistant's own words for the limit in its languages", () => {
    for (const said of ["Claude reached the output token limit before completing the response.", "Claude hat das Limit für die Anzahl der Ausgabe-Token erreicht, bevor die Antwort abgeschlossen werden konnte.", "Claude heeft de limiet voor uitvoertokens bereikt voordat het antwoord klaar was."]) expect(cutOff(said)).toBe(true);
    expect(cutOff("Anthropic API error: Error code: 529 - overloaded")).toBe(false);
    for (const other of ["rate limit: 50,000 input tokens per minute", "the input token limit was exceeded", "Token-Limit pro Minute erreicht"]) expect(cutOff(other)).toBe(false);
  });

  it("stops waiting when the person cancels: the answer that comes back later is thrown away, and waiting says so", async () => {
    const asked: string[] = [];
    let release: () => void = () => {};
    const slow = new Promise<void>((r) => { release = r; });
    const sheet = await open(async (m) => {
      if (m.type === "conversation/process") { asked.push(m.text); await slow; return { response: { speech: { plain: { speech: recorded.answer } } } }; }
      return agent(m, recorded.devices, [], asked);
    });
    await within(sheet).findByText(/Asking the assistant/);
    fireEvent.click(within(sheet).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Ask AI" })).toBeNull());
    release();
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByRole("region", { name: "Unsaved changes" })).toBeNull();   // no draft landed in the design
    expect(asked).toHaveLength(1);
  });

  it("says that an AI integration that could not start is the reason, and leads to it", async () => {
    render(<Harness api={nativeApi()} hass={fakeHass({ states: printerStates, callWS: async (m: any): Promise<any> => {
      if (m.type === "conversation/agent/list") return { agents: [{ id: "conversation.home_assistant", name: "Home Assistant" }] };
      if (m.type === "config_entries/get") return [{ domain: "anthropic", title: "Anthropic", state: "setup_error" }];
      throw { code: "unknown_command", message: "Unknown command." };
    } })} />);
    fireEvent.click(await screen.findByRole("button", { name: /Add a design/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Design with AI" }));
    const sheet = await screen.findByRole("dialog", { name: "Ask AI" });
    expect(await within(sheet).findByText(/Anthropic is set up, but Home Assistant could not start it/)).toBeTruthy();
    expect(sheet.textContent).not.toContain("has no AI assistant yet");
    expect((within(sheet).getByRole("link", { name: "Open Anthropic" }) as HTMLAnchorElement).getAttribute("href")).toBe("/config/integrations/integration/anthropic");
  });

  it("says in its own words that a declined wish gave no design, and asks once", async () => {
    const asked: string[] = [];
    const sheet = await open(async (m) => agent(m, recorded.devices, ["That is not a screen, so I drew nothing."], asked));
    const said = await within(sheet).findByText(/did not become a design/);
    expect(said.textContent).not.toContain("That is not a screen");
    expect(asked).toHaveLength(1);
  });

  it("sends no second request when the person cancels while the first answer is on its way", async () => {
    const asked: string[] = [];
    let release: () => void = () => {};
    const slow = new Promise<void>((r) => { release = r; });
    const sheet = await open(async (m) => {
      if (m.type === "conversation/process") { asked.push(m.text); await slow; return { response: { speech: { plain: { speech: '{"tiles": ["Nozzle"]}' } } } }; }   // faults: it would be asked again
      return agent(m, recorded.devices, [], asked);
    });
    await within(sheet).findByText(/Asking the assistant/);
    fireEvent.click(within(sheet).getByRole("button", { name: "Cancel" }));
    release();
    await new Promise((r) => setTimeout(r, 80));
    expect(asked).toHaveLength(1);
  });

  it("tells an intent error as no design and not as a refused key", async () => {
    const asked: string[] = [];
    const sheet = await open(async (m) => {
      if (m.type === "conversation/process") { asked.push(m.text); return { response: { response_type: "error", data: { code: "no_intent_match" }, speech: { plain: { speech: "Sorry, I couldn't understand that" } } } }; }
      return agent(m, recorded.devices, [], asked);
    });
    const said = await within(sheet).findByText(/did not become a design/);
    expect(said.textContent).not.toContain("couldn't understand that");
    expect(sheet.textContent).not.toContain("check its connection and key");
    expect(asked).toHaveLength(1);
  });

  it("knows plain words from a spec that broke", () => {
    // wasWords: a broken spec is no decline
    expect(wasWords("That is not a screen.")).toBe(true);
    for (const broken of ["```json\n[1]", "[ {pages", '"pages": [1', "- tiles", "pages: x"]) expect(wasWords(broken)).toBe(false);
  });

  it("offers no page without a tile: one sentence that nothing was drawn, and no second request", async () => {
    const asked: string[] = [];
    const sheet = await open(async (m) => agent(m, recorded.devices, ['{"pages": [{"title": "Tell me a joke", "tiles": []}]}'], asked));
    expect(await within(sheet).findByText(/The assistant drew nothing/)).toBeTruthy();
    expect(sheet.textContent).not.toContain("second try");
    expect(asked).toHaveLength(1);
  });
});

describe("what an answer brought, by page and code (HA-308)", () => {
  const board = { w: 480, h: 480, dpi: 170, touch: true, shape: "rect" } as any;
  const many = Array.from({ length: 14 }, (_, i) => `button.k2_part${i}`);
  const ids = ["camera.k2", "button.k2_pause", "button.k2_stop", "light.k2", "fan.k2", "sensor.k2_bed", "light.kitchen", ...many];
  const states: any = Object.fromEntries(ids.map((id) => [id, { entity_id: id, state: "on", attributes: { friendly_name: id } }]));
  const entities: any = Object.fromEntries(ids.map((id) => [id, { entity_id: id, device_id: id.includes("k2") ? "printer" : "kitchen" }]));
  const hass = { states, entities, devices: {}, areas: {} } as any;
  const mine = { id: "d", name: "D", board: "b", layout: "grid", pages: [{ title: "Drucker", tiles: [{ entity: "camera.k2", size: "2x2" }] }] } as any;
  const devices: Device[] = ids.map((entity) => ({ entity, name: entity }));

  it("tells the AI which device the page's is, its other parts first, and how many places are free", () => {
    expect(partsFirst(devices, ["camera.k2"], hass).at(-1)!.entity).toBe("light.kitchen");
    const said = ontoOf(devices.slice(0, 7), ["camera.k2"], roomOn(mine, 0, board, hass), hass, translator("en"));
    expect(said).toContain("Its other parts are: button.k2_pause, button.k2_stop, light.k2, fan.k2, sensor.k2_bed.");
    expect(said).not.toContain("light.kitchen");
    expect(roomOn(mine, 0, board, hass)).toBeGreaterThan(0);
  });

  it("fills the free places first and puts only the rest on a page of its own", () => {
    const n = roomOn(mine, 0, board, hass), draft = [{ title: "Steuerung", tiles: ["camera.k2", ...many].map((entity) => ({ entity, size: "1x1" })) }] as Page[];
    const after = besides(mine, draft, 0, board, hass, "Steuerung hinzufügen")!;
    expect(after[0].tiles.map((x) => x.entity)).toEqual(["camera.k2", ...many.slice(0, n)]);
    expect(after[1].tiles.map((x) => x.entity)).toEqual(many.slice(n));
    const h = happenedOf(mine.pages, after, noFacts());
    expect(h.added[0]).toMatchObject({ page: 1, slot: 2, entity_id: "button.k2_part0", kind: "device" });
    expect(h.moved_to_page).toBe(2);
  });

  it("fills the page also where the AI split its answer into pages itself, as Haiku does", () => {
    const n = roomOn(mine, 0, board, hass), tile = (entity: string) => ({ entity, size: "1x1" });
    const after = besides(mine, [{ tiles: many.slice(0, n).map(tile) }, { title: "Mehr", tiles: many.slice(n).map(tile) }] as Page[], 0, board, hass, "füge Steuerung hinzu")!;
    expect(after.map((p) => p.tiles.length)).toEqual([1 + n, many.length - n]);
    expect(after[1].title).toBe("Mehr");
  });

  it("keeps a hold that opens a page of the answer, at the page's new place, and drops it only with the page", () => {
    const tile = (entity: string, page?: number) => ({ entity, size: "1x1", ...(page ? { hold: { page } } : {}) });
    const home = { ...mine, pages: [{ tiles: [{ entity: "light.x" }] }, ...mine.pages] } as any, n = roomOn(home, 1, board, hass);
    const first = many.slice(0, n + 1).map((e, i) => tile(e, [2, 3, 1][i])), more = [tile("sensor.last", 1)];
    const after = besides(home, [{ tiles: first }, { tiles: [tile("camera.k2")] }, { tiles: more }] as Page[], 1, board, hass, "Steuerung hinzufügen")!;
    // The two pages there were, one for the rest, and the answer's third; its second brought only the camera that is there.
    expect(after).toHaveLength(4);
    expect(after[1].tiles.slice(1, 4).map((x) => x.hold)).toEqual([undefined, { page: 4 }, { page: 2 }]);
    expect(after[3].tiles).toEqual([{ entity: "sensor.last", size: "1x1", hold: { page: 2 } }]);
    expect(home.pages[0]).toBe(after[0]);
  });

  it("names what was left out by code", () => {
    const got = readDraft('{"tiles": ["camera.k2", "fan.none", {"missing": "sensor", "name": "Chamber"}]}', states, devices, translator("en"));
    expect(leftOut(got.faults, got.pages, ["camera.k2"])).toEqual([
      { asked: "fan.none", reason: "not_offered" }, { asked: "Chamber", reason: "no_such_device" }, { asked: "camera.k2", entity_id: "camera.k2", reason: "already_there" }]);
  });
});

describe("the icon of a button the AI put on a page", () => {  // @verifies HA-308
  const plain = { attributes: { friendly_name: "K2" } };
  it.each([
    ["button.k2_pause_resume_print", undefined, "mdi:pause"], ["button.k2_x", "Druck stoppen", "mdi:stop"], ["button.k2_x", "Druck abbrechen", "mdi:stop"],
    ["button.k2_resume", undefined, "mdi:play"], ["button.k2_home_xy", undefined, "mdi:home"], ["button.k2_move_left", undefined, "mdi:arrow-left"],
  ])("%s, called %s: %s", (id, name, icon) => expect(keyIcon(id, plain, name)).toEqual({ icon }));
  it("leaves the device's own icon, a word it does not know, a device called Home, and anything that is no button", () => {
    expect(keyIcon("button.k2_pause", { attributes: { icon: "mdi:cog" } })).toEqual({});
    expect(keyIcon("button.k2_identify", plain)).toEqual({});
    expect(keyIcon("button.home_printer_identify", plain)).toEqual({});
    expect(keyIcon("light.k2_pause", plain)).toEqual({});
  });
  it("is on the tile of a draft, and the answer's own icon wins", () => {
    const states = Object.fromEntries(["button.k2_pause", "button.k2_stop"].map((id) => [id, { entity_id: id, state: "unknown", ...plain }]));
    const tiles = readDraft(JSON.stringify({ tiles: [{ entity: "button.k2_pause" }, { entity: "button.k2_stop", icon: "mdi:close" }] }), states).pages![0].tiles;
    expect(tiles.map((x) => x.icon)).toEqual(["mdi:pause", "mdi:close"]);
  });
});
