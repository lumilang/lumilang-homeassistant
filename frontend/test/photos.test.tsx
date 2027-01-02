/* Photos beside a request, and the conversation (@req HA-320 HA-321): in the line under the design, the "Ask AI" sheet and
 * "Change with AI"; what goes to the AI, who reads it, and that none is left out without a word. */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// The test runner has no canvas: the shrinking itself is proven in a browser (tests/e2e/test_ai_photos.py).
vi.mock("../../custom_components/lumilang/frontend/photos.js", async (original) => ({
  ...(await original<object>()),
  withFiles: async (photos: any[], files: File[]) => {
    const fits = files.filter((f) => f.type.startsWith("image/")), room = 3 - photos.length;
    return { photos: [...photos, ...fits.slice(0, room).map((f) => ({ id: f.name, name: f.name, full: `FULL-${f.name}`, small: `SMALL-${f.name}` }))], problem: fits.length > room ? "many" : fits.length < files.length ? "kind" : null };
  },
}));
import { DisplaysApp } from "../src/App";
import type { Api, Design } from "../src/api/types";
import { App as Ctx, type AppCtx } from "../src/context";
import { AiSheet } from "../src/editor/AiSheet";
import { ChangeWithAi } from "../src/editor/SavedScreens";
import { translator } from "../src/i18n";
import { fakeHass, nativeApi } from "./fixtures";

const kitchen: Design = { id: "k1", name: "Kitchen", board: "dlc35010r", area_id: "kitchen", rev: 1, pages: [{ title: "Kitchen", tiles: [{ entity: "light.kitchen_ceiling" }] }], panels: [] };
const agents = [{ id: "conversation.claude", name: "Claude" }, { id: "conversation.old", name: "Old" }];
type Home = { asked: any[]; talk: { talk: string | null; turns: any[]; dropped: number }; hass: any };

/** A Home Assistant that keeps a conversation as talks.py does, as far as the page sees it. */
function home({ reply, readers = { "conversation.claude": { id: "ai_task.claude", name: "Claude AI Task" }, "conversation.old": null }, refuse = false, turns = [] as any[] }: { reply?: (m: any) => any; readers?: any; refuse?: boolean; turns?: any[] } = {}): Home {
  const h: Home = { asked: [], talk: { talk: turns.length ? "t" : null, turns, dropped: 0 }, hass: null };
  h.hass = fakeHass({
    callWS: async (m: any): Promise<any> => {
      h.asked.push(m);
      if (m.type === "conversation/agent/list") return { agents };
      if (m.type === "lumilang/draft/devices") return { devices: Object.keys(h.hass.states).map((entity) => ({ entity, name: entity })) };
      if (m.type === "lumilang/draft/readers") return readers;
      if (m.type === "lumilang/draft/ask") return reply?.(m) ?? { response: { speech: { plain: { speech: '{"tiles": ["switch.coffee"], "note": "The coffee machine."}' } } }, photos: { seen: "A sketch.", blind: false } };
      if (m.type.startsWith("lumilang/talk/") && refuse) throw { code: "storage", message: "full" };
      if (m.type === "lumilang/talk/get") return JSON.parse(JSON.stringify(h.talk));
      if (m.type === "lumilang/talk/ask") { h.talk.talk = "t"; h.talk.turns.push({ id: `${h.talk.turns.length}`, state: m.back ? "back" : "asked", wish: "", ...m }); return { talk: "t", turn: `${h.talk.turns.length - 1}` }; }
      if (m.type === "lumilang/talk/done") { Object.assign(h.talk.turns[+m.turn], m, m.pages ? { n: +m.turn + 1, kind: "page" } : {}); return { kept: true }; }
      if (m.type === "lumilang/talk/open") return { pages: h.talk.turns[+m.turn].pages };
      if (m.type === "lumilang/talk/clear") { h.talk = { talk: "t", turns: [], dropped: 0 }; return null; }
      throw { code: "unknown_command", message: "Unknown command." };
    },
  });
  return h;
}
function Harness({ api, hass }: { api: Api; hass: any }) {
  const [path, setPath] = useState("/design/k1");
  return <DisplaysApp hass={hass} api={api} narrow={false} path={path} navigate={(p) => setPath(p)} />;
}
const show = async (h: Home, designs = [kitchen]) => { render(<Harness api={nativeApi({ designs })} hass={h.hass} />); return within(await screen.findByRole("search", { name: "Ask the AI" })); };
const file = (name: string, type = "image/jpeg") => new File(["x"], name, { type });
const choose = (line: { getByRole: any }, ...files: File[]) => {
  const input = (line.getByRole("button", { name: "Add photos" }) as HTMLElement).parentElement!.querySelector("input[type=file]") as HTMLInputElement;
  Object.defineProperty(input, "files", { value: files, configurable: true });
  fireEvent.change(input);
};
const write = (text: string) => fireEvent.input(screen.getByLabelText("Tell the AI what to add"), { target: { value: text } });
const sendKey = () => screen.getByRole("button", { name: "Send" }) as HTMLButtonElement;
const of = (h: Home, type: string) => h.asked.filter((m) => m.type === `lumilang/${type}`);

