import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AssistEntry, Assistant, LinkStatus } from "../src/api/types";
import { ConnectAi, boardOf, fitScale, phaseOf } from "../src/connect/ConnectAi";
import { fresh, scarfHareSession, stateOf, stepWorld, tap } from "../src/connect/scarfHare";
import scene from "../src/connect/scarf-hare.lumi.json";
import { App } from "../src/context";
import de from "../src/i18n/de.json";
import { translator } from "../src/i18n";
import { forgetChoices } from "../src/editor/tryControl";
import { FALLBACK_BOARDS } from "../src/model/boards";

afterEach(() => { cleanup(); localStorage.clear(); forgetChoices(); });
const t = translator("en");
const TRIAL = "https://mcp.example/mcp/l/secret";
const entry = (over: Partial<AssistEntry>): AssistEntry => ({ id: "e1", time: "2026-10-10T10:00:00+00:00", link: "l1", board: "480x320", errors: 0, warnings: 0, touch_errors: null, findings: [], pictures: 1, caught_up: false, ...over });
const link = (over: Partial<Assistant> = {}): Assistant => ({ id: "l1", kind: "trial", expires_at: Date.now() / 1000 + 600, first_seen: null, last_used: null, shares: 4, name: null, carried: false, others: 0, ops: 0, missed: 0, pad_gone: false, ...over });
const status = (over: Partial<LinkStatus> = {}): LinkStatus => ({ address: "https://mcp.example/mcp", signed_in: null, state: "online", assistants: [], ...over });

function mount(shown: LinkStatus = status(), boards = FALLBACK_BOARDS, extra: Record<string, unknown> = {}) {
  let push: (e: AssistEntry[], dropped?: number) => void = () => {};
  const api: any = {
    listPanels: vi.fn(async () => []),
    subscribeAssist: vi.fn(async (cb: (e: AssistEntry[], dropped?: number) => void) => { push = cb; cb([], 0); return () => {}; }),
    assistGet: vi.fn(async () => ({ renderings: [{ board: "480x320", png: "AAAA" }] })),
    assistDelete: vi.fn(async () => {}),
    linkStatus: vi.fn(async () => shown),
    linkPreview: vi.fn(async () => ({ consent: { domains: ["light"], names: true, areas: true, safety: [], exclude: [] }, domains: [{ domain: "light", count: 4, ticked: true }], safety: [], catalog: {}, pad: null, sha: "s" })),
    linkCreate: vi.fn(async () => ({ link_id: "l1", kind: "trial", url: TRIAL, expires_at: Date.now() / 1000 + 600 })),
    subscribePanels: vi.fn(async () => () => {}),
    previewBundle: vi.fn(() => new Promise(() => {})),
    tryEntry: vi.fn(() => new Promise(() => {})),
    ...extra,
  };
  const toast = vi.fn();
  const ctx: any = { api, t, hass: { user: { id: "u1", is_admin: true }, language: "en" }, toast, confirm: vi.fn(() => new Promise((r) => setTimeout(() => r(true), 650))), boards, navigate: vi.fn() };
  render(<App.Provider value={ctx}><ConnectAi /></App.Provider>);
  return { api, toast, push: (e: AssistEntry[], dropped = 0) => act(() => push(e, dropped)) };
}

