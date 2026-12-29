import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AssistEntry, Assistant, LinkStatus } from "../src/api/types";
import { ConnectAi, boardOf, fitScale, phaseOf } from "../src/connect/ConnectAi";
import { flappyDocument, flappySession, stateOf, stepWorld } from "../src/connect/flappy";
import { App } from "../src/context";
import { translator } from "../src/i18n";
import { FALLBACK_BOARDS } from "../src/model/boards";

afterEach(cleanup);
const t = translator("en");
const TRIAL = "https://mcp.example/mcp/l/secret";
const entry = (over: Partial<AssistEntry>): AssistEntry => ({ id: "e1", time: "2026-10-10T10:00:00+00:00", link: "l1", board: "480x320", errors: 0, warnings: 0, touch_errors: null, findings: [], pictures: 1, caught_up: false, ...over });
const link = (over: Partial<Assistant> = {}): Assistant => ({ id: "l1", kind: "trial", expires_at: Date.now() / 1000 + 600, first_seen: null, last_used: null, shares: 4, name: null, carried: false, others: 0, ops: 0, missed: 0, pad_gone: false, ...over });
const status = (over: Partial<LinkStatus> = {}): LinkStatus => ({ address: "https://mcp.example/mcp", signed_in: null, state: "online", assistants: [], ...over });