beforeEach(() => {
  localStorage.clear();
  Object.assign(HTMLElement.prototype, { ondrop: null, ondragover: null });  // the runner's page lacks them, and Preact listens by them
  vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("photos for the AI", () => {
  it("go with the request, and what the AI saw and made is in the design and in the conversation", async () => {
    const h = home(), line = await show(h);
    choose(line, file("a.jpg"), file("b.jpg"));
    expect(await screen.findByRole("img", { name: "Photo 2: b.jpg" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Remove photo 1" }));
    expect(await screen.findByText("Claude AI Task looks at the photos and answers.")).toBeTruthy();
    write("like this");
    fireEvent.click(sendKey());
    expect(await screen.findByText(/In the photos it saw: A sketch\./)).toBeTruthy();
    expect(of(h, "draft/ask")[0].photos).toEqual(["FULL-b.jpg"]);
    expect(of(h, "talk/ask")[0]).toMatchObject({ of: "k1", wish: "like this", ai: "Claude", photos: ["SMALL-b.jpg"] });
    await waitFor(() => expect(of(h, "talk/done")[0]).toMatchObject({ state: "made", said: "The coffee machine.", seen: "A sketch." }));
    expect(JSON.stringify(of(h, "talk/done")[0].pages)).toContain("switch.coffee");
    expect(screen.queryByRole("img", { name: /Photo/ })).toBeNull(); // they went with that request and not with the next
  });

  it("are three at most, and what is no picture is said", async () => {
    const line = await show(home());
    choose(line, file("a.jpg"), file("notes.txt", "text/plain"));
    expect(await screen.findByText(/could not be opened as a photo/)).toBeTruthy();
    choose(line, file("b.jpg"), file("c.jpg"), file("d.jpg"));
    expect(await screen.findByText(/Only 3 photos can go with one request/)).toBeTruthy();
    expect(screen.getAllByRole("img", { name: /^Photo/ })).toHaveLength(3);
    expect((screen.getByRole("button", { name: "3 photos can go with one request." }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("are pasted and dropped, and words pasted with a picture stay words", async () => {
    await show(home());
    const field = screen.getByLabelText("Tell the AI what to add");
    fireEvent.paste(field, { clipboardData: { files: [file("word.png", "image/png")], getData: () => "some words" } });
    fireEvent.paste(field, { clipboardData: { files: [file("p.png", "image/png")], getData: () => "" } });
    expect(await screen.findByRole("img", { name: "Photo 1: p.png" })).toBeTruthy();
    fireEvent.drop(field, { dataTransfer: { files: [file("d.png", "image/png")], types: ["Files"] } });
    expect(await screen.findByRole("img", { name: "Photo 2: d.png" })).toBeTruthy();
  });

  it("stop a request to an AI that cannot be given them, which names one that can", async () => {
    const h = home(), line = await show(h);
    write("like this");
    fireEvent.change(await line.findByRole("combobox"), { target: { value: "conversation.old" } });
    choose(line, file("a.jpg"));
    expect((await screen.findByText(/Old cannot be given photos\. Claude can\./)).closest("[role=alert]")).toBeTruthy();
    expect(sendKey().disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Use Claude" }));
    await waitFor(() => expect(sendKey().disabled).toBe(false));
    fireEvent.change(line.getByRole("combobox"), { target: { value: "conversation.old" } });
    fireEvent.click(await screen.findByRole("button", { name: "Remove the photos" }));
    await waitFor(() => expect(sendKey().disabled).toBe(false));
    expect(of(h, "draft/ask")).toHaveLength(0);
  });

  it("say so when the AI answers that it cannot see them, ask it no second time and keep words and photos", async () => {
    const h = home({ reply: () => ({ response: { speech: { plain: { speech: '{"cannot": "photos"}' } } }, photos: { seen: null, blind: true } }) }), line = await show(h);
    choose(line, file("a.jpg"));
    await screen.findByText(/looks at the photos/);
    write("like this");
    fireEvent.click(sendKey());
    expect(await screen.findByText(/it cannot see the photos, so it made nothing/)).toBeTruthy();
    expect(of(h, "draft/ask")).toHaveLength(1);
    expect(screen.getByRole("img", { name: "Photo 1: a.jpg" })).toBeTruthy();
    await waitFor(() => expect(of(h, "talk/done")[0]).toMatchObject({ state: "failed", said: expect.stringContaining("cannot see the photos") }));
  });

  it("say so when a design came without a word about them", async () => {
    const h = home({ reply: () => ({ response: { speech: { plain: { speech: '{"tiles": ["switch.coffee"]}' } } }, photos: { seen: null, blind: false } }) }), line = await show(h);
    choose(line, file("a.jpg"));
    await screen.findByText(/looks at the photos/);
    write("like this");
    fireEvent.click(sendKey());
    expect(await screen.findByText(/did not say what it saw in the photos/)).toBeTruthy();
  });
});

describe("photos in the two windows that ask an AI", () => {
  const board = { id: "b", w: 480, h: 320, dpi: 165, shape: "rect" } as any, t = translator("en");
  const talk = (said: any[]) => ({ talk: null, turns: [], dropped: 0, begin: (...a: any[]) => { said.push(a); return async (...b: any[]) => { said.push(b); }; } }) as any;
  const inApp = (hass: any, el: any) => render(<Ctx.Provider value={{ hass, t, api: {}, toast: () => {} } as unknown as AppCtx}>{el}</Ctx.Provider>);

  it("go along in the sheet, whose design and answer are kept", async () => {
    const h = home(), said: any[] = [], made: any[] = [];
    inApp(h.hass, <AiSheet name="K" board={board} talk={talk(said)} onClose={() => {}} onDraft={(pages, _r, saw) => { made.push(saw); return { ...kitchen, pages }; }} />);
    choose(screen, file("a.jpg"));
    fireEvent.input(screen.getByLabelText("What should it show?"), { target: { value: "like this" } });
    await screen.findByText(/looks at the photos/);
    fireEvent.click(screen.getByRole("button", { name: "Draft it" }));
    await waitFor(() => expect(said).toHaveLength(2));
    expect(of(h, "draft/ask")[0].photos).toEqual(["FULL-a.jpg"]);
    expect(made).toEqual(["In the photos it saw: A sketch."]);
    expect(said[0].slice(0, 2)).toEqual(["like this", "Claude"]);
    expect(said[1]).toMatchObject(["made", { said: "The coffee machine.", seen: "A sketch." }]);
  });

  it("go along with a change of a drawing, and one the AI cannot see is a failed turn", async () => {
    const said: any[] = [], sent: any[] = [], made: any[] = [];
    let events: ((ev: any) => void) | undefined;
    const hass = { language: "en", states: {}, connection: { subscribeMessage: async (cb: any, m: any) => { events = cb; sent.push(m); return async () => {}; } }, callWS: async (m: any) => (m.type === "lumilang/draft/agents" ? { agents: [{ id: "ai_task.one", name: "One" }], preferred: "ai_task.one" } : m.type === "lumilang/draft/readers" ? { "ai_task.one": { id: "ai_task.one", name: "One" } } : m.type === "lumilang/draft/page" ? { page: { title: "New", tiles: [] } } : { model: null, limit: null, small: false }) };
    inApp(hass, <ChangeWithAi draft="d1" board={board} talk={talk(said)} onNew={() => {}} onClose={() => {}} onDraft={(page, told) => { made.push(told); return { ...kitchen, pages: [page] }; }} />);
    await waitFor(() => screen.getByLabelText("What should change?"));
    fireEvent.input(screen.getByLabelText("What should change?"), { target: { value: "in this style" } });
    choose(screen, file("a.jpg"));
    await screen.findByRole("img", { name: "Photo 1: a.jpg" });
    await waitFor(() => expect((screen.getByRole("button", { name: "Change it" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "Change it" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ draft: "d1", photos: ["FULL-a.jpg"] });
    events!({ failed: "ai_blind" });
    expect(await screen.findByText(/it cannot see the photos/)).toBeTruthy();
    expect(said[1]).toMatchObject(["failed", { said: expect.stringContaining("cannot see the photos") }]);
    await waitFor(() => expect((screen.getByRole("button", { name: "Change it" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "Change it" }));
    await waitFor(() => expect(sent).toHaveLength(2));
    events!({ made: { screen: "d2", note: "Darker.", seen: "A dark screen.", mended: true } });
    await waitFor(() => expect(said[3]).toMatchObject(["made", { said: "Darker.", seen: "A dark screen.", pages: [{ title: "New", tiles: [] }] }]));
    expect(made[0]).toContain("In the photos it saw: A dark screen.");
  });
});

describe("the conversation with the AI", () => {
  const pages = (entity: string) => [{ title: "Old", tiles: [{ entity }] }];
  const turns = () => [
    { id: "0", state: "made", wish: "a lamp", ai: "Claude", said: "One lamp.", seen: "A room.", photos: ["AAAA"], n: 1, kind: "page", pages: pages("light.kitchen_ceiling"), at: "2026-12-01T10:00:00+00:00" },
    { id: "1", state: "failed", wish: "a camera", said: "Your AI sent no design." },
    { id: "2", state: "stopped", wish: "a fan" },
    { id: "3", state: "asked", wish: "a blind" },
    { id: "4", state: "made", wish: "a coffee key", n: 2, lost: true },
  ];
  const open = async (h: Home) => { const line = await show(h); fireEvent.click(await line.findByRole("button", { name: "Conversation with your AI" })); return within(await screen.findByRole("dialog", { name: "Conversation with your AI" })); };

  it("has no key before the first request, and shows every turn after it: answers, failures and photos", async () => {
    const line = await show(home());
    expect(line.queryByRole("button", { name: "Conversation with your AI" })).toBeNull();
    cleanup();
    const h = home({ turns: turns() });
    h.talk.dropped = 2;
    const talk = await open(h);
    for (const text of ["a lamp", "One lamp.", "In the photos it saw: A room.", "Your AI sent no design.", "You stopped it before the answer came.", "No answer arrived. The page was probably closed before.", "This version is no longer kept, because the conversation got too long.", "The 2 oldest entries are no longer kept, because the conversation got too long."]) expect(talk.getByText(text)).toBeTruthy();
    expect((talk.getByRole("img", { name: "Photo 1" }) as HTMLImageElement).src).toBe("data:image/jpeg;base64,AAAA");
    expect(talk.getAllByRole("button", { name: /Look at version/ })).toHaveLength(1);
  });

  it("shows an older version and goes back to it as an edit to undo, keeping the later ones", async () => {
    const h = home({ turns: [{ ...turns()[0], pages: pages("switch.coffee") }, { id: "1", state: "made", wish: "more", n: 2, kind: "page", pages: kitchen.pages }] });
    const talk = await open(h);
    fireEvent.click(talk.getByRole("button", { name: "Look at version 2" }));
    expect(await screen.findByText("This is your design now")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Back to the conversation" }));
    fireEvent.click(screen.getByRole("button", { name: "Look at version 1" }));
    fireEvent.click(await screen.findByRole("button", { name: "Go back to this version" }));
    await waitFor(() => expect(of(h, "talk/ask")).toEqual([{ type: "lumilang/talk/ask", of: "k1", back: 1 }]));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect((screen.getByRole("button", { name: "Undo" }) as HTMLButtonElement).disabled).toBe(false);
    expect(h.talk.turns).toHaveLength(3);
  });

  it("is deleted alone, after a question", async () => {
    const h = home({ turns: turns() }), talk = await open(h);
    fireEvent.click(talk.getByRole("button", { name: "Delete conversation" }));
    fireEvent.click(within(await screen.findByRole("dialog", { name: "Delete this conversation?" })).getByRole("button", { name: "Delete conversation" }));
    await waitFor(() => expect(of(h, "talk/clear")).toHaveLength(1));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Conversation with your AI" })).toBeNull());
  });

  it("that cannot be kept says so and does not stop the request", async () => {
    const h = home({ refuse: true });
    await show(h);
    write("the coffee machine");
    await waitFor(() => expect(sendKey().disabled).toBe(false));
    fireEvent.click(sendKey());
    expect(await screen.findByText(/could not be added to the conversation/)).toBeTruthy();
    expect(await screen.findByText("The AI's draft, not saved yet.")).toBeTruthy();
  });
});
