/* @req HA-290: the warning before asking where the output limit is known to be too small, the link to the steps, and
 * nothing where the limit is not known to be small. */
import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App as Ctx, type AppCtx } from "../src/context";
import { limitDocs } from "../src/editor/AiLimit";
import { AiLine } from "../src/editor/AiLine";
import { AiSheet, cutOff, unfinished } from "../src/editor/AiSheet";
import { DraftNote } from "../src/editor/DraftNote";
import { ChangeWithAi } from "../src/editor/SavedScreens";
import { translator } from "../src/i18n";
import { FALLBACK_BOARDS } from "../src/model/boards";
import { fakeHass } from "./fixtures";

const board = FALLBACK_BOARDS[0];
const small = { model: "Made-up model 1", limit: 3000, small: true, name: "One conversation", settings: "/config/integrations/integration/anthropic#config_entry=abc" };
const enough = { model: "Made-up model 1", limit: 30000, small: false, name: "One conversation", settings: small.settings };
const unknown = { model: null, limit: null, small: false };

function app(limit: object | (() => object), answer = "", lang = "en") {
  const asked: string[] = [], told = vi.fn();
  const hass = fakeHass({
    language: lang,
    callWS: async (m: any): Promise<any> => {
      if (m.type === "conversation/agent/list") return { agents: [{ id: "conversation.one", name: "One" }] };
      if (m.type === "lumilang/draft/agents") return { agents: [{ id: "ai_task.one", name: "One" }], preferred: "ai_task.one" };
      if (m.type === "lumilang/draft/limit") return typeof limit === "function" ? limit() : limit;
      if (m.type === "lumilang/draft/page") return { faults: [] };
      if (m.type === "lumilang/draft/devices") return { devices: [{ entity: "light.kitchen_ceiling", name: "Ceiling" }] };
      if (m.type === "conversation/process") { asked.push(m.text); return { response: { speech: { plain: { speech: answer } } } }; }
      throw { code: "unknown_command", message: "Unknown command." };
    },
  });
  return { asked, told, ctx: { t: translator(lang), hass, boards: FALLBACK_BOARDS, toast: told } as unknown as AppCtx };
}
const sheet = (ctx: AppCtx) => render(<Ctx.Provider value={ctx}><AiSheet name="Kitchen" board={board} onDraft={() => {}} onClose={() => {}} /></Ctx.Provider>);
const change = (ctx: AppCtx) => render(<Ctx.Provider value={ctx}><ChangeWithAi draft="d0123456789abcdef" board={board} onDraft={() => {}} onNew={() => {}} onClose={() => {}} /></Ctx.Provider>);
const line = (ctx: AppCtx) => render(<Ctx.Provider value={ctx}><AiLine name="Kitchen" board={board} drafted={false} onDraft={() => {}} onKeep={() => {}} onUndo={() => {}}>{(ai) => <>{ai.aside}{ai.line}</>}</AiLine></Ctx.Provider>);
const steps = () => screen.queryByRole("button", { name: /How to set 30,000|So stellst du 30.000 ein/ });
const settle = () => new Promise((r) => setTimeout(r, 30));

