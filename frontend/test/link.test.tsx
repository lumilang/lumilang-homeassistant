import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Assistant, LinkPreview, LinkStatus } from "../src/api/types";
import { App } from "../src/context";
import { AiSheet } from "../src/editor/AiSheet";
import { formatTime } from "../src/hass";
import { LinkPanel } from "../src/editor/LinkSheet";
import { SIGN_IN_POLL_MS } from "../src/editor/SignIn";
import { translator } from "../src/i18n";

afterEach(cleanup);

const PREVIEW: LinkPreview = {
  consent: { domains: ["light"], names: false, areas: false, safety: [], exclude: [] },
  domains: [{ domain: "light", count: 3, ticked: true }, { domain: "person", count: 1, ticked: false }],
  safety: [{ group: "lock", count: 2, ticked: false }],
  catalog: { entities: [{ entity_id: "light.kitchen" }] },
  pad: { origin: { id: "d1", rev: 2 }, documents: 1, sidecar: true, entity_ids: [], bytes: 900 },
  sha: "abc",
};
const ADDRESS = "https://cloud.test/mcp";
const TRIAL = "https://cloud.test/mcp/l/s3cret";
const SIGNED_IN = { entry_id: "e1", name: "Ada", state: "signed_in" as const };

/** A status as link/status answers it, with nobody signed in and nothing connected. */
function status(over: Partial<LinkStatus> = {}): LinkStatus {
  return { address: ADDRESS, signed_in: null, state: "closed", assistants: [], ...over };
}

const assistant = (over: Partial<Assistant> = {}): Assistant => ({
  id: "l1", kind: "account", name: "Claude", expires_at: null, first_seen: 1, last_used: null, shares: 3,
  carried: false, others: 0, ops: 3, missed: 0, pad_gone: false, ...over,
});

function mount(s: LinkStatus, extra: Record<string, unknown> = {}, lang = "en", page = false) {
  const api: any = {
    linkStatus: vi.fn(async () => s),
    linkPreview: vi.fn(async () => PREVIEW),
    linkCreate: vi.fn(async () => ({ link_id: "l1", kind: "account", url: ADDRESS, expires_at: 1900000000 })),
    linkRevoke: vi.fn(async () => {}),
    ...extra,
  };
  const ctx: any = { api, t: translator(lang as "en"), toast: vi.fn() };
  render(<App.Provider value={ctx}>{page ? <LinkPanel designId={null} howTo={false} compact /> : <LinkPanel designId="d1" />}</App.Provider>);
  return api;
}

const trialCreate = () => vi.fn(async () => ({ link_id: "t1", kind: "trial", url: TRIAL, expires_at: Date.now() / 1000 + 600 }));

