/* @req HA-320 HA-321: in the dashboard card's editor photos go with a request, an AI that cannot be given them is not asked,
 * and the conversation shows every request and leads back to an older version. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { defineEditor } from "../../custom_components/lumilang/frontend/card-editor.js";
import * as real from "../../custom_components/lumilang/frontend/photos.js";
import * as talk from "../../custom_components/lumilang/frontend/talk.js";
import texts from "../../custom_components/lumilang/frontend/text.json";

const photos = { ...real, withFiles: async (had: any[], files: File[]) => ({ photos: [...had, ...files.map((f) => ({ id: f.name, name: f.name, full: `FULL-${f.name}`, small: `SMALL-${f.name}` }))].slice(0, 3), problem: had.length + files.length > 3 ? "many" : null }) };
defineEditor({ printersOf: async () => [], bestRoom: () => null, devicesFor: () => [], rowsOf: () => 4, faultsOf: () => [] }, { offered: null, texts: async () => texts }, { photos, talk });
customElements.define("lumilang-card", class extends HTMLElement { setConfig() {} getGridOptions() { return { rows: 4 }; } async drawnTree() { return []; } });
const settle = async () => { for (let i = 0; i < 20; i++) await new Promise((r) => setTimeout(r, 0)); };
const made = (screen: string, more = {}) => ({ screen, title: "Lamp", note: "A lamp.", rows: 4, measured: true, uses: [], unshared: [], back: false, mended: false, ...more });

async function open({ agents = [{ id: "ai_task.one", name: "One" }], blind = [] as string[], config = {}, turns = [] as any[] } = {}) {
  const asked: any[] = [], sent: any[] = [], answer: ((ev: any) => void)[] = [], changed: any[] = [];
  const el = document.createElement("lumilang-card-editor") as any;
  el.setConfig({ type: "custom:lumilang-card", ...config });
  el.addEventListener("config-changed", (e: any) => changed.push(e.detail.config));
  el.hass = {
    states: {}, locale: { language: "en" },
    callWS: async (m: any) => {
      asked.push(m);
      if (m.type === "lumilang/draft/agents") return { agents, preferred: agents[0].id };
      if (m.type === "lumilang/draft/limit") return { model: null, limit: null, small: false };
      if (m.type === "lumilang/draft/readers") return Object.fromEntries(m.agents.map((a: string) => [a, blind.includes(a) ? null : { id: a, name: a }]));
      if (m.type === "lumilang/draft/get") return made(m.draft);
      if (m.type === "lumilang/talk/get") return { talk: turns.length ? "t" : null, turns: [...turns], dropped: 0 };
      if (m.type === "lumilang/talk/ask") { turns.push({ id: `${turns.length}`, state: m.back ? "back" : "asked", ...m }); return { talk: "t", turn: `${turns.length - 1}` }; }
      if (m.type === "lumilang/talk/done") { Object.assign(turns[+m.turn], m, m.draft ? { n: +m.turn + 1, kind: "drawn" } : {}); return { kept: true }; }
      if (m.type === "lumilang/talk/open") return { draft: "d9", pages: [] };
      return { designs: [], files: [], screens: [] };
    },
    connection: { subscribeMessage: async (cb: any, m: any) => { sent.push(m); answer.push(cb); return async () => {}; } },
  };
  document.body.append(el);
  await settle();
  const root = el.shadowRoot as ShadowRoot, key = (text: string) => [...root.querySelectorAll("button")].find((b) => b.textContent === text)!;
  const say = (text: string) => { const f = root.querySelector("textarea")!; f.value = text; f.dispatchEvent(new Event("input")); };
  const add = async (...names: string[]) => { const f = root.querySelector("input[type=file]") as HTMLInputElement; Object.defineProperty(f, "files", { value: names.map((n) => new File(["x"], n)) }); f.dispatchEvent(new Event("change")); await settle(); };
  return { el, root, key, say, add, asked, sent, answer, changed, turns };
}

describe("photos and the conversation in the card's editor", () => {
  afterEach(() => { document.body.innerHTML = ""; vi.restoreAllMocks(); });

  it("sends the photos left beside the sentence, says what the AI saw, and keeps the turn", async () => {
    const { root, key, say, add, sent, answer, changed, turns } = await open();
    say("like this");
    await add("a.jpg", "b.jpg");
    (root.querySelector("[aria-label='Remove photo 1']") as HTMLElement).click();
    expect(root.querySelector("textarea")!.value).toBe("like this");
    key("Make it").click();
    await settle();
    expect(sent[0].photos).toEqual(["FULL-b.jpg"]);
    answer[0]({ made: made("d1", { seen: "A sketch." }) });
    await settle();
    expect(changed.at(-1).screen).toBe("d1");
    expect(root.textContent).toContain("In the photos it saw: A sketch.");
    expect(turns[0]).toMatchObject({ wish: "like this", ai: "One", photos: ["SMALL-b.jpg"], state: "made", draft: "d1", said: "A lamp." });
    expect(root.querySelector(".photos")).toBeNull();
  });

  it("asks nothing of an AI that cannot be given photos, and names one that can", async () => {
    const { root, key, say, add, sent } = await open({ agents: [{ id: "ai_task.one", name: "One" }, { id: "ai_task.two", name: "Two" }], blind: ["ai_task.one"] });
    say("like this");
    await add("a.jpg");
    expect(root.querySelector("[role=alert]")!.textContent).toContain("One cannot be given photos. Two can.");
    expect(key("Make it").disabled).toBe(true);
    key("Use Two").click();
    expect(key("Make it").disabled).toBe(false);
    key("Make it").click();
    await settle();
    expect(sent[0]).toMatchObject({ agent: "ai_task.two", photos: ["FULL-a.jpg"] });
  });

  it("shows failed requests too, and goes back to an older version with the later one still there", async () => {
    const turns = [{ id: "0", state: "made", wish: "a lamp", said: "A lamp.", n: 1, kind: "drawn" }, { id: "1", state: "failed", wish: "a camera", said: "No card came." }, { id: "2", state: "made", wish: "bigger", said: "Bigger.", n: 2, kind: "drawn" }];
    const { root, key, asked, changed } = await open({ config: { screen: "d2" }, turns });
    key("Conversation with your AI").click();
    for (const text of ["a lamp", "No card came.", "Bigger."]) expect(root.textContent).toContain(text);
    key("Look at version 1").click();
    await settle();
    expect(changed).toEqual([]);  // looked at, not taken
    expect(asked.find((m) => m.type === "lumilang/talk/open")).toMatchObject({ talk: "t", turn: "0", draft: "d2" });
    key("Go back to this version").click();
    await settle();
    expect(changed.at(-1).screen).toBe("d9");
    expect(turns).toHaveLength(4);
    expect(asked.find((m) => m.type === "lumilang/talk/ask")).toMatchObject({ talk: "t", back: 1 });
  });

  it("takes the AI's words off the card with the conversation, and leaves them where that failed", async () => {
    const { el, root, key, say, answer, changed, turns } = await open();
    say("a lamp");
    key("Make it").click();
    await settle();
    answer[0]({ made: made("d1") });
    await settle();
    const card = changed.at(-1), call = el.h.callWS;
    const clear = async (works: boolean) => {
      el.h.callWS = async (m: any) => {
        if (m.type !== "lumilang/talk/clear") return call(m);
        if (!works) throw { code: "unknown_error" };
        turns.length = 0;
        return {};
      };
      key("Conversation with your AI").click();
      key("Delete conversation").click();
      key("Delete conversation").click();
      await settle();
    };
    await clear(false);
    expect(root.textContent).toContain("A lamp.");
    await clear(true);
    expect(root.textContent).not.toContain("A lamp.");
    expect(changed.at(-1)).toEqual(card);
  });
});
