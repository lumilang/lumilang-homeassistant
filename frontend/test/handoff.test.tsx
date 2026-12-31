/* The card that hands a design to the person's own AI (HA-176): the prompt, each state with the one signal behind it,
 * and that it never claims more than that signal. @req HA-176 */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Assistant, AssistEntry, Design, LinkStatus } from "../src/api/types";
import { App } from "../src/context";
import { AiHandoff, QUIET_AFTER_S, phaseOf, promptOf, type HandoffDesign } from "../src/editor/AiHandoff";
import { formatTime } from "../src/hass";
import { translator } from "../src/i18n";
import deTexts from "../src/i18n/de.json";
import en from "../src/i18n/en.json";

afterEach(() => { cleanup(); vi.useRealTimers(); });
const T0 = 1_800_000_000; // seconds
const DESIGN: HandoffDesign = { id: "d1", name: "abcd", rev: 3 };
const SIGNED = { entry_id: "e", name: "Ada", state: "signed_in" as const };
const reader = (over: Partial<Assistant> = {}): Assistant => ({
  id: "l1", kind: "account", name: "Claude", expires_at: null, first_seen: T0 - 100, last_used: T0 - 100, shares: 4, carried: false, others: 0,
  ops: 2, missed: 0, pad_gone: false, all: true, editing: null, editing_op: null, ...over,
});
const status = (over: Partial<LinkStatus> = {}): LinkStatus => ({ address: "https://mcp.example/mcp", signed_in: SIGNED, state: "online", assistants: [], ...over });
const entry = (over: Partial<AssistEntry> = {}): AssistEntry => ({
  id: "e1", time: "2026-12-29T10:00:00+00:00", link: "l1", board: "480x320", errors: 0, warnings: 0, touch_errors: null, findings: [], pictures: 1, caught_up: false,
  screen: { name: "abcd", kind: "design", id: "d1", rev: 3 }, ...over,
});

describe("phaseOf: the state from what Home Assistant knows", () => {
  const base = { l1: 2 };
  const at = (s: LinkStatus | null, over: Partial<Parameters<typeof phaseOf>[0]> = {}) => phaseOf({ status: s, design: DESIGN, base, fresh: null, now: T0, ...over });
  it("names each state by its own signal", () => {
    expect(at(null)).toBe("loading");
    expect(at(status({ signed_in: null }))).toBe("signed_out");
    expect(at(status())).toBe("never");
    expect(at(status({ assistants: [reader({ first_seen: null, ops: 0 })] }))).toBe("never"); // a connection nobody took yet
    expect(at(status({ assistants: [reader()] }))).toBe("waiting"); // connected, no call after the prompt showed
    expect(at(status({ assistants: [reader({ ops: 3, last_used: T0 })] }))).toBe("home");
    expect(at(status({ assistants: [reader({ ops: 4, last_used: T0, editing: { name: "abcd", kind: "design", id: "d1" }, editing_op: 4 })] }))).toBe("editing");
    expect(at(status({ assistants: [reader({ ops: 3, last_used: T0 })] }), { fresh: entry() })).toBe("version");
    expect(at(status({ assistants: [reader({ all: false })] }))).toBe("reconnect");
  });
  it("calls it editing only after a call that names this design, and only a call after the prompt showed", () => {
    const named = (id: string, op: number) => status({ assistants: [reader({ ops: 5, last_used: T0, editing: { name: "x", kind: "design", id }, editing_op: op })] });
    expect(at(named("d2", 5))).toBe("home"); // another design
    expect(at(named("d1", 2))).toBe("home"); // read before the prompt was shown; a later call named nothing
    expect(at(named("d1", 5))).toBe("editing");
  });
  it("turns quiet only after the named quiet period without a call, and never says finished", () => {
    const s = status({ assistants: [reader({ ops: 3, last_used: T0 })] });
    expect(at(s, { now: T0 + QUIET_AFTER_S })).toBe("home");
    expect(at(s, { now: T0 + QUIET_AFTER_S + 1 })).toBe("quiet");
  });
});

