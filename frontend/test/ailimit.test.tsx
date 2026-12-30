/* @req HA-290: the warning before asking where the output limit is known to be too small, the link to the steps, and
 * nothing where the limit is not known to be small. */
import { cleanup, fireEvent, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { App as Ctx, type AppCtx } from "../src/context";
import { limitDocs } from "../src/editor/AiLimit";
import { AiSheet, cutOff, unfinished } from "../src/editor/AiSheet";
import { ChangeWithAi } from "../src/editor/SavedScreens";
import { translator } from "../src/i18n";
import { FALLBACK_BOARDS } from "../src/model/boards";
import { fakeHass } from "./fixtures";

const board = FALLBACK_BOARDS[0];
const small = { model: "Made-up model 1", limit: 3000, small: true };
const enough = { model: "Made-up model 1", limit: 30000, small: false };
const unknown = { model: null, limit: null, small: false };

function app(limit: object, answer = "", lang = "en") {
  const asked: string[] = [];
  const hass = fakeHass({
    language: lang,
    callWS: async (m: any): Promise<any> => {
      if (m.type === "conversation/agent/list") return { agents: [{ id: "conversation.one", name: "One" }] };
      if (m.type === "lumilang/draft/agents") return { agents: [{ id: "ai_task.one", name: "One" }], preferred: "ai_task.one" };
      if (m.type === "lumilang/draft/limit") return limit;
      if (m.type === "lumilang/draft/page") return { faults: [] };
      if (m.type === "lumilang/draft/devices") return { devices: [{ entity: "light.kitchen_ceiling", name: "Ceiling" }] };
      if (m.type === "conversation/process") { asked.push(m.text); return { response: { speech: { plain: { speech: answer } } } }; }
      throw { code: "unknown_command", message: "Unknown command." };
    },
  });
  return { asked, ctx: { t: translator(lang), hass, boards: FALLBACK_BOARDS } as unknown as AppCtx };
}
const sheet = (ctx: AppCtx) => render(<Ctx.Provider value={ctx}><AiSheet name="Kitchen" board={board} onDraft={() => {}} onClose={() => {}} /></Ctx.Provider>);
const change = (ctx: AppCtx) => render(<Ctx.Provider value={ctx}><ChangeWithAi draft="d0123456789abcdef" board={board} onDraft={() => {}} onNew={() => {}} onClose={() => {}} /></Ctx.Provider>);
const link = () => screen.queryByRole("link", { name: /How to raise the limit|So erhöhst du die Grenze/ });
const settle = () => new Promise((r) => setTimeout(r, 30));

describe("the output limit of the person's AI", () => {
  afterEach(cleanup);

  for (const [name, open, what] of [["Ask AI", sheet, "this agent"], ["Change with AI", change, "this AI task"]] as const) {
    it(`${name} warns before asking, with the model, the limit and the steps`, async () => {
      open(app(small).ctx);
      const note = await screen.findByRole("note");
      expect(note.textContent).toContain(`${what} (Made-up model 1) is limited to 3,000 output tokens`);
      expect(link()!.getAttribute("href")).toBe("https://lumilang.ai/home-assistant/ai/#token-limit");
      expect(screen.getByRole("textbox")).toBeTruthy();  // nothing is blocked
    });

    it(`${name} says nothing where the limit is large enough or unknown`, async () => {
      for (const limit of [enough, unknown]) {
        open(app(limit).ctx);
        await screen.findByRole("textbox");
        await settle();
        expect(screen.queryByRole("note")).toBeNull();
        expect(link()).toBeNull();
        cleanup();
      }
    });
  }

  it("says an answer stopped in the middle where the provider said nothing, asks once, and links the German page", async () => {
    const { ctx, asked } = app(unknown, '{"pages": [{"title": "Küche", "tiles": [{"entity": "light.kit', "de");
    sheet(ctx);
    const box = await screen.findByRole("textbox");
    fireEvent.input(box, { target: { value: "lights" } });
    await settle();
    fireEvent.click(screen.getByRole("button", { name: "Entwerfen" }));
    await screen.findByText(/brach mittendrin ab/);
    expect(asked).toHaveLength(1);
    expect(link()!.getAttribute("href")).toBe("https://lumilang.ai/de/home-assistant/ai/#token-limit");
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