describe("One MCP server address, two ways in (HA-80)", () => {
  it("names the MCP server address and asks for nothing to be configured first (issue 36)", async () => {
    const api = mount(status(), { linkCreate: trialCreate() });
    expect(((await screen.findByLabelText("MCP server address")) as HTMLInputElement).value).toBe(ADDRESS);
    expect(screen.queryByText(/Set a cloud address/)).toBeNull();
    expect(screen.getByText(/then press “Connect my assistant” here. From then on your assistant can sign in too, for a day at most/)).toBeTruthy();
    expect(screen.getByText("Sign in to LumiLang").closest("button")).toBeTruthy();
    // With nothing configured and nobody signed in, a newcomer still has a way through: the trial link.
    await screen.findByText(/Light \(3\)/);
    const trial = screen.getByText("Make a trial link").closest("button") as HTMLButtonElement;
    expect(trial.disabled).toBe(false);
    fireEvent.click(trial);
    await waitFor(() => expect(api.linkCreate).toHaveBeenCalled());
  });

  it("leads with signing in, and connects on the hash it showed once an account is there", async () => {
    const api = mount(status({ signed_in: SIGNED_IN, state: "online" }), {}, "en", true);
    await screen.findByText(/You are signed in as Ada/);
    await screen.findByText(/Light \(3\)/);
    expect((screen.getByText("Connect my assistant").closest("button") as HTMLButtonElement).disabled).toBe(false);
    // Before it is pressed the page says what happens: the same account, the first one, the chosen time.
    expect(screen.getByText(/Your AI reads your home and your designs. It never controls anything/)).toBeTruthy();
    expect(screen.getByText(/the first assistant that signs in with the same account is connected for the time you chose/)).toBeTruthy();
    fireEvent.click(screen.getByText("Connect my assistant"));
    // Nothing is picked for a connection through the account: it reads everything and controls nothing (HA-146).
    await waitFor(() => expect(api.linkPreview).toHaveBeenLastCalledWith(null, { all: true }));
    await waitFor(() => expect(api.linkCreate).toHaveBeenCalledWith(null, PREVIEW.consent, "abc", { kind: "account", lifetime_s: 604800 }));
  });

  it("connects as soon as the person has signed in from the one path, with nothing to pick (HA-146)", async () => {
    let signed = false;
    const api: any = {
      linkStatus: vi.fn(async () => status(signed ? { signed_in: SIGNED_IN, state: "online" } : {})),
      linkPreview: vi.fn(async () => PREVIEW),
      linkCreate: vi.fn(async () => ({ link_id: "l1", kind: "account", url: ADDRESS, expires_at: 1900000000 })),
      accountSignIn: vi.fn(async () => { signed = true; return { state: "done" }; }),
    };
    render(<App.Provider value={{ api, t: translator("en"), toast: vi.fn() } as any}><LinkPanel designId={null} howTo={false} path /></App.Provider>);
    expect(await screen.findByText("Sign in and connect")).toBeTruthy();
    expect(screen.getByText(/It never controls anything/)).toBeTruthy();
    expect(api.linkCreate).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Sign in and connect"));
    await waitFor(() => expect(api.linkPreview).toHaveBeenCalledWith(null, { all: true }));
    await waitFor(() => expect(api.linkCreate).toHaveBeenCalledWith(null, PREVIEW.consent, "abc", { kind: "account", lifetime_s: 604800 }));
  });

  it("connects through the account with a design open, without sending the design, and says it is sent only by a trial link (HA-105, HA-176)", async () => {
    const api = mount(status({ signed_in: SIGNED_IN, account_state: "signed_in" }));
    const connect = await screen.findByText("Connect my assistant");
    // The design's words sit inside the trial section: they are about the trial route alone.
    const trial = screen.getByText("Try it without an account").closest("details")!;
    expect(trial.contains(screen.getByLabelText("Edit this design with an assistant"))).toBe(true);
    expect(trial.contains(screen.getByText(/This design is sent to the assistant service/))).toBe(true);
    await screen.findByText(/Light \(3\)/);
    fireEvent.click(connect);
    await waitFor(() => expect(api.linkCreate).toHaveBeenCalled());
    expect(api.linkCreate.mock.calls[0][0]).toBeNull(); // the account route carries no design
  });

  it("offers no Connect for a sign-in that ended or is not confirmed, and says which", async () => {
    mount(status({ account_state: "signed_out" }), {}, "en", true);
    await screen.findByText(/Your sign-in to LumiLang has ended/);
    expect(screen.getByText("Sign in again").closest("button")).toBeTruthy();
    expect(screen.queryByText("Connect my assistant")).toBeNull();
    cleanup();
    const api = mount(status({ account_state: "unreachable" }), {}, "en", true);
    await screen.findByText(/cannot confirm your sign-in with LumiLang right now/);
    expect(screen.queryByText("Connect my assistant")).toBeNull();
    fireEvent.click(screen.getByText("Check again"));
    await waitFor(() => expect(api.linkStatus).toHaveBeenCalledTimes(2));
  });

  it("shows a waiting connection with its end, lets it be cancelled, and opens no second one", async () => {
    const until = Date.now() / 1000 + 600, time = formatTime({ language: "en" } as never, until * 1000, { date: true });
    const api = mount(status({ signed_in: SIGNED_IN, account_state: "signed_in", assistants: [assistant({ name: null, first_seen: null, expires_at: until })] }), {}, "en", true);
    await screen.findByText("This connection waits for your assistant");
    expect(screen.getByText(`It ends on ${time} if no assistant comes.`)).toBeTruthy();
    expect(screen.getByText(/ask your assistant for a screen, and it connects/).textContent).toContain(`until ${time}`);
    expect((screen.getByText("Connect my assistant").closest("button") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByText("Cancel"));
    await waitFor(() => expect(api.linkRevoke).toHaveBeenCalledWith("l1"));
  });

  it("names the assistant that belongs to another Home Assistant, as text, and moves it only when pressed", async () => {
    const waits = { name: null, first_seen: null, expires_at: Date.now() / 1000 + 600 };
    const api = mount(status({ signed_in: SIGNED_IN, assistants: [assistant({ ...waits, elsewhere: { name: "<b>Claude</b>" } })] }), { linkMove: vi.fn(async () => {}) }, "en", true);
    expect(await screen.findByText(/“<b>Claude<\/b>” wants this connection and still belongs to another Home Assistant/)).toBeTruthy();
    expect(api.linkMove).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Move it here"));
    await waitFor(() => expect(api.linkMove).toHaveBeenCalledWith("l1"));
    await waitFor(() => expect(api.linkStatus).toHaveBeenCalledTimes(2));
  });

  it("asks before an assistant the person just ended is let in again, with the host it signed in from", async () => {
    const waits = { name: null, first_seen: null, expires_at: Date.now() / 1000 + 600, elsewhere: { name: "Claude", host: "claude.ai", revoked: true } };
    const api = mount(status({ signed_in: SIGNED_IN, assistants: [assistant(waits)] }), { linkMove: vi.fn(async () => {}) }, "en", true);
    expect(await screen.findByText("Claude (claude.ai) wants access again. You ended its last access a short time ago.")).toBeTruthy();
    fireEvent.click(screen.getByText("Allow again"));
    await waitFor(() => expect(api.linkMove).toHaveBeenCalledWith("l1"));
  });

  it("connects for the chosen time, and takes the place of one waiting in another home only when pressed", async () => {
    const s = status({ signed_in: SIGNED_IN, account_state: "signed_in" });
    const refused = vi.fn(async (..._a: any[]) => { if (!_a[3].replace) { s.unknown = [{ id: "w1", kind: "account", name: null, waits: true }]; s.unknown_count = 1; throw Object.assign(new Error("one waits"), { code: "grant_waiting" }); } return { link_id: "l1", kind: "account", url: ADDRESS, expires_at: 1900000000 }; });
    const api: any = { linkStatus: vi.fn(async () => ({ ...s })), linkPreview: vi.fn(async () => PREVIEW), linkCreate: refused, linkRevoke: vi.fn(async () => {}) };
    render(<App.Provider value={{ api, t: translator("en"), toast: vi.fn() } as any}><LinkPanel designId={null} howTo={false} path part="now" /></App.Provider>);
    const choice = await screen.findByLabelText("Access lasts") as HTMLSelectElement;
    expect([...choice.options].map((o) => o.text)).toEqual(["1 hour", "1 day", "3 days", "7 days", "14 days"]);
    expect(choice.value).toBe("604800"); // 7 days, chosen already
    fireEvent.change(choice, { target: { value: "3600" } });
    fireEvent.click(screen.getByText("Connect"));
    expect(await screen.findByText(/Another Home Assistant of your account still waits/)).toBeTruthy();
    expect(screen.queryByText("one waits")).toBeNull();
    expect(refused).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByText("Connect here instead"));
    await waitFor(() => expect(refused).toHaveBeenLastCalledWith(null, PREVIEW.consent, "abc", { kind: "account", lifetime_s: 3600, replace: true }));
    fireEvent.click(screen.getByText("Stop waiting there"));
    await waitFor(() => expect(api.linkRevoke).toHaveBeenCalledWith("w1"));
  });

  it("offers no move for a connection no other assistant wants, and says why one failed", async () => {
    const waits = { name: null, first_seen: null, expires_at: Date.now() / 1000 + 600 };
    mount(status({ signed_in: SIGNED_IN, assistants: [assistant({ ...waits, elsewhere: null })] }), { linkMove: vi.fn() }, "en", true);
    await screen.findByText("This connection waits for your assistant");
    expect(screen.queryByText("Move it here")).toBeNull();
    cleanup();
    mount(status({ signed_in: SIGNED_IN, assistants: [assistant({ ...waits, elsewhere: { name: null } })] }), { linkMove: vi.fn(async () => { throw new Error("it no longer waits"); }) }, "en", true);
    expect(await screen.findByText(/An assistant wants this connection/)).toBeTruthy();
    fireEvent.click(screen.getByText("Move it here"));
    expect(await screen.findByText("it no longer waits")).toBeTruthy();
  });

  it("reads the list again while a connection waits, and shows the assistant that took it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let now = status({ signed_in: SIGNED_IN, assistants: [assistant({ name: null, first_seen: null, expires_at: Date.now() / 1000 + 600 })] });
      mount(now, { linkStatus: vi.fn(async () => now) }, "en", true);
      await screen.findByText("This connection waits for your assistant");
      now = status({ signed_in: SIGNED_IN, assistants: [assistant()] });
      await vi.advanceTimersByTimeAsync(4100);
      expect(await screen.findByText("“Claude”")).toBeTruthy();
    } finally { vi.useRealTimers(); }
  });

  it("shows a name as the assistant's own claim, and as text only", async () => {
    mount(status({ assistants: [assistant({ name: "<img src=x onerror=alert(1)>" }), assistant({ id: "l2", name: null })] }));
    expect(await screen.findByText("“<img src=x onerror=alert(1)>”")).toBeTruthy();
    expect(document.querySelector("img")).toBeNull();
    expect(screen.getAllByText(/It gave itself this name/).length).toBe(1);
    expect(screen.getByText("An assistant that gave no name")).toBeTruthy();
  });

  it("keeps a revoke the cloud has not confirmed in the list, with nothing left to press", async () => {
    mount(status({ ending: [{ id: "l9", kind: "account", name: "Claude" }] }), {}, "en", true);
    expect(await screen.findByText("is being revoked")).toBeTruthy();
    expect(screen.queryByText("Revoke")).toBeNull();
    expect(screen.queryByText("No assistant is connected.")).toBeNull();
  });

  it("shows connections Home Assistant did not make apart, counts those left out, and ends them", async () => {
    const api = mount(status({ unknown: [{ id: "x1", kind: "account", name: null }], unknown_count: 60 }), {}, "en", true);
    expect(await screen.findByText(/lists 60 connections that this Home Assistant did not make/)).toBeTruthy();
    expect(screen.getByText(/59 more are not shown/)).toBeTruthy();
    fireEvent.click(screen.getByText("Revoke"));
    await waitFor(() => expect(api.linkRevoke).toHaveBeenCalledWith("x1"));
  });

  it("says why no more can be connected", async () => {
    mount(status({ signed_in: SIGNED_IN, max: 1, assistants: [assistant()] }), {}, "en", true);
    expect(await screen.findByText(/1 assistant is connected, and no more can be/)).toBeTruthy();
  });

  it("offers signing in, and no Connect, with nobody signed in", async () => {
    mount(status());
    await screen.findByText(/Light \(3\)/);
    expect(screen.queryByText("Connect my assistant")).toBeNull();
  });

  it("offers the trial link smaller, with no sign-in, and says when it stops working", async () => {
    const api = mount(status(), { linkCreate: trialCreate() }, "en", true);
    await screen.findByText(/Light \(3\)/);
    const trial = screen.getByText("Try it without an account").closest("details")!;
    expect(trial.open).toBe(false); // subordinate to the main way in, not hidden
    expect(trial.compareDocumentPosition(document.querySelector("section.link-main")!) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
    fireEvent.click(screen.getByText("Make a trial link"));
    expect(((await screen.findByLabelText("Your trial link")) as HTMLInputElement).value).toBe(TRIAL);
    expect(api.linkCreate).toHaveBeenCalledWith(null, PREVIEW.consent, "abc", { kind: "trial" });
    // The end can be days away: a clock time without its day says the wrong thing.
    const day = new Date(Date.now() + 600_000).toLocaleString("en", { day: "numeric", month: "short" });
    expect(screen.getByRole("timer").textContent).toMatch(new RegExp(`^This link stops working on ${day}, `));
    expect(screen.getByText(/Anyone with this link can propose designs as you until it expires/)).toBeTruthy();
  });

  it("names the technology and then what it means, in German", async () => {
    mount(status(), {}, "de");
    await screen.findByLabelText("MCP-Server-Adresse");
    expect(screen.getByText(/Diese Adresse erwartet das Konnektor-Feld/)).toBeTruthy();
    expect(screen.getByText("Bei LumiLang anmelden")).toBeTruthy();
    expect(screen.getByText("Ohne Konto ausprobieren")).toBeTruthy();
  });

  it("says what each assistant shares, when it was last used, and revokes it from the one list", async () => {
    const api = mount(status({
      state: "online",
      assistants: [assistant({ others: 1 }), assistant({ id: "t1", kind: "trial", name: null, expires_at: 1900000000, shares: null })],
    }));
    const rows = await screen.findAllByText("Revoke");
    expect(rows.length).toBe(2);
    expect(screen.getByText("“Claude”")).toBeTruthy();
    expect(screen.getByText("Trial link")).toBeTruthy();
    expect(screen.getByText(/sees 3 entities/)).toBeTruthy();
    const day = new Date(1900000000_000).toLocaleString("en", { day: "numeric", month: "short" });
    expect(screen.getByText(new RegExp(`ends on ${day}, `))).toBeTruthy();
    expect(screen.getAllByText(/not used yet/).length).toBe(2);
    expect(screen.getByText(/stays until you revoke it/)).toBeTruthy();
    expect(screen.getByText(/1 more connections/)).toBeTruthy();
    fireEvent.click(rows[0]);
    await waitFor(() => expect(api.linkRevoke).toHaveBeenCalledWith("l1"));
  });

  it("says in the list which one was made before the fixed address", async () => {
    mount(status({ state: "online", assistants: [assistant({ id: "t1", kind: "trial", carried: true })] }));
    await screen.findByText(/Made before the fixed address/);
  });

  it("says no assistant is connected rather than showing an empty list", async () => {
    mount(status());
    expect(await screen.findByText("No assistant is connected.")).toBeTruthy();
  });

  it("says the design and its entity ids are sent, and starts empty without sending it", async () => {
    const api = mount(status({ signed_in: SIGNED_IN }));
    await screen.findByText(/each page as a document, which entity each tile shows and what a tap does/);
    expect((screen.getByLabelText(/lock \(2\)/) as HTMLInputElement).checked).toBe(false);
    fireEvent.click(screen.getByLabelText(/lock \(2\)/));
    await waitFor(() => expect(api.linkPreview).toHaveBeenLastCalledWith("d1", { ...PREVIEW.consent, safety: ["lock"] }));
    fireEvent.click(screen.getByLabelText("Start with an empty page"));
    await waitFor(() => expect(api.linkPreview).toHaveBeenLastCalledWith(null, expect.anything()));
    expect(screen.queryByText(/is sent to the assistant service/)).toBeNull();
  });

  it("keeps the list open while a choice is read, holds Connect until then, and says a connected assistant keeps its own", async () => {
    let answer: (p: any) => void = () => {};
    const linkPreview = vi.fn().mockResolvedValueOnce(PREVIEW).mockImplementation(() => new Promise((r) => (answer = r)));
    mount(status({ signed_in: SIGNED_IN, assistants: [assistant({})] }), { linkPreview }, "en", true);
    const more = (await screen.findByText("Change what it shares")).closest("details")!;
    more.open = true;
    expect(await screen.findByText(/revoke it below and connect it again/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText(/lock \(2\)/));
    await waitFor(() => expect(linkPreview).toHaveBeenCalledTimes(2));
    const connect = () => screen.getByText("Make a trial link").closest("button") as HTMLButtonElement;
    expect(more.isConnected && more.open && connect().disabled).toBe(true);
    answer({ ...PREVIEW, sha: "def" });
    await waitFor(() => expect(connect().disabled).toBe(false));
  });

  it("keeps two quick choices, and connects with the list of the last one only (HA-80)", async () => {
    const answers: ((p: any) => void)[] = [];
    const linkPreview = vi.fn().mockResolvedValueOnce(PREVIEW).mockImplementation(() => new Promise((r) => answers.push(r)));
    const linkCreate = vi.fn().mockRejectedValue(new Error("enough"));
    mount(status({ signed_in: SIGNED_IN }), { linkPreview, linkCreate }, "en", true);
    const box = async (name: RegExp) => (await screen.findByLabelText(name)) as HTMLInputElement;
    fireEvent.click(await box(/lock \(2\)/));
    await waitFor(() => expect(linkPreview).toHaveBeenCalledTimes(2));
    expect((await box(/lock \(2\)/)).checked).toBe(true);
    const names = !PREVIEW.consent.names;
    fireEvent.click(await box(/names/i));
    await waitFor(() => expect(linkPreview).toHaveBeenCalledTimes(3));
    expect(linkPreview.mock.calls[2][1]).toMatchObject({ names, safety: ["lock"] });
    answers[0]({ ...PREVIEW, sha: "first" });
    await new Promise((r) => setTimeout(r));
    const connect = () => screen.getByText("Make a trial link").closest("button") as HTMLButtonElement;
    expect(connect().disabled).toBe(true);
    answers[1]({ ...PREVIEW, consent: linkPreview.mock.calls[2][1], sha: "last" });
    await waitFor(() => expect(connect().disabled).toBe(false));
    fireEvent.click(connect());
    await waitFor(() => expect(linkCreate).toHaveBeenCalledTimes(1));
    expect(linkCreate.mock.calls[0].slice(1, 3)).toEqual([linkPreview.mock.calls[2][1], "last"]);
  });

  it("shares nothing between a choice and the list that answers it, however soon Connect is pressed (HA-80)", async () => {
    const wide = { ...PREVIEW, consent: { ...PREVIEW.consent, safety: ["lock"] }, safety: [{ group: "lock", count: 2, ticked: true }], sha: "wide" };
    const answers: ((p: LinkPreview) => void)[] = [];
    const linkPreview = vi.fn().mockResolvedValueOnce(wide).mockImplementation(() => new Promise((r) => answers.push(r)));
    const linkCreate = vi.fn().mockRejectedValue(new Error("enough"));
    mount(status({ signed_in: SIGNED_IN }), { linkPreview, linkCreate }, "en", true);
    const buttons = () => ["Make a trial link"].map((name) => screen.getByText(name).closest("button") as HTMLButtonElement);
    const lock = (await screen.findByLabelText(/lock \(2\)/)) as HTMLInputElement;
    await waitFor(() => expect(buttons().map((b) => b.disabled)).toEqual([false]));
    // Native clicks: fireEvent runs effects at once, a browser only after it has drawn the next frame. The page is drawn
    // again within the promises already due, and no effect runs before a timer does: so this moment needs no luck.
    lock.click();
    for (let n = 0; n < 10; n++) await null;
    expect(linkPreview).toHaveBeenCalledTimes(1); // the effect that asks for the new list has not run: the moment meant
    expect(buttons().map((b) => b.disabled)).toEqual([true]);
    buttons().forEach((b) => b.click());
    await waitFor(() => expect(linkPreview).toHaveBeenCalledTimes(2));
    expect(linkCreate).not.toHaveBeenCalled();
    answers[0]({ ...PREVIEW, sha: "narrow" });
    await waitFor(() => expect(buttons()[0].disabled).toBe(false));
    fireEvent.click(buttons()[0]);
    await waitFor(() => expect(linkCreate).toHaveBeenCalledTimes(1));
    expect(linkCreate.mock.calls[0].slice(1, 3)).toEqual([PREVIEW.consent, "narrow"]);
  });

  it.each([[0, 1], [1, 0]])("takes only the answer to the last choice, whichever comes first (%i, then %i) (HA-80)", async (...order) => {
    const answers: ((p: LinkPreview) => void)[] = [];
    const linkPreview = vi.fn(() => new Promise<LinkPreview>((r) => answers.push(r)));
    mount(status({ signed_in: SIGNED_IN }), { linkPreview });
    const trial = () => screen.getByText("Make a trial link").closest("button") as HTMLButtonElement;
    await waitFor(() => expect(answers.length).toBe(1));
    fireEvent.click(screen.getByLabelText("Start with an empty page"));
    await waitFor(() => expect(answers.length).toBe(2));
    for (const n of order) {
      answers[n](PREVIEW);
      await new Promise((r) => setTimeout(r, 60));
      expect(trial().disabled).toBe(n === 0 && order[0] === 0);
    }
  });

  it("offers to catch up on versions a missed push left out", async () => {
    const api = mount(status({ state: "online", assistants: [assistant({ missed: 2 })] }), { linkCatchUp: vi.fn(async () => 2) });
    await screen.findByText(/2 assistant versions were missed while Home Assistant was offline/);
    fireEvent.click(screen.getByText("Catch up"));
    await waitFor(() => expect(api.linkCatchUp).toHaveBeenCalledWith("l1"));
  });

  it("shows the refusal, not a silent button", async () => {
    mount(status({ signed_in: SIGNED_IN }), { linkCreate: vi.fn(async () => { throw new Error("The cloud service cannot be reached."); }) }, "en", true);
    await screen.findByText(/Light \(3\)/);
    fireEvent.click(screen.getByText("Connect my assistant"));
    await screen.findByText("The cloud service cannot be reached.");
  });

  it("copies the address and says so", async () => {
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    mount(status());
    fireEvent.click(await screen.findByText("Copy address"));
    await screen.findByText("Copied");
    expect(writeText).toHaveBeenCalledWith(ADDRESS);
  });

  it("selects the address for a manual copy where the browser has no clipboard", async () => {
    Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });
    mount(status());
    fireEvent.click(await screen.findByText("Copy address"));
    await screen.findByText(/The link is selected/);
    expect(screen.queryByText("Copied")).toBeNull();
  });

  it("gives a step per assistant, each in that assistant's own words", async () => {
    mount(status());
    await screen.findByText(/Claude: Settings → Plugins → at the bottom/);
    expect(screen.getByText(/ChatGPT: turn on developer mode/)).toBeTruthy();
    expect(screen.getByText(/Any other assistant: use the address as its MCP server URL over Streamable HTTP/)).toBeTruthy();
  });

  it("gives the steps in German", async () => {
    mount(status(), {}, "de");
    await screen.findByText(/Claude: Einstellungen → Plugins → unten „Weitere Plugins suchen und hinzufügen“ → „Hinzufügen“ → „Benutzerdefinierten Konnektor hinzufügen“/);
    expect(screen.getByText(/ChatGPT: Schalte den Entwicklermodus ein/)).toBeTruthy();
    expect(screen.getByText("Adresse kopieren")).toBeTruthy();
  });
});

