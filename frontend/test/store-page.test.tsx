import { act, cleanup, fireEvent, screen, waitFor } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, type Board } from "../src/api/types";
import { StorePreview } from "../src/store/StoreCard";
import { boardSizes, glassFor } from "../src/store/glass";
import { StorePage } from "../src/store/StorePage";
import { FALLBACK_BOARDS } from "../src/model/boards";
import { wsApi } from "../src/api/ws";
import { fakeHass } from "./fixtures";
import { mountWith } from "./storeHelpers";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const titles = () => screen.getAllByRole("heading", { level: 4 }).map((h) => h.textContent);

/** happy-dom's IntersectionObserver reports nothing, and a card draws only once one says it is in view. */
const inView = () => vi.stubGlobal("IntersectionObserver", class {
  constructor(private told: (seen: { isIntersecting: boolean; target: Element }[]) => void) {}
  observe(el: Element) { queueMicrotask(() => this.told([{ isIntersecting: true, target: el }])); }
  unobserve() {}
  disconnect() {}
});

describe("the store page", () => {
  it("asks the store only after typing stops, with the words typed", async () => {
    const { api } = mountWith(<StorePage />);
    const list = vi.spyOn(api, "storeList");
    await screen.findByText("Weather (e-paper)");
    fireEvent.input(screen.getByLabelText("Search designs"), { target: { value: "w" } });
    fireEvent.input(screen.getByLabelText("Search designs"), { target: { value: "weather" } });
    expect(list).not.toHaveBeenCalledWith(expect.objectContaining({ q: "w" }));
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ q: "weather" })));
    expect(list.mock.calls.filter(([q]) => q.q)).toHaveLength(1);
    await waitFor(() => expect(titles()).toEqual(["Weather (e-paper)"]));
  });

  it("sorts by rating first, then by installs or newest as chosen", async () => {
    const { api } = mountWith(<StorePage />);
    const list = vi.spyOn(api, "storeList");
    await screen.findByText("Weather (e-paper)");
    expect(titles()[0]).toBe("Weather (e-paper)");
    fireEvent.click(screen.getByRole("button", { name: "Newest" }));
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ sort: "new" })));
    await waitFor(() => expect(titles()[0]).toBe("Weather (e-paper)"));
    fireEvent.click(screen.getByRole("button", { name: "Most installed" }));
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ sort: "installs" })));
    await waitFor(() => expect(titles()).toEqual(["Weather (e-paper)", "Room climate", "Front door"]));
  });

  it("loads the next page with the cursor and keeps the first", async () => {
    const { api } = mountWith(<StorePage />);
    const list = vi.spyOn(api, "storeList");
    await screen.findByText("Weather (e-paper)");
    expect(titles()).toHaveLength(3);
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    await waitFor(() => expect(titles()).toHaveLength(4));
    expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ cursor: "3" }));
    expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
  });

  it("shows ratings, installs, ports and the update waiting for a pinned design, and opens it in update mode", async () => {
    mountWith(<StorePage />);
    await screen.findByText("Weather (e-paper)");
    expect(screen.getByText("★ 4.5 (4)")).toBeTruthy();
    expect(screen.getByText("· 41 installs")).toBeTruthy();
    expect(screen.getByRole("group", { name: "Room climate" }).textContent).toContain("sensor");
    expect(screen.getByRole("group", { name: "Front door" }).textContent).toMatch(/lock.*Details/);
    fireEvent.click(screen.getByRole("button", { name: "Update available: 1.2.0" }));
    expect(await screen.findByRole("dialog", { name: "Update “Weather (e-paper)” to 1.2.0" })).toBeTruthy();
    expect(screen.getByText(/only new or changed ports need you/)).toBeTruthy();
    expect(await screen.findByText("New")).toBeTruthy(); // humidity came with 1.2.0
  });

  it("says when the home lacks what a design needs, and can show only what it can bind", async () => {
    const { api } = mountWith(<StorePage />);
    const list = vi.spyOn(api, "storeList");
    await screen.findByText("Weather (e-paper)");
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect(await screen.findByText("This home has no valve")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Only what I can bind"));
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ bindable_only: true })));
    await waitFor(() => expect(screen.queryByText("Garden irrigation")).toBeNull());
  });

  it("says on the card why a design cannot be shown, instead of leaving a blank panel", async () => {
    inView();
    mountWith(<StorePage />, { api: { storeDocument: async () => { throw new ApiError("bad_document", "bad_document"); } } });
    const said = await screen.findAllByText("This design cannot be shown: the design is not a valid LumiLang document.");
    expect(said).toHaveLength(titles().length);
  });

  it("says it does not know the reason when the code is not one it knows, instead of showing the bare code", async () => {
    inView();
    mountWith(<StorePage />, { api: { storeDocument: async () => { throw new ApiError("unknown_error", "unknown_error"); } } });
    const said = await screen.findAllByText("This design cannot be shown: the reason is one this version does not know (unknown_error).");
    expect(said).toHaveLength(titles().length);
  });

  it("says what the store answered when its answer cannot be used, and only then that it did not answer", async () => {
    const page = { state: "offline" as const, reason: "bad_answer", items: [], next: null };
    mountWith(<StorePage />, { api: { storeList: async () => page } });
    expect(await screen.findByText(/cannot use its answer: the store answered in a way that cannot be read/)).toBeTruthy();
    expect(screen.queryByText("Store offline")).toBeNull();  // a store that answered is not offline
    cleanup();
    mountWith(<StorePage />, { api: { storeList: async () => ({ ...page, reason: "unreachable" }) } });
    expect(await screen.findByText(/Your store did not answer/)).toBeTruthy();
  });

  it("offers LumiLang's store as one button, or another address right there, and asks no store before the press", async () => {
    let chosen: string | undefined | null = null;
    const storeList = vi.fn(async () => (chosen === null ? { state: "off" as const, items: [], next: null } : { state: "ok" as const, items: [], next: null }));
    const storeUse = vi.fn(async (url?: string) => { chosen = url; });
    mountWith(<StorePage />, { api: { storeList, storeUse } });
    expect(await screen.findByText(/No store chosen yet/)).toBeTruthy();
    expect(screen.queryByText(/Settings →/)).toBeNull();  // no menu path to follow
    fireEvent.click(screen.getByText("Use the LumiLang store"));
    await waitFor(() => expect(storeUse).toHaveBeenCalledWith(undefined));
    expect(await screen.findByText("No design matches.")).toBeTruthy();
    cleanup();
    chosen = null;
    mountWith(<StorePage />, { api: { storeList, storeUse } });
    fireEvent.click(await screen.findByText("Use another store"));
    fireEvent.input(screen.getByLabelText("Store address"), { target: { value: " https://store.example.test " } });
    fireEvent.click(screen.getByText("Use"));
    await waitFor(() => expect(storeUse).toHaveBeenLastCalledWith("https://store.example.test"));
  });

  it("shows why an address was refused and stays on the choice", async () => {
    const storeUse = vi.fn(async () => { throw new ApiError("store_address_invalid", "This is not a web address."); });
    mountWith(<StorePage />, { api: { storeList: async () => ({ state: "off" as const, items: [], next: null }), storeUse } });
    fireEvent.click(await screen.findByText("Use the LumiLang store"));
    expect(await screen.findByText(/This is not a web address/)).toBeTruthy();
    expect(screen.getByText("Use the LumiLang store")).toBeTruthy();
  });

  it("says the connection to Home Assistant was lost, on the page and on a card, when the websocket library drops the call", async () => {
    inView();
    const lost = { type: "result", success: false, error: { code: 3, message: "Connection lost" } };
    const ws = wsApi(() => fakeHass({ callWS: async () => { throw lost; } }));
    mountWith(<StorePage />, { api: { storeList: ws.storeList } });
    expect(await screen.findByText(/^Something went wrong: the connection to Home Assistant was lost/)).toBeTruthy();
    cleanup();
    mountWith(<StorePage />, { api: { storeDocument: ws.storeDocument } });
    expect((await screen.findAllByText(/^This design cannot be shown: the connection to Home Assistant was lost/)).length).toBe(titles().length);
  });

  it("offers a lapsed account its sign-in again beside the store choice, since a second account would be refused", async () => {
    mountWith(<StorePage />, { api: { storeList: async () => ({ state: "off" as const, items: [], next: null }), storeUse: async () => {}, accountSignIn: async () => ({ state: "done" as const }), account: async () => ({ entry_id: "a", name: "T", state: "signed_out" as const }) } });
    expect(await screen.findByText(/Your LumiLang sign-in has ended/)).toBeTruthy();
    expect(screen.getByText("Sign in again").closest("button")).toBeTruthy();
    expect(screen.getByText("Use the LumiLang store")).toBeTruthy();
  });

  it("keeps a refusal that comes late off the preview that replaced it", async () => {
    inView();
    const fail: Record<string, (e: unknown) => void> = {};
    const storeDocument = (version: string) => new Promise<any>((_, reject) => { fail[version] = reject; });
    const snaps = { draw: async () => null, forget: () => {} } as any;
    let show!: (version: string) => void;
    const Sheet = () => {
      const [version, set] = useState("v1");
      show = set;
      return <StorePreview entry={{ title: "Clock" }} version={version} board={FALLBACK_BOARDS[0]} snaps={snaps} />;
    };
    mountWith(<Sheet />, { api: { storeDocument } });
    await waitFor(() => expect(fail.v1).toBeTruthy());
    await act(async () => show("v2"));
    await waitFor(() => expect(fail.v2).toBeTruthy());
    await act(async () => fail.v1(new ApiError("unreachable", "unreachable")));
    expect(screen.queryByText(/This design cannot be shown/)).toBeNull();
    await act(async () => fail.v2(new ApiError("yanked", "yanked")));
    expect(await screen.findByText(/This design cannot be shown: the store withdrew this version/)).toBeTruthy();
  });
});