describe("Connect your own AI", () => {
  it("waits with one path: the address, one action, one consent line, everything else under More options, and the game", async () => {
    const { api } = mount();
    expect(((await screen.findByLabelText("MCP server address")) as HTMLInputElement).value).toBe("https://mcp.example/mcp");
    const signIn = await screen.findByText("Sign in and connect");
    // Not signed in: the one action on the page is signing in; connecting and the help per assistant come later.
    expect(screen.queryByText("Connect my assistant")).toBeNull();
    expect(screen.getAllByRole("tab").length).toBe(5); // the steps for each assistant are in the open (HA-173)
    expect(screen.queryByText("Ask it for a screen")).toBeNull();
    const more = screen.getByText("More options").closest("details")!;
    expect(more.open).toBe(false);
    expect(more.contains(screen.getByText("Make a trial link"))).toBe(true);
    expect(screen.queryByText("Connected assistants")).toBeNull();  // no empty list
    expect(more.contains(await screen.findByText(/It sees 4 entities you share and changes nothing/))).toBe(true);
    expect(signIn.closest("details")).toBeNull();
    expect(screen.getByText("Connect an assistant to begin")).toBeTruthy();
    expect(screen.getByText("Meanwhile, tap the screen to play.")).toBeTruthy();
    // The glass asks for the renderer; the game is its session, not HA's Try it.
    await waitFor(() => expect(api.previewBundle).toHaveBeenCalled());
    expect(api.tryEntry).not.toHaveBeenCalled();
  });

  it("walks sign-in → connect → waiting → connected with one action each, and folds what is done into a line", async () => {
    const signed = { entry_id: "e", name: "Ada", state: "signed_in" as const };
    const { api } = mount(status({ signed_in: signed, account_state: "signed_in" }));
    expect(await screen.findByText(/You are signed in as Ada/)).toBeTruthy();
    const connect = await screen.findByText("Connect my assistant");
    expect(connect.closest("details")).toBeNull();
    expect(await screen.findByText(/It sees 4 entities you share and changes nothing/)).toBeTruthy();  // the consent, by the button
    expect(screen.queryByText("Sign in and connect")).toBeNull();
    cleanup();
    const until = Date.now() / 1000 + 600;
    mount(status({ signed_in: signed, account_state: "signed_in", assistants: [link({ kind: "account", expires_at: until })] }));
    expect(await screen.findByText(/Add the address above to your assistant and sign in there with the same account. Until/)).toBeTruthy();
    expect(screen.queryByText("Connect my assistant")).toBeNull();
    expect(screen.getByText("Cancel")).toBeTruthy();
    expect(screen.getByRole("tabpanel").textContent).toMatch(/^Open claude\.ai\/customize\/connectors/);
    fireEvent.click(screen.getByRole("tab", { name: "ChatGPT" }));
    expect(screen.getByRole("tabpanel").textContent).toMatch(/^Open chatgpt\.com\/plugins/);
    cleanup();
    mount(status({ signed_in: signed, account_state: "signed_in", assistants: [link({ kind: "account", name: "Claude", first_seen: Date.now() / 1000 })] }));
    expect(await screen.findByText("Connected with Claude.")).toBeTruthy();
    expect(screen.getByText(/Your assistant is connected\. Chat with it/)).toBeTruthy();
    expect(screen.queryByText(/Add the address above/)).toBeNull();
    expect(api).toBeTruthy();
  });

  it("shows the MCP server address once, before everything else on the page", async () => {
    mount();
    const address = await screen.findByLabelText("MCP server address");
    const after = (el: Element) => address.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING;
    // How to connect and what the assistant can then do are said in the open (HA-167).
    for (const words of ["How to connect", "What it can then do", /add a custom connector with the address shown here/, "Nothing is saved until you say so."]) expect(after(screen.getByText(words))).toBeTruthy();
    expect(after(screen.getByText("Sign in and connect"))).toBeTruthy();
    expect(after(document.querySelector(".cai-emu")!)).toBeTruthy();
    expect(screen.getAllByLabelText("MCP server address").length).toBe(1);
  });

  it("makes the trial link from More options with the consent it showed, and says where the address goes", async () => {
    const { api } = mount();
    await screen.findByText(/It sees 4 entities/); // Create quotes the answer it showed
    fireEvent.click(screen.getByText("Make a trial link"));
    await waitFor(() => expect(api.linkCreate).toHaveBeenCalledWith(null, expect.objectContaining({ domains: ["light"] }), "s", { kind: "trial" }));
    expect(((await screen.findByLabelText("Your trial link")) as HTMLInputElement).value).toBe(TRIAL);
    expect(screen.getByRole("tabpanel").textContent).toMatch(/^Open claude\.ai\/customize\/connectors/);
  });

  it("calls a trial link connected only once an assistant has used it", async () => {
    const shown = status({ assistants: [link()] });
    const { api } = mount(shown);
    await screen.findByText(/It sees 4 entities/);
    fireEvent.click(screen.getByText("Make a trial link"));
    await screen.findByLabelText("Your trial link");
    expect(screen.queryByText(/is connected|Connected with/)).toBeNull();
    expect(screen.getByText("Add LumiLang to your assistant")).toBeTruthy();
    api.linkStatus.mockResolvedValue(status({ assistants: [link({ first_seen: Date.now() / 1000, name: "Claude" })] }));
    cleanup();
    mount(status({ assistants: [link({ first_seen: Date.now() / 1000, name: "Claude" })] }));
    expect(await screen.findByText(/Connected with Claude/)).toBeTruthy();
  });

  it("keeps the trial link it made in view, with Copy, when the first version lands and when versions are there already", async () => {
    // The audit: making the link folded the Connection card (it followed the phase) and the link went out of sight.
    const { push } = mount();
    await screen.findByText(/It sees 4 entities/);
    fireEvent.click(screen.getByText("Make a trial link"));
    await screen.findByLabelText("Your trial link");
    push([entry({ id: "a" })]); // the page turns from the steps to the versions
    await screen.findByText("Versions");
    const url = (await screen.findByLabelText("Your trial link")) as HTMLInputElement;
    expect(url.value).toBe(TRIAL);
    expect(url.closest("details")!.open).toBe(true);
    expect(screen.getAllByRole("button", { name: "Copy address" }).length).toBeGreaterThan(0);
  });

  it("keeps what the person chose to share when the first version changes the page around it (HA-80)", async () => {
    const usual = { domains: ["light"], names: true, areas: true, safety: ["lock"], exclude: [] as string[] };
    const linkPreview = vi.fn(async (_design: string | null, choice?: Partial<typeof usual>) => {
      const consent = { ...usual, ...choice };
      return { consent, domains: [{ domain: "light", count: 4, ticked: true }], safety: [{ group: "lock", count: 2, ticked: consent.safety.includes("lock") }], catalog: {}, pad: null, sha: `locks: ${consent.safety.length}` };
    });
    const { api, push } = mount(status({ signed_in: { entry_id: "e", name: "Ada", state: "signed_in" } }), FALLBACK_BOARDS, { linkPreview });
    const lock = () => screen.getByLabelText(/lock \(2\)/) as HTMLInputElement;
    const connect = () => screen.getByText("Make a trial link").closest("button") as HTMLButtonElement; // the boxes are the trial link's
    await screen.findByLabelText(/lock \(2\)/);
    const before = connect();
    fireEvent.click(lock());
    await waitFor(() => expect(connect().disabled).toBe(false));
    await push([entry({})]);
    await screen.findByLabelText(/lock \(2\)/);
    expect(connect()).not.toBe(before); // the panel was made anew
    await waitFor(() => expect(connect().disabled).toBe(false));
    expect(lock().checked).toBe(false);
    fireEvent.click(connect());
    await waitFor(() => expect(api.linkCreate).toHaveBeenCalled());
    expect(api.linkCreate.mock.calls[0].slice(1, 3)).toEqual([{ ...usual, safety: [] }, "locks: 0"]);
  });

  it("names one of this home's designs in the card's prompt, so it can be pasted as it is (HA-148, HA-176)", async () => {
    const shown = status({ signed_in: { entry_id: "e", name: "Ada", state: "signed_in" }, assistants: [link({ kind: "account", name: "Claude", first_seen: 1 })] });
    mount(shown, FALLBACK_BOARDS, { listDesigns: vi.fn(async () => [{ id: "d", name: "abc" }]), listScreens: vi.fn(async () => []) });
    await waitFor(() => expect(document.querySelector("#df-handoff-prompt")!.textContent).toBe("Use the LumiLang MCP server to open this LumiLang design by its name. Show it to me first.\nDesign: abc (id d)\nIf I haven't said what to change, ask me once you have shown it."));
  });

  it("has one lead on the waiting page: the card where the home has a design, else the line; the steps once, the address once (HA-173, HA-176)", async () => {
    const withDesign = { listDesigns: vi.fn(async () => [{ id: "d", name: "abc" }]), listScreens: vi.fn(async () => []) };
    mount(status({ signed_in: { entry_id: "e", name: "Ada", state: "signed_in" } }), FALLBACK_BOARDS, withDesign);
    await waitFor(() => expect(document.querySelector(".handoff")).toBeTruthy());
    expect(document.querySelector(".cai-lead")).toBeNull();
    expect(document.querySelectorAll(".handoff").length).toBe(1);
    expect(screen.getAllByText("Add LumiLang to your assistant").length).toBe(1);
    expect(document.querySelector(".handoff")!.textContent).not.toContain("Claude");
    cleanup();
    mount(status(), FALLBACK_BOARDS, { listDesigns: vi.fn(async () => []), listScreens: vi.fn(async () => []) });
    await screen.findByText("Add LumiLang to your assistant");
    expect(document.querySelector(".handoff")).toBeNull();
    expect(document.querySelectorAll(".cai-lead").length).toBe(1);
  });

  it("shows an assistant's save request, opens the review, and takes a no (HA-149)", async () => {
    const assistSaveDismiss = vi.fn(async () => {});
    const claimReview = vi.fn(() => new Promise(() => {}));
    const { push } = mount(status(), FALLBACK_BOARDS, { assistSaveDismiss, claimReview });
    await push([entry({ id: "a", save_request: { name: "abc", at: "2026-10-10T10:00:00+00:00" } })]);
    expect(await screen.findByText(/asks to save version 1 as “abc”. Nothing is saved until you confirm/)).toBeTruthy();
    fireEvent.click(screen.getByText("Don’t save"));
    expect(assistSaveDismiss).toHaveBeenCalledWith("a");
    fireEvent.click(screen.getByText("Review and save"));
    await waitFor(() => expect(claimReview).toHaveBeenCalledWith({ entry_id: "a" }));
  });

  it("has no second card for the connection where the home has a design: it is under More options of the card (HA-176)", async () => {
    const { push } = mount(status({ signed_in: { entry_id: "e", name: "Ada", state: "signed_in" } }), FALLBACK_BOARDS, { listDesigns: vi.fn(async () => [{ id: "d", name: "abc" }]), listScreens: vi.fn(async () => []) });
    await push([entry({ id: "a" })]);
    await screen.findByText("Versions");
    await waitFor(() => expect(document.querySelector(".handoff")).toBeTruthy());
    expect(screen.queryByText("Connection")).toBeNull();
    const card = document.querySelector("details.handoff")!;
    await waitFor(() => expect(card.textContent).toContain("https://")); // the server's address
    fireEvent.click(screen.getByText("More options"));
    expect(card.contains(await screen.findByText("Try it without an account"))).toBe(true);
  });

  it("opens the Connection card with versions there and no assistant, and keeps it open after a trial link", async () => {
    const { push } = mount();
    push([entry({ id: "a" })]);
    await screen.findByText("Versions");
    const card = () => screen.getByText("Connection").closest("details")!;
    await waitFor(() => expect(card().open).toBe(true));
    await screen.findByText(/It sees 4 entities/);
    fireEvent.click(screen.getByText("Make a trial link"));
    await screen.findByLabelText("Your trial link");
    expect(card().open).toBe(true);
  });

  it("says when the assistant has connected", async () => {
    mount(status({ assistants: [link({ first_seen: Date.now() / 1000 })] }));
    expect(await screen.findByText("Connected. Waiting for its first picture")).toBeTruthy();
  });

  it("turns into versions beside the glass when the first picture lands, and follows the newest", async () => {
    const { api, toast, push } = mount();
    await screen.findByText("Sign in and connect");
    push([entry({ id: "a" })]);
    expect(await screen.findByText("Versions")).toBeTruthy();
    expect(toast).toHaveBeenCalledWith("Your assistant's first picture is here");
    await waitFor(() => expect(api.tryEntry).toHaveBeenCalledWith(expect.objectContaining({ entry_id: "a" }), expect.any(Function)));
    push([entry({ id: "b", warnings: 1, findings: [{ id: "x", path: "/", severity: "warning", message: "too small" }] }), entry({ id: "a" })]);
    await waitFor(() => expect(api.tryEntry).toHaveBeenCalledWith(expect.objectContaining({ entry_id: "b" }), expect.any(Function)));
    expect(toast).not.toHaveBeenCalledWith("A new version from your assistant");
    expect(screen.getByText("too small")).toBeTruthy();
    // An older version picked: a new one is announced but not jumped to.
    fireEvent.click(screen.getByText("Version 1"));
    await waitFor(() => expect(api.tryEntry).toHaveBeenLastCalledWith(expect.objectContaining({ entry_id: "a" }), expect.any(Function)));
    push([entry({ id: "c", link: "l2" }), entry({ id: "b" }), entry({ id: "a" })]);
    await screen.findByText("Version 3");
    expect(toast).toHaveBeenCalledWith("A new version from your assistant");
    expect(api.tryEntry).toHaveBeenLastCalledWith(expect.objectContaining({ entry_id: "a" }), expect.any(Function));
    expect(screen.getByText("Earlier link")).toBeTruthy();
    fireEvent.click(screen.getByText("Go to newest"));
    await waitFor(() => expect(api.tryEntry).toHaveBeenLastCalledWith(expect.objectContaining({ entry_id: "c" }), expect.any(Function)));
  });

  it("asks which design a version belongs to that does not say so, the ones its assistant had opened first (HA-148)", async () => {
    // Planted: the version put with the design that was read last. Watched: a new screen stood as a version of it.
    const assistAssign = vi.fn(async () => {});
    const { push } = mount(status(), FALLBACK_BOARDS, { assistAssign, listDesigns: vi.fn(async () => [{ id: "d1", name: "Attic" }, { id: "d2", name: "Hall" }]), listScreens: vi.fn(async () => []) });
    await push([entry({ id: "a", read: [{ name: "Hall", kind: "design", id: "d2" }] })]);
    const pick = (await screen.findByLabelText("This version belongs to")) as HTMLSelectElement;
    expect([...pick.options].map((o) => o.textContent)).toEqual(["A new design", "Hall", "Attic"]);
    fireEvent.change(pick, { target: { value: "design:d2" } });
    await waitFor(() => expect(assistAssign).toHaveBeenCalledWith("a", "design", "d2"));
    await push([entry({ id: "a", screen: { name: "Hall", kind: "design", id: "d2" } })]);
    await waitFor(() => expect(screen.queryByLabelText("This version belongs to")).toBeNull());
  });

  it("leaves the panel as it is when a newer version arrives; only a press sends it (HA-81)", async () => {
    // Planted: the panel following to the newest version. Watched: assistPreview called for "b" with nobody pressing.
    const assistPreview = vi.fn(async (_: { entry_id: string }) => ({ stop: () => {} }));
    const { api, push } = mount(status(), FALLBACK_BOARDS, { assistPreview, subscribePanels: vi.fn(async (cb: (p: unknown[]) => void) => { cb([{ panel_id: "p1", name: "Tab5", status: "online" }]); return () => {}; }) });
    push([entry({ id: "a" })]);
    fireEvent.click(await screen.findByText("Show on a panel"));
    await waitFor(() => expect(assistPreview).toHaveBeenCalledTimes(1));
    push([entry({ id: "b" }), entry({ id: "a" })]);
    await waitFor(() => expect(api.tryEntry).toHaveBeenCalledWith(expect.objectContaining({ entry_id: "b" }), expect.any(Function)));
    expect(assistPreview).toHaveBeenCalledTimes(1);
    fireEvent.click(await screen.findByText("Show on a panel"));
    await waitFor(() => expect(assistPreview.mock.calls.at(-1)![0].entry_id).toBe("b"));
  });

  it("says how many older versions the history no longer lists, and nothing while it lists them all", async () => {
    const { push } = mount();
    await screen.findByText("Sign in and connect");
    push([entry({ id: "a" })]);
    await screen.findAllByText("Version 1");
    expect(screen.queryByText(/no longer listed/)).toBeNull();
    push([entry({ id: "a" })], 3);
    expect((await screen.findByText(/older versions are no longer listed/)).textContent).toBe("3 older versions are no longer listed: Home Assistant keeps the newest 200 versions, at most 8 MB");
  });

  it("says when the panel a screen would be shown on draws it on another glass than the assistant drew for (R73)", async () => {
    const panel = (dpi: number) => ({ panel_id: "p1", name: "Tab5", status: "online", display: { w: 1280, h: 720, dpi } });
    for (const [dpi, shown] of [[294, false], [160, true]] as const) {
      // (a panel that reports no density gets the same note without it: below)
      const { push } = mount(status(), FALLBACK_BOARDS, { assistPreview: vi.fn(), subscribePanels: vi.fn(async (cb: (p: unknown[]) => void) => { cb([panel(dpi)]); return () => {}; }) });
      push([entry({ board: "1280x720@294" })]);
      await screen.findAllByText("Version 1");
      await waitFor(() => expect(document.querySelector(".cai-bar")).toBeTruthy());
      expect(!!screen.queryByText(/Tab5 draws this design on its own glass, 1280 × 720 at 160 dpi\. The assistant drew it for 1280 × 720 at 294 dpi/)).toBe(shown);
      cleanup();
    }
    const { push } = mount(status(), FALLBACK_BOARDS, { assistPreview: vi.fn(), subscribePanels: vi.fn(async (cb: (p: unknown[]) => void) => { cb([{ panel_id: "p1", name: "Tab5", status: "online", display: { w: 800, h: 480 } }]); return () => {}; }) });
    push([entry({ board: "1280x720@294" })]);
    expect(await screen.findByText("Tab5 draws this design on its own glass, 800 × 480. The assistant drew it for 1280 × 720 at 294 dpi, so sizes on that panel differ from this picture.")).toBeTruthy();
  });

  it("says beside the glass what is live, what is linked to nothing and why a control does not act, and asks before a lock (R73, R74)", async () => {
    let said: ((leaf: string, payload: string) => void) | null = null;
    const confirmTap = vi.fn(async () => {});
    const m = mount(status(), FALLBACK_BOARDS, {
      previewBundle: vi.fn(() => new Promise(() => {})),
      tryEntry: vi.fn(async (_input: unknown, onMessage: (leaf: string, payload: string) => void) => { said = onMessage; return { emit: vi.fn(), confirm: confirmTap, stop: vi.fn() }; }),
    });
    m.push([entry({ board: "480x320" })]);
    await waitFor(() => expect(said).not.toBeNull());
    await act(async () => said!("status", JSON.stringify({ live: ["light.porch"], unbound: [{ key: "kitchen_state", sample: true }], controls: [{ verb: "light.porch.toggle", device: "Porch" }, { verb: "lock.front.unlock", device: "Front door", asks: true }, { verb: "made_up", why: "made_up: no control of an entity" }] })));
    expect(await screen.findByText(/Live values of your home\. The assistant itself changes nothing/)).toBeTruthy();
    expect(screen.getByText(/show the assistant's sample value, not your home's: kitchen_state/)).toBeTruthy();
    expect(screen.getByText("Asks before it acts: Front door.")).toBeTruthy();
    expect(screen.getByText("made_up: no control of an entity")).toBeTruthy();
    await act(async () => said!("ask", JSON.stringify({ token: "t1", verb: "lock.front.unlock", device: "Front door", action: "lock.unlock" })));
    await waitFor(() => expect(confirmTap).toHaveBeenCalledWith("t1"));
  });

  it("asks before a version's first tap controls a device, says when it only looks, and asks again for the next one (HA-34)", async () => {
    let said: ((leaf: string, payload: string) => void) | null = null;
    const turn = vi.fn(async (_on: boolean) => {});
    const tryEntry = vi.fn(async (_input: unknown, onMessage: (leaf: string, payload: string) => void) => { said = onMessage; return { emit: vi.fn(), act: turn, confirm: vi.fn(), stop: vi.fn() }; });
    const m = mount(status(), FALLBACK_BOARDS, { previewBundle: vi.fn(() => new Promise(() => {})), tryEntry });
    m.push([entry({ id: "a", board: "480x320" })]);
    await waitFor(() => expect(tryEntry).toHaveBeenCalledTimes(1));
    expect(tryEntry.mock.calls[0]![0]).not.toHaveProperty("acts");
    const tap = () => act(async () => said!("would_run", JSON.stringify(["light.toggle · Porch"])));
    const press = async (name: string) => { await act(async () => { await new Promise((r) => setTimeout(r, 650)); }); fireEvent.click(await screen.findByRole("button", { name })); };
    await tap();
    expect(await screen.findByText("Taps here will control real devices. Continue?")).toBeTruthy();
    const dlg = screen.getByRole("dialog");
    await act(async () => { await new Promise((r) => setTimeout(r, 650)); });
    fireEvent.click(within(dlg).getByRole("button", { name: "Look only" }));
    await waitFor(() => expect(turn).toHaveBeenLastCalledWith(false));
    await tap();
    expect(await screen.findByText("This tap would switch Porch.")).toBeTruthy();
    await press("Control real devices");
    await waitFor(() => expect(turn).toHaveBeenLastCalledWith(true));
    expect(screen.getByText("Taps control your real devices.")).toBeTruthy();
    await act(async () => said!("ran", JSON.stringify({ device: "Porch", action: "light.toggle" })));
    expect(await screen.findByText("Sent to Porch.")).toBeTruthy();
    m.push([entry({ id: "b", board: "480x320" }), entry({ id: "a", board: "480x320" })]);
    await waitFor(() => expect(tryEntry).toHaveBeenCalledTimes(2));
    expect(tryEntry.mock.calls[1]![0]).toMatchObject({ entry_id: "b" });
    expect(tryEntry.mock.calls[1]![0]).not.toHaveProperty("acts");
    fireEvent.click(screen.getByText("Version 1")); // allowed before: it does not ask again
    await waitFor(() => expect(tryEntry).toHaveBeenCalledTimes(3));
    expect(tryEntry.mock.calls[2]![0]).toMatchObject({ entry_id: "a", acts: true });
  });

  it("knows the phase, the board and the scale", () => {
    expect(phaseOf(null)).toBe("start");
    expect(phaseOf(status({ assistants: [link({ expires_at: 1 })] }))).toBe("start");
    expect(phaseOf(status({ assistants: [link()] }))).toBe("connect");
    expect(phaseOf(status({ assistants: [link({ first_seen: 1 })] }))).toBe("connected");
    const fallback = FALLBACK_BOARDS[1];
    expect(boardOf(entry({ board: "480x320" }), FALLBACK_BOARDS, fallback).id).toBe("dlc35010r");
    expect(boardOf(entry({ board: "junk" }), FALLBACK_BOARDS, fallback)).toBe(fallback);
    // A size no catalogue board has is the user's screen, drawn as a glass of its own (2026-10-11): never the fallback.
    const own = boardOf(entry({ board: "1024x600@170" }), FALLBACK_BOARDS, fallback);
    expect([own.w, own.h, own.dpi, own.shape, own.id.startsWith("custom:")]).toEqual([1024, 600, 170, "rect", true]);
    expect(boardOf(entry({ board: "720x720-round" }), FALLBACK_BOARDS, fallback)).toMatchObject({ w: 720, h: 720, dpi: 160, shape: "round" });
    expect(boardOf(entry({ board: "gc9a01" }), FALLBACK_BOARDS, fallback).id).toBe("gc9a01"); // the cloud's board id
    // R73: the glass the MCP server drew on, density included: a catalogue board of that glass by name, else exactly it.
    expect(boardOf(entry({ board: "480x320@165" }), FALLBACK_BOARDS, fallback).id).toBe("dlc35010r");
    expect(boardOf(entry({ board: "1280x720@294" }), FALLBACK_BOARDS, fallback)).toMatchObject({ w: 1280, h: 720, dpi: 294, shape: "rect" });
    const small = FALLBACK_BOARDS[2]; // 320 x 240
    expect(fitScale(small, 0, Infinity, 1)).toBe(1);
    // Room to spare: whole device pixels per panel pixel, as many as the width and the height allow.
    expect(fitScale(small, 10_000, 500, 1)).toBe(1);
    expect(fitScale(small, 900, 700, 1)).toBe(2);
    expect(fitScale(small, 2000, 2000, 1)).toBe(5);
    expect(fitScale(small, 900, 700, 2)).toBe(2.5); // 5 device pixels at 2x
    expect(fitScale(small, 500, 700, 3)).toBeCloseTo(4 / 3); // 4 device pixels at 3x, never a fraction of one
    // Too narrow: smaller than natural to fit, an e-paper glass by whole device pixels where it can.
    expect(fitScale(FALLBACK_BOARDS[1], 300, Infinity, 1)).toBeLessThan(300 / 480);
    const paper = { ...small, kind: "epaper" as const, color: "bwr" };
    expect(fitScale(paper, 300, Infinity, 2)).toBe(0.5);
    expect(fitScale(paper, 300, Infinity, 1)).toBeLessThan(1); // narrower than one device pixel each: it still fits
  });

  it("says a version has no picture, and lists the version's findings and the connection under the glass", async () => {
    const { api, push } = mount();
    await screen.findByText("Sign in and connect");
    push([entry({ id: "b", warnings: 1, findings: [{ id: "x", path: "/", severity: "warning", message: "light.ghost: no such entity" }] }), entry({ id: "a", pictures: 0 })]);
    expect(await screen.findByText("No picture yet")).toBeTruthy();
    expect(api.assistGet).toHaveBeenCalledTimes(1); // only the version that has one is fetched
    expect(screen.getByText("What Home Assistant found")).toBeTruthy();
    expect(screen.getByText("light.ghost: no such entity")).toBeTruthy();
    expect(screen.getByText("Connection")).toBeTruthy();
    fireEvent.click(screen.getByText("Version 1"));
    expect(await screen.findByText("Home Assistant found nothing to fix in this version.")).toBeTruthy();
    expect(screen.getAllByText(/the preview draws it live/).length).toBeGreaterThan(0);
  });

  it("draws an e-paper version on paper and any other in the board's colours", async () => {
    const boards = [...FALLBACK_BOARDS, { id: "nm-epd-420", name: "EPD", w: 400, h: 300, dpi: 119, shape: "rect" as const, touch: false, color: "bwr", kind: "epaper" as const, nodes: 100, product: true }];
    const { push } = mount(undefined, boards);
    await screen.findByText("Sign in and connect");
    push([entry({ id: "p", board: "nm-epd-420" })]);
    await screen.findByText("Versions");
    expect(document.querySelector(".cai-glass .glass")!.classList.contains("light")).toBe(true);
    expect(document.querySelector(".cai-glass .glass .paper")).toBeTruthy();
    push([entry({ id: "l", board: "480x320" }), entry({ id: "p", board: "nm-epd-420" })]);
    await waitFor(() => expect(document.querySelector(".cai-glass .glass")!.classList.contains("light")).toBe(false));
    expect(document.querySelector(".cai-glass .glass .paper")).toBeNull();
  });
});

