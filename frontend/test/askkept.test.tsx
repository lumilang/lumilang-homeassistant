/* Going on with a kept screen in the person's own AI (HA-150). */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Panel } from "../src/api/types";
import { App } from "../src/context";
import { AskAi, filePrompt } from "../src/home/AskAi";
import { useScreenEditor } from "../src/home/ScreenEdit";
import { translator } from "../src/i18n";

afterEach(cleanup);

const FILE = "evening.lumi.json";
const PANELS = [{ panel_id: "p1", name: "Hall", file: FILE }] as Panel[];
const reader = (o = {}) => ({ id: "l1", kind: "account", name: "Claude", first_seen: 1, all: true, ...o });

function ctx(assistants: object[], extra: Record<string, unknown> = {}) {
  const status = { address: "https://mcp.example/mcp", signed_in: null, state: "online", assistants };
  const draft = { text: "{}", added: { values: {}, controls: {} }, parts: [], document: null, state: {}, problem: null, base: "b", versions: [] };
  const api: any = { linkStatus: vi.fn(async () => status), editScreen: vi.fn(async () => draft), listScreens: vi.fn(async () => [{ file: FILE, origin: "assistant" }, { file: "hand.lumi.json", origin: "file" }]), previewBundle: vi.fn(async () => { throw new Error("none"); }), ...extra };
  return { api, t: translator("en"), toast: vi.fn(), confirm: vi.fn(async () => true), navigate: vi.fn(), boards: [{ id: "x", name: "x", w: 480, h: 480, dpi: 170, shape: "rect" }], hass: { language: "en", states: {} } } as any;
}

describe("continue with AI", () => {
  it("the prompt names the LumiLang MCP server first, then the design with its id and its panel, in both languages", () => {
    expect(filePrompt(translator("en"), FILE, "Hall")).toBe("Use the LumiLang MCP server to open this LumiLang design by its name. Show it to me first.\nDesign: evening (id evening.lumi.json)\nPanel: Hall\nIf I haven't said what to change, ask me once you have shown it.");
    expect(filePrompt(translator("de"), FILE)).toBe("Nutze den LumiLang-MCP-Server und öffne damit dieses LumiLang-Design über seinen Namen. Zeig es mir zuerst.\nDesign: evening (Kennung evening.lumi.json)\nWenn ich nicht geschrieben habe, was sich ändern soll, frag mich, sobald du es gezeigt hast.");
  });

  it.each([
    ["ready", [reader()], "Your AI is connected", null],
    ["none", [reader({ first_seen: null })], "No AI connected", "Connect AI"], // one that only waits is not connected
    ["access", [reader({ all: false })], "Your AI needs access to your designs", "Give access"],
    ["ended", [reader({ ended: true, expires_at: 5 })], "Access ended", "Extend"], // its time is over: it reads nothing
    ["ready beside an ended one", [reader({ id: "l0", ended: true, expires_at: 5 }), reader()], "Your AI is connected", null],
  ])("says whether an AI is connected: %s", async (_, assistants, says, action) => {
    const c = ctx(assistants), onClose = vi.fn();
    render(<App.Provider value={c}><AskAi file={FILE} panels={PANELS} onClose={onClose} /></App.Provider>);
    expect(await screen.findByText(says)).toBeTruthy();
    expect(screen.getByText(/^Use the LumiLang MCP server/).textContent).toContain("Panel: Hall"); // the prompt is there in every state
    if (!action) return expect(screen.queryByText(/^(Connect AI|Give access)$/)).toBeNull();
    fireEvent.click(screen.getByText(action));
    expect(onClose).toHaveBeenCalled();
    expect(c.navigate).toHaveBeenCalledWith("/ai");
  });

  function Page() {
    const e = useScreenEditor(PANELS);
    return <>{e.sheet}<button onClick={() => e.edit(FILE)}>edit</button><button onClick={() => e.edit("hand.lumi.json")}>edit hand</button><i>{String(e.canAsk(FILE))} {String(e.canAsk("hand.lumi.json"))}</i></>;
  }

  it("the editor says what is changed by hand and leads to the prompt; only for a kept screen, which a new version may replace", async () => {
    render(<App.Provider value={ctx([reader()])}><Page /></App.Provider>);
    expect(await screen.findByText("true false")).toBeTruthy();
    fireEvent.click(screen.getByText("edit"));
    expect(await screen.findByText(/^Here you change texts, remove parts and add devices\./)).toBeTruthy();
    fireEvent.click(screen.getByText("Continue with AI"));
    expect(await screen.findByText(/^Use the LumiLang MCP server/)).toBeTruthy();
    expect(screen.queryByText(/^Here you change texts/)).toBeNull();
    cleanup();
    render(<App.Provider value={ctx([reader()])}><Page /></App.Provider>);
    await screen.findByText("true false");
    fireEvent.click(screen.getByText("edit hand"));
    await waitFor(() => expect(screen.getByRole("dialog")).toBeTruthy());
    expect(screen.queryByText("Continue with AI")).toBeNull();
  });
});
