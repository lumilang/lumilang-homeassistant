/* The card that hands a design to the person's own AI (HA-176): the prompt, each state with the one signal behind it,
 * and that it never claims more than that signal. @req HA-176 */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Assistant, AssistEntry, Design, LinkStatus } from "../src/api/types";
import { App } from "../src/context";
import { AiHandoff, QUIET_AFTER_S, phaseOf, promptOf, type HandoffDesign } from "../src/editor/AiHandoff";
import { translator } from "../src/i18n";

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
  it("is the owner's sentence, with the panel left out where there is none and the id where the name is used twice", () => {
    expect(promptOf(t, DESIGN, "Kitchen", false)).toBe("Edit the LumiLang design “abcd” for panel “Kitchen” for me. Use the LumiLang connector.");
    expect(promptOf(t, DESIGN, null, false)).toBe("Edit the LumiLang design “abcd” for me. Use the LumiLang connector.");
    expect(promptOf(t, DESIGN, "Kitchen", true)).toContain("“abcd” (id d1) for panel “Kitchen”");
    expect(promptOf(de, DESIGN, "Küche", false)).toBe("Bearbeite für mich das LumiLang-Design „abcd“ für das Panel „Küche“. Nutze dafür den LumiLang-Konnektor.");
  });
});

/** A card with pushes the test controls: `link` and `versions` deliver what Home Assistant would push. */
function mount(first: LinkStatus, opts: { panels?: string[]; designs?: Partial<Design>[]; entries?: AssistEntry[]; lang?: string; states?: Record<string, any>; design?: HandoffDesign; extra?: Record<string, unknown> } = {}) {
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
  render(<App.Provider value={ctx}><AiHandoff design={opts.design ?? DESIGN} panels={opts.panels ?? ["Kitchen"]} onVersions={() => {}} /></App.Provider>);
  return { api, link: (s: LinkStatus) => act(() => link(s)), versions: (e: AssistEntry[]) => act(() => versions(e)), ctx };
}
const phase = () => document.querySelector(".handoff")!.getAttribute("data-phase");