describe("how long the person's AI may answer", () => {
  afterEach(() => { cleanup(); vi.useRealTimers(); });

  for (const [name, open] of [["the line", line], ["Ask AI", sheet], ["Change with AI", change]] as const) {
    it(`${name} warns before asking, says what to set and shows the steps with Home Assistant's page`, async () => {
      open(app(small).ctx);
      const note = await screen.findByRole("note");
      expect(note.textContent).toContain("short answers (3,000 tokens). Large screens get cut off. Set it to 30,000.");
      expect((screen.getByRole("textbox") as HTMLInputElement).disabled).toBe(false);  // nothing is blocked
      fireEvent.click(steps()!);
      const dialog = (await screen.findByText("Allow longer answers")).closest("[role=dialog], dialog")!;
      for (const words of ["“One conversation”", "“Recommended model settings”", "If it is off already, leave it so", "Enter 30000 at “Maximum tokens to return in response”", "it is in the next window"]) expect(dialog.textContent).toContain(words);
      expect(screen.getByRole("link", { name: "Open the settings" }).getAttribute("href")).toBe(small.settings);
    });

    it(`${name} says nothing where the limit is large enough or unknown`, async () => {
      for (const limit of [enough, unknown]) {
        open(app(limit).ctx);
        await screen.findByRole("textbox");
        await settle();
        expect(screen.queryByRole("note")).toBeNull();
        expect(steps()).toBeNull();
        cleanup();
      }
    });
  }

  it("asks with the warning shown, and says that the limit was why where the answer was cut off", async () => {
    const { ctx, asked } = app(small, '{"pages": [{"title": "Kitchen", "tiles": [{"entity": "light.kit');
    line(ctx);
    await screen.findByRole("note");
    fireEvent.input(screen.getByRole("textbox"), { target: { value: "every room" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const said = await screen.findByRole("alert");
    expect(said.textContent).toMatch(/cut off.*may not answer that long.*Allow longer answers/);
    expect(asked).toHaveLength(1);
    expect(steps()).toBeTruthy();
  });

  const cut = '{"pages": [{"title": "Kitchen", "tiles": [{"entity": "light.kit';
  const asks = async (ctx: AppCtx, open = sheet, button = "Draft it") => {
    open(ctx);
    fireEvent.input(await screen.findByRole("textbox"), { target: { value: "every room" } });
    await settle();
    fireEvent.click(screen.getByRole("button", { name: button }));
  };

  it("asks with the warning shown in Ask AI, too", async () => {
    const { ctx, asked } = app(small, cut);
    await asks(ctx);
    await screen.findByText(/Allow longer answers, then ask again/);
    expect(asked).toHaveLength(1);
    expect(steps()).toBeTruthy();
  });

  it("offers the steps after a cut-off answer under a limit from 16,000 to 30,000, and says once it was raised", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let now: object = { ...enough, limit: 19400 };
    await asks(app(() => now, cut).ctx);
    fireEvent.click(await screen.findByRole("button", { name: "How to set 30,000" }));
    await screen.findByText(/Turn off “Recommended model settings”/);
    now = enough;
    await vi.advanceTimersByTimeAsync(4100);
    expect(screen.queryByText(/Turn off “Recommended model settings”/)).toBeNull();
    const dialog = screen.getByRole("dialog", { name: "Allow longer answers" });
    expect(dialog.textContent).toContain("Done: your AI may give long answers now.");
    expect(dialog.contains(document.activeElement)).toBe(true);  // the link that had the focus is gone
  });

  it("advises to ask for less where the limit is 30,000 already", async () => {
    await asks(app(enough, cut).ctx);
    fireEvent.click(await screen.findByRole("button", { name: "What you can do" }));
    await screen.findByText(/already give answers of 30,000 tokens\. Ask for less/);
    expect(screen.queryByText(/Done:/)).toBeNull();
  });

  it("the steps stand outside the message and the form, and the field gets the focus when their button is gone", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let now: object = small;
    line(app(() => now).ctx);
    await screen.findByRole("note");
    steps()!.focus();
    fireEvent.click(steps()!);
    const dialog = await screen.findByRole("dialog");
    expect(dialog.closest("form, [role=alert], [role=status], [role=note]")).toBeNull();
    now = enough;
    await vi.advanceTimersByTimeAsync(4100);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    await vi.advanceTimersByTimeAsync(50);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("textbox"));
  });

  it("reads the limit in a page opened in the background, and again after a read that failed", async () => {
    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    line(app(small).ctx);
    await screen.findByRole("note");
    hidden.mockRestore();
    cleanup();
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let reads = 0;
    line(app(() => { if (!reads++) throw new Error("starting"); return small; }).ctx);
    await vi.advanceTimersByTimeAsync(100);
    expect(screen.queryByRole("note")).toBeNull();
    await vi.advanceTimersByTimeAsync(4100);
    expect(screen.queryByRole("note")).toBeTruthy();
  });

  it("keeps the warning while Home Assistant is away for longer", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let away = false;
    line(app(() => { if (away) throw new Error("Connection lost"); return small; }).ctx);
    await screen.findByRole("note");
    away = true;
    await vi.advanceTimersByTimeAsync(60_000);
    expect(screen.queryByRole("note")).toBeTruthy();
  });

  it("does not take another agent's larger limit for a raised one", async () => {
    let now: object = small;
    const { ctx } = app(() => now, cut), call = ctx.hass.callWS;
    ctx.hass.callWS = (async (m: any) => (m.type === "conversation/agent/list" ? { agents: [{ id: "conversation.one", name: "One" }, { id: "conversation.two", name: "Two" }] } : call(m))) as typeof call;
    await asks(ctx);
    await screen.findByText(/Allow longer answers, then ask again/);
    now = { ...enough, limit: 20000 };
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "conversation.two" } });
    await settle();
    expect(screen.queryByText(/Done:/)).toBeNull();
    expect(steps()).toBeTruthy();
  });

  it("asks with the warning shown in Change with AI, and names the agent of a cut-off second look", async () => {
    const { ctx } = app(small), draft = vi.fn(), sent: any[] = [];
    let event: any = { failed: "ai_cut_off", with: {} };
    const call = ctx.hass.callWS;
    ctx.hass.callWS = (async (m: any) => (m.type === "lumilang/draft/page" ? { page: { tiles: [] } } : call(m))) as typeof call;
    (ctx.hass as any).connection = { subscribeMessage: async (cb: (e: any) => void, m: any) => { sent.push(m); setTimeout(() => cb(event)); return async () => {}; } };
    render(<Ctx.Provider value={ctx}><ChangeWithAi draft="d0123456789abcdef" board={board} onDraft={draft} onNew={() => {}} onClose={() => {}} /></Ctx.Provider>);
    await screen.findByRole("note");
    const go = async () => { fireEvent.input(screen.getByRole("textbox"), { target: { value: "bigger" } }); await settle(); fireEvent.click(screen.getByRole("button", { name: "Change it" })); await settle(); };
    await go();
    expect(sent).toHaveLength(1);
    expect(screen.getByText(/longer than your AI may give/)).toBeTruthy();
    expect(steps()).toBeTruthy();
    event = { looked: { screen: "d0123456789abcdee", rounds: 1, improved: false, ended: "cut_off" } };
    await go();
    expect(draft.mock.calls[0][2]).toBe("ai_task.one");
  });

  it("stops reading a limit that stays unknown", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let reads = 0;
    line(app(() => { reads++; return unknown; }).ctx);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(reads).toBe(5);
  });

  it("offers the steps where the second look was cut off", async () => {
    render(<Ctx.Provider value={app(small).ctx}><DraftNote said="cut" keep="Keep" undo="Undo" limit="ai_task.one" onKeep={() => {}} onUndo={() => {}} /></Ctx.Provider>);
    fireEvent.click(steps()!);
    await screen.findByText(/Turn off “Recommended model settings”/);
  });

  it("goes by itself once the limit is raised, and says so; a moment without a limit is not that", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let now: object = small;
    const { ctx, told } = app(() => now);
    line(ctx);
    await screen.findByRole("note");
    now = unknown;  // Home Assistant starts the integration again
    await vi.advanceTimersByTimeAsync(4100);
    expect(screen.queryByRole("note")).toBeTruthy();
    now = enough;
    await vi.advanceTimersByTimeAsync(4100);
    expect(screen.queryByRole("note")).toBeNull();
    expect(told).toHaveBeenCalledWith("Done: your AI may give long answers now.");
  });

  it("says an answer stopped in the middle where the limit cannot be read, asks once, and links the German page", async () => {
    const { ctx, asked } = app(unknown, '{"pages": [{"title": "Küche", "tiles": [{"entity": "light.kit', "de");
    sheet(ctx);
    const box = await screen.findByRole("textbox");
    fireEvent.input(box, { target: { value: "lights" } });
    await settle();
    fireEvent.click(screen.getByRole("button", { name: "Entwerfen" }));
    await screen.findByText(/brach mittendrin ab/);
    expect(asked).toHaveLength(1);
    fireEvent.click(steps()!);
    await screen.findByText(/falls es eine Grenze für die Token/);
    expect(screen.getByRole("link", { name: "Mehr dazu" }).getAttribute("href")).toBe("https://lumilang.ai/de/home-assistant/ai/#token-limit");
  });

  it("knows OpenAI's and Home Assistant Cloud's words for a cut-off, and an unfinished answer", () => {
    expect(cutOff("OpenAI response incomplete: max output tokens reached")).toBe(true);
    expect(cutOff("OpenAI response incomplete: content filter triggered")).toBe(false);
    expect(unfinished('{"pages": [{"tiles": ["a"')).toBe(true);
    expect(unfinished('{"pages": [{"title": "a } b"}]}')).toBe(false);
    expect(unfinished("no {brace} here {")).toBe(false);
    expect(unfinished('```json\n{"pages": [{"tiles": []}\n```')).toBe(false);  // finished, only broken
    expect(limitDocs("de-CH")).toContain("/de/");
  });
});
