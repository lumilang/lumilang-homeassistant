import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ClaimReview } from "../src/api/types";
import { App } from "../src/context";
import { Claim } from "../src/editor/Claim";
import { translator } from "../src/i18n";

afterEach(cleanup);

const REVIEW: ClaimReview = {
  claim_id: "c1",
  source: "link",
  name: "kitchen",
  existing: [],
  blocked: false,
  keep_seconds: 900,
  pads: [{
    pad_id: "p1",
    pages: 2,
    sidecar: true,
    diff: { pages: [1, 2], nodes: [4, 9], entities_added: ["light.ghost"], entities_removed: [], texts_added: ["Hello"], texts_removed: [] },
    introduced: [{ entity_id: "light.ghost", problem: "unknown_entity" }, { entity_id: "light.hall", problem: null }],
    needs_entity: ["temp"],
    findings: [],
    errors: 0,
    warnings: 1,
    skipped: ["gen/source.js"],
    problems: [],
  }],
};

function mount(review: ClaimReview, extra: Record<string, unknown> = {}) {
  const api: any = {
    claimReview: vi.fn(async () => review),
    claimApply: vi.fn(async () => ({ files: [{ file: "kitchen.lumi.json", sidecar: "kitchen.lumi.yaml", stem: "kitchen" }], folder: "lumilang/screens", undo: [], handed_over: true })),
    claimUndo: vi.fn(async () => {}),
    ...extra,
  };
  const ctx: any = { api, t: translator("en"), toast: vi.fn() };
  render(<App.Provider value={ctx}><Claim source={{ link_id: "l1" }} onClose={() => {}} /></App.Provider>);
  return api;
}

