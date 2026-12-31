/* @req HA-185: every way an answer can be bad, in the line, in Ask AI and in Change with AI: what happened stands at the
 * field, with the way out that fits, the request stays, and no design is handed over. */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App as Ctx, type AppCtx } from "../src/context";
import { AiLine } from "../src/editor/AiLine";
import { AiSheet } from "../src/editor/AiSheet";
import { ChangeWithAi } from "../src/editor/SavedScreens";
import { translator } from "../src/i18n";
import { FALLBACK_BOARDS } from "../src/model/boards";
import { fakeHass } from "./fixtures";

const SETTINGS = "/config/integrations/integration/anthropic#config_entry=abc";
const enough = { model: "M", limit: 30000, small: false, name: "One", settings: SETTINGS };
const unknown = { model: null, limit: null, small: false };
interface Answer { speech?: string; no?: { why?: string; reason?: string }; failed?: string }

function app(limit: object, answer: Answer) {
  const made = vi.fn();
  const hass = fakeHass({
    language: "en",
    callWS: async (m: any): Promise<any> => {
      if (m.type === "conversation/agent/list") return { agents: [{ id: "conversation.one", name: "One" }] };
      if (m.type === "lumilang/draft/agents") return { agents: [{ id: "ai_task.one", name: "One" }], preferred: "ai_task.one" };
      if (m.type === "lumilang/draft/limit") return limit;
      if (m.type === "lumilang/draft/page") return { faults: [] };
      if (m.type === "lumilang/draft/devices") return { devices: [{ entity: "light.kitchen_ceiling", name: "Ceiling" }] };
      if (m.type === "lumilang/draft/ask") return { response: { ...(answer.no ? { response_type: "error", data: { code: "unknown", ...answer.no } } : { speech: { plain: { speech: answer.speech } } }) } };
      throw { code: "unknown_command", message: "Unknown command." };
    },
  }) as any;
  hass.connection = { ...hass.connection, subscribeMessage: async (cb: (e: any) => void) => { setTimeout(() => cb({ failed: answer.failed, with: answer.no ?? {} })); return async () => {}; } };
  return { made, ctx: { t: translator("en"), hass, boards: FALLBACK_BOARDS, toast: vi.fn() } as unknown as AppCtx };
}
const board = FALLBACK_BOARDS[0];
const windows = {
  "the line": { go: "Send", el: (made: () => void) => <AiLine name="K" board={board} filled drafted={false} onDraft={made} onKeep={() => {}} onUndo={() => {}}>{(ai) => <>{ai.aside}{ai.line}</>}</AiLine> },
  "Ask AI": { go: "Draft it", el: (made: () => void) => <AiSheet name="K" board={board} filled present={[]} onDraft={made} onClose={() => {}} /> },
  "Change with AI": { go: "Change it", el: (made: () => void) => <ChangeWithAi draft="d0123456789abcdef" board={board} onDraft={made} onNew={() => {}} onClose={() => {}} /> },
};
type Where = keyof typeof windows;
async function ask(where: Where, limit: object, answer: Answer) {
  const { made, ctx } = app(limit, answer);
  render(<Ctx.Provider value={ctx}>{windows[where].el(made)}</Ctx.Provider>);
  fireEvent.input(await screen.findByRole("textbox"), { target: { value: "every room" } });
  const key = screen.getByRole("button", { name: windows[where].go }) as HTMLButtonElement;
  await waitFor(() => expect(key.disabled).toBe(false));
  fireEvent.click(key);
  const said = await screen.findByRole("alert");
  expect((screen.getByRole("textbox") as HTMLInputElement).value).toBe("every room");
  expect(made).not.toHaveBeenCalled();
  return said;
}
const STEPS = "How to change it";
const NONE = "Your AI sent no design. Ask again, or describe it in more detail.";
const FAULTY = "The design had faults we could not mend. Your old one is as it was.";
const other = '{"pages": [{"tiles": [{"entity": "light.someone_elses"}]}]}';

describe("a bad answer is explained at the field", () => {
  afterEach(() => { cleanup(); vi.restoreAllMocks(); });
  const cases: [string, Answer, Answer, string][] = [
    ["empty", { speech: "" }, { failed: "ai_nothing" }, NONE],
    ["a design without a tile", { speech: '{"pages": [{"tiles": []}]}' }, { failed: "ai_nothing" }, NONE],
    ["words", { speech: "I would rather not." }, { failed: "ai_nothing" }, NONE],
    ["unreadable", { speech: '{"pages": nonsense}' }, { failed: "ai_poor" }, FAULTY],
  ];
  for (const where of Object.keys(windows) as Where[]) {
    for (const [name, spoken, event, sentence] of cases) {
      it(`${where}: ${name}, in plain words, without the steps to longer answers`, async () => {
        const answer = where === "Change with AI" ? event : spoken;
        for (const limit of [enough, unknown]) {
          const said = await ask(where, limit, answer);
          expect(said.textContent).toContain(sentence);
          expect(screen.queryByRole("button", { name: STEPS })).toBeNull();
          cleanup();
        }
      });
    }

    for (const [no, sentence] of [
      [{ why: "credit" }, "Your AI's credit is used up."], [{ why: "key" }, "The key of your AI is not accepted."], [{ why: "busy" }, "Your AI has too many requests just now."],
      [{ why: "limited" }, "too many requests, or its credit is used up"], [{ why: "away" }, "Your AI cannot be reached just now."],
      [{ reason: "blocked by its safety rules" }, "Your AI refused: blocked by its safety rules."], [{}, "Your AI could not be asked."],
    ] as const) it(`${where}: the provider refuses (${JSON.stringify(no)}): why, and the AI's settings`, async () => {
      const said = await ask(where, enough, where === "Change with AI" ? { failed: "ai_failed", no } : { no });
      expect(said.textContent).toContain(sentence);
      await waitFor(() => expect(screen.getByRole("link", { name: "Open the settings" }).getAttribute("href")).toBe(SETTINGS));
    });

    it(`${where}: the sentence stays while the person types and goes when it is closed`, async () => {
      const said = await ask(where, enough, where === "Change with AI" ? { failed: "ai_nothing" } : { speech: "" });
      fireEvent.input(screen.getByRole("textbox"), { target: { value: "every room, please" } });
      expect(screen.queryByRole("alert")).toBeTruthy();
      fireEvent.click(said.querySelector("button.icb")!);
      expect(screen.queryByRole("alert")).toBeNull();
    });
  }

  it("names the devices as the reason only where the answer named others, and never sharing", async () => {
    const said = await ask("Ask AI", enough, { speech: other });
    expect(said.textContent).toContain("The design did not fit your devices. Name the devices you want");
    expect(said.textContent).not.toMatch(/share|Expose/);
  });

  it("Change with AI says that the answer took too long, with what to do", async () => {
    expect((await ask("Change with AI", enough, { failed: "ai_slow" })).textContent).toContain("Your AI did not answer in time. Ask again");
  });
});
