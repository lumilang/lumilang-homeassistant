/* "Add a panel": one dialog from the question whether LumiLang is on it to the panel that is online.  @req HA-291 */
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/preact";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import { mockApi } from "../src/api/mock";
import type { Api, Design, Fleet, FoundPanel, Reach } from "../src/api/types";
import { HELP_AFTER } from "../src/home/AddPanel";
import { fakeHass } from "./fixtures";

beforeEach(() => localStorage.clear());
afterEach(() => { vi.useRealTimers(); cleanup(); });

const kitchen: Design = { id: "k1", name: "Kitchen", board: "dlc35010r", rev: 1, pages: [{ title: "Kitchen", tiles: [] }], panels: [] };
const waits = (panel_id: string, name: string): FoundPanel => ({ panel_id, name, board: "tab5", fw: "1.0", via: "ws", broker: null, state: "waiting", reason: null, ignored: false, code: true, heard: true, last_seen: null });
const ADDRESS: Reach = { address: "192.168.1.20", problem: null, others: [] };

function show(found: FoundPanel[] = [], reach = ADDRESS) {
  const api: Api = mockApi({ designs: [kitchen], found, reach });
  const inner = api.subscribeFleet;
  let say: (f: Fleet) => void = () => {}, last: Fleet;
  api.subscribeFleet = (cb) => inner((f) => { last = f; say = cb; cb(f); });
  render(<DisplaysApp hass={fakeHass()} api={api} narrow={false} path="" navigate={() => {}} />);
  return { api, appears: (...more: FoundPanel[]) => act(() => say({ ...last, found: more })) };
}
const press = async (name: string | RegExp) => fireEvent.click(await screen.findByRole("button", { name }));
const dialog = (name: string | RegExp) => screen.findByRole("dialog", { name });
const settled = () => act(async () => void (await new Promise((done) => setTimeout(done, 30))));
const late = () => act(() => void vi.advanceTimersByTime(HELP_AFTER));

describe("Add a panel (HA-291)", () => {
  it("is on the page with and without panels", async () => {
    show();
    expect(await screen.findByText("No panels yet. Tap “Add a panel”.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Add a panel" })).toBeTruthy();
  });

  it("leads to the code of the panel that appears, and to the panel that was added", async () => {
    const { api, appears } = show();
    const add = vi.spyOn(api, "addPanel");
    await press("Add a panel");
    await dialog("Is LumiLang on the panel already?");
    await press("Yes");
    const look = await dialog("Let the panel show its code");
    expect(within(look).getByRole("status").textContent).toContain("Looking for your panel");
    appears(waits("p1", "Hall panel"));
    const code = await within(await dialog("Add Hall panel")).findByLabelText("Code on the panel");
    expect((code.getRootNode() as Document).activeElement).toBe(code);
    fireEvent.input(code, { target: { value: "123456" } });
    add.mockResolvedValue("entry");
    await press("Add");
    expect(within(await dialog("Hall panel is added")).getByRole("status").textContent).toContain("connecting");
    await press("Done");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("starts at the code when one panel waits, and lists several", async () => {
    show([waits("p1", "Hall panel")]);
    await screen.findByText("Hall panel");
    await press("Add a panel");
    await dialog("Add Hall panel");
    await press("Back");
    const which = await dialog("Which panel?");
    expect(within(which).getByText("Hall panel")).toBeTruthy();
    cleanup();
    show([waits("p1", "Hall panel"), waits("p2", "Kitchen panel")]);
    await screen.findByText("Hall panel");
    await press("Add a panel");
    fireEvent.click(within(await dialog("Which panel?")).getByRole("button", { name: "Add Kitchen panel" }));
    await dialog("Add Kitchen panel");
  });

  it("pairs a panel again that is added already and shows a code", async () => {
    show([{ ...waits("p1", "Hall"), again: true }]);
    await screen.findAllByText("Hall");
    await press("Add a panel");
    await dialog("Connect “Hall” again");
  });

  it("names the address to type once nothing appeared, not before", async () => {
    show();
    await press("Add a panel");
    await settled();
    vi.useFakeTimers();
    fireEvent.click(screen.getByRole("button", { name: "Yes" }));
    await act(async () => {});
    expect(screen.queryByDisplayValue("192.168.1.20")).toBeNull();
    late();
    expect(screen.getByLabelText("Tap “Type the address” there and enter:")).toHaveProperty("value", "192.168.1.20");
    expect(screen.getByRole("button", { name: "Copy address" })).toBeTruthy();
  });

  it.each([
    [{ address: null, problem: "off", others: [] }, /takes no panels right now/],
    [{ address: null, problem: "no_address", others: [] }, /no address on your home network/],
    [{ address: "192.168.1.20", problem: "forwarded", others: [] }, /in a network of its own/],
    [{ address: "192.168.1.20", problem: "silent", others: [] }, /cannot announce itself/],
  ] as [Reach, RegExp][])("says why no panel finds it: %o", async (reach, words) => {
    show([], reach);
    await press("Add a panel");
    await settled();
    vi.useFakeTimers();
    fireEvent.click(screen.getByRole("button", { name: "Yes" }));
    await act(async () => {});
    late();
    expect(screen.getByText(words)).toBeTruthy();
    expect(!!screen.queryByLabelText(/Type the address/)).toBe(!!reach.address);
  });

  it("names another Home Assistant that is offered the same code", async () => {
    show([waits("p1", "Hall panel")], { ...ADDRESS, others: ["Holiday home"] });
    await screen.findByText("Hall panel");
    await press("Add a panel");
    expect(await screen.findByText(/Holiday home is on your network too/)).toBeTruthy();
  });
});