describe("Keep as a screen (HA-82)", () => {
  it("shows the differences, the entities the assistant added and the values that need an entity", async () => {
    const api = mount(REVIEW);
    await screen.findByText(/can no longer be edited in the tile editor/);
    expect(api.claimReview).toHaveBeenCalledWith({ link_id: "l1" });
    expect(screen.getByText("Pages: 1 before, 2 now. Elements: 4 before, 9 now.")).toBeTruthy();
    expect(screen.getByText("no such entity here")).toBeTruthy();
    expect(screen.getByText("exists")).toBeTruthy();
    expect(screen.getByText("needs an entity")).toBeTruthy();
    expect(screen.getByText(/1 other file was not copied. Generator code is never copied/)).toBeTruthy();
  });

  it("leaves every critical device off until the person ticks it, and sends only what was ticked (HA-147)", async () => {
    const critical = [{ entity_id: "lock.front", name: "Front door" }, { entity_id: "cover.garage", name: "Garage" }];
    const api = mount({ ...REVIEW, critical });
    const box = (await screen.findByLabelText(/Allow this screen to operate Front door/)) as HTMLInputElement;
    expect(screen.getAllByRole("checkbox").filter((c) => (c as HTMLInputElement).checked)).toEqual([]);
    fireEvent.click(box);
    fireEvent.click(screen.getByText("Keep as a screen", { selector: "button" }));
    await waitFor(() => expect(api.claimApply).toHaveBeenCalled());
    expect(api.claimApply.mock.calls[0][0].allow).toEqual(["lock.front"]);
  });

  it("says one thing found once, however many places it was found in", async () => {
    const twice = { id: "safety", message: "cover.gate: a safety entity" };
    mount({ ...REVIEW, pads: [{ ...REVIEW.pads[0], findings: [{ ...twice, path: "/a" }, { ...twice, path: "/b" }] as any }] });
    expect((await screen.findAllByText("cover.gate: a safety entity")).length).toBe(1);
  });

  it("saves as new under the typed name, and offers replace only when an earlier claim exists", async () => {
    const api = mount(REVIEW);
    await screen.findByText(/can no longer be edited/);
    expect(screen.queryByLabelText(/Replace/)).toBeNull();
    fireEvent.input(screen.getByLabelText("Name of the screen file"), { target: { value: "hall" } });
    fireEvent.click(screen.getAllByText("Keep as a screen").find((e) => e.tagName === "BUTTON")!);
    await screen.findByText(/1 screen file saved in lumilang\/screens/);
    expect(api.claimApply).toHaveBeenCalledWith({ claim_id: "c1", mode: "new", name: "hall" });
  });

  it("replaces an earlier claim and offers undo", async () => {
    const api = mount({ ...REVIEW, existing: ["kitchen"] }, { claimApply: vi.fn(async () => ({ files: [{ file: "kitchen.lumi.json", sidecar: "kitchen.lumi.yaml", stem: "kitchen" }], folder: "f", undo: ["kitchen"], handed_over: false })) });
    await screen.findByText(/Replace kitchen; the old copy is kept for undo/);
    fireEvent.click(screen.getAllByText("Keep as a screen").find((e) => e.tagName === "BUTTON")!);
    await screen.findByText(/the cloud could not be told/);
    expect(api.claimApply).toHaveBeenCalledWith({ claim_id: "c1", mode: "replace" });
    fireEvent.click(screen.getByText("Undo: bring back the old kitchen"));
    await waitFor(() => expect(api.claimUndo).toHaveBeenCalledWith("kitchen"));
  });

  it("cannot be kept while a file is damaged, and shows a refusal", async () => {
    mount({ ...REVIEW, blocked: true, pads: [{ ...REVIEW.pads[0], problems: ["state/sidecar.json"] }] });
    await screen.findByText(/These files cannot be used: state\/sidecar.json/);
    expect((screen.getAllByText("Keep as a screen").find((e) => e.tagName === "BUTTON") as HTMLButtonElement).disabled).toBe(true);
    cleanup();
    mount(REVIEW, { claimReview: vi.fn(async () => { throw new Error("This claim link is unknown, expired, or already used."); }) });
    await screen.findByText(/unknown, expired, or already used/);
  });

  it("lists what is missing now as not allowed, apart from what the screen will operate", async () => {
    mount({ ...REVIEW, pads: [{ ...REVIEW.pads[0], controls: [], not_allowed: [
      { entity_id: "switch.heater", control: "on", problem: "unknown_entity" },
      { entity_id: "cover.blind", control: "position.50", problem: "not_offered" },
    ] }] });
    const said = await screen.findByText(/Not allowed: these are missing now, and stay refused if they appear later/);
    const rows = [...said.nextElementSibling!.children].map((row) => row.textContent);
    expect(rows).toEqual(["switch.heater: on no such entity here", "cover.blind: position.50 not offered now"]);
    expect(screen.getByText("Nothing: this screen operates no device.")).toBeTruthy();
  });

  it("lists what the design's own actions do without a device, and a name no one can judge", async () => {
    mount({ ...REVIEW, pads: [{ ...REVIEW.pads[0], controls: [], calls: [{ action: "light.turn_off", aim: '{"area_id": "hall"}' }, { action: "script.night", aim: "" }], not_allowed: [
      { entity_id: "light.{room}", control: "on", problem: "composed" },
      { entity_id: "script.gone", control: "", problem: "not_offered" },
    ] }] });
    const does = [...(await screen.findByText("What its buttons do once it is on a panel")).nextElementSibling!.children].map((row) => row.textContent);
    expect(does).toEqual(['light.turn_off: {"area_id": "hall"}', "script.night"]);
    expect(screen.queryByText("Nothing: this screen operates no device.")).toBeNull();
    const not = [...screen.getByText(/^Not allowed:/).nextElementSibling!.children].map((row) => row.textContent);
    expect(not).toEqual(["light.{room}: on put together from a value", "script.gone not offered now"]);
  });

  it("names what the screen will operate, and after keeping puts it on a panel with one press", async () => {
    const panels = [{ panel_id: "a", name: "Hall", status: "online", file: null }, { panel_id: "b", name: "Bath", status: "online", file: null }];
    const api = mount({ ...REVIEW, pads: [{ ...REVIEW.pads[0], controls: [{ entity_id: "cover.blind", name: "Blind", controls: ["open", "position"] }] }] }, {
      listPanels: vi.fn(async () => panels),
      assignScreen: vi.fn(async () => panels.map((p) => (p.panel_id === "b" ? { ...p, file: "kitchen.lumi.json" } : p))),
    });
    await screen.findByText(/open, position/);
    fireEvent.click(screen.getAllByText("Keep as a screen").find((e) => e.tagName === "BUTTON")!);
    await screen.findByText("Show kitchen on a panel now:");
    expect(api.assignScreen).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Bath"));
    await screen.findByText("Bath shows it");
    expect(api.assignScreen).toHaveBeenCalledWith("kitchen.lumi.json", ["b"]);
    expect(screen.getByText("Hall").tagName).toBe("BUTTON");
  });
});