describe("the card", () => {
  beforeEach(() => { Object.defineProperty(navigator, "clipboard", { value: { writeText: vi.fn(async () => {}) }, configurable: true }); });

  it("shows the setup and no prompt until an assistant has connected, then the prompt by itself", async () => {
    const { link } = mount(status({ assistants: [reader({ first_seen: null, ops: 0, expires_at: Date.now() / 1000 + 600 })] }));
    await waitFor(() => expect(phase()).toBe("never"));
    // The prompt is there from the start, after the steps that come first: connect here, add LumiLang with the address, paste.
    expect(document.querySelector("#df-handoff-prompt")!.textContent).toContain("Edit the LumiLang design “abcd”");
    expect(screen.getByText("Connected here. Your AI is waiting to be asked.")).toBeTruthy(); // step 1 done, step 2 is the next
    expect(screen.getByText("Add LumiLang to your AI with this address.")).toBeTruthy();
    expect(screen.getByText("Do step 1 first.")).toBeTruthy();
    expect(document.querySelector(".handoff-steps li.next .n")!.textContent).toBe("2");
    await link(status({ assistants: [reader({ ops: 0 })] }));
    expect(phase()).toBe("waiting");
    expect(document.querySelector("#df-handoff-prompt")!.textContent).toBe("Edit the LumiLang design “abcd” for panel “Kitchen” for me. Use the LumiLang connector.");
    expect(screen.getByText("Waiting for your AI. Start with this prompt:")).toBeTruthy();
  });

  it("shows the way as three steps before anything is connected: step 1 next, the prompt and an example with real devices, the guide link", async () => {
    mount(status({ assistants: [] }), { states: { "light.sofa": { entity_id: "light.sofa", state: "on", attributes: { friendly_name: "Sofa lamp" } }, "sensor.out": { entity_id: "sensor.out", state: "4", attributes: { friendly_name: "Outside temperature", device_class: "temperature" } } }, design: { ...DESIGN, entities: ["light.sofa"] } });
    await waitFor(() => expect(phase()).toBe("never"));
    expect(screen.getByText("Connect your AI here.")).toBeTruthy();
    expect(document.querySelector(".handoff-steps li.next .n")!.textContent).toBe("1");
    expect(document.querySelectorAll(".handoff-steps > li").length).toBe(3);
    expect(document.querySelector("#df-handoff-example")!.textContent).toBe("Edit the LumiLang design “abcd” for panel “Kitchen” for me. Use the LumiLang connector. Make “Sofa lamp” bigger and add “Outside temperature”."); // devices of this design and home, none invented
    const guide = screen.getByRole("link", { name: /Step by step with pictures/ }) as HTMLAnchorElement;
    expect(guide.getAttribute("href")).toBe("https://lumilang.ai/home-assistant/ai/");
    expect(guide.getAttribute("target")).toBe("_blank");
    cleanup();
    mount(status({ assistants: [] }), { lang: "de" });
    expect((await screen.findByRole("link", { name: /Schritt für Schritt mit Bildern/ })).getAttribute("href")).toBe("https://lumilang.ai/de/home-assistant/ai/");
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
    await waitFor(() => expect(navigator.clipboard.writeText).toHaveBeenCalledWith("Edit the LumiLang design “abcd” for panel “Kitchen” for me. Use the LumiLang connector."));
    expect(await screen.findByText("Copied")).toBeTruthy();
  });

  it("asks for a panel where several are assigned, and leaves it out where there is none", async () => {
    const { link } = mount(status({ assistants: [reader()] }), { panels: ["Kitchen", "Hall"] });
    await screen.findByText("Copy prompt");
    fireEvent.change(screen.getByLabelText("Panel"), { target: { value: "Hall" } });
    await waitFor(() => expect(document.querySelector("#df-handoff-prompt")!.textContent).toContain("for panel “Hall”"));
    cleanup();
    mount(status({ assistants: [reader()] }), { panels: [] });
    await screen.findByText("Copy prompt");
    expect(document.querySelector("#df-handoff-prompt")!.textContent).toBe("Edit the LumiLang design “abcd” for me. Use the LumiLang connector.");
    void link;
  });

  it("puts the id in the prompt and a warning on the card when a screen file or another design has the same name", async () => {
    mount(status({ assistants: [reader()] }), { extra: { listScreens: vi.fn(async () => [{ file: "ABCD.lumi.json", origin: "assistant" }]) } });
    await waitFor(() => expect(document.querySelector("#df-handoff-prompt")!.textContent).toContain("(id d1)"));
    expect(screen.getByText(/Another design is also called “abcd”/)).toBeTruthy();
    cleanup();
    mount(status({ assistants: [reader()] }), { designs: [{ id: "d1", name: "abcd" }, { id: "d9", name: "ABCD " }] });
    await waitFor(() => expect(document.querySelector("#df-handoff-prompt")!.textContent).toContain("(id d1)"));
  });

  it("says in German with the words design, panel and screen", async () => {
    mount(status({ assistants: [reader()] }), { lang: "de" });
    expect((await screen.findByText(/^Bearbeite für mich das LumiLang-Design „abcd“/)).textContent).toBe("Bearbeite für mich das LumiLang-Design „abcd“ für das Panel „Kitchen“. Nutze dafür den LumiLang-Konnektor.");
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
    expect(screen.getByText("Your AI is connected and looking at your home.")).toBeTruthy();
    await link(status({ assistants: [reader({ ops: 4, last_used: Date.now() / 1000, editing: { name: "abcd", kind: "design", id: "d1" }, editing_op: 4 })] }));
    expect(phase()).toBe("editing");
    expect(screen.getByText("Your AI is editing “abcd”.")).toBeTruthy();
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
    expect(screen.getByText("Nothing heard from your AI for a while.")).toBeTruthy();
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
    expect(screen.getByText("Version 1 from your AI.")).toBeTruthy();
    expect(document.querySelector(".handoff-version b")!.parentElement!.textContent).toMatch(/Version 1 · .+ · /);
    expect(screen.getByText(/Your design stays as it is\. Keeping saves the AI’s version as a design of its own/)).toBeTruthy();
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

  it("asks nothing of the link service while Details is closed", async () => {
    const { api } = mount(status({ assistants: [reader()] }));
    await screen.findByText("Copy prompt");
    expect(api.linkPreview).not.toHaveBeenCalled();
    expect(screen.getByText("Your AI reads your home and your designs. It never controls anything. Nothing is saved until you say so.")).toBeTruthy();
  });
});