describe("the prompt", () => {
  const t = translator("en"), de = translator("de");
  it("names the LumiLang MCP server first, then the design and the panel on lines of their own without quotation marks", () => {
    expect(promptOf(t, DESIGN, "Kitchen", false)).toBe("Use the LumiLang MCP server to edit this LumiLang design.\nDesign: abcd\nPanel: Kitchen");
    expect(promptOf(t, DESIGN, null, false)).toBe("Use the LumiLang MCP server to edit this LumiLang design.\nDesign: abcd");
    expect(promptOf(t, DESIGN, "Kitchen", true)).toContain("Design: abcd (id d1)\n");
    // A name that ends in an inch sign reads broken inside quotation marks.
    expect(promptOf(de, { ...DESIGN, name: '3.6"-Bildschirm' }, 'ESP32S3 4.0"', false)).toBe('Nutze den LumiLang-MCP-Server und bearbeite damit dieses LumiLang-Design.\nDesign: 3.6"-Bildschirm\nPanel: ESP32S3 4.0"');
  });

  it("every prompt offered for copying names the LumiLang MCP server, in both languages", () => {
    const prompts = (texts: Record<string, string>) => Object.entries(texts).filter(([k]) => /^(handoff\.prompt$|cai\.prompt|cai\.ex\.(?!title$|lead$))/.test(k));
    expect(prompts(en).map(([k]) => k).sort()).toEqual(["cai.ex.bigger", "cai.ex.heating", "cai.ex.light_dark", "cai.prompt", "handoff.prompt"]);
    for (const [k, v] of prompts(en)) expect([k, v]).toEqual([k, expect.stringMatching(/^Use the LumiLang MCP server to /)]);
    for (const [k, v] of prompts(deTexts)) expect([k, v]).toEqual([k, expect.stringMatching(/^Nutze den LumiLang-MCP-Server und /)]);
  });
});

/** A card with pushes the test controls: `link` and `versions` deliver what Home Assistant would push. */
function mount(first: LinkStatus, opts: { panels?: string[]; designs?: Partial<Design>[]; entries?: AssistEntry[]; lang?: string; states?: Record<string, any>; design?: HandoffDesign; extra?: Record<string, unknown>; alone?: boolean } = {}) {
  let link: (s: LinkStatus) => void = () => {};
  let versions: (e: AssistEntry[]) => void = () => {};
  const api: any = {
    listPanels: vi.fn(async () => []),
    subscribeLink: vi.fn(async (cb: (s: LinkStatus) => void) => { link = cb; cb(first); return () => {}; }),
    linkStatus: vi.fn(async () => first),
    subscribeAssist: vi.fn(async (cb: (e: AssistEntry[], d: number) => void) => { versions = (e) => cb(e, 0); cb(opts.entries ?? [], 0); return () => {}; }),
    assistGet: vi.fn(async () => ({ renderings: [{ board: "480x320", png: "AAAA" }] })),
    listDesigns: vi.fn(async () => opts.designs ?? [{ id: "d1", name: "abcd" }]),
    linkPreview: vi.fn(async () => ({ consent: { all: true, domains: [], names: true, areas: true, safety: [], exclude: [] }, domains: [], safety: [], catalog: {}, pad: null, sha: "s" })),
    linkCreate: vi.fn(async () => ({ link_id: "l2", kind: "account", url: "u", expires_at: null })),
    linkRevoke: vi.fn(async () => {}),
    linkWiden: vi.fn(async () => {}),
    claimReview: vi.fn(async () => new Promise(() => {})),
    ...opts.extra,
  };
  const ctx: any = { api, t: translator(opts.lang ?? "en"), toast: vi.fn(), confirm: vi.fn(), boards: [], navigate: vi.fn(), hass: { locale: { language: opts.lang ?? "en" }, language: opts.lang ?? "en", states: opts.states ?? {} } };
  render(<App.Provider value={ctx}><AiHandoff design={opts.design ?? DESIGN} panels={opts.panels ?? ["Kitchen"]} alone={opts.alone} onVersions={() => {}} /></App.Provider>);
  return { api, link: (s: LinkStatus) => act(() => link(s)), versions: (e: AssistEntry[]) => act(() => versions(e)), ctx };
}
/** The title of the one step that is open. */
const openStep = () => { const open = [...document.querySelectorAll(".handoff-steps details[open] > summary")]; expect(open.length).toBe(1); return open[0].textContent; };
const phase = () => document.querySelector(".handoff")!.getAttribute("data-phase");

