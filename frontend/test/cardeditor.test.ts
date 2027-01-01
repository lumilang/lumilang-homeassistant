/* @req HA-290 HA-117: the dashboard card's editor sends no request to an AI that may only answer briefly, and advises
 * against a Haiku for drawing. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { defineEditor } from "../../custom_components/lumilang/frontend/card-editor.js";
import * as photos from "../../custom_components/lumilang/frontend/photos.js";
import * as talk from "../../custom_components/lumilang/frontend/talk.js";
import texts from "../../custom_components/lumilang/frontend/text.json";

defineEditor({ printersOf: async () => [], bestRoom: () => null, devicesFor: () => [] }, { offered: null, texts: async () => texts }, { photos, talk });

const settle = async () => { for (let i = 0; i < 8; i++) await vi.advanceTimersByTimeAsync(0); };
async function open(limit: (agent: string) => unknown, language = "en", agents = [{ id: "ai_task.one", name: "One" }]) {
  const sent: any[] = [];
  const el = document.createElement("lumilang-card-editor") as any;
  el.setConfig({ type: "custom:lumilang-card" });
  el.hass = {
    states: {}, locale: { language },
    callWS: async (m: any) => {
      if (m.type === "lumilang/draft/agents") return { agents, preferred: "ai_task.one" };
      if (m.type === "lumilang/draft/limit") { const v = await limit(m.agent); if (!v) throw new Error("starting"); return v; }
      return { designs: [], files: [], screens: [] };
    },
    connection: { subscribeMessage: async (_: unknown, m: any) => { sent.push(m); return async () => {}; } },
  };
  document.body.append(el);
  await settle();
  const root = el.shadowRoot as ShadowRoot, field = () => root.querySelector("textarea")!, go = () => root.querySelector("button.go") as HTMLButtonElement;
  field().value = "The lamps";
  field().dispatchEvent(new Event("input"));
  return { sent, root, field, go };
}

describe("a card asked of an AI", () => {
  afterEach(() => { document.body.innerHTML = ""; vi.useRealTimers(); });

  it("is not sent under a limit that is too small: it says why, keeps the words, and goes once the limit is raised", async () => {
    vi.useFakeTimers();
    let limit: any = { model: "Claude Haiku 5.5", limit: 3000, small: true };
    const { sent, root, field, go } = await open(() => limit);
    expect(root.querySelector("[role=note]")!.textContent).toContain("limited to 3,000 output tokens");
    go().click();
    await settle();
    expect(sent).toHaveLength(0);
    const said = root.querySelector("[role=alert]")!;
    expect(said.textContent).toContain("Nothing was sent: this AI task (Claude Haiku 5.5) may only answer with 3,000 tokens, which is usually not enough. Set 15,000 to 30,000.");
    expect(root.activeElement).toBe(said);
    expect(said.querySelector("a")!.getAttribute("href")).toBe("https://lumilang.ai/home-assistant/ai/#token-limit");
    expect(field().value).toBe("The lamps");
    field().dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", ctrlKey: true }));  // no way round it
    await settle();
    expect(sent).toHaveLength(0);
    limit = { ...limit, limit: 15000, small: false };
    await vi.advanceTimersByTimeAsync(4100);
    expect(root.textContent).toContain("Done: your AI may give long answers now.");
    expect(root.activeElement).toBe(go());
    go().click();
    expect(sent.map((m) => [m.type, m.wish])).toEqual([["lumilang/draft/make", "The lamps"]]);
  });

  it("is held for one AI only: another says nothing of its own limit before that is read", async () => {
    vi.useFakeTimers();
    let read = (_: unknown) => {};
    const other = new Promise((ok) => { read = ok; }), small = { model: "One", limit: 3000, small: true };
    const { sent, root, go } = await open((agent) => (agent === "ai_task.one" ? small : other), "en", [{ id: "ai_task.one", name: "One" }, { id: "ai_task.two", name: "Two" }]);
    go().click();
    await settle();
    expect(root.querySelector("[role=alert]")).not.toBeNull();
    const pick = root.querySelector("select")!;
    pick.value = "ai_task.two";
    pick.dispatchEvent(new Event("change"));
    await vi.advanceTimersByTimeAsync(9000);
    expect(root.querySelector("[role=alert]")).toBeNull();
    expect(root.textContent).not.toContain("Done:");
    read({ model: "Two", limit: 30000, small: false });
    await settle();
    expect(root.textContent).not.toContain("Done:");
    go().click();
    expect(sent).toHaveLength(1);
  });

  it("leaves the cursor in the field when the limit is raised while the person types", async () => {
    vi.useFakeTimers();
    let limit = { model: "One", limit: 3000, small: true };
    const { root, field, go } = await open(() => limit);
    go().click();
    await settle();
    field().focus();
    field().setSelectionRange(4, 4);
    limit = { model: "One", limit: 30000, small: false };
    await vi.advanceTimersByTimeAsync(4100);
    expect(root.textContent).toContain("Done: your AI may give long answers now.");
    expect([root.activeElement === field(), field().selectionStart]).toEqual([true, 4]);
  });

  it("is sent where the limit is unknown or cannot be read", async () => {
    vi.useFakeTimers();
    for (const limit of [{ model: null, limit: null, small: false }, null]) {
      const { sent, go } = await open(() => limit);
      go().click();
      expect(sent).toHaveLength(1);
      document.body.innerHTML = "";
    }
  });

  it("advises against a Haiku, with our page on models, and says nothing of another model", async () => {
    vi.useFakeTimers();
    const { sent, root, go } = await open(() => ({ model: "claude-haiku-5-5", limit: 30000, small: false }), "de");
    expect(root.textContent).toContain("Für gezeichnete Karten empfehlen wir Haiku nicht. Nimm besser Sonnet oder Opus.");
    expect([...root.querySelectorAll("a")].map((a) => a.getAttribute("href"))).toContain("https://lumilang.ai/de/home-assistant/ai/");
    go().click();
    expect(sent).toHaveLength(1);
    document.body.innerHTML = "";
    expect((await open(() => ({ model: "claude-sonnet-5-6", limit: 30000, small: false }))).root.textContent).not.toContain("Haiku");
  });
});