describe("The assistant identity (#247)", () => {
  const IDENTITY = { kind: "installation" as const, made_at: 1, used: true, renewed: null };

  it("says what Home Assistant signs in as, and resets only on a second click", async () => {
    const api = mount(status({ state: "online", identity: IDENTITY }), { linkResetIdentity: vi.fn(async () => ({ revoked: 2, unreached: 0, hub: "retired" })) });
    await screen.findByText(/Light \(3\)/);
    expect(screen.getAllByText(/signs in to the cloud as this installation: a random id and secret made here, never your MAC address/).length).toBe(1);
    fireEvent.click(screen.getByText("Sign in as a new installation"));
    expect(api.linkResetIdentity).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("End every open link and make a new identity"));
    await waitFor(() => expect(api.linkResetIdentity).toHaveBeenCalledTimes(1));
  });

  it("says when a restore made a new identity, and that an http cloud outside the home is refused", async () => {
    mount(status({ insecure: true, identity: { ...IDENTITY, renewed: { at: 1900000000, why: "restored" } } }), { linkResetIdentity: vi.fn() });
    await screen.findByText(/restored from a backup or copied, so it made itself a new identity/);
    expect(screen.getByText(/plain http outside your home network/)).toBeTruthy();
  });

  it("with an account, says nothing about it: only a home without one signs in as an installation", async () => {
    mount(status({ signed_in: SIGNED_IN, identity: { ...IDENTITY, kind: "account" } }), { linkResetIdentity: vi.fn() });
    await screen.findByText(/You are signed in as Ada/);
    expect(screen.queryByText("How Home Assistant signs in without an account")).toBeNull();
    expect(screen.queryByText(/a random id and secret made here/)).toBeNull();
  });
});

