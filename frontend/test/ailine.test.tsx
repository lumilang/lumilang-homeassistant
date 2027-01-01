/* The AI is present in the design editor (@req HA-185): its line under the design, "Add with AI" beside "Add a device"
 * and first on an empty design, a way to get an AI where none is set up, the answer as a draft to keep or undo that never
 * replaces and says what it can open, the Inspector's size said once, cameras found as cameras. */
import { vouchEdit } from "../src/editor/tryControl";
import { known, vouch } from "../src/editor/tryKnown";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import type { Api, Design } from "../src/api/types";
import { customId } from "../src/model/boards";
import { fakeHass, nativeApi } from "./fixtures";

// What the link says when nobody has connected yet: the hand-off card (HA-176) reads it.
const noAssistant = { address: "https://mcp.example/mcp", signed_in: null, state: "online", assistants: [] };

const kitchen: Design = {
  id: "k1", name: "Kitchen", board: "dlc35010r", area_id: "kitchen", rev: 1,
  pages: [{ title: "Kitchen", tiles: [{ entity: "light.kitchen_ceiling" }] }], panels: [],
};
const empty: Design = { id: "e1", name: "Empty", board: "dlc35010r", rev: 1, pages: [{ tiles: [] }], panels: [] };

function Harness({ api, hass, start }: { api: Api; hass: any; start: string }) {
  const [path, setPath] = useState(start);
  return <><DisplaysApp hass={hass} api={api} narrow={false} path={path} navigate={(p) => setPath(p)} /><output data-testid="path">{path}</output></>;
}
/** A Home Assistant with the agents given and every answer the one the test sets. */
function home(agents: { id: string; name: string }[], answer: () => string, asked: any[] = []) {
  const h: any = fakeHass({
    callWS: async (m: any): Promise<any> => {
      asked.push(m);
      if (m.type === "conversation/agent/list") return { agents };
      if (m.type === "lumilang/draft/devices") return { devices: Object.keys(h.states).map((entity) => ({ entity, name: entity })) }; // what the person shares
      if (m.type === "lumilang/draft/ask") return { response: { speech: { plain: { speech: answer() } } } };
      throw { code: "unknown_command", message: "Unknown command." };
    },
  });
  return h;
}
const claude = [{ id: "conversation.claude", name: "Claude" }];
const line = () => screen.getByLabelText("Tell the AI what to add") as HTMLInputElement;
const entities = (api: Api, id: string) => api.getDesign(id).then((d) => d.pages.map((p) => p.tiles.map((t) => t.entity)));

