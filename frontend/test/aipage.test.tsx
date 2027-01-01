/* A saved AI screen as a page, and a drawing in it changed with AI (@req HA-174). */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import type { Compiled, Design, Page, Tile } from "../src/api/types";
import { App as Ctx, type AppCtx } from "../src/context";
import { ChangeWithAi } from "../src/editor/SavedScreens";
import { Inspector } from "../src/editor/Inspector";
import { translator } from "../src/i18n";
import { FALLBACK_BOARDS, boardById } from "../src/model/boards";
import { changedPage, isDrawnScreen, withScreenPage } from "../src/model/screens";
import { forgetShots } from "../src/setup/Snapshots";
import { known, vouch } from "../src/editor/tryKnown";
import { fakeHass, nativeApi } from "./fixtures";

const measured = vi.hoisted(() => ({ faults: [] as { say: string; texts: string[] }[], of: [] as unknown[] }));
vi.mock("../src/editor/looks", () => ({ STRIP: 40, faultsIn: vi.fn(async (_api: unknown, _board: unknown, page: unknown) => { measured.of.push(page); return measured.faults; }), pictureOf: vi.fn(async (_api: unknown, _board: unknown, _page: unknown, code: string) => `PNG:${code}`) }));

const DRAWN = "d" + "a".repeat(16), NEXT = "d" + "b".repeat(16);
const drawing = (draft: string, more: Partial<Tile> = {}): Tile => ({ tile: "lumilang", node: { type: "col", children: [] }, bindings: {}, actions: {}, made: { draft }, ...more });
const lamp: Tile = { entity: "light.kitchen_ceiling" };

describe("the pages", () => {
  it("knows a saved AI screen by its id", () => {
    expect([DRAWN, "d1", "d0a1b2c3d", "light.a"].map((id) => isDrawnScreen({ id }))).toEqual([true, false, false, false]);
  });

  it("adds the screen after the person's pages, or alone where there was no tile", () => {
    const mine: Page[] = [{ tiles: [lamp] }], drawn: Page = { title: "Sofa", layout: "focus", tiles: [drawing(DRAWN)] };
    const got = withScreenPage(mine, drawn);
    expect(got[0]).toBe(mine[0]);
    expect(got[1]).toBe(drawn);
    expect(withScreenPage([{ tiles: [] }], drawn)).toEqual([drawn]);
  });

  it("changes the tiles of one drawn screen and leaves the page's other tiles and the person's name, size and cell as they are", () => {
    const pages: Page[] = [
      { tiles: [lamp] },
      { tiles: [lamp, drawing(DRAWN, { name: "Dial", size: "2x1", at: [1, 0] }), { entity: "switch.coffee" }, drawing(DRAWN)] },
    ];
    const next: Page = { title: "Bigger", tiles: [drawing(NEXT, { rows: 4 }), { entity: "light.kitchen_counter", made: { draft: NEXT } }] };
    const got = changedPage(pages, DRAWN, next, 1, 1);
    expect(got[0]).toBe(pages[0]);
    expect(got[1].tiles.map((t) => t.entity ?? t.made?.draft)).toEqual(["light.kitchen_ceiling", NEXT, "light.kitchen_counter", "switch.coffee"]);
    expect(got[1].tiles[1]).toMatchObject({ name: "Dial", size: "2x1", at: [1, 0], rows: 4 });
    expect(changedPage(pages, "d" + "c".repeat(16), next, 1, 1)).toBe(pages);
    expect(changedPage(pages, DRAWN, next, 1, 0)).toBe(pages);  // the selection is not a drawing of that screen
  });

  it("changes the page the person selected when the same saved screen was added twice", () => {
    const twice: Page[] = [{ tiles: [lamp] }, { title: "Sofa", tiles: [drawing(DRAWN, { name: "Two" })] }, { title: "Sofa", tiles: [drawing(DRAWN, { name: "Three" })] }];
    const next: Page = { title: "Bigger", tiles: [drawing(NEXT)] };
    const got = changedPage(twice, DRAWN, next, 2, 0);
    expect(got[1]).toBe(twice[1]);  // page 2 stays as it was
    expect(got[2].tiles.map((t) => t.made?.draft)).toEqual([NEXT]);
    expect(got[2].tiles[0].name).toBe("Three");
  });
});