describe("Create it with AI without an agent (HA-58)", () => {
  function ask(agents: unknown[], onLink?: () => void) {
    const hass: any = { language: "en", states: {}, callWS: vi.fn(async () => ({ agents })) };
    const ctx: any = { hass, api: {}, t: translator("en"), toast: vi.fn() };
    render(<App.Provider value={ctx}><AiSheet name="Hall" board={{ w: 320, h: 240 } as any} onDraft={() => {}} onClose={() => {}} onLink={onLink} /></App.Provider>);
  }

  it("keeps its explanation and offers the link sheet, which creates nothing itself", async () => {
    const onLink = vi.fn();
    ask([], onLink);
    await screen.findByText(/Home Assistant has no AI assistant yet/);
    fireEvent.click(screen.getByText("Connect an external assistant"));
    expect(onLink).toHaveBeenCalledTimes(1);
  });

  it("offers no button with an agent, or where the link is not available", async () => {
    ask([{ id: "conversation.llm", name: "LLM" }], vi.fn());
    await screen.findByLabelText("What should it show?");
    expect(screen.queryByText("Connect an external assistant")).toBeNull();
    cleanup();
    ask([]);
    await screen.findByText(/Home Assistant has no AI assistant yet/);
    expect(screen.queryByText("Connect an external assistant")).toBeNull();
  });
});