describe("what to do next, in every state (HA-173)", () => {
  const SERVER = "https://mcp.example/mcp";
  const connected = { first_seen: Date.now() / 1000, name: "Claude" };

  it("says in each of the four states to chat with the assistant and that the designs appear on this page (HA-173)", async () => {
    mount();
    expect(await screen.findByText(/Add the LumiLang MCP server to your assistant once, then chat with it: ask for a design and it appears on this page/)).toBeTruthy();
    cleanup();
    mount(status({ assistants: [link({ kind: "account" })] }));
    expect(await screen.findByText(/linked but has not connected yet\. Open a chat with it and ask for a design; it appears on this page/)).toBeTruthy();
    cleanup();
    mount(status({ assistants: [link({ kind: "account", ...connected })] }));
    expect(await screen.findByText(/Your assistant is connected\. Chat with it and ask for a design; it appears on this page/)).toBeTruthy();
    cleanup();
    const { push } = mount(status({ assistants: [link({ kind: "account", ...connected })] }));
    await screen.findByText(/Your assistant is connected/);
    push([entry({ id: "a" })]);
    expect(await screen.findByText(/Keep chatting with your assistant: each new design or change it makes is added to the list here, without reloading/)).toBeTruthy();
    expect(screen.getByText("Design by chatting.")).toBeTruthy(); // the same lead, above the versions
  });

  it("gives each named assistant the steps and the link of its own documentation, with this page's address, and claims none works (HA-173)", async () => {
    mount(status({ assistants: [link({ kind: "account", ...connected })] }));
    await screen.findByText("Add LumiLang to your assistant");
    const hosts: Record<string, string> = { Claude: "support.claude.com", "Claude Code": "code.claude.com", ChatGPT: "developers.openai.com", "GitHub Copilot": "code.visualstudio.com" };
    expect(screen.getAllByRole("tab").map((x) => x.textContent)).toEqual(["Claude", "Claude Code", "ChatGPT", "GitHub Copilot", "Other"]);
    for (const [name, host] of Object.entries(hosts)) {
      fireEvent.click(screen.getByRole("tab", { name }));
      const panel = screen.getByRole("tabpanel");
      expect(panel.querySelectorAll("ol li").length).toBeGreaterThan(1);
      const doc = panel.querySelector("a.cai-doc") as HTMLAnchorElement;
      expect(new URL(doc.href).host).toBe(host); // the assistant's own documentation, not a third party
      expect(doc.rel).toContain("noopener");
      expect(doc.textContent).toBe(`${name}: official instructions`);
    }
    fireEvent.click(screen.getByRole("tab", { name: "Claude Code" }));
    expect(screen.getByRole("tabpanel").textContent).toContain(`claude mcp add --transport http lumilang ${SERVER}`);
    fireEvent.click(screen.getByRole("tab", { name: "ChatGPT" }));
    expect(screen.getByRole("tabpanel").textContent).toContain(`${SERVER} as the Server URL`);
    fireEvent.click(screen.getByRole("tab", { name: "GitHub Copilot" }));
    expect(screen.getByRole("tabpanel").textContent).toContain(`enter ${SERVER}`);
    fireEvent.click(screen.getByRole("tab", { name: "Other" }));
    expect(screen.getByRole("tabpanel").querySelector("a")).toBeNull();
    // Without a real connection tested, the page says "supports MCP" and never that an assistant works.
    expect(document.body.textContent).toMatch(/Any assistant that supports MCP can connect/);
    expect(document.body.textContent).not.toMatch(/works with|tested with|compatible with|certified/i);
  });

  it("has the same steps once versions are there, in a card that is closed until it is wanted (HA-173)", async () => {
    const { push } = mount();
    await screen.findByText("Add LumiLang to your assistant");
    push([entry({ id: "a" })]);
    await screen.findByText("Versions");
    const card = screen.getByText("Add an assistant, and requests to copy").closest("details")!;
    expect(card.open).toBe(false);
    expect(card.contains(screen.getByText("Add LumiLang to your assistant"))).toBe(true);
    expect(card.contains(screen.getByText("Things to ask"))).toBe(true);
    fireEvent.click(screen.getByRole("tab", { name: "Claude Code" }));
    expect(screen.getByRole("tabpanel").textContent).toContain(`claude mcp add --transport http lumilang ${SERVER}`);
  });

  it("offers requests that copy as they are written; where the home has a design, the card has the request to edit it, said once (HA-173)", async () => {
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    mount(status(), FALLBACK_BOARDS, { listDesigns: vi.fn(async () => [{ id: "d", name: "abc" }]), listScreens: vi.fn(async () => []) });
    await screen.findByText("Things to ask");
    const list = document.querySelector(".cai-asks")!;
    expect([...list.querySelectorAll("q")].map((q) => q.textContent)).toEqual(expect.arrayContaining([
      expect.stringMatching(/^Use the LumiLang MCP server to design a home screen for my .+ with the living room lights and the outside temperature\.$/),
      "Use the LumiLang MCP server to make the clock bigger, and the numbers easy to read from across the room.",
    ]));
    expect(list.textContent).not.toContain("Design: abc");
    for (const q of list.querySelectorAll("q")) expect(q.textContent).toMatch(/^Use the LumiLang MCP server to /);
    const row = [...list.querySelectorAll(".cai-prompt")].find((r) => r.textContent!.includes("clock bigger"))!;
    fireEvent.click(row.querySelector("button")!);
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("Use the LumiLang MCP server to make the clock bigger, and the numbers easy to read from across the room."));
    expect(row.querySelector("button")!.textContent).toBe("Copied");
  });

  it("adds a design the assistant makes to the list as it arrives, with no reload and no new request for the list (HA-173)", async () => {
    const { api, push } = mount();
    await screen.findByText("Add LumiLang to your assistant");
    push([entry({ id: "a" })]);
    await screen.findByText("Versions");
    expect(document.querySelectorAll(".cai-ver").length).toBe(1);
    push([entry({ id: "b" }), entry({ id: "a" })]);
    await waitFor(() => expect(document.querySelectorAll(".cai-ver").length).toBe(2));
    expect(document.querySelector(".cai-ver.on")?.getAttribute("data-id")).toBe("b"); // and the newest is the one shown
    expect(api.subscribeAssist).toHaveBeenCalledTimes(1);
  });

  it("keeps the actions of a version to its three buttons and a menu, so a narrow row never ends in a lone button (HA-173)", async () => {
    const panels = [{ panel_id: "p1", name: "Tab5", status: "online", display: { w: 1280, h: 720, dpi: 294 } }];
    const { push } = mount(status(), FALLBACK_BOARDS, {
      assistPreview: vi.fn(), assistSave: vi.fn(), sharePublish: vi.fn(), claimReview: vi.fn(),
      subscribePanels: vi.fn(async (cb: (p: unknown[]) => void) => { cb(panels); return () => {}; }),
    });
    push([entry({ id: "a" })]);
    await waitFor(() => expect(document.querySelector(".cai-bar")).toBeTruthy());
    await waitFor(() => expect(screen.getByText("Show on a panel")).toBeTruthy());
    const acts = [...document.querySelectorAll(".cai-acts > *")];
    expect(acts.map((e) => e.textContent)).toEqual(["Show on a panel", "Keep as a design…", "Share"]);
    expect(document.querySelectorAll(".cai-bar > .btn").length).toBe(0); // "Go to newest" shows only after an older one was picked
    fireEvent.click(screen.getByLabelText("More actions"));
    expect(screen.getAllByRole("menuitem").map((e) => e.textContent)).toEqual(["Edit", "Delete"]);
  });

  it("names a design a design in German on this page, never a Bildschirm or a Display (HA-173)", () => {
    const own = Object.entries(de as Record<string, string>).filter(([k]) => /^(cai\.(start|go|ex|more|prompt|panel_glass)|assist\.keep$|claim\.(title|keep)$)/.test(k));
    expect(own.length).toBeGreaterThan(40);
    for (const [k, v] of own) {
      if (k === "cai.prompt") continue; // "Startbildschirm": what the glass shows
      if (k.startsWith("cai.panel_glass")) { expect(v).toContain("Design"); continue; } // the glass itself is the Bildschirm
      expect([k, /Bildschirm|Display|Entwurf/.test(v)]).toEqual([k, false]);
    }
    expect(de["assist.keep"]).toBe("Als Design behalten…");
  });
});