beforeEach(() => {
  localStorage.clear();
  vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("the AI line", () => {
  it("is always under the design, with a send key, in edit mode and not while trying it", async () => {
    render(<Harness api={nativeApi({ designs: [kitchen] })} hass={home(claude, () => "")} start="/design/k1" />);
    expect(await screen.findByRole("search", { name: "Ask the AI" })).toBeTruthy();
    expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(true); // nothing typed
    fireEvent.input(line(), { target: { value: "the blinds" } });
    await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: /Try it/ }));
    // Hidden, not gone: the glass must not move when Try it starts, or a tap lands beside the tile.
    await waitFor(() => expect(screen.queryByRole("search", { name: "Ask the AI" })).toBeNull());
    expect(document.querySelector(".ailine.unseen")).toBeTruthy();
    expect(document.querySelector(".ailine.unseen")!.hasAttribute("inert")).toBe(true); // not reachable by keyboard, pointer or screen reader
    expect(screen.queryByRole("button", { name: "Add page" })).toBeNull();
  });

  it("keeps the note of a new warning back until the draft is kept or undone (HA-13)", async () => {
    const api = nativeApi({ designs: [{ ...kitchen, pages: [{ title: "Kitchen", tiles: [{ entity: "light.gone" }] }] }] });
    render(<Harness api={api} hass={home(claude, () => '{"tiles": ["switch.coffee"]}')} start="/design/k1" />);
    const note = () => document.querySelector(".alert.fresh");
    await waitFor(() => expect(note()).toBeTruthy());
    fireEvent.input(line(), { target: { value: "the coffee machine" } });
    await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText(/The AI's draft, not saved yet/);
    expect(note()).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Keep" }));
    await waitFor(() => expect(note()).toBeTruthy());
  });

  it("says nothing of a warning that went with the draft it came with (HA-13)", async () => {
    const base = nativeApi({ designs: [kitchen] });
    const api = { ...base, compile: async (...a: Parameters<typeof base.compile>) => {
      const c = await base.compile(...a), at = JSON.stringify(a[0].pages).includes("climate.kitchen");
      return at ? { ...c, findings: [{ severity: "warning" as const, code: "camera_limit", index: 0, page: 0, message: "one too many" }] } : c;
    } };
    render(<Harness api={api} hass={home(claude, () => '{"tiles": ["climate.kitchen"]}')} start="/design/k1" />);
    await screen.findByRole("search", { name: "Ask the AI" });
    const draft = async () => {
      fireEvent.input(line(), { target: { value: "the heating" } });
      await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      await screen.findByText(/The AI's draft, not saved yet/);
      await screen.findByRole("button", { name: /1 issue/ }); // the draft brought it
    };
    await draft();
    fireEvent.click(within(document.querySelector<HTMLElement>(".addslot")!).getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(screen.queryByText(/The AI's draft, not saved yet/)).toBeNull());
    await screen.findByRole("button", { name: /No issues/ });
    expect(document.querySelector(".alert.fresh")).toBeNull();
  });

  it("answers as a draft in the design, not saved, to keep or to undo, beside what the page has", async () => {
    const api = nativeApi({ designs: [kitchen] });
    const asked: any[] = [];
    render(<Harness api={api} hass={home(claude, () => '{"tiles": ["switch.coffee"]}', asked)} start="/design/k1" />);
    await screen.findByRole("search", { name: "Ask the AI" });
    fireEvent.input(line(), { target: { value: "the coffee machine" } });
    await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
    expect(asked.some((m) => m.type === "lumilang/draft/ask")).toBe(false); // nothing is sent before asking
    const pageBefore = document.querySelector(".pg-at")?.textContent;
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const status = await screen.findByText(/The AI's draft, not saved yet/);
    expect(await entities(api, "k1")).toEqual([["light.kitchen_ceiling"]]); // not saved
    expect(asked.find((m) => m.type === "lumilang/draft/ask").text).toContain("The page shows these already: light.kitchen_ceiling.");
    expect(line().value).toBe(""); // the line is ready for the next
    // Undo takes it back, and the line stops talking of a draft.
    fireEvent.click(within(status.closest(".alert") as HTMLElement).getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(screen.queryByText(/The AI's draft, not saved yet/)).toBeNull());
    expect(screen.queryByRole("region", { name: "Unsaved changes" })).toBeNull();
    // The editor is back on the page the person was on.
    expect(document.querySelector(".pg-at")?.textContent).toBe(pageBefore);
    expect(screen.queryByText(/drop a device here/i)).toBeNull();
    // Keep saves nothing by itself; Save then keeps the tile beside the first.
    fireEvent.input(line(), { target: { value: "the coffee machine" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    fireEvent.click(within((await screen.findByText(/The AI's draft, not saved yet/)).closest(".alert") as HTMLElement).getByRole("button", { name: "Keep" }));
    await waitFor(() => expect(screen.queryByText(/The AI's draft, not saved yet/)).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(async () => expect(await entities(api, "k1")).toEqual([["light.kitchen_ceiling", "switch.coffee"]]));
  });

  it("makes no page of an answer that only repeats the page: asks once more, then says so (HA-308)", async () => {
    const api = nativeApi({ designs: [kitchen] }), asked: any[] = [];
    render(<Harness api={api} hass={home(claude, () => '{"tiles": ["light.kitchen_ceiling"]}', asked)} start="/design/k1" />);
    await screen.findByRole("search", { name: "Ask the AI" });
    fireEvent.input(line(), { target: { value: "add controls" } });
    await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText(/The AI found nothing new/)).toBeTruthy();
    expect(asked.filter((m) => m.type === "lumilang/draft/ask")).toHaveLength(2);
    expect(line().value).toBe("add controls");
    expect(screen.queryByRole("button", { name: "Keep" })).toBeNull();
  });

  it("shows why the second wish brought nothing, over the first draft that still waits, and keeps the wish", async () => {
    const answers = ['{"tiles": ["switch.coffee"]}', "I cannot do that."];
    render(<Harness api={nativeApi({ designs: [kitchen] })} hass={home(claude, () => answers.shift()!)} start="/design/k1" />);
    await screen.findByRole("search", { name: "Ask the AI" });
    const send = async (text: string) => {
      fireEvent.input(line(), { target: { value: text } });
      await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
    };
    await send("the coffee machine");
    await screen.findByText(/The AI's draft, not saved yet/);
    await send("something nicer");
    const said = await screen.findByRole("alert");
    expect(said.textContent).toContain("Your AI sent no design");
    expect(line().value).toBe("something nicer");
    fireEvent.click(within(said).getByRole("button", { name: "Close" }));
    expect(await screen.findByText(/The AI's draft, not saved yet/)).toBeTruthy();
  });

  it("shows why the second wish brought nothing, over the first draft that still waits, and keeps the wish", async () => {
    const answers = ['{"tiles": ["switch.coffee"]}', "I cannot do that."];
    render(<Harness api={nativeApi({ designs: [kitchen] })} hass={home(claude, () => answers.shift()!)} start="/design/k1" />);
    await screen.findByRole("search", { name: "Ask the AI" });
    const send = async (text: string) => {
      fireEvent.input(line(), { target: { value: text } });
      await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
    };
    await send("the coffee machine");
    await screen.findByText(/The AI's draft, not saved yet/);
    await send("something nicer");
    const said = await screen.findByRole("alert");
    expect(said.textContent).toContain("Your AI sent no design");
    expect(line().value).toBe("something nicer");
    fireEvent.click(within(said).getByRole("button", { name: "Close" }));
    expect(await screen.findByText(/The AI's draft, not saved yet/)).toBeTruthy();
  });

  it.each(["line", "dialog"])("is not covered by the person's yes to control devices, saved or not; what they add by hand is (HA-34): %s", async (from) => {
    const api = nativeApi({ designs: [kitchen] }), h = home(claude, () => '{"tiles": ["switch.coffee"]}');
    h.user = { id: "u1", is_admin: true };
    const before = await api.getDesign("k1");
    localStorage.setItem(`df-try-devices:${h.user.id}`, "on");
    vouch(h, before);
    vouchEdit(h, before, { ...before, pages: [...before.pages, { tiles: [{ entity: "light.own" }] }] });
    expect(known(h, { ...before, pages: [{ tiles: [{ entity: "light.own" }] }] })).toBe(true);
    render(<Harness api={api} hass={h} start="/design/k1" />);
    await screen.findByRole("search", { name: "Ask the AI" });
    if (from === "line") {
      fireEvent.input(line(), { target: { value: "the coffee machine" } });
      await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      fireEvent.click(within((await screen.findByText(/The AI's draft, not saved yet/)).closest(".alert") as HTMLElement).getByRole("button", { name: "Keep" }));
    } else {
      fireEvent.click(await screen.findByRole("button", { name: "Ask AI" }));
      const sheet = await screen.findByRole("dialog", { name: "Ask AI" });
      fireEvent.input(within(sheet).getByLabelText("What should it show?"), { target: { value: "the coffee machine" } });
      await waitFor(() => expect((within(sheet).getByRole("button", { name: "Draft it" }) as HTMLButtonElement).disabled).toBe(false));
      fireEvent.click(within(sheet).getByRole("button", { name: "Draft it" }));
      await waitFor(() => expect(screen.queryByRole("dialog", { name: "Ask AI" })).toBeNull());
    }
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(async () => expect((await entities(api, "k1")).flat()).toContain("switch.coffee"));
    expect(known(h, await api.getDesign("k1"))).toBe(false);
  });

  it("shows why the second wish brought nothing, over the first draft that still waits, and keeps the wish", async () => {
    const answers = ['{"tiles": ["switch.coffee"]}', "I cannot do that."];
    render(<Harness api={nativeApi({ designs: [kitchen] })} hass={home(claude, () => answers.shift()!)} start="/design/k1" />);
    await screen.findByRole("search", { name: "Ask the AI" });
    const send = async (text: string) => {
      fireEvent.input(line(), { target: { value: text } });
      await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
    };
    await send("the coffee machine");
    await screen.findByText(/The AI's draft, not saved yet/);
    await send("something nicer");
    const said = await screen.findByRole("alert");
    expect(said.textContent).toContain("Your AI sent no design");
    expect(line().value).toBe("something nicer");
    fireEvent.click(within(said).getByRole("button", { name: "Close" }));
    expect(await screen.findByText(/The AI's draft, not saved yet/)).toBeTruthy();
  });

  it("sends the design's pages along when the person replaces them, and only then", async () => {
    const asked: any[] = [];
    const answers = [() => '{"tiles": ["switch.coffee"]}'];
    render(<Harness api={nativeApi({ designs: [kitchen] })} hass={home(claude, () => answers[0](), asked)} start="/design/k1" />);
    const ask = async (replace: boolean) => {
      fireEvent.click(await screen.findByRole("button", { name: "Ask AI" }));
      const sheet = await screen.findByRole("dialog", { name: "Ask AI" });
      fireEvent.input(within(sheet).getByLabelText("What should it show?"), { target: { value: "make the lamp bigger" } });
      fireEvent.click(within(sheet).getByRole("radio", { name: replace ? /Replace/ : /Add as new pages/ }));
      await waitFor(() => expect((within(sheet).getByRole("button", { name: "Draft it" }) as HTMLButtonElement).disabled).toBe(false));
      fireEvent.click(within(sheet).getByRole("button", { name: "Draft it" }));
      await waitFor(() => expect(screen.queryByRole("dialog", { name: "Ask AI" })).toBeNull());
      return asked.filter((m) => m.type === "lumilang/draft/ask").at(-1).text as string;
    };
    expect(await ask(false)).not.toContain("The design has these pages now");
    const replacing = await ask(true);
    expect(replacing).toContain("The design has these pages now");
    expect(replacing).toContain("light.kitchen_ceiling");
  });

  it("shows the waiting words and Cancel in the strip of the add keys, the line itself unchanged, and Cancel stops the wait", async () => {
    let release: () => void = () => {};
    const slow = new Promise<void>((r) => { release = r; });
    const h = home(claude, () => '{"tiles": ["switch.coffee"]}');
    const call = h.callWS;
    h.callWS = async (m: any) => { if (m.type === "lumilang/draft/ask") await slow; return call(m); };
    const api = { ...nativeApi({ designs: [kitchen] }), linkStatus: async () => noAssistant } as unknown as Api;
    render(<Harness api={api} hass={h} start="/design/k1" />);
    await screen.findByRole("search", { name: "Ask the AI" });
    const own = screen.getAllByRole("button", { name: "Connect it (MCP)" }).length;   // the line about one's own AI, and its key on a low window
    expect(own).toBeGreaterThan(0);
    const add = await screen.findByTitle("Add a device to this page");
    fireEvent.input(line(), { target: { value: "the coffee machine" } });
    await waitFor(() => expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText(/Asking the assistant… \d+ s/)).toBeTruthy();
    expect(add.parentElement!.getAttribute("aria-hidden")).toBe("true");   // the waiting words stand in the add keys' place
    expect(screen.getAllByRole("button", { name: "Connect it (MCP)" }).length).toBe(own);   // the line keeps its height
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByText(/Asking the assistant/)).toBeNull());
    expect(add.parentElement!.getAttribute("aria-hidden")).toBeNull();
    release();
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByText(/The AI's draft, not saved yet/)).toBeNull();   // the late answer was thrown away
  });

  it("never replaces the person's work, and says beside Keep and Undo which lock its draft can open", async () => {
    const api = nativeApi({ designs: [kitchen] });
    const hass = home(claude, () => '{"pages": [{"tiles": [{"entity": "lock.front_door", "tap": [{"action": "lock.unlock", "target": {"entity_id": "lock.front_door"}}]}]}]}');
    hass.states["lock.front_door"] = { entity_id: "lock.front_door", state: "locked", attributes: { friendly_name: "Front door" } } as any;
    render(<Harness api={api} hass={hass} start="/design/k1" />);
    await screen.findByRole("search", { name: "Ask the AI" });
    fireEvent.input(line(), { target: { value: "the door" } });
    fireEvent.click(await screen.findByRole("button", { name: "Send" }));
    await screen.findByText("Can open or unlock: Front door. Allow this in the design?");
    fireEvent.click(screen.getByRole("button", { name: "Allow all and continue" }));   // @req HA-294
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(async () => expect(await entities(api, "k1")).toEqual([["light.kitchen_ceiling", "lock.front_door"]]));
    const saved = await api.getDesign("k1");
    expect(saved.pages[0].tiles[1].tap).toEqual([{ action: "lock.unlock", target: { entity_id: "lock.front_door" } }]);
  });

  it("stays with no AI set up, says how to get one in one step, and sends nothing", async () => {
    const asked: any[] = [];
    const api = { ...nativeApi({ designs: [kitchen] }), linkStatus: async () => noAssistant } as unknown as Api;
    render(<Harness api={api} hass={home([{ id: "conversation.home_assistant", name: "Home Assistant" }], () => "", asked)} start="/design/k1" />);
    expect(await screen.findByText(/No AI yet: add your provider's integration under Settings → Devices & services/)).toBeTruthy();
    // The way to get one is a link, the same as the sheet's (HA-231), wherever the notice stands.
    expect((screen.getByRole("link", { name: "Add the Anthropic integration" }) as HTMLAnchorElement).getAttribute("href")).toBe("/config/integrations/dashboard/add?domain=anthropic");
    fireEvent.input(line(), { target: { value: "the blinds" } });
    expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(true);
    expect(line().value).toBe("the blinds"); // what was typed is kept
    fireEvent.click(screen.getByRole("button", { name: "Your own AI (MCP)" }));
    // The card that hands the design over opens as a sheet (HA-176); the editor stays where it is.
    await screen.findByRole("region", { name: "Edit with your own AI" });
    expect(screen.getByTestId("path").textContent).toBe("/design/k1");
    expect(asked.some((m) => m.type === "lumilang/draft/ask")).toBe(false);
  });

  it("says that a declined wish gave no design, asks once, and keeps what was typed", async () => {
    render(<Harness api={nativeApi({ designs: [kitchen] })} hass={home(claude, () => "I cannot do that.")} start="/design/k1" />);
    await screen.findByRole("search", { name: "Ask the AI" });
    fireEvent.input(line(), { target: { value: "something odd" } });
    fireEvent.click(await screen.findByRole("button", { name: "Send" }));
    expect(await screen.findByText(/Your AI sent no design/)).toBeTruthy();
    expect(screen.queryByText(/I cannot do that/)).toBeNull();
    expect(screen.queryByText(/did not come back with a design/)).toBeNull();
    expect(line().value).toBe("something odd");
  });
});

describe("Add with AI", () => {
  it("stands beside Add a device and takes the person to the line", async () => {
    render(<Harness api={nativeApi({ designs: [kitchen] })} hass={home(claude, () => "")} start="/design/k1" />);
    const add = await screen.findByRole("button", { name: "Add with AI" });
    const device = screen.getByTitle("Add a device to this page");
    expect(add.parentElement).toBe(device.parentElement);
    expect(device.compareDocumentPosition(add) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy(); // after it
    fireEvent.click(add);
    expect(document.activeElement).toBe(line());
  });

  it("leads on an empty design", async () => {
    render(<Harness api={nativeApi({ designs: [empty] })} hass={home(claude, () => "")} start="/design/e1" />);
    const add = await screen.findByRole("button", { name: "Add with AI" });
    const device = screen.getByTitle("Add a device to this page");
    expect(add.compareDocumentPosition(device) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy(); // before it
    expect(add.className).toContain("first");
  });
});

describe("the editor's other lines in the same picture", () => {
  it("says the glass once: a custom size's name already holds it", async () => {
    const custom: Design = { ...kitchen, id: "c1", board: customId({ w: 480, h: 480, dpi: 169, shape: "rect" }) };
    render(<Harness api={nativeApi({ designs: [custom] })} hass={home(claude, () => "")} start="/design/c1" />);
    const field = (await screen.findByText("Screen size and type")).parentElement!;
    const text = field.querySelector(".grow")!.textContent!;
    expect(text.match(/480 × 480/g)).toHaveLength(1);
  });

  it("lists cameras that belong to no room under Cameras, not under everything else", async () => {
    const hass = home(claude, () => "");
    hass.states["camera.nursery"] = { entity_id: "camera.nursery", state: "idle", attributes: { friendly_name: "Nursery" } } as any;
    hass.states["sensor.loose"] = { entity_id: "sensor.loose", state: "1", attributes: { friendly_name: "Loose" } } as any;
    render(<Harness api={nativeApi({ designs: [kitchen] })} hass={hass} start="/design/k1" />);
    fireEvent.click(await screen.findByRole("button", { name: "All" }));
    const group = await screen.findByText("Cameras");
    expect(group).toBeTruthy();
    expect(within(group.closest("div,section,details") as HTMLElement).queryByText("Loose")).toBeNull();
    expect(screen.getAllByText("Cameras")).toHaveLength(1); // one group, with the camera under it
  });
});

describe("your own assistant stays on offer (MCP)", () => {
  const link = (api: Api) => ({ ...api, linkStatus: async () => noAssistant }) as unknown as Api;

  it("is one quiet line in the sheet and under the line while Home Assistant has an AI, and opens the hand-off card", async () => {
    render(<Harness api={link(nativeApi({ designs: [kitchen] }))} hass={home(claude, () => "")} start="/design/k1" />);
    await screen.findByRole("search", { name: "Ask the AI" });
    fireEvent.click(await screen.findByRole("button", { name: "Ask AI" }));
    const sheet = await screen.findByRole("dialog", { name: "Ask AI" });
    expect(within(sheet).getByText("Prefer your own AI, such as Claude Code or ChatGPT?")).toBeTruthy();
    expect(within(sheet).queryByText(/No assistant of your own is set up/)).toBeNull(); // the wish stays the main path
    expect(within(sheet).getByLabelText("What should it show?")).toBeTruthy();
    fireEvent.click(within(sheet).getByRole("button", { name: "Connect it (MCP)" }));
    await screen.findByRole("region", { name: "Edit with your own AI" });
    expect(screen.queryByRole("dialog", { name: "Connect an assistant" })).toBeNull();
  });

  it("is the line's own offer too, opening the hand-off card", async () => {
    render(<Harness api={link(nativeApi({ designs: [kitchen] }))} hass={home(claude, () => "")} start="/design/k1" />);
    const form = await screen.findByRole("search", { name: "Ask the AI" });
    // Two keys to the same place, one shown at a time by the window's height: the line below, and one by the star where it is low.
    const keys = within(form).getAllByRole("button", { name: "Connect it (MCP)" });
    expect(keys).toHaveLength(2);
    expect(keys.some((k) => k.classList.contains("own-mini"))).toBe(true);
    fireEvent.click(keys[1]);
    await screen.findByRole("region", { name: "Edit with your own AI" });
    expect(screen.getByTestId("path").textContent).toBe("/design/k1");
  });

  it("is there with no AI set up as before: the notice and its key, once", async () => {
    render(<Harness api={link(nativeApi({ designs: [kitchen] }))} hass={home([], () => "")} start="/design/k1" />);
    const form = await screen.findByRole("search", { name: "Ask the AI" });
    expect(await within(form).findByText(/No AI yet: add your provider's integration under Settings → Devices & services/)).toBeTruthy();
    expect(within(form).queryByText("Prefer your own AI, such as Claude Code or ChatGPT?")).toBeNull(); // not twice
    fireEvent.click(await screen.findByRole("button", { name: "Ask AI" }));
    const sheet = await screen.findByRole("dialog", { name: "Ask AI" });
    expect(await within(sheet).findByText(/Home Assistant has no AI assistant yet/)).toBeTruthy();
    expect(within(form).getByRole("link", { name: "Add the Anthropic integration" }).getAttribute("href")).toBe("/config/integrations/dashboard/add?domain=anthropic");
    expect(within(sheet).getByRole("link", { name: "Add the Anthropic integration" }).getAttribute("href")).toBe("/config/integrations/dashboard/add?domain=anthropic");
    expect(within(sheet).queryByText("Prefer your own AI, such as Claude Code or ChatGPT?")).toBeNull();
  });
});