describe("the card", () => {
  beforeEach(() => { localStorage.clear(); Object.defineProperty(navigator, "clipboard", { value: { writeText: vi.fn(async () => {}) }, configurable: true }); });

  it("while a connection waits: says what is true, what is left of the time and which account the AI needs; then the prompt by itself", async () => {
    const waits = reader({ first_seen: null, ops: 0, expires_at: Date.now() / 1000 + 475, lifetime_s: 604800 });
    const { link } = mount(status({ signed_in: { ...SIGNED, email: "ada@example.com" }, assistants: [waits] }));
    await waitFor(() => expect(phase()).toBe("never"));
    expect(screen.getByText(/^Access is open\. Your AI can connect until .+; from then it has access for 7 days\.$/)).toBeTruthy();
    expect(document.querySelector(".handoff")!.textContent).not.toMatch(/connected here/i);
    expect(screen.getByText("Your AI must be signed in to the same LumiLang account: Ada (ada@example.com).")).toBeTruthy();
    expect(openStep()).toBe("Only the first time: add LumiLang to your AI"); // nothing shows that it has the address
    expect(document.querySelector("#df-handoff-address")!.textContent).toBe("https://mcp.example/mcp");
    await link(status({ assistants: [reader({ ops: 0 })] }));
    expect(phase()).toBe("waiting");
    expect(document.querySelector("#df-handoff-prompt")!.textContent).toBe("Use the LumiLang MCP server to edit this LumiLang design.\nDesign: abcd\nPanel: Kitchen");
    expect(screen.getByText("Your AI is connected. Send it this prompt:")).toBeTruthy();
  });

  it("goes straight to the prompt while waiting where an assistant has sent versions before", async () => {
    mount(status({ assistants: [reader({ first_seen: null, ops: 0, expires_at: Date.now() / 1000 + 475 })] }), { entries: [entry()] });
    await waitFor(() => expect(openStep()).toBe("Send your AI this prompt"));
  });

  it("says when the wait ran out, names the account to check first, and opens the prompt after the next Connect", async () => {
    const waits = (id: string) => reader({ id, first_seen: null, ops: 0, expires_at: Date.now() / 1000 + 475 });
    const { link } = mount(status({ assistants: [waits("l1")] }));
    await waitFor(() => expect(phase()).toBe("never"));
    await link(status());
    expect(screen.getByText(/^The time is over and no AI has connected\. First check that your AI is signed in to the same LumiLang account: Ada\./)).toBeTruthy(); // no email from an older service: the name alone
    expect(screen.getByText("Time ran out")).toBeTruthy();
    expect(openStep()).toBe("Allow your AI in");
    await link(status({ assistants: [waits("l2")] }));
    expect(openStep()).toBe("Send your AI this prompt");
  });

  it("does not call a wait that the person cancelled run out", async () => {
    const { link, api } = mount(status({ assistants: [reader({ first_seen: null, ops: 0, expires_at: Date.now() / 1000 + 475 })] }));
    fireEvent.click(await screen.findByText("Cancel"));
    await waitFor(() => expect(api.linkRevoke).toHaveBeenCalledWith("l1"));
    await link(status());
    expect(screen.queryByText(/The ten minutes are over/)).toBeNull();
    expect(screen.getByText("Not connected")).toBeTruthy();
  });

  it("folds to a line that says its state and Open, and opened says Close; the choice is remembered, and the keyboard stays on it", async () => {
    mount(status(), { alone: false });
    const card = () => document.querySelector("details.handoff") as HTMLDetailsElement, line = () => card().querySelector("summary")!;
    await waitFor(() => expect(line().textContent).toBe("Your own AINot connectedOpen"));
    expect(card().open).toBe(false);
    fireEvent.click(line());
    expect(card().open).toBe(true);
    expect(line().textContent).toBe("Your own AINot connectedClose");
    cleanup();
    mount(status(), { alone: false }); // the next visit
    await waitFor(() => expect(card().open).toBe(true));
    fireEvent.click(line());
    expect(card().open).toBe(false);
    expect(document.activeElement).toBe(line());
    cleanup();
    mount(status()); // folded by the person: it stays so where the page has nothing else, too
    expect(card().open).toBe(false);
  });

  it("opens by itself only where the page has nothing else", () => {
    mount(status());
    expect((document.querySelector("details.handoff") as HTMLDetailsElement).open).toBe(true);
    cleanup();
    mount(status(), { alone: false });
    expect((document.querySelector("details.handoff") as HTMLDetailsElement).open).toBe(false);
  });

  it("offers Close in every state, and says on the line what needs the person", async () => {
    const now = Date.now() / 1000, edits = { ops: 3, last_used: now, editing: { name: "abcd", kind: "design" as const, id: "d1" }, editing_op: 3 };
    const { link } = mount(status({ assistants: [reader()] }));
    const says = async (s: LinkStatus, chip: string) => { await link(s); expect(document.querySelector("details.handoff > summary")!.textContent).toBe(`Your own AI${chip}Close`); };
    await waitFor(() => expect(document.querySelector("#df-handoff-prompt")).toBeTruthy());
    await says(status({ assistants: [reader()] }), "Connected");
    await says(status({ assistants: [reader(edits)] }), "Editing");
    await says(status({ assistants: [reader({ all: false })] }), "Needs access");
    await says(status({ signed_in: null }), "Not connected");
    await says(status({ assistants: [reader({ first_seen: null, expires_at: now + 475 })] }), `Waiting until ${formatTime({ language: "en" } as never, (now + 475) * 1000, { date: true })}`);
    await says(status({ assistants: [reader({ first_seen: null, elsewhere: { name: "Claude", revoked: true } })] }), "Waits for your yes");
    await says(status({ assistants: [reader({ expires_at: now - 5, ended: true })] }), "Access ended");
    await says(status({ assistants: [reader({ expires_at: now + 475 })] }), `Connected until ${formatTime({ language: "en" } as never, (now + 475) * 1000, { date: true })}`);
    await says(status({ assistants: [reader({ first_seen: null, expires_at: now + 475 })] }), `Waiting until ${formatTime({ language: "en" } as never, (now + 475) * 1000, { date: true })}`);
    await says(status(), "Time ran out");
  });
  it("shows the way as three steps before anything is connected, one open at a time, and any of them opens on a press", async () => {
    mount(status(), { states: { "light.sofa": { entity_id: "light.sofa", state: "on", attributes: { friendly_name: "Sofa lamp" } }, "sensor.out": { entity_id: "sensor.out", state: "4", attributes: { friendly_name: "Outside temperature", device_class: "temperature" } } }, design: { ...DESIGN, entities: ["light.sofa"] } });
    await waitFor(() => expect(openStep()).toBe("Allow your AI in"));
    expect(document.querySelectorAll(".handoff-steps > li").length).toBe(3);
    fireEvent.click(screen.getByText("Send your AI this prompt"));
    expect(openStep()).toBe("Send your AI this prompt");
    expect(screen.getByText("Add what you want, for example: Make Sofa lamp bigger.")).toBeTruthy(); // a device on the design; none it does not show
    expect(document.body.textContent).not.toContain("Outside temperature");
    const guide = screen.getByRole("link", { name: /Step by step with pictures/, hidden: true }) as HTMLAnchorElement;
    expect(guide.getAttribute("href")).toBe("https://lumilang.ai/home-assistant/ai/");
    expect(guide.getAttribute("target")).toBe("_blank");
    cleanup();
    mount(status(), { lang: "de" });
    await waitFor(() => expect(document.querySelector(".handoff-guide")!.getAttribute("href")).toBe("https://lumilang.ai/de/home-assistant/ai/"));
    expect(document.body.textContent).not.toContain("zum Beispiel: Mach"); // no device on the design: no example
  });
  it("counts the call that took the connection: the status that says it was taken may already carry its call", async () => {
    const { link } = mount(status({ assistants: [reader({ first_seen: null, ops: 0, expires_at: Date.now() / 1000 + 600 })] }));
    await waitFor(() => expect(phase()).toBe("never"));
    await link(status({ assistants: [reader({ ops: 1, last_used: Date.now() / 1000, editing: { name: "abcd", kind: "design", id: "d1" }, editing_op: 1 })] }));
    expect(phase()).toBe("editing");
  });

  it("copies the prompt with its button", async () => {
    mount(status({ assistants: [reader()] }));
    fireEvent.click(await screen.findByText("Copy prompt"));
    await waitFor(() => expect(navigator.clipboard.writeText).toHaveBeenCalledWith("Use the LumiLang MCP server to edit this LumiLang design.\nDesign: abcd\nPanel: Kitchen"));
    expect(await screen.findByText("Copied")).toBeTruthy();
  });

  it("asks for a panel where several are assigned, and leaves it out where there is none", async () => {
    const { link } = mount(status({ assistants: [reader()] }), { panels: ["Kitchen", "Hall"] });
    await screen.findByText("Copy prompt");
    fireEvent.change(screen.getByLabelText("Panel"), { target: { value: "Hall" } });
    await waitFor(() => expect(document.querySelector("#df-handoff-prompt")!.textContent).toContain("Panel: Hall"));
    cleanup();
    mount(status({ assistants: [reader()] }), { panels: [] });
    await screen.findByText("Copy prompt");
    expect(document.querySelector("#df-handoff-prompt")!.textContent).toBe("Use the LumiLang MCP server to edit this LumiLang design.\nDesign: abcd");
    void link;
  });

  it("puts the id in the prompt and a warning on the card when a screen file or another design has the same name", async () => {
    mount(status({ assistants: [reader()] }), { extra: { listScreens: vi.fn(async () => [{ file: "ABCD.lumi.json", origin: "assistant" }]) } });
    await waitFor(() => expect(document.querySelector("#df-handoff-prompt")!.textContent).toContain("(id d1)"));
    expect(screen.getByText(/Another design has the same name/)).toBeTruthy();
    cleanup();
    mount(status({ assistants: [reader()] }), { designs: [{ id: "d1", name: "abcd" }, { id: "d9", name: "ABCD " }] });
    await waitFor(() => expect(document.querySelector("#df-handoff-prompt")!.textContent).toContain("(id d1)"));
  });

  it("says in German with the words design, panel and screen", async () => {
    mount(status({ assistants: [reader()] }), { lang: "de" });
    await waitFor(() => expect(document.querySelector("#df-handoff-prompt")!.textContent).toBe("Nutze den LumiLang-MCP-Server und bearbeite damit dieses LumiLang-Design.\nDesign: abcd\nPanel: Kitchen"));
    expect(document.body.textContent).not.toMatch(/Display/);
  });

  it("learns of each call by push, without asking again: waiting, looking at the home, editing", async () => {
    const { api, link } = mount(status({ assistants: [reader()] }));
    await screen.findByText("Copy prompt");
    expect(phase()).toBe("waiting");
    // An older read of this design does not count: the call that wrote it came before the prompt showed.
    await link(status({ assistants: [reader({ editing: { name: "abcd", kind: "design", id: "d1" }, editing_op: 2 })] }));
    expect(phase()).toBe("waiting");
    await link(status({ assistants: [reader({ ops: 3, last_used: Date.now() / 1000, editing: { name: "abcd", kind: "design", id: "d1" }, editing_op: 2 })] }));
    expect(phase()).toBe("home");
    expect(screen.getByText(/^Your AI is looking at your home\./)).toBeTruthy();
    await link(status({ assistants: [reader({ ops: 4, last_used: Date.now() / 1000, editing: { name: "abcd", kind: "design", id: "d1" }, editing_op: 4 })] }));
    expect(phase()).toBe("editing");
    expect(screen.getByText("Your AI is editing this design. What it sends appears here.")).toBeTruthy();
    expect(api.linkStatus).not.toHaveBeenCalled(); // pushed, never polled
  });

  it("turns quiet on its own clock, offers the prompt again, and never says finished, stopped or thinking", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
    vi.setSystemTime(T0 * 1000);
    const { link } = mount(status({ assistants: [reader()] }));
    await act(async () => { await vi.advanceTimersByTimeAsync(10); });
    await link(status({ assistants: [reader({ ops: 3, last_used: T0 })] }));
    expect(phase()).toBe("home");
    await act(async () => { await vi.advanceTimersByTimeAsync((QUIET_AFTER_S + 10) * 1000); });
    expect(phase()).toBe("quiet");
    expect(screen.getByText(/^Nothing heard from your AI for a while\./)).toBeTruthy();
    expect(document.querySelector("#df-handoff-prompt")).toBeTruthy();
    expect(document.querySelector(".handoff")!.textContent).not.toMatch(/\b(finished|stopped|thinking|done)\b/i);
  });

  it("shows a new version of this design as it arrives, and none of another design", async () => {
    const { versions, api } = mount(status({ assistants: [reader()] }));
    await screen.findByText("Copy prompt");
    await versions([entry({ id: "other", screen: { name: "zzz", kind: "design", id: "d7", rev: 1 } })]);
    expect(phase()).toBe("waiting");
    await versions([entry({ id: "mine" }), entry({ id: "other", screen: { name: "zzz", kind: "design", id: "d7", rev: 1 } })]);
    expect(phase()).toBe("version");
    expect(screen.getByText(/^Version 1 from your AI/)).toBeTruthy();
    expect(document.querySelector(".handoff-state")!.textContent).toMatch(/Version 1 from your AI .+ · /);
    expect(screen.getByText(/Your design stays as it is\. Keeping saves this version as a second design/)).toBeTruthy();
    await waitFor(() => expect(api.assistGet).toHaveBeenCalledWith("mine"));
    // Keep opens the review of the claim; nothing is written by the card itself.
    fireEvent.click(screen.getByText("Keep as a design"));
    await waitFor(() => expect(api.claimReview).toHaveBeenCalledWith({ entry_id: "mine" }));
  });

  it("leaves a version that was there before the card opened to the list of versions", async () => {
    mount(status({ assistants: [reader()] }), { entries: [entry({ id: "old" })] });
    await screen.findByText("Copy prompt");
    expect(phase()).toBe("waiting");
  });

  it("dismisses a version without touching the design", async () => {
    const { versions, api } = mount(status({ assistants: [reader()] }));
    await screen.findByText("Copy prompt");
    await versions([entry()]);
    fireEvent.click(screen.getByText("Dismiss"));
    expect(screen.getByText("Dismissed. Your design is unchanged.")).toBeTruthy();
    expect(phase()).not.toBe("version");
    expect(api.linkCreate).not.toHaveBeenCalled();
  });

  it("says so when the design changed after the AI read it, offers Keep mine first, and names what keeping would lose", async () => {
    const { versions } = mount(status({ assistants: [reader()] }), { design: { ...DESIGN, rev: 5 } });
    await screen.findByText("Copy prompt");
    await versions([entry({ screen: { name: "abcd", kind: "design", id: "d1", rev: 3 } })]);
    expect(screen.getByText(/You changed this design after your AI read it\./)).toBeTruthy();
    expect(screen.getByText(/none of the taps and bindings you set since/)).toBeTruthy();
    const buttons = [...document.querySelectorAll(".handoff .acts .btn")].map((b) => b.textContent);
    expect(buttons.slice(0, 2)).toEqual(["Keep mine", "Keep the AI’s version anyway"]);
  });

  it("asks before it widens a connection made with a picked list, and widens that one: none is made and none is ended", async () => {
    const { api } = mount(status({ assistants: [reader({ all: false })] }));
    await screen.findByText(/cannot open this design yet/);
    expect(api.linkWiden).not.toHaveBeenCalled(); // nothing is widened until the person says so
    fireEvent.click(screen.getByText("Extend access"));
    await waitFor(() => expect(api.linkWiden).toHaveBeenCalledWith("l1", "s"));
    expect(api.linkPreview).toHaveBeenCalledWith(null, { all: true });
    expect(api.linkCreate).not.toHaveBeenCalled();
    expect(api.linkRevoke).not.toHaveBeenCalled();
  });

  it("widens one assistant of several, the one whose button is pressed", async () => {
    const { api } = mount(status({ assistants: [reader({ all: false }), reader({ id: "l2", name: "ChatGPT", all: false })] }));
    fireEvent.click(await screen.findByText("Extend access for ChatGPT"));
    await waitFor(() => expect(api.linkWiden).toHaveBeenCalledWith("l2", "s"));
    expect(api.linkWiden).toHaveBeenCalledTimes(1);
  });

  it("says so when it could not widen, and that the connection is as it was", async () => {
    const { api } = mount(status({ assistants: [reader({ all: false })] }));
    api.linkWiden.mockRejectedValue(new Error("not now"));
    fireEvent.click(await screen.findByText("Extend access"));
    expect(await screen.findByText("That did not work: not now. Your AI still reads only the devices you chose.")).toBeTruthy();
  });

  it("keeps a picked list picked when the person says so", async () => {
    const { api } = mount(status({ assistants: [reader({ all: false })] }));
    fireEvent.click(await screen.findByText("Share only my devices"));
    expect(screen.getByText(/still reads only the devices you chose/)).toBeTruthy();
    expect(api.linkWiden).not.toHaveBeenCalled();
  });

  it("reads the status once where the integration has no subscription", async () => {
    const { api } = mount(status({ assistants: [reader()] }), { extra: { subscribeLink: undefined } });
    await screen.findByText("Copy prompt");
    expect(api.linkStatus).toHaveBeenCalledTimes(1);
  });

  it("says which AI has access and until when, and extends or ends it, also after the end", async () => {
    const linkExtend = vi.fn(async () => {}), linkRevoke = vi.fn(async () => {}), end = Date.now() / 1000 + 3 * 86400;
    const { link } = mount(status({ assistants: [reader({ host: "claude.ai", expires_at: end })] }), { extra: { linkExtend, linkRevoke } });
    expect(await screen.findByText(/^Claude \(claude\.ai\) has access until /)).toBeTruthy();
    await link(status({ assistants: [reader({ host: "claude.ai", expires_at: end - 9 * 86400, ended: true })] }));
    expect(phase()).toBe("ended");
    expect(document.querySelector("#df-handoff-prompt")).toBeNull();
    fireEvent.change(screen.getByLabelText("New time from now"), { target: { value: "86400" } });
    fireEvent.click(screen.getByText("Extend"));
    await waitFor(() => expect(linkExtend).toHaveBeenCalledWith("l1", 86400));
    await link(status({ assistants: [reader({ expires_at: null })] }));
    expect(screen.getByText("Claude has access until you end it.")).toBeTruthy();
    expect(screen.queryByText("Extend")).toBeNull(); // made before there was a choice: it stays as it is
    fireEvent.click(screen.getByText("End access"));
    await waitFor(() => expect(linkRevoke).toHaveBeenCalledWith("l1"));
  });
  it("asks nothing of the link service while Details is closed", async () => {
    const { api } = mount(status({ assistants: [reader()] }));
    await screen.findByText("Copy prompt");
    expect(api.linkPreview).not.toHaveBeenCalled();
    expect(screen.getByText("Your AI reads your home and your designs. It never controls anything. Nothing is saved until you say so. Nothing from this connection reaches a panel before you confirm it.")).toBeTruthy();
  });
});

