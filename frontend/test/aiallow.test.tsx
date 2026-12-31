/* A draft that can open the home waits for one yes: until then nothing of the design is saved, previewed or copied. And an
 * empty tile opens the search with the word from the wish.  @req HA-294 */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import type { Api, Design } from "../src/api/types";
import { fakeHass, nativeApi } from "./fixtures";

const kitchen: Design = { id: "k1", name: "Kitchen", board: "dlc35010r", rev: 1, pages: [{ tiles: [{ entity: "light.kitchen_ceiling" }] }], panels: [] };
const HELD = "First allow what this design can open.";
const LOCK = '{"tiles": ["lock.front_door"]}';

function Harness({ api, hass }: { api: Api; hass: any }) {
  const [path, setPath] = useState("/design/k1");
  return <DisplaysApp hass={hass} api={api} narrow={false} path={path} navigate={setPath} />;
}
function open(answer: string, designs = [kitchen], over: Partial<Api> = {}) {
  const h: any = fakeHass({ callWS: async (m: any): Promise<any> => {
    if (m.type === "conversation/agent/list") return { agents: [{ id: "conversation.a", name: "A" }] };
    if (m.type === "lumilang/draft/devices") return { devices: Object.keys(h.states).map((entity) => ({ entity, name: entity })) };
    if (m.type === "conversation/process") return { response: { speech: { plain: { speech: answer } } } };
    throw { code: "unknown_command", message: "Unknown command." };
  } });
  const api = { ...nativeApi({ designs }), ...over }, saves = vi.spyOn(api, "updateDesign");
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
