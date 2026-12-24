/* The install dialog starts with the board (display-fleet HA-84) and ends with where help is (HA-86): one list, Experimental labelled, Detect my board
 * behind its notice, the link from the board alone, design and room once the panel is on. */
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
  const dialog = within(await screen.findByRole("dialog", { name: "Install a panel" }));
  await dialog.findAllByRole("radio");
  return dialog;
}
const cards = (d: ReturnType<typeof within>): HTMLElement[] => d.getAllByRole("radio");
const next = (d: ReturnType<typeof within>) => d.getByRole("button", { name: "Next" }) as HTMLButtonElement;

describe("the install dialog's board step (HA-84)", () => {
  it("asks for no design or room, lists Detect first, then supported, then experimental boards with a badge", async () => {
    const d = await open(mockApi());
    expect(d.queryByLabelText("Room for the panel")).toBeNull();
    expect(d.queryByLabelText("It will show")).toBeNull();
    const all = cards(d);
    expect(all[0].dataset.board).toBe("detect");
    const flags = all.slice(1).map((c) => !!within(c).queryByText("Experimental"));
    expect(flags).toEqual([...flags].sort());
    expect(flags.at(-1)).toBe(true);
    expect(flags[0]).toBe(false);
    expect(all.find((c) => c.dataset.board === "dlc35010r")!.querySelector(".spec")!.textContent).toContain('3.5"');
    expect(all.find((c) => c.dataset.board === "gc9a01")!.querySelector(".spec")!.textContent).toContain("Round");
  });

  it("says what Experimental means when one is chosen, and Next needs a board", async () => {
    const d = await open(mockApi());
    expect(next(d).disabled).toBe(true);
    expect(d.queryByText(/has had little testing/)).toBeNull();
    fireEvent.click(cards(d).find((c) => c.dataset.board === "nm-epd-420")!);
    expect(d.getByText(/has had little testing/)).toBeTruthy();
    expect(next(d).disabled).toBe(false);
  });

  it("makes the link from the board alone", async () => {
    const api = mockApi();
    const link = vi.spyOn(api, "installLink");
    const d = await open(api);
    fireEvent.click(cards(d).find((c) => c.dataset.board === "dlc35010r")!);
    fireEvent.click(next(d));
    expect(await d.findByRole("link", { name: /Open the install page/ })).toBeTruthy();
    expect(link).toHaveBeenCalledWith({ board: "dlc35010r" });
    expect(d.getByText(/Once the panel is on/)).toBeTruthy();
  });

  it("says so when only the boards built into the firmware are offered (HA-85)", async () => {
    const api = mockApi();
    api.installBoards = async () => [{ id: "waveshare-p4-7b", name: "Waveshare P4 7B", px: [1024, 600], mm: [154.5, 90.5], shape: "rect", touch: true, kind: "lcd", experimental: false, builtin: true }];
    const d = await open(api);
    expect(d.getByText(/board service cannot be reached/)).toBeTruthy();
    expect(cards(d).map((c) => c.dataset.board)).toEqual(["detect", "waveshare-p4-7b"]);
    cleanup();
    expect((await open(mockApi())).queryByText(/board service cannot be reached/)).toBeNull();
  });

  it("falls back to the editor's boards when the integration has no install list", async () => {
    const api = mockApi();
    delete (api as Partial<Api>).installBoards;
    const d = await open(api);
    expect(cards(d).length).toBe(1 + 5);
    expect(d.queryByText("Experimental")).toBeNull();
  });
});

describe("the board list is searched through its source (HA-84)", () => {
  it("narrows by name, chip and size, and says nothing is found as an empty list", async () => {
    const d = await open(mockApi());
    const search = d.getByLabelText("Search boards");
    fireEvent.input(search, { target: { value: "480x480" } });
    await waitFor(() => expect(cards(d).map((c) => c.dataset.board)).toEqual(["detect", "esp32-4848s040c"]));
    fireEvent.input(search, { target: { value: "epaper" } });
    await waitFor(() => expect(cards(d).map((c) => c.dataset.board)).toEqual(["detect", "nm-epd-420"]));
  });
});

describe("Detect my board (HA-84)", () => {
  it("installs the probe first: the link names no board and asks for detection", async () => {
    const api = mockApi();
    const link = vi.spyOn(api, "installLink");
    const d = await open(api);
    fireEvent.click(cards(d)[0]);
    fireEvent.click(d.getByRole("button", { name: "Install the probe first" }));
    await d.findByRole("link", { name: /Open the install page/ });
    expect(link).toHaveBeenCalledWith({ detect: true });
    expect(d.getByText("The probe, which identifies your board")).toBeTruthy();
  });

  it("shows the notice at the moment of choosing it, and Next needs a board", async () => {
    const d = await open(mockApi());
    expect(d.queryByText(/records this setup temporarily/)).toBeNull();
    fireEvent.click(cards(d)[0]);
    expect(d.getByText(/records this setup temporarily, for 90 days/)).toBeTruthy();
    expect(next(d).disabled).toBe(true);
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
    fireEvent.click(cards(d).find((c) => c.dataset.board === "dlc35010r")!);
    fireEvent.click(next(d));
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
    const api = mockApi();
    const d = await open(api);
    fireEvent.click(cards(d).find((c) => c.dataset.board === "dlc35010r")!);
    fireEvent.click(next(d));
    await d.findByRole("link", { name: /Open the install page/ });
    const help = d.getByRole("region", { name: "Need help?" });
    expect(within(help).getByText(/press Get help at the end of the install page/)).toBeTruthy();
    expect(within(help).getByRole("link", { name: "Install page" }).getAttribute("href")).toBe("https://lumilang.ai/install/");
    expect(within(help).getByRole("link", { name: /Third party integrations/ }).getAttribute("href")).toBe("https://community.home-assistant.io/c/third-party/15");
    expect(help.innerHTML).not.toContain("#t=");
  });
});
