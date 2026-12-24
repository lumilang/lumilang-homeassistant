import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { LinkPreview, LinkStatus } from "../src/api/types";
import { App } from "../src/context";
import { AiSheet } from "../src/editor/AiSheet";
import { LinkSheet, timeLeft } from "../src/editor/LinkSheet";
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

function mount(status: LinkStatus, extra: Record<string, unknown> = {}, lang = "en") {
  const api: any = {
    linkStatus: vi.fn(async () => status),
    linkPreview: vi.fn(async () => PREVIEW),
    linkCreate: vi.fn(async () => ({ link_id: "l1", url: "https://cloud.test/mcp/l/s3cret", expires_at: 1900000000 })),
    linkRevoke: vi.fn(async () => {}),
    ...extra,
  };
  const ctx: any = { api, t: translator(lang as "en"), toast: vi.fn() };
  render(<App.Provider value={ctx}><LinkSheet designId="d1" onClose={() => {}} onHistory={() => {}} /></App.Provider>);
  return api;
}

describe("Connect an assistant (HA-80)", () => {
  it("asks for a cloud address first, and previews nothing without one", async () => {
    const api = mount({ enabled: false, state: "closed", links: [] });
    await screen.findByText(/Set a cloud address/);
    expect(api.linkPreview).not.toHaveBeenCalled();
    expect((screen.getByText("Create the link") as HTMLButtonElement).disabled).toBe(true);
  });

  it("says the design and its entity ids are sent, and creates the link on the hash it showed", async () => {
    const api = mount({ enabled: true, state: "closed", links: [] });
    await screen.findByText(/each page as a document, which entity each tile shows and what a tap does/);
    await screen.findByText(/Light \(3\)/);
    expect(screen.getByText(/lock \(2\)/)).toBeTruthy();
    expect((screen.getByLabelText(/lock \(2\)/) as HTMLInputElement).checked).toBe(false);
    fireEvent.click(screen.getByText("Create the link"));
    const url = (await screen.findByDisplayValue("https://cloud.test/mcp/l/s3cret")) as HTMLInputElement;
    expect(url.readOnly).toBe(true);
    expect(api.linkCreate).toHaveBeenCalledWith("d1", PREVIEW.consent, "abc");
    expect(screen.getByText(/not shown again/)).toBeTruthy();
  });

  it("starts empty without sending the design, and ticking a safety group re-asks with it", async () => {
    const api = mount({ enabled: true, state: "closed", links: [] });
    await screen.findByText(/Light \(3\)/);
    fireEvent.click(screen.getByLabelText(/lock \(2\)/));
    await waitFor(() => expect(api.linkPreview).toHaveBeenLastCalledWith("d1", { ...PREVIEW.consent, safety: ["lock"] }));
    fireEvent.click(screen.getByLabelText("Start with an empty page"));
    await waitFor(() => expect(api.linkPreview).toHaveBeenLastCalledWith(null, expect.anything()));
    expect(screen.queryByText(/is sent to the assistant service/)).toBeNull();
  });

  it("revokes an open link", async () => {
    const api = mount({ enabled: true, state: "online", links: [{ id: "l1", expires_at: 1900000000, first_seen: 1, others: 1, ops: 3, missed: 0, pad_gone: false }] });
    fireEvent.click(await screen.findByText("Revoke"));
    await waitFor(() => expect(api.linkRevoke).toHaveBeenCalledWith("l1"));
    expect(screen.getByText(/1 more connections/)).toBeTruthy();
  });

  it("offers to catch up on versions a missed push left out", async () => {
    const api = mount({ enabled: true, state: "online", links: [{ id: "l1", expires_at: 1900000000, first_seen: 1, others: 0, ops: 3, missed: 2, pad_gone: false }] }, { linkCatchUp: vi.fn(async () => 2) });
    await screen.findByText(/2 assistant versions were missed while Home Assistant was offline/);
    fireEvent.click(screen.getByText("Catch up"));
    await waitFor(() => expect(api.linkCatchUp).toHaveBeenCalledWith("l1"));
  });

  it("shows the refusal, not a silent button", async () => {
    mount({ enabled: true, state: "closed", links: [] }, { linkCreate: vi.fn(async () => { throw new Error("The cloud service cannot be reached."); }) });
    await screen.findByText(/Light \(3\)/);
    fireEvent.click(screen.getByText("Create the link"));
    await screen.findByText("The cloud service cannot be reached.");
  });

  async function created(extra: Record<string, unknown> = {}, lang = "en", expires = Date.now() / 1000 + 600) {
    const api = mount({ enabled: true, state: "closed", links: [] }, { linkCreate: vi.fn(async () => ({ link_id: "l1", url: "https://cloud.test/mcp/l/s3cret", expires_at: expires })), ...extra }, lang);
    await screen.findByText(/Light \(3\)/);
    fireEvent.click(screen.getByText(lang === "de" ? "Link erstellen" : "Create the link"));
    await screen.findByDisplayValue("https://cloud.test/mcp/l/s3cret");
    return api;
  }

  it("copies the link and says so, and revokes it from the same place", async () => {
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const api = await created();
    fireEvent.click(screen.getByText("Copy link"));
    await screen.findByText("Copied");
    expect(writeText).toHaveBeenCalledWith("https://cloud.test/mcp/l/s3cret");
    fireEvent.click(screen.getByText("Revoke"));
    await waitFor(() => expect(api.linkRevoke).toHaveBeenCalledWith("l1"));
  });

  it("selects the link for a manual copy where the browser has no clipboard", async () => {
    Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });
    await created();
    fireEvent.click(screen.getByText("Copy link"));
    await screen.findByText(/The link is selected/);
    expect(screen.queryByText("Copied")).toBeNull();
  });

  it("counts the time left down and warns about the link, with a step per assistant", async () => {
    await created();
    expect(screen.getByRole("timer").textContent).toMatch(/^Expires in (9:5\d|10:00)$/);
    expect(screen.getByText(/Anyone with this link can propose designs as you until it expires/)).toBeTruthy();
    expect(screen.getByText(/Claude: Settings, Connectors, Add custom connector/)).toBeTruthy();
    expect(screen.getByText(/ChatGPT: Developer mode.*Authentication: none/)).toBeTruthy();
    expect(screen.getByText(/Any other assistant: use the link as its MCP server URL \(Streamable HTTP\)/)).toBeTruthy();
  });

  it("says an old link has expired", async () => {
    await created({}, "en", Date.now() / 1000 - 5);
    expect(screen.getByRole("timer").textContent).toBe("This link has expired.");
  });

  it("gives the steps in German", async () => {
    await created({}, "de");
    expect(screen.getByText("Link kopieren")).toBeTruthy();
    expect(screen.getByText(/Läuft ab in/)).toBeTruthy();
    expect(screen.getByText(/Claude: Einstellungen, Konnektoren/)).toBeTruthy();
    expect(screen.getByText(/ChatGPT: Entwicklermodus/)).toBeTruthy();
    expect(screen.getByText(/Wer diesen Link hat/)).toBeTruthy();
  });

  it("formats the time left", () => {
    expect(timeLeft(61)).toBe("1:01");
    expect(timeLeft(7322)).toBe("2:02:02");
    expect(timeLeft(-3)).toBe("0:00");
  });
});

