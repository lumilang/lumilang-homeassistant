/* The card that hands a design to the person's own AI is a sheet the design editor's AI line opens, and the old dialog
 * "Connect an assistant" is gone (HA-176). */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import type { Api, AssistEntry, Design, LinkStatus } from "../src/api/types";
import { forgetShots } from "../src/setup/Snapshots";
import { fakeHass, nativeApi } from "./fixtures";

const link: LinkStatus = {
  address: "https://mcp.example/mcp", signed_in: { entry_id: "e", name: "Ada", state: "signed_in" }, state: "online",
  assistants: [{ id: "l1", kind: "account", name: "Claude", expires_at: null, first_seen: 1, last_used: 1, shares: 4, carried: false, others: 0, ops: 2, missed: 0, pad_gone: false, all: true }],
};

const kitchen: Design = {
  id: "k1", name: "Kitchen", board: "dlc35010r", area_id: "kitchen", rev: 1,
  pages: [{ title: "Kitchen", tiles: [{ entity: "light.kitchen_ceiling" }, { entity: "switch.coffee" }] }], panels: [],
};

function Harness({ api, hass, start }: { api: Api; hass: any; start: string }) {
  const [path, setPath] = useState(start);
  return <DisplaysApp hass={hass} api={api} narrow={false} path={path} navigate={(p) => setPath(p)} />;
}

describe("the editor hands the design to the person's own AI", () => {
  beforeEach(() => {
    forgetShots();
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
    vi.stubGlobal("IntersectionObserver", class { observe() {} unobserve() {} disconnect() {} });
  });
  afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

  it("opens the card with the prompt in a sheet from the AI line, and its menu entry opens it again; the old dialog is gone", async () => {
    const api = nativeApi({ designs: [kitchen] });
    const listeners = new Set<(e: AssistEntry[], d: number) => void>(); // the app's arrival note and the card both listen
    const pushVersions = (e: AssistEntry[]) => act(() => listeners.forEach((cb) => cb(e, 0)));
    api.linkStatus = async () => link;
    api.subscribeLink = async (cb) => { cb(link); return () => {}; };
    api.subscribeAssist = async (cb) => { listeners.add(cb); cb([], 0); return () => listeners.delete(cb); };
    api.assistGet = async () => ({ renderings: [{ board: "480x320", png: "AAAA" }] } as any);
    const design = (await api.listDesigns())[0];
    render(<Harness api={api} hass={fakeHass()} start={`/design/${design.id}`} />);
    // The card is not on the editor's page: it opens as a sheet from the AI line, and the glass keeps its room.
    expect(screen.queryByRole("region", { name: "Edit with your own AI" })).toBeNull();
    fireEvent.click(await screen.findByRole("button", { name: "Your own AI (MCP)" }));
    const card = await screen.findByRole("region", { name: "Edit with your own AI" });
    expect(document.querySelector(".handoff-slot")).toBeNull();
    await waitFor(() => expect(card.querySelector("#df-handoff-prompt")!.textContent).toBe(`Use the LumiLang MCP server to open this LumiLang design by its name. Show it to me first.\nDesign: ${design.name} (id ${design.id})\nIf I haven't said what to change, ask me once you have shown it.`));
    expect(within(card).getByText("Your AI is connected. Send it this prompt:")).toBeTruthy();
    // A version of this design arrives while the editor is open: it shows on the card, with no reload.
    const entryOf = (id: string): AssistEntry => ({ id, time: "2026-12-29T10:00:00+00:00", link: "l1", board: "480x320", errors: 0, warnings: 0, touch_errors: null, findings: [], pictures: 1, caught_up: false, screen: { name: design.name, kind: "design", id: design.id, rev: design.rev } });
    await pushVersions([entryOf("v1")]);
    expect(await within(card).findByText(/^Version 1 from your AI/)).toBeTruthy();
    // The global note "Your assistant drew a new version" is not shown for the design that is open ...
    expect(screen.queryByText("Your assistant drew a new version.")).toBeNull();
    // ... and is for a version of another design.
    await pushVersions([{ ...entryOf("v2"), screen: { name: "Other", kind: "design", id: "k9", rev: 1 } }, entryOf("v1")]);
    expect(await screen.findByText("Your assistant drew a new version.")).toBeTruthy();
    expect(screen.queryByRole("dialog", { name: "Connect an assistant" })).toBeNull();
    fireEvent.click(within(screen.getByRole("dialog")).getAllByRole("button", { name: "Close" })[0]); // the sheet closes; the menu entry opens it again
    await waitFor(() => expect(screen.queryByRole("region", { name: "Edit with your own AI" })).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "More actions" }));
    expect(screen.getByRole("menuitem", { name: "Edit with your own AI" })).toBeTruthy();
  });
});
