/* A draft that can open the home waits for one yes: until then nothing of the design is saved, previewed or copied. And an
 * empty tile opens the search with the word from the wish.  @req HA-294 */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import type { Api, Design, Panel } from "../src/api/types";
import { App as Ctx } from "../src/context";
import { Picker } from "../src/editor/Picker";
import { translator } from "../src/i18n";
import { fakeHass, nativeApi } from "./fixtures";

const kitchen: Design = { id: "k1", name: "Kitchen", board: "dlc35010r", rev: 1, pages: [{ tiles: [{ entity: "light.kitchen_ceiling" }] }], panels: [] };
const HELD = "Allow it above first";
const LOCK = '{"tiles": ["lock.front_door"]}';

function Harness({ api, hass }: { api: Api; hass: any }) {
  const [path, setPath] = useState("/design/k1");
  return <DisplaysApp hass={hass} api={api} narrow={false} path={path} navigate={setPath} />;
}
function open(answer: string, designs = [kitchen], over: Partial<Api> = {}, panels: Panel[] = []) {
  const h: any = fakeHass({ callWS: async (m: any): Promise<any> => {
    if (m.type === "conversation/agent/list") return { agents: [{ id: "conversation.a", name: "A" }] };
    if (m.type === "lumilang/draft/devices") return { devices: Object.keys(h.states).map((entity) => ({ entity, name: entity })) };
    if (m.type === "conversation/process") return { response: { speech: { plain: { speech: answer } } } };
    throw { code: "unknown_command", message: "Unknown command." };
  } });
  const api = { ...nativeApi({ designs, panels }), ...over }, saves = vi.spyOn(api, "updateDesign");
  render(<Harness api={api} hass={h} />);
  return { api, saves };
}
async function ask() {
  fireEvent.input(await screen.findByLabelText("Tell the AI what to add"), { target: { value: "the front door" } });
  await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
}
const save = () => screen.getByRole("button", { name: /^Save/ }) as HTMLButtonElement;

