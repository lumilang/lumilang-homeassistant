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
    listPanels: vi.fn(async () => []),
    ...extra,
  };
  const ctx: any = { api, t: translator("en"), toast: vi.fn() };
  render(<App.Provider value={ctx}><Claim source={{ link_id: "l1" }} onClose={() => {}} /></App.Provider>);
  return api;
}

describe("Keep as a design (HA-82)", () => {
  it("shows the differences, the entities the assistant added and the values that need an entity", async () => {
    const api = mount(REVIEW);
    await screen.findByText(/can't edit this design with tiles/);
    expect(api.claimReview).toHaveBeenCalledWith({ link_id: "l1" });
    expect(screen.getByText("Pages: 1 before, 2 now. Elements: 4 before, 9 now.")).toBeTruthy();
    expect(screen.getByText("no such entity here")).toBeTruthy();
    expect(screen.getByText("exists")).toBeTruthy();
    expect(screen.getByText("needs an entity")).toBeTruthy();
    expect(screen.getByText(/1 other file was not copied. Generator code is never copied/)).toBeTruthy();
  });

  it("says one thing found once, however many places it was found in", async () => {
    const twice = { id: "safety", message: "cover.gate: a safety entity" };
    mount({ ...REVIEW, pads: [{ ...REVIEW.pads[0], findings: [{ ...twice, path: "/a" }, { ...twice, path: "/b" }] as any }] });
    expect((await screen.findAllByText("cover.gate: a safety entity")).length).toBe(1);
  });

  it("saves as new under the typed name, and offers replace only when an earlier claim exists", async () => {
    const api = mount(REVIEW);
    await screen.findByText(/can't edit this design with tiles/);
    expect(screen.queryByLabelText(/Replace/)).toBeNull();
    fireEvent.input(screen.getByLabelText("Name of the design"), { target: { value: "hall" } });
    fireEvent.click(screen.getByRole("button", { name: "Keep" }));
    await screen.findByText("“hall” is saved.");
    expect(api.claimApply).toHaveBeenCalledWith({ claim_id: "c1", mode: "new", name: "hall" });
  });

  it("replaces an earlier claim and offers undo", async () => {
    const api = mount({ ...REVIEW, existing: ["kitchen"], same: true }, { claimApply: vi.fn(async () => ({ files: [{ file: "kitchen.lumi.json", sidecar: "kitchen.lumi.yaml", stem: "kitchen" }], folder: "f", undo: ["kitchen"], handed_over: false })) });
    await screen.findByText(/Replace kitchen\. The old version stays under Earlier versions\./);
    fireEvent.click(screen.getByRole("button", { name: "Keep" }));
    await screen.findByText(/the cloud could not be told/);
    expect(api.claimApply).toHaveBeenCalledWith({ claim_id: "c1", mode: "replace", name: "kitchen" });
    fireEvent.click(screen.getByText("Undo: bring back the old kitchen"));
    await waitFor(() => expect(api.claimUndo).toHaveBeenCalledWith("kitchen"));
  });

  it("says which panel then shows the new version, and asks for a name only for a new design", async () => {
    mount({ ...REVIEW, existing: ["kitchen"], same: true }, { listPanels: vi.fn(async () => [{ panel_id: "p1", name: "Hall panel", file: "kitchen.lumi.json" }, { panel_id: "p2", name: "Other", file: null }]) });
    expect(await screen.findByText("Hall panel then shows the new version.")).toBeTruthy();
    expect(screen.queryByLabelText("Name of the design")).toBeNull();
    fireEvent.click(screen.getByLabelText("Save as a new design"));
    expect((screen.getByLabelText("Name of the design") as HTMLInputElement).value).toBe("kitchen");
  });

  it("leaves the name empty and waits for one where nothing gives it", async () => {
    mount({ ...REVIEW, name: "assistant", named: false });
    const keep = () => screen.getByRole("button", { name: "Keep" }) as HTMLButtonElement;
    const name = (await screen.findByLabelText("Name of the design")) as HTMLInputElement;
    expect(name.value).toBe("");
    expect(keep().disabled).toBe(true);
    fireEvent.input(name, { target: { value: "Evening" } });
    expect(keep().disabled).toBe(false);
  });

  it("does not choose beforehand to replace a screen that only has the same name", async () => {
    const api = mount({ ...REVIEW, existing: ["kitchen"], same: false });
    await screen.findByText(/Replace kitchen/);
    fireEvent.click(screen.getByRole("button", { name: "Keep" }));
    await waitFor(() => expect(api.claimApply).toHaveBeenCalledWith({ claim_id: "c1", mode: "new", name: "kitchen" }));
  });

  it("cannot be kept while a file is damaged, and shows a refusal", async () => {
    mount({ ...REVIEW, blocked: true, pads: [{ ...REVIEW.pads[0], problems: ["state/sidecar.json"] }] });
    await screen.findByText(/These files cannot be used: state\/sidecar.json/);
    expect((screen.getByRole("button", { name: "Keep" }) as HTMLButtonElement).disabled).toBe(true);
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
    expect(screen.getAllByText("Nothing: this screen operates no device.").length).toBeGreaterThan(0);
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
    const api = mount({ ...REVIEW, pads: [{ ...REVIEW.pads[0], pages: 1, controls: [{ entity_id: "cover.blind", name: "Blind", controls: ["open", "position"] }] }] }, {
      listPanels: vi.fn(async () => panels),
      assignScreen: vi.fn(async () => panels.map((p) => (p.panel_id === "b" ? { ...p, file: "kitchen.lumi.json" } : p))),
    });
    expect((await screen.findByText(/open, position/)).closest("details")!.open).toBe(false);
    screen.getByText("Operates: Blind.");
    expect((screen.getByRole("button", { name: "Keep and show on a panel" }) as HTMLButtonElement).disabled).toBe(true);  // two, and neither shows it
    fireEvent.click(screen.getByRole("button", { name: "Only keep" }));
    await screen.findByText("Show kitchen on a panel now:");
    expect(api.assignScreen).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Bath"));
    await screen.findByText("Bath shows it");
    expect(api.assignScreen).toHaveBeenCalledWith("kitchen.lumi.json", ["b"]);
    expect(screen.getByText("Hall").tagName).toBe("BUTTON");
  });

  const HALL = { panel_id: "a", name: "Hall", status: "online", file: null, design_id: "other" };
  const BATH = { panel_id: "b", name: "Bath", status: "online", file: null, design_id: "d1" };
  const single = (more = {}) => ({ ...REVIEW, began: "d1", pads: [{ ...REVIEW.pads[0], pages: 1, ...more }] });
  const shows = (panels: any[]) => ({ listPanels: vi.fn(async () => panels), assignScreen: vi.fn(async (file: string, ids: string[]) => panels.map((p) => (ids.includes(p.panel_id) ? { ...p, file } : p))) });

  it("keeps and shows with one press on the panel that shows what it began from", async () => {
    const api = mount(single(), shows([HALL, BATH]));
    fireEvent.click(await screen.findByRole("button", { name: "Keep and show on Bath" }));
    await screen.findByText("Bath shows it");
    expect(api.claimApply).toHaveBeenCalledTimes(1);
    expect(api.assignScreen).toHaveBeenCalledTimes(1);
    expect(api.assignScreen).toHaveBeenCalledWith("kitchen.lumi.json", ["b"]);
  });

  it("goes to the panel the person chooses, and says when it is kept but not shown", async () => {
    const assignScreen = vi.fn(async () => { throw new Error("offline"); });
    mount(single(), { ...shows([HALL, BATH]), assignScreen });
    fireEvent.change(await screen.findByLabelText("Panel"), { target: { value: "a" } });
    fireEvent.click(screen.getByRole("button", { name: "Keep and show on Hall" }));
    await screen.findByText("The design is saved, but the panel does not show it: offline");
    expect(assignScreen).toHaveBeenCalledWith("kitchen.lumi.json", ["a"]);
    screen.getByText("“kitchen” is saved.");
  });

  it("names what opens above the one button that allows it", async () => {
    const api = mount(single({ opens: ["Front door", "Garage"] }), shows([BATH]));
    await screen.findByText(/^Can open, unlock or disarm: Front door, Garage\./);
    expect(screen.queryByRole("button", { name: /^Keep and show/ })).toBeNull();
    expect(api.claimApply).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Allow all and show on Bath" }));
    await screen.findByText("Bath shows it");
    expect(api.claimApply).toHaveBeenCalledTimes(1);
  });

  it("shows no id, count or call outside More options", async () => {
    mount(single({ calls: [{ action: "light.turn_off", aim: "{{ x }}" }] }));
    await screen.findByText("1 device is missing here or can't do that. Buttons for them do nothing.");
    for (const code of document.querySelectorAll("code")) expect(code.closest("details")).not.toBeNull();
    expect(screen.getByText(/^Pages:/).closest("details")!.open).toBe(false);
  });
});