describe("Change with AI", () => {
  afterEach(cleanup);
  const board = boardById(FALLBACK_BOARDS, "dlc35010r");
  const page: Page = { title: "Bigger", tiles: [drawing(NEXT)] };

  function ask(events: any[], callWS?: (m: any) => any) {
    const sent: any[] = [], unsub = vi.fn(async () => {});
    const hass = fakeHass({
      language: "de",
      callWS: async (m: any) => {
        if (callWS) { const r = callWS(m); if (r !== undefined) return r; }
        if (m.type === "lumilang/draft/agents") return { agents: [{ id: "ai_task.one", name: "One" }], preferred: "ai_task.one" };
        if (m.type === "lumilang/draft/page") return { page };
        throw { code: "unknown_command" };
      },
      connection: { subscribeMessage: async (cb: any, msg: any) => { sent.push(msg); queueMicrotask(async () => { for (const e of events) { if (typeof e === "function") await e(); else await cb(e); } }); return unsub; } },
    } as any);
    const onDraft = vi.fn(), onClose = vi.fn(), onNew = vi.fn();
    render(<Ctx.Provider value={{ t: translator("en"), hass, boards: FALLBACK_BOARDS } as unknown as AppCtx}>
      <ChangeWithAi draft={DRAWN} board={board} onDraft={onDraft} onNew={onNew} onClose={onClose} />
    </Ctx.Provider>);
    return { sent, unsub, onDraft, onClose, onNew };
  }
  const wish = async (text: string) => {
    const box = await screen.findByLabelText("What should change?");
    await waitFor(() => expect((screen.getByRole("button", { name: "Change it" }) as HTMLButtonElement).disabled).toBe(true));
    fireEvent.input(box, { target: { value: text } });
    await waitFor(() => expect((screen.getByRole("button", { name: "Change it" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "Change it" }));
  };

  it("sends one wish about that drawing, and hands the answer's page over as a draft", async () => {
    const { sent, unsub, onDraft, onClose } = ask([{ step: "drawing" }, { step: "checking" }, { made: { screen: NEXT } }]);
    await wish("  bigger temperature ");
    await waitFor(() => expect(onDraft).toHaveBeenCalledWith(page, undefined));
    expect(sent).toEqual([{ type: "lumilang/draft/make", wish: "bigger temperature", width: board.w, glass: { w: board.w, h: board.h, dpi: board.dpi, shape: board.shape }, language: "de", agent: "ai_task.one", draft: DRAWN }]);
    expect(onClose).toHaveBeenCalled();
    expect(unsub).toHaveBeenCalled();
  });

  // @req HA-270
  it("measures a drawing on the glass before the person sees it and has what is cut off mended, once", async () => {
    measured.faults = [{ say: "the text [0] is cut off", texts: ["Living room"] }];
    measured.of = [];
    try {
      const { sent, onDraft } = ask([{ made: { screen: NEXT } }]);
      await wish("bigger");
      await waitFor(() => expect(onDraft).toHaveBeenCalledTimes(1));
      expect(sent).toHaveLength(2);
      expect(sent[0]).not.toHaveProperty("faults");
      expect(sent[1]).toMatchObject({ wish: "bigger", draft: NEXT, faults: measured.faults });
      expect(measured.of).toEqual([page]);  // the mended one stands
      cleanup();
      const once = ask([{ made: { screen: NEXT, mended: true } }]);
      await wish("bigger");
      await waitFor(() => expect(once.onDraft).toHaveBeenCalledTimes(1));
      expect(once.sent).toHaveLength(1);
    } finally { measured.faults = []; }
  });

  // @req HA-292
  it("exposes what the drawing lacks only on the click, asks once more, and keeps the first drawing if that fails", async () => {
    const missing = { kinds: ["camera"], matches: [{ entity: "camera.printer", name: "Printer camera", device: "Printer", guards: false, tick: true }], absent: [] };
    const calls: any[] = [];
    let n = 0;
    const { sent, onDraft } = ask({ [Symbol.iterator]: () => (n++ ? [{ failed: "ai_poor" }] : [{ made: { screen: NEXT, missing } }])[Symbol.iterator]() } as any,
      (m) => { if (m.type === "homeassistant/expose_entity") { calls.push(m); return null; } });
    await wish("with the camera");
    const go = await screen.findByRole("button", { name: "Expose and draw" });
    expect(calls).toEqual([]);
    expect(onDraft).not.toHaveBeenCalled();
    fireEvent.click(go);
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(calls.map((m) => m.entity_ids)).toEqual([["camera.printer"]]);
    await waitFor(() => expect(screen.queryByRole("button", { name: "Expose and draw" })).toBeNull());
    fireEvent.click(await screen.findByRole("button", { name: "Use it as it is" }));
    expect(onDraft).toHaveBeenCalledWith(page, undefined);
  });

  it("keeps the drawing where the mending fails", async () => {
    measured.faults = [{ say: "the text [0] is cut off", texts: ["Living room"] }];
    try {
      let n = 0;
      const again = ask({ [Symbol.iterator]: () => (n++ ? [{ failed: "ai_poor" }] : [{ made: { screen: NEXT } }])[Symbol.iterator]() } as any);
      await wish("bigger");
      await waitFor(() => expect(again.onDraft).toHaveBeenCalledTimes(1));
      expect(again.sent).toHaveLength(2);
    } finally { measured.faults = []; }
  });

  it("asks for a look only when the person ticked it, shows the drawing when the assistant has looked, and answers the server's picture request", async () => {
    const later = "d" + "c".repeat(16);
    const called: any[] = [];
    const { sent, onDraft, onClose } = ask(
      [{ step: "drawing" }, { made: { screen: NEXT, looks: true } }, { step: "looking", look: { draft: NEXT, round: 1, code: "QRST", of: 2 } }, { improved: { screen: later, why: "the key reads better", keys: [] } }, { looked: { screen: later, rounds: 1, improved: true } }],
      (m) => { called.push(m); },
    );
    fireEvent.click(await screen.findByLabelText("Let the assistant look at its own picture and correct it"));
    await wish("bigger temperature");
    await waitFor(() => expect(onDraft).toHaveBeenCalledTimes(1));
    expect(sent[0]).toMatchObject({ type: "lumilang/draft/make", look: true });
    expect(called.find((m) => m.type === "lumilang/draft/look")).toEqual({ type: "lumilang/draft/look", draft: NEXT, round: 1, png: "PNG:QRST", findings: [] });
    expect(called.filter((m) => m.type === "lumilang/draft/page").map((m) => m.draft).slice(-1)).toEqual([later]);  // the last drawing is what is handed over
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("says why no look happened, with the drawing, and starts unticked for each wish", async () => {
    const { onDraft } = ask([{ made: { screen: NEXT }, nolook: "no_pictures" }]);
    expect((await screen.findByLabelText("Let the assistant look at its own picture and correct it") as HTMLInputElement).checked).toBe(false);
    await wish("bigger");
    await waitFor(() => expect(onDraft).toHaveBeenCalledTimes(1));
    expect(onDraft.mock.calls[0][1]).toBe("The assistant did not look again: this assistant cannot read pictures.");
  });

  it("says why a look that was asked for ended, each in its own words, and nothing where it went well", async () => {
    const reasons: Record<string, string> = {
      picture: "the picture of the screen did not arrive in time.",
      picture_bad: "the picture of the screen was too large or not the size asked for.",
      failed: "it could not be asked.",
      cut_off: "its answer was longer than it may give.",
      not_json: "The assistant looked, but its answer was not in the form asked for, so the screen is as it was drawn.",
      no_code: "The assistant answered without the four letters under the picture, so it may not have seen it.",
      wrong_code: "The assistant gave other letters than the picture shows, so it probably cannot read pictures.",
      cannot: "The assistant said it cannot look at the picture.",
      refused: "The assistant's changes could not be used (they added or changed what a key does, or made the screen taller), so it is as it was drawn.",
      slow: "The assistant did not finish looking in time.",
    };
    const told = new Set<string>();
    for (const [ended, said] of Object.entries(reasons)) {
      const { onDraft } = ask([{ made: { screen: NEXT, looks: true } }, { step: "looking", look: { draft: NEXT, round: 1, code: "ABCD", of: 2 } }, { looked: { screen: NEXT, rounds: 1, improved: false, ended } }]);
      fireEvent.click(await screen.findByLabelText("Let the assistant look at its own picture and correct it"));
      await wish("bigger");
      await waitFor(() => expect(onDraft).toHaveBeenCalledTimes(1));
      const got = onDraft.mock.calls[0][1] as string;
      expect(got.endsWith(said)).toBe(true);
      told.add(got);
      cleanup();
    }
    expect(told.size).toBe(Object.keys(reasons).length);  // no two reasons share a sentence
    const { onDraft } = ask([{ made: { screen: NEXT, looks: true } }, { looked: { screen: NEXT, rounds: 1, improved: false } }]);
    fireEvent.click(await screen.findByLabelText("Let the assistant look at its own picture and correct it"));
    await wish("bigger");
    await waitFor(() => expect(onDraft).toHaveBeenCalledWith(page, undefined));
  });

  it("names the keys changed and says the second look failed, when the first one changed something", async () => {
    const later = "d" + "c".repeat(16);
    const { onDraft } = ask([{ made: { screen: NEXT, looks: true } }, { step: "looking", look: { draft: NEXT, round: 1, code: "ABCD", of: 2 } }, { improved: { screen: later, why: "better", keys: ["Switch"] } }, { looked: { screen: later, rounds: 2, improved: true, ended: "not_json" } }]);
    fireEvent.click(await screen.findByLabelText("Let the assistant look at its own picture and correct it"));
    await wish("bigger");
    await waitFor(() => expect(onDraft).toHaveBeenCalledTimes(1));
    expect(onDraft.mock.calls[0][1]).toBe("Keys changed: Switch. The assistant's second look did not lead to a change (it could not be finished or its change could not be used), so the screen is as after its first change.");
  });

  it("says that a drawing which still scrolls does, with the drawing", async () => {
    const { onDraft } = ask([{ made: { screen: NEXT, scrolls: 12 } }]);
    await wish("bigger");
    await waitFor(() => expect(onDraft).toHaveBeenCalledTimes(1));
    expect(onDraft.mock.calls[0][1]).toBe("This screen is taller than the glass, so it scrolls.");
  });

  it("hands the drawing over once when Use it as it is is pressed just before the look ends", async () => {
    const { onDraft, onClose } = ask([
      { made: { screen: NEXT, looks: true } },
      { step: "looking", look: { draft: NEXT, round: 1, code: "ABCD", of: 2 } },
      async () => { fireEvent.click(await screen.findByRole("button", { name: "Use it as it is" })); },
      { looked: { screen: NEXT, rounds: 1, improved: false } },
    ]);
    fireEvent.click(await screen.findByLabelText("Let the assistant look at its own picture and correct it"));
    await wish("bigger");
    await waitFor(() => expect(onDraft).toHaveBeenCalledTimes(1));
    await new Promise((r) => setTimeout(r, 50));
    expect(onDraft).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("says that the names and values on the screen go to the AI provider with the picture", async () => {
    ask([]);
    fireEvent.click(await screen.findByLabelText("Let the assistant look at its own picture and correct it"));
    expect(await screen.findByText(/names and values on the screen.*other pages.*AI provider/)).toBeTruthy();
    expect(screen.getByText(/at most four for one wish/)).toBeTruthy();
  });

  it("tells the server the header the design shows, which takes room from the drawing", async () => {
    const { sent } = ask([{ step: "drawing" }]);
    cleanup();
    const hass = fakeHass({ language: "en", callWS: async (m: any) => (m.type === "lumilang/draft/agents" ? { agents: [{ id: "ai_task.one", name: "One" }], preferred: "ai_task.one" } : { page }), connection: { subscribeMessage: async (_cb: any, msg: any) => { sent.push(msg); return async () => {}; } } } as any);
    render(<Ctx.Provider value={{ t: translator("en"), hass, boards: FALLBACK_BOARDS } as unknown as AppCtx}><ChangeWithAi draft={DRAWN} board={board} wears={{ header: "status" }} onDraft={vi.fn()} onNew={vi.fn()} onClose={vi.fn()} /></Ctx.Provider>);
    await wish("bigger");
    await waitFor(() => expect(sent.length).toBeGreaterThan(0));
    expect(sent.at(-1).glass).toEqual({ w: board.w, h: board.h, dpi: board.dpi, shape: board.shape, header: "status" });
  });

  it("sends no look and shows the drawing at once where the person did not tick it", async () => {
    const { sent, onDraft } = ask([{ made: { screen: NEXT } }]);
    await wish("bigger");
    await waitFor(() => expect(onDraft).toHaveBeenCalled());
    expect("look" in sent[0]).toBe(false);
    expect((screen.getByRole("checkbox") as HTMLInputElement).checked).toBe(false);
  });

  it("says what went wrong and changes nothing", async () => {
    const { onDraft } = ask([{ failed: "ai_poor", with: {} }]);
    await wish("bigger");
    expect(await screen.findByText(/faults we could not mend\. Your old one is as it was/)).toBeTruthy();
    expect(onDraft).not.toHaveBeenCalled();
  });

  it("where the drawing's history is gone, says so before a wish is written and offers a new one", async () => {
    const { sent, onDraft, onNew } = ask([], (m) => (m.type === "lumilang/draft/page" ? null : undefined));
    expect(await screen.findByText(/is gone, so the AI has nothing to go on from. Nothing was changed/)).toBeTruthy();
    expect(screen.queryByLabelText("What should change?")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Make a new one with AI" }));
    expect(onNew).toHaveBeenCalled();
    expect(sent).toEqual([]);
    expect(onDraft).not.toHaveBeenCalled();
  });

  it("says the same when the history went while the wish was written", async () => {
    const { onDraft, onNew } = ask([{ failed: "ai_gone", with: {} }]);
    await wish("bigger");
    expect(await screen.findByText(/is gone, so the AI has nothing to go on from/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Make a new one with AI" }));
    expect(onNew).toHaveBeenCalled();
    expect(onDraft).not.toHaveBeenCalled();
  });

  it("says so where no assistant of the person's own is set up, and asks nothing", async () => {
    const { sent } = ask([], (m) => (m.type === "lumilang/draft/agents" ? { agents: [], preferred: "" } : undefined));
    expect(await screen.findByText(/No assistant of your own is set up/)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Change it" }) as HTMLButtonElement).disabled).toBe(true);
    expect(sent).toEqual([]);
  });

  it("is offered on a drawing an AI drew, and on no other", () => {
    const compiled = { pages: 1, findings: [], rows_fit: 3, drawn: { "0": { rows: 1, span: 1 } },
      layout: [{ page: 0, tiles: [{ index: 0, page: 0, page_index: 0, tid: "t0", col: 0, row: 0, span: 1, rows: 1, size: "1x1", shown_size: "1x1" }] }] } as unknown as Compiled;
    const open = (tile: Tile, onChangeAi = vi.fn()) => {
      const design = { id: "d", name: "n", board: "dlc35010r", rev: 1, panels: [], pages: [{ tiles: [tile] }] } as unknown as Design;
      render(<Ctx.Provider value={{ t: translator("en"), hass: fakeHass({ language: "en" }), boards: FALLBACK_BOARDS } as unknown as AppCtx}>
        <Inspector design={design} board={board} compiled={compiled} panels={[]} selected={{ index: 0, tile }} onTile={() => {}} onChangeEntity={() => {}}
          onRemove={() => {}} onChangeAi={onChangeAi} onDesign={() => {}} page={0} onPageLayout={() => {}} onPanels={() => {}} />
      </Ctx.Provider>);
      return onChangeAi;
    };
    const run = open(drawing(DRAWN));
    fireEvent.click(screen.getByRole("button", { name: "Change with AI" }));
    expect(run).toHaveBeenCalled();
    cleanup();
    open(drawing(DRAWN, { made: undefined }));
    expect(screen.queryByRole("button", { name: "Change with AI" })).toBeNull();
  });
});

function Harness({ api, hass, start }: { api: any; hass: any; start: string }) {
  const [path, setPath] = useState(start);
  return <DisplaysApp hass={hass} api={api} narrow={false} path={path} navigate={(p) => setPath(p)} />;
}

describe("a saved AI screen is added to a design in the editor", () => {
  beforeEach(() => {
    forgetShots();
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
    vi.stubGlobal("IntersectionObserver", class { observe() {} unobserve() {} disconnect() {} });
  });
  afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

  it("asks again in Try it for a saved screen and for Change with AI, whoever said yes before (HA-34)", async () => {
    const page = { title: "Sofa lamp", layout: "focus", tiles: [drawing(DRAWN)] }, next = { title: "Bigger", tiles: [drawing(NEXT)] };
    const mine = { id: "dmine", name: "Kitchen", board: "dlc35010r", rev: 1, panels: [], pages: [{ tiles: [lamp] }] };
    const saved = { id: DRAWN, name: "Sofa lamp", board: "dlc35010r", rev: 1, panels: [], pages: [{ tiles: [drawing(DRAWN)] }] };
    const hass = fakeHass({ callWS: async (m: any): Promise<any> => { if (m.type === "lumilang/draft/page" && m.draft === DRAWN) return { page }; if (m.type === "lumilang/draft/page") return { page: next }; if (m.type === "lumilang/draft/agents") return { agents: [{ id: "ai_task.one", name: "One" }], preferred: "ai_task.one" }; throw { code: "unknown_command" }; } });
    const connection = hass.connection as any, subscribe = connection.subscribeMessage?.bind(connection);
    connection.subscribeMessage = async (cb: any, msg: any, ...rest: any[]) => {
      if (msg.type !== "lumilang/draft/make") return subscribe ? subscribe(cb, msg, ...rest) : async () => {};
      queueMicrotask(() => cb({ made: { screen: NEXT } }));
      return async () => {};
    };
    hass.user = { id: "u1", is_admin: true } as any;
    const api = nativeApi({ designs: [mine, saved] as unknown as Design[] });
    localStorage.setItem("df-try-devices:u1", "on");
    vouch(hass, mine as unknown as Design);
    render(<Harness api={api} hass={hass} start="/design/dmine" />);
    fireEvent.click(await screen.findByRole("button", { name: "More actions" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Add a saved AI screen as a page" }));
    fireEvent.click(await within(await screen.findByRole("dialog", { name: "Add a saved AI screen as a page" })).findByRole("button", { name: "Add as a page" }));
    await screen.findAllByText(/is a page of this design now/);
    const now = async () => (await api.listDesigns()).find((d) => d.id === "dmine")!;
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(async () => expect((await now()).pages).toHaveLength(2));
    expect(known(hass, await now())).toBe(false);

    vouch(hass, await now()); // they said yes to it; then an AI changes the drawing
    await waitFor(() => { fireEvent.click(document.querySelector(".glass .tile.hit")!); expect(screen.getByRole("button", { name: "Change with AI" })).toBeTruthy(); });
    fireEvent.click(screen.getByRole("button", { name: "Change with AI" }));
    fireEvent.input(await screen.findByLabelText("What should change?"), { target: { value: "bigger" } });
    await waitFor(() => expect((screen.getByRole("button", { name: "Change it" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "Change it" }));
    fireEvent.click(await screen.findByRole("button", { name: "Keep" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(async () => expect((await now()).pages[1]!.tiles[0]!.made?.draft).toBe(NEXT));
    expect(known(hass, await now())).toBe(false);
  });

  it("lists only saved AI screens, adds one as the last page, and saves it with where it came from", async () => {
    const mine = { id: "dmine", name: "Kitchen", board: "dlc35010r", rev: 1, panels: [], pages: [{ tiles: [lamp] }] };
    const saved = { id: DRAWN, name: "Sofa lamp", board: "dlc35010r", rev: 1, panels: [], pages: [{ tiles: [drawing(DRAWN)] }] };
    const other = { id: "d0a1b2c3d", name: "Not AI", board: "dlc35010r", rev: 1, panels: [], pages: [{ tiles: [lamp] }] };
    const page = { title: "Sofa lamp", layout: "focus", tiles: [drawing(DRAWN)] };
    const hass = fakeHass({ callWS: async (m: any): Promise<any> => { if (m.type === "lumilang/draft/page" && m.draft === DRAWN) return { page }; throw { code: "unknown_command" }; } });
    const api = nativeApi({ designs: [mine, saved, other] as unknown as Design[] });
    render(<Harness api={api} hass={hass} start="/design/dmine" />);
    fireEvent.click(await screen.findByRole("button", { name: "More actions" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Add a saved AI screen as a page" }));
    const sheet = await screen.findByRole("dialog", { name: "Add a saved AI screen as a page" });
    expect(await within(sheet).findByText("Sofa lamp")).toBeTruthy();
    expect(within(sheet).queryByText("Not AI")).toBeNull();
    expect(within(sheet).queryByText("Kitchen")).toBeNull();
    fireEvent.click(within(sheet).getByRole("button", { name: "Add as a page" }));
    expect((await screen.findAllByText(/is a page of this design now/)).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(async () => {
      const got = (await api.listDesigns()).find((d) => d.id === "dmine")!;
      expect(got.pages.map((p) => p.tiles.map((t) => t.entity ?? t.made?.draft))).toEqual([["light.kitchen_ceiling"], [DRAWN]]);
    });
  });
});