beforeEach(() => {
  localStorage.clear();
  vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("saves a lock the AI drew only after the one click", async () => {
  const { saves } = open(LOCK);
  await ask();
  const allow = await screen.findByRole("button", { name: "Allow all and continue" });
  expect(allow.closest(".alert")!.textContent).toContain("Can open or unlock: Front door.");
  expect(save().disabled).toBe(true);
  expect(within(screen.getByRole("region", { name: "Unsaved changes" })).getByText(HELD)).toBeTruthy();
  fireEvent.keyDown(document, { key: "s", ctrlKey: true });
  await new Promise((r) => setTimeout(r, 50));
  expect(saves).not.toHaveBeenCalled();
  fireEvent.click(allow);
  await waitFor(() => expect(save().disabled).toBe(false));
  fireEvent.click(save());
  await waitFor(() => expect(saves).toHaveBeenCalledTimes(1));
});

it("asks once for all that opens or disarms, and one click allows all of it", async () => {
  const { saves } = open('{"tiles": ["lock.front_door", "alarm_control_panel.home", "switch.coffee"]}');
  await ask();
  const allow = await screen.findAllByRole("button", { name: "Allow all and continue" });
  expect(allow).toHaveLength(1);
  expect(allow[0].closest(".alert")!.textContent).toMatch(/Can open or unlock: Front door\. Can disarm: Alarm\./);
  fireEvent.click(allow[0]);
  await waitFor(() => expect(save().disabled).toBe(false));
  expect(screen.queryByRole("button", { name: "Allow all and continue" })).toBeNull();
  fireEvent.click(save());
  await waitFor(() => expect(saves).toHaveBeenCalledTimes(1));
});

it("still asks after the page was left and the unsaved draft restored", async () => {
  open(LOCK);
  await ask();
  await screen.findByRole("button", { name: "Allow all and continue" });
  cleanup();
  open(LOCK);
  fireEvent.click(await screen.findByRole("button", { name: "Restore" }));
  expect(await screen.findByRole("button", { name: "Allow all and continue" })).toBeTruthy();
  expect(save().disabled).toBe(true);
});

const panel = { panel_id: "p1", name: "Hall panel", status: "online", design_id: null } as unknown as Panel;

it("starts no preview on a panel before the click", async () => {
  const livePreview = vi.fn(async () => ({ update: async () => {}, stop() {} }));
  open(LOCK, [kitchen], { livePreview } as any, [panel]);
  await ask();
  const allow = await screen.findByRole("button", { name: "Allow all and continue" });
  fireEvent.click(await screen.findByRole("button", { name: "Preview on Hall panel" }));
  expect((await screen.findByRole("alert")).textContent).toBe(HELD);
  expect(livePreview).not.toHaveBeenCalled();
  fireEvent.click(allow);
  fireEvent.click(screen.getByRole("button", { name: "Preview on Hall panel" }));
  await waitFor(() => expect(livePreview).toHaveBeenCalledTimes(1));
});

it("sends the draft to no preview that runs already before the click", async () => {
  const shown: any[] = [];
  open(LOCK, [kitchen], { livePreview: async () => ({ update: async (d: any) => void shown.push(JSON.stringify(d)), stop() {} }) } as any, [panel]);
  fireEvent.click(await screen.findByRole("button", { name: "Preview on Hall panel" }));
  await screen.findByRole("button", { name: "Stop the preview on Hall panel" });
  await ask();
  const allow = await screen.findByRole("button", { name: "Allow all and continue" });
  await new Promise((r) => setTimeout(r, 500));
  expect(shown.some((d) => d.includes("lock.front_door"))).toBe(false);
  fireEvent.click(allow);
  await waitFor(() => expect(shown.at(-1)).toContain("lock.front_door"));
});

it("copies the design to no other size before the click", async () => {
  const { api } = open(LOCK, [{ ...kitchen, panels: ["p1"] }], {}, [{ ...panel, design_id: "k1" }]);
  const made = vi.spyOn(api, "createDesign");
  await ask();
  const allow = await screen.findByRole("button", { name: "Allow all and continue" });
  const copy = async () => {
    fireEvent.click(await screen.findByRole("button", { name: "Change" }));
    const box = await screen.findByRole("dialog");
    fireEvent.click(within(box).getByDisplayValue("gc9a01"));
    fireEvent.click(within(box).getByRole("button", { name: "Make a copy in this size" }));
  };
  await copy();
  expect((await screen.findAllByText(HELD)).length).toBeGreaterThan(1);
  expect(made).not.toHaveBeenCalled();
  fireEvent.click(allow);
  await copy();
  await waitFor(() => expect(made).toHaveBeenCalledTimes(1));
});

it("says what is still open where it would say that there are no issues", async () => {
  open('{"tiles": ["lock.front_door", {"missing": "light", "name": "Lamp"}]}');
  await ask();
  const line = await screen.findByRole("button", { name: /1 open question · Choose 1 device/ });
  expect(screen.queryByText("No issues")).toBeNull();
  fireEvent.click(line);
  expect(screen.getByText("Lamp: Choose a light")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Allow all and continue" }));
  await waitFor(() => expect(screen.queryByText(/open question/)).toBeNull());
  expect(screen.getByRole("button", { name: "Choose 1 device" })).toBeTruthy();
});

it("asks nothing for a lamp, nor for a lock the person had in the design", async () => {
  open('{"tiles": ["switch.coffee", "lock.front_door"]}', [{ ...kitchen, pages: [{ tiles: [{ entity: "lock.front_door" }] }] }]);
  await ask();
  await screen.findByRole("button", { name: "Keep" });
  expect(screen.queryByRole("button", { name: "Allow all and continue" })).toBeNull();
  expect(save().disabled).toBe(false);
});

it("opens the search of an empty tile with the word from the wish", async () => {
  open('{"tiles": [{"missing": "device", "name": "Coffee"}]}');
  await ask();
  fireEvent.click(await screen.findByRole("button", { name: "Keep" }));
  const tile = await waitFor(() => { const el = document.querySelector("[data-index='1'], [data-tile='1']") as HTMLElement; expect(el).toBeTruthy(); return el; });
  fireEvent.click(tile);
  const box = (await screen.findByRole("listbox")).closest(".pop") as HTMLElement;
  expect((within(box).getByRole("searchbox") as HTMLInputElement).value).toBe("Coffee");
  expect(within(box).getByText("Coffee machine")).toBeTruthy();
});

it("finds any device in the search of a tile, a person and a lock too, and says how many more there are", async () => {
  const states: any = Object.fromEntries(Array.from({ length: 70 }, (_, i) => [`light.l${i}`, { entity_id: `light.l${i}`, state: "off", attributes: { friendly_name: `Lamp ${i}` } }]));
  states["person.anna"] = { entity_id: "person.anna", state: "home", attributes: { friendly_name: "Anna" } };
  states["lock.shed"] = { entity_id: "lock.shed", state: "locked", attributes: { friendly_name: "Shed" } };
  const hass = fakeHass({ states }), onPick = vi.fn();
  render(<Ctx.Provider value={{ hass, t: translator("en") } as any}><Picker anchor={new DOMRect()} onPick={onPick} onClose={() => {}} /></Ctx.Provider>);
  const box = screen.getByRole("searchbox"), type = (value: string) => fireEvent.input(box, { target: { value } });
  type("Lamp");
  expect(screen.getAllByRole("option")).toHaveLength(60);
  screen.getByText("10 more. Type more of its name.");
  for (const [word, id] of [["Anna", "person.anna"], ["Shed", "lock.shed"]]) {
    type(word);
    fireEvent.click(screen.getByRole("option"));
    expect(onPick).toHaveBeenLastCalledWith(id);
  }
});
