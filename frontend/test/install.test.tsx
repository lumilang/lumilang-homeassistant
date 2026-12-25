/* The install dialog asks nothing about the board (display-fleet HA-84) and ends with where help is (HA-86): what to do
 * before the page, a link that leaves the board to the install page, design and room once the panel is on. */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useState } from "preact/hooks";
import { DisplaysApp } from "../src/App";
import { mockApi } from "../src/api/mock";
import type { Api, Design, Panel } from "../src/api/types";
import { fakeHass } from "./fixtures";

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

function Harness({ api }: { api: Api }) {
  const [path, setPath] = useState("");
  return <DisplaysApp hass={fakeHass()} api={api} narrow={false} path={path} navigate={(p) => setPath(p)} />;
}

async function open(api: Api) {
  render(<Harness api={api} />);
  fireEvent.click((await screen.findAllByRole("button", { name: /I already have a panel|Install a panel/ }))[0]);
  return within(await screen.findByRole("dialog", { name: "Install a panel" }));
}
const make = (d: ReturnType<typeof within>) => d.getByRole("button", { name: "Make the install link" }) as HTMLButtonElement;

describe("the install dialog (HA-84)", () => {
  it("asks for no board, design or room, and says what a person does before the install page", async () => {
    const d = await open(mockApi());
    expect(d.queryAllByRole("radio")).toEqual([]);
    expect(d.queryByLabelText("Search boards")).toBeNull();
    expect(d.queryByLabelText("Room for the panel")).toBeNull();
    expect(d.queryByLabelText("It will show")).toBeNull();
    expect(d.getByText(/asks which board you have, or detects it/)).toBeTruthy();
    expect(d.getByText(/USB data cable/)).toBeTruthy();
    expect(d.getByText(/Chrome or Edge/)).toBeTruthy();
  });

  it("makes a link that names no board and asks the page to detect it", async () => {
    const api = mockApi();
    const link = vi.spyOn(api, "installLink");
    const d = await open(api);
    expect(link).not.toHaveBeenCalled();  // a link mints a broker login: not on opening the dialog
    fireEvent.click(make(d));
    expect(await d.findByRole("link", { name: /Open the install page/ })).toBeTruthy();
    expect(link).toHaveBeenCalledWith({ detect: true });
    expect(d.getByText(/Once the panel is on/)).toBeTruthy();
  });

  it("says why no link was made and lets the person try again", async () => {
    const api = mockApi();
    const link = vi.spyOn(api, "installLink").mockRejectedValueOnce(new Error("MQTT is not set up"));
    const d = await open(api);
    fireEvent.click(make(d));
    expect((await d.findByRole("alert")).textContent).toContain("MQTT is not set up");
    fireEvent.click(make(d));
    expect(await d.findByRole("link", { name: /Open the install page/ })).toBeTruthy();
    expect(link).toHaveBeenCalledTimes(2);
  });
});

describe("after the install (HA-84)", () => {
  const design: Design = { id: "k1", name: "Kitchen", board: "dlc35010r", rev: 1, pages: [{ title: "Kitchen", tiles: [] }], panels: [] };
  const up: Panel = { panel_id: "dfp_demo", device_id: "dev1", name: "Display", status: "online", board: "dlc35010r", design_id: null };

  it("offers a design once the panel is on, and skipping needs nothing", async () => {
    const api = mockApi({ designs: [design] });
    const subs = new Set<(p: Panel[]) => void>();
    const push = (p: Panel[]) => subs.forEach((cb) => cb(p));
    api.subscribePanels = async (cb) => { subs.add(cb); cb([]); return () => void subs.delete(cb); };
    const assign = vi.spyOn(api, "assign");
    const d = await open(api);
    fireEvent.click(make(d));
    await d.findByRole("link", { name: /Open the install page/ });
    expect(d.getByText(/Closing this skips both/)).toBeTruthy();
    expect(d.queryByLabelText("What should it show?")).toBeNull();
    await waitFor(() => expect(subs.size).toBeGreaterThan(0));
    act(() => push([up]));
    expect(await d.findByText("Display is on.")).toBeTruthy();
    expect(d.getByRole("link", { name: "Device page" }).getAttribute("href")).toBe("/config/devices/device/dev1");
    fireEvent.change(d.getByLabelText("What should it show?"), { target: { value: "k1" } });
    fireEvent.click(d.getByRole("button", { name: "Show it" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("k1", ["dfp_demo"]));
    expect(await d.findByRole("button", { name: "Shown" })).toBeTruthy();
  });
});

describe("where to get help (HA-86)", () => {
  it("names the install page's Get help, and links the page without its token and the forum category", async () => {
    const d = await open(mockApi());
    fireEvent.click(make(d));
    await d.findByRole("link", { name: /Open the install page/ });
    const help = d.getByRole("region", { name: "Need help?" });
    expect(within(help).getByText(/press Get help at the end of the install page/)).toBeTruthy();
    expect(within(help).getByRole("link", { name: "Install page" }).getAttribute("href")).toBe("https://lumilang.ai/install/");
    expect(within(help).getByRole("link", { name: /Third party integrations/ }).getAttribute("href")).toBe("https://community.home-assistant.io/c/third-party/15");
    expect(help.innerHTML).not.toContain("#t=");
  });
});