describe("The assistant identity (#247)", () => {
  const IDENTITY = { kind: "installation" as const, made_at: 1, used: true, renewed: null };

  it("says what Home Assistant signs in as beside Create, and resets only on a second click", async () => {
    const api = mount({ enabled: true, state: "online", links: [], identity: IDENTITY }, { linkResetIdentity: vi.fn(async () => ({ revoked: 2, unreached: 0, hub: "retired" })) });
    await screen.findByText(/Light \(3\)/);
    expect(screen.getByText(/signs in to the cloud as this installation: a random id and secret made here, never your MAC address/)).toBeTruthy();
    fireEvent.click(screen.getByText("Reset assistant identity"));
    expect(api.linkResetIdentity).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("End every open link and make a new identity"));
    await waitFor(() => expect(api.linkResetIdentity).toHaveBeenCalledTimes(1));
  });

  it("says when a restore made a new identity, and that an http cloud outside the home is refused", async () => {
    mount({ enabled: true, insecure: true, state: "closed", links: [], identity: { ...IDENTITY, renewed: { at: 1900000000, why: "restored" } } }, { linkResetIdentity: vi.fn() });
    await screen.findByText(/restored from a backup or copied, so it made itself a new identity/);
    expect(screen.getByText(/plain http outside your home network/)).toBeTruthy();
  });

  it("with an account, says the account is used", async () => {
    mount({ enabled: true, state: "closed", links: [], identity: { ...IDENTITY, kind: "account" } }, { linkResetIdentity: vi.fn() });
    await screen.findByText(/An account is linked/);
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
    await screen.findByText(/No assistant of your own is set up/);
    fireEvent.click(screen.getByText("Connect an external assistant"));
    expect(onLink).toHaveBeenCalledTimes(1);
  });

  it("offers no button with an agent, or where the link is not available", async () => {
    ask([{ id: "conversation.llm", name: "LLM" }], vi.fn());
    await screen.findByLabelText("What should it show?");
    expect(screen.queryByText("Connect an external assistant")).toBeNull();
    cleanup();
    ask([]);
    await screen.findByText(/No assistant of your own is set up/);
    expect(screen.queryByText("Connect an external assistant")).toBeNull();
  });
});