describe("several assistants", () => {
  beforeEach(() => localStorage.clear());
  const second = (over: Partial<Assistant> = {}) => reader({ id: "l2", name: "ChatGPT", host: "chatgpt.com", ...over });
  const button = (name: RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;

  it("lists each with its own end, says how many, and connects one more with a time of its own", async () => {
    const { api } = mount(status({ assistants: [reader({ host: "claude.ai" }), second()] }));
    await waitFor(() => expect(document.querySelector(".handoff .chip")!.textContent).toBe("2 AIs connected"));
    expect(document.querySelectorAll(".handoff-access").length).toBe(2);
    expect(screen.getAllByRole("button", { name: "End access" }).length).toBe(2);
    fireEvent.click(button(/Connect another AI/));
    fireEvent.change(await screen.findByLabelText("Access lasts"), { target: { value: "3600" } });
    fireEvent.click(button(/^Connect$/));
    await waitFor(() => expect(api.linkCreate).toHaveBeenCalledWith(null, expect.objectContaining({ all: true }), "s", expect.objectContaining({ kind: "account", lifetime_s: 3600 })));
  });

  it("says on the button that one is awaited, and lets the person stop waiting", async () => {
    const { api, link } = mount(status({ assistants: [reader(), second({ first_seen: null, name: null, ops: 0, expires_at: Date.now() / 1000 + 600 })] }));
    await waitFor(() => expect(button(/^Waiting for another AI$/).disabled).toBe(true));
    fireEvent.click(button(/^Cancel$/));
    await waitFor(() => expect(api.linkRevoke).toHaveBeenCalledWith("l2"));
    await link(status({ assistants: [reader(), second({ first_seen: null, elsewhere: { name: "ChatGPT", revoked: true } as any })] }));
    expect(document.querySelector(".handoff .chip")!.textContent).toBe("Waits for your yes");
  });

  it("says how many fit when no more do", async () => {
    mount(status({ max: 2, assistants: [reader(), second()] }));
    await screen.findByText("Up to 2 AIs can be connected. End one first.");
    expect(button(/Connect another AI/).disabled).toBe(true);
  });

  it("names who made a new version, and says what the other assistant changed meanwhile", async () => {
    const { versions } = mount(status({ assistants: [reader(), second()] }));
    await waitFor(() => expect(phase()).toBe("waiting"));
    await versions([entry({ by: { name: "ChatGPT", host: "chatgpt.com" }, beside: { name: "Claude" } })]);
    expect(document.querySelector(".handoff-state")!.textContent).toContain("ChatGPT (chatgpt.com)");
    expect(document.querySelector(".handoff-version")!.textContent).toContain("Claude also sent a version of this design");
  });
});