function mount(shown: LinkStatus = status(), boards = FALLBACK_BOARDS, extra: Record<string, unknown> = {}) {
  let push: (e: AssistEntry[], dropped?: number) => void = () => {};
  const api: any = {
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
  const ctx: any = { api, t, toast, confirm: vi.fn(async () => true), boards, navigate: vi.fn() };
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
    expect(screen.queryByRole("tab")).toBeNull();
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
    fireEvent.click(screen.getByText("Where does the address go?"));
    expect(screen.getByRole("tabpanel").textContent).toMatch(/^Claude: Settings → Plugins → at the bottom/);
    fireEvent.click(screen.getByRole("tab", { name: "ChatGPT" }));
    expect(screen.getByRole("tabpanel").textContent).toMatch(/^ChatGPT: turn on developer mode/);
    cleanup();
    mount(status({ signed_in: signed, account_state: "signed_in", assistants: [link({ kind: "account", name: "Claude", first_seen: Date.now() / 1000 })] }));
    expect(await screen.findByText("Connected with Claude.")).toBeTruthy();
    expect(screen.getByText(/Ask your assistant to change one of your screens/)).toBeTruthy();  // what to ask, only now
    expect(screen.queryByText(/Add the address above/)).toBeNull();
    expect(api).toBeTruthy();
  });

  it("shows the MCP server address once, before everything else on the page", async () => {
    mount();
    const address = await screen.findByLabelText("MCP server address");
    const after = (el: Element) => address.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING;
    // How to connect and what the assistant can then do are said in the open (HA-167).
    for (const words of ["How to connect", "What it can then do", /add a custom connector with the address/, "Nothing is saved until you say so."]) expect(after(screen.getByText(words))).toBeTruthy();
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
    fireEvent.click(screen.getByText("Where does the address go?"));
    expect(screen.getByRole("tabpanel").textContent).toMatch(/^Claude: Settings → Plugins → at the bottom/);
  });

  it("calls a trial link connected only once an assistant has used it", async () => {
    const shown = status({ assistants: [link()] });
    const { api } = mount(shown);
    await screen.findByText(/It sees 4 entities/);
    fireEvent.click(screen.getByText("Make a trial link"));
    await screen.findByLabelText("Your trial link");
    expect(screen.queryByText(/is connected|Connected with/)).toBeNull();
    expect(screen.getByText("Where does the address go?")).toBeTruthy();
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

  it("names one of this home's screens in the prompt, so it can be pasted as it is (HA-148)", async () => {
    const shown = status({ signed_in: { entry_id: "e", name: "Ada", state: "signed_in" }, assistants: [link({ kind: "account", name: "Claude", first_seen: 1 })] });
    mount(shown, FALLBACK_BOARDS, { listDesigns: vi.fn(async () => [{ id: "d", name: "abc" }]), listScreens: vi.fn(async () => []) });
    expect(await screen.findByText("Please edit screen “abc” for me.")).toBeTruthy();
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
    expect(toast).toHaveBeenCalledWith("A new version from your assistant");
    expect(screen.getByText("too small")).toBeTruthy();
    // An older version picked: a new one is announced but not jumped to.
    fireEvent.click(screen.getByText("Version 1"));
    await waitFor(() => expect(api.tryEntry).toHaveBeenLastCalledWith(expect.objectContaining({ entry_id: "a" }), expect.any(Function)));
    push([entry({ id: "c", link: "l2" }), entry({ id: "b" }), entry({ id: "a" })]);
    await screen.findByText("Version 3");
    expect(api.tryEntry).toHaveBeenLastCalledWith(expect.objectContaining({ entry_id: "a" }), expect.any(Function));
    expect(screen.getByText("Earlier link")).toBeTruthy();
    fireEvent.click(screen.getByText("Go to newest"));
    await waitFor(() => expect(api.tryEntry).toHaveBeenLastCalledWith(expect.objectContaining({ entry_id: "c" }), expect.any(Function)));
  });

  it("says how many older versions the history no longer lists, and nothing while it lists them all", async () => {
    const { push } = mount();
    await screen.findByText("Sign in and connect");
    push([entry({ id: "a" })]);
    await screen.findAllByText("Version 1");
    expect(screen.queryByText(/no longer listed/)).toBeNull();
    push([entry({ id: "a" })], 3);
    expect((await screen.findByRole("note")).textContent).toBe("3 older versions are no longer listed: Home Assistant keeps the newest 200 versions, at most 8 MB");
  });

  it("says when the panel a screen would be shown on draws it on another glass than the assistant drew for (R73)", async () => {
    const panel = (dpi: number) => ({ panel_id: "p1", name: "Tab5", status: "online", display: { w: 1280, h: 720, dpi } });
    for (const [dpi, shown] of [[294, false], [160, true]] as const) {
      // (a panel that reports no density gets the same note without it: below)
      const { push } = mount(status(), FALLBACK_BOARDS, { assistPreview: vi.fn(), subscribePanels: vi.fn(async (cb: (p: unknown[]) => void) => { cb([panel(dpi)]); return () => {}; }) });
      push([entry({ board: "1280x720@294" })]);
      await screen.findAllByText("Version 1");
      await waitFor(() => expect(document.querySelector(".cai-bar")).toBeTruthy());
      expect(!!screen.queryByText(/Tab5 draws this screen on its own glass, 1280 × 720 at 160 dpi\. The assistant drew it for 1280 × 720 at 294 dpi/)).toBe(shown);
      cleanup();
    }
    const { push } = mount(status(), FALLBACK_BOARDS, { assistPreview: vi.fn(), subscribePanels: vi.fn(async (cb: (p: unknown[]) => void) => { cb([{ panel_id: "p1", name: "Tab5", status: "online", display: { w: 800, h: 480 } }]); return () => {}; }) });
    push([entry({ board: "1280x720@294" })]);
    expect(await screen.findByText("Tab5 draws this screen on its own glass, 800 × 480. The assistant drew it for 1280 × 720 at 294 dpi, so sizes on that panel differ from this picture.")).toBeTruthy();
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
    expect(await screen.findByText(/Live values of your home\. A tap on a control linked to a device switches it for real/)).toBeTruthy();
    expect(screen.getByText(/show the assistant's sample value, not your home's: kitchen_state/)).toBeTruthy();
    expect(screen.getByText("Asks before it acts: Front door.")).toBeTruthy();
    expect(screen.getByText("made_up: no control of an entity")).toBeTruthy();
    await act(async () => said!("ask", JSON.stringify({ token: "t1", verb: "lock.front.unlock", device: "Front door", action: "lock.unlock" })));
    await waitFor(() => expect(confirmTap).toHaveBeenCalledWith("t1"));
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

describe("the waiting game", () => {
  const words = { tap: t("cai.game.tap"), score: (n: number) => t("cai.game.score", { n }) };
  let seed = 3;
  const rand = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);

  it("plays itself for a long time without touching a pipe, and scores", () => {
    let w: any = null;
    // Reach the world through the session's first state, then step the pure function.
    const start = { by: 45, vy: 0, px: [70, 116, 162], gy: [40, 50, 45], gx: 0, score: 0, passed: [false, false, false], mode: "play" as const, overAt: 0, t: 0 };
    w = { ...start, mode: "auto" };
    for (let i = 0; i < 1500; i++) w = stepWorld(w, 0.04, rand, i * 40);
    expect(w.mode).toBe("auto");
    expect(w.score).toBeGreaterThan(10);
    // The same flight under a player who never taps ends on the ground, then plays itself again.
    let p: any = { ...start };
    let over = false;
    for (let i = 0; i < 400 && !over; i++) { p = stepWorld(p, 0.04, rand, i * 40); over = p.mode === "over"; }
    expect(over).toBe(true);
    for (let i = 0; i < 100; i++) p = stepWorld(p, 0.04, rand, 20_000 + i * 40);
    expect(p.mode).toBe("auto");
    expect(stateOf(p, words)).toMatchObject({ show_hint: 1, hint: "Tap to play" });
  });

  it("is one widget of shapes and two labels, tapped as a whole", () => {
    const d: any = flappyDocument(480, 320);
    expect(d.root.on.tap).toBe("flap");
    expect(d.root.children.map((c: any) => c.type)).toEqual(["shapes", "label", "label"]);
    // Every coordinate written as a number keeps two decimals at most (lumilangcheck refuses a third).
    const nums = JSON.stringify(d).match(/-?\d+\.\d+/g) ?? [];
    expect(nums.filter((n) => !/^-?\d+\.\d{1,2}$/.test(n) && !JSON.stringify(d).includes(`* ${n}`))).toEqual([]);
  });

  it("sends the document, then patches, and a tap on the glass is a flap that hands the game over", async () => {
    vi.useFakeTimers();
    const sent: [string, string][] = [];
    const s = await flappySession({ w: 480, h: 320 }, words, () => 0.5)((l, p) => sent.push([l, p]));
    expect(sent.map(([l]) => l)).toEqual(["dn/lumilang/theme", "dn/lumilang/doc", "dn/lumilang/state"]);
    vi.advanceTimersByTime(200);
    expect(sent.at(-1)![0]).toBe("dn/lumilang/patch");
    expect(JSON.parse(sent.at(-1)![1]).show_hint).toBe(1);
    await s.emit("up/lumilang/emit", JSON.stringify({ doc: "flappy", v: "flap" }));
    vi.advanceTimersByTime(80);
    const after = JSON.parse(sent.at(-1)![1]);
    expect(after.show_hint).toBe(0);
    expect(after.score).toBe("0");
    s.stop();
    const n = sent.length;
    vi.advanceTimersByTime(500);
    expect(sent.length).toBe(n);
    vi.useRealTimers();
  });
});
