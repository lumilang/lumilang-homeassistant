import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import { mockApi } from "../src/api/mock";
import type { WaitingDesign } from "../src/api/types";
import { fakeHass } from "./fixtures";

afterEach(cleanup);
const design = (over: Partial<WaitingDesign> = {}): WaitingDesign => ({ id: "w1", panel_id: "p", panel: "Hall", online: true, display: { w: 480, h: 480, dpi: 170, shape: "rect" },
  version: 1, newer: false, follow: false, at: "2026-12-31T10:00:00+00:00", until: "2027-01-07T10:00:00+00:00", reads: ["Outside"], buttons: [], links: [], ...over });

async function mount(first: WaitingDesign[]) {
  let push: (w: WaitingDesign[]) => void = () => {};
  const studioAnswer = vi.fn(async (_id: string, _show: boolean) => ({ t: "built" }));
  const api = Object.assign(mockApi(), { studioAnswer, subscribeWaiting: vi.fn(async (cb: (w: WaitingDesign[]) => void) => { push = cb; cb(first); return () => {}; }) });
  render(<DisplaysApp hass={fakeHass()} api={api} narrow={false} path="" navigate={() => {}} />);
  await screen.findByText("Add a design");
  return { studioAnswer, push: (w: WaitingDesign[]) => act(async () => push(w)) };
}

describe("a design of the studio waits for a yes (HA-100)", () => {
  it("says what it asks for and shows it only on the yes", async () => {
    const { studioAnswer } = await mount([design({ buttons: [{ verb: "lamp", name: "Table lamp", control: "toggle" }], links: ["https://pictures.example/a.png"], follow: true })]);
    fireEvent.click(await screen.findByText("Look at it"));
    const dialog = screen.getByRole("dialog");
    for (const said of ["Hall", "Outside", "Table lamp: Toggle", "Connect", "https://pictures.example/a.png", "Later versions", "Connect ends that"]) expect(dialog.textContent).toContain(said);
    expect(studioAnswer).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Yes, show it on Hall"));
    expect(studioAnswer).toHaveBeenCalledWith("w1", true);
    expect(await screen.findByText("Hall shows the design.")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("takes a no, and closing the dialog is no answer", async () => {
    const { studioAnswer } = await mount([design()]);
    fireEvent.click(await screen.findByText("Look at it"));
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(studioAnswer).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Look at it"));
    fireEvent.click(screen.getByText("No, don’t show it"));
    await waitFor(() => expect(studioAnswer).toHaveBeenCalledWith("w1", false));
  });

  it("offers no yes for a version that was replaced under the open dialog", async () => {
    const { push } = await mount([design()]);
    fireEvent.click(await screen.findByText("Look at it"));
    await push([design({ id: "w2", version: 2 })]);
    expect(screen.getByRole("dialog").textContent).toContain("no longer waits");
    expect(screen.queryByText("Yes, show it on Hall")).toBeNull();
  });
});