describe("the waiting game", () => {
  const words = { tap: t("cai.game.tap"), score: (n: number) => t("cai.game.score", { n }) };
  let seed = 3;
  const rand = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);

  it("plays itself for a long time without a crash, and ends a player's run at the first obstacle missed", () => {
    let w = fresh(rand, "auto");
    for (let i = 0; i < 4000; i++) w = stepWorld(w, 0.04, rand, i * 40);
    expect(w.mode).toBe("auto");
    expect(w.score).toBeGreaterThan(30);
    // A player who never taps after the first jump runs into an obstacle, then the game plays itself again.
    let p = fresh(rand, "play");
    for (let i = 0; i < 400 && p.mode !== "over"; i++) p = stepWorld(p, 0.04, rand, i * 40);
    expect(p.mode).toBe("over");
    expect(tap(p, rand, 20_000)).toBe(p);
    p = stepWorld(p, 0.04, rand, p.overAt + 3000);
    expect(p.mode).toBe("auto");
    expect(stateOf(p, words)).toMatchObject({ show_hint: 1, hint: "Tap to jump" });
  });

  it("is one widget of shapes and two labels, tapped as a whole", () => {
    expect(scene.root.on.tap).toBe("jump");
    expect(scene.root.children.map((c) => c.type)).toEqual(["shapes", "label", "label"]);
  });

  it("sends the document, then patches, and a tap on the glass is a jump that hands the game over", async () => {
    vi.useFakeTimers();
    const sent: [string, string][] = [];
    const s = await scarfHareSession(words, () => 0.5)((l, p) => sent.push([l, p]));
    expect(sent.map(([l]) => l)).toEqual(["dn/lumilang/theme", "dn/lumilang/doc", "dn/lumilang/state"]);
    vi.advanceTimersByTime(200);
    expect(sent.at(-1)![0]).toBe("dn/lumilang/patch");
    expect(JSON.parse(sent.at(-1)![1]).show_hint).toBe(1);
    await s.emit("up/lumilang/emit", JSON.stringify({ doc: "scarf_hare", v: "jump" }));
    vi.advanceTimersByTime(80);
    const after = JSON.parse(sent.at(-1)![1]);
    expect(after.show_hint).toBe(0);
    expect(after.score).toBe("0");
    expect(after.jy).toBeGreaterThan(0);
    s.stop();
    const n = sent.length;
    vi.advanceTimersByTime(500);
    expect(sent.length).toBe(n);
    vi.useRealTimers();
  });
});