describe("One press signs in (HA-42)", () => {
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });
  const WAITING = { state: "waiting" as const, flow_id: "f1", url: "https://lumilang.test/device?user_code=1234-5678", code: "1234-5678" };

  it("opens LumiLang's sign-in in a new tab from the press itself, waits, and shows the person signed in", { timeout: 15000 }, async () => {
    const tab: any = { opener: {}, location: { href: "" }, close: vi.fn() };
    const open = vi.fn(() => tab);
    vi.stubGlobal("open", open);
    let n = 0;
    const accountSignIn = vi.fn(async (flowId?: string) => (!flowId ? WAITING : ++n < 2 ? WAITING : { state: "done" as const }));
    let signedIn = false;
    const linkStatus = vi.fn(async () => status(signedIn ? { signed_in: SIGNED_IN, account_state: "signed_in" } : {}));
    mount(status(), { accountSignIn, linkStatus }, "en", true);
    fireEvent.click(await screen.findByText("Sign in to LumiLang"));
    expect(open).toHaveBeenCalledWith("", "_blank");  // within the press: no pop-up blocker stops it
    await screen.findByText(/opened in a new tab \(code 1234-5678\)/);
    expect(tab.location.href).toBe(WAITING.url);
    expect(tab.opener).toBeNull();
    expect(accountSignIn).toHaveBeenCalledWith();
    signedIn = true;
    await waitFor(() => expect(accountSignIn).toHaveBeenCalledWith("f1"), { timeout: SIGN_IN_POLL_MS * 3 });
    await screen.findByText(/You are signed in as Ada/, undefined, { timeout: SIGN_IN_POLL_MS * 4 });
  });

  it("offers the sign-in page as a link when the browser blocked the tab, and says why a sign-in failed", { timeout: 15000 }, async () => {
    vi.stubGlobal("open", vi.fn(() => null));
    const accountSignIn = vi.fn(async (flowId?: string) => (!flowId ? WAITING : { state: "failed" as const, reason: "link_denied" }));
    mount(status(), { accountSignIn }, "en", true);
    fireEvent.click(await screen.findByText("Sign in to LumiLang"));
    const link = (await screen.findByText("Open the sign-in page")).closest("a")!;
    expect(link.getAttribute("href")).toBe(WAITING.url);
    expect(link.getAttribute("target")).toBe("_blank");
    expect(await screen.findByText("The sign-in was declined.", undefined, { timeout: SIGN_IN_POLL_MS * 3 })).toBeTruthy();
    expect(screen.getByText("Sign in to LumiLang")).toBeTruthy();  // pressed again, it starts anew
  });

  it("puts nothing but a web address into the tab, and ends that sign-in", async () => {
    const tab: any = { opener: {}, location: { href: "" }, close: vi.fn() };
    vi.stubGlobal("open", vi.fn(() => tab));
    const accountSignIn = vi.fn(async (flowId?: string) =>
      !flowId ? { ...WAITING, url: "javascript:alert(1)" } : { state: "failed" as const, reason: "cancelled" });
    mount(status(), { accountSignIn }, "en", true);
    fireEvent.click(await screen.findByText("Sign in to LumiLang"));
    await waitFor(() => expect(tab.close).toHaveBeenCalled());
    expect(tab.location.href).toBe("");
    expect(accountSignIn).toHaveBeenCalledWith("f1", true);
    expect(screen.queryByText("Open the sign-in page")).toBeNull();
  });

  it("Cancel ends the sign-in in Home Assistant too", async () => {
    vi.stubGlobal("open", vi.fn(() => null));
    const accountSignIn = vi.fn(async (flowId?: string, cancel?: boolean) =>
      !flowId ? WAITING : cancel ? { state: "failed" as const, reason: "cancelled" } : WAITING);
    mount(status(), { accountSignIn }, "en", true);
    fireEvent.click(await screen.findByText("Sign in to LumiLang"));
    await screen.findByText("Open the sign-in page");
    const box = screen.getByText("Open the sign-in page").closest(".sign-in") as HTMLElement;
    fireEvent.click(within(box).getByText("Cancel"));
    expect(accountSignIn).toHaveBeenCalledWith("f1", true);
    expect(await screen.findByText("Sign in to LumiLang")).toBeTruthy();
  });
});