describe("the glass a store design is previewed on (HA-164)", () => {
  const EPD: Board = { id: "nm-epd-420", name: 'NM-EPD-420 4.2" e-paper', w: 400, h: 300, dpi: 119, shape: "rect", touch: false, color: "bwr", kind: "epaper", nodes: 100, product: true };
  const all = [...FALLBACK_BOARDS, EPD];
  const of = (boards: string[], tags: string[] = [], panels = [EPD]) => glassFor({ boards, tags }, all, panels);

  it("is one the design names, in colour for a colour design, whatever the home's first panel is", () => {
    expect(of(["320x240", "480x320"], ["colour"]).id).toBe("dlc35010r");
    expect(of(["320x240"], ["colour"]).id).toBe("esp32_2432s024");
    expect(of(["400x300"], ["epaper", "colour"]).id).toBe("nm-epd-420");
    expect(of([], ["colour"]).id).toBe("dlc35010r");
  });

  it("is a panel of the home where one suits, and an e-paper one for an e-paper design", () => {
    expect(of(["320x240", "800x480"], ["colour"], [FALLBACK_BOARDS[0]]).id).toBe(FALLBACK_BOARDS[0].id);
    expect(of([], ["epaper"]).id).toBe("nm-epd-420");
  });

  it("is a glass of the design's own size where no board has it", () => {
    const made = of(["400x400"], ["colour"]);
    expect([made.w, made.h, made.color]).toEqual([400, 400, "rgb565"]);
  });

  it("is the picked one for every card once one is picked under Preview on", async () => {
    inView();
    const { api } = mountWith(<StorePage />);
    const drawnOn = vi.spyOn(api, "previewBundle");
    await screen.findByText("Weather (e-paper)");
    await waitFor(() => expect(drawnOn.mock.calls.map(([b]) => b)).toContain("esp32_2432s024"));
    drawnOn.mockClear();
    fireEvent.change(screen.getByLabelText("Preview on"), { target: { value: "gc9a01" } });
    await waitFor(() => expect(drawnOn).toHaveBeenCalledWith("gc9a01"));
    expect(drawnOn.mock.calls.every(([b]) => b === "gc9a01")).toBe(true);
  });

  it("filters by glass size, which is what the store records", async () => {
    const { api } = mountWith(<StorePage />);
    const list = vi.spyOn(api, "storeList");
    await screen.findByText("Weather (e-paper)");
    fireEvent.change(screen.getByLabelText("Board"), { target: { value: "480x320" } });
    await waitFor(() => expect(list).toHaveBeenCalledWith(expect.objectContaining({ board: "480x320" })));
    expect(boardSizes(FALLBACK_BOARDS, [], [{ boards: ["dlc35010r", "480x320"] }])).toEqual([{ value: "480x320", label: '480 × 320 · Elecrow CrowPanel 3.5"' }]);
  });
});
