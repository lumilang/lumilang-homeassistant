/* "Ask AI" (@req HA-172, HA-231): offered at the board step, added after the person's pages unless they say replace, and the
 * answer's names, icons and actions kept. */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import type { Api, Page } from "../src/api/types";
import { draftOf, withDraft } from "../src/editor/AiSheet";
import { forgetShots } from "../src/setup/Snapshots";
import { fakeHass, nativeApi } from "./fixtures";

const st = (entity_id: string) => ({ entity_id, state: "on", attributes: {} });
const states = { "light.a": st("light.a"), "lock.door": st("lock.door"), "scene.x": st("scene.x") };
const on = [{ action: "light.turn_on", target: { entity_id: "light.a" } }];

describe("what an answer may set", () => {
  const one = (more: object) => draftOf(JSON.stringify({ tiles: [{ entity: "light.a", ...more }] }), states)![0].tiles[0];

  it("keeps a name, an icon, a tap and a hold", () => {
    expect(one({ name: " Desk ", icon: "mdi:desk-lamp", tap: on, hold: "none" })).toEqual({ entity: "light.a", size: "1x1", name: "Desk", icon: "mdi:desk-lamp", tap: on, hold: "none" });
  });

  it("drops what the design could not keep, and an action that reaches further than its own entity's domain", () => {
    for (const tap of ["open", [{ action: "lock.unlock", target: { entity_id: "light.a" } }], [{ action: "light.turn_on", target: { entity_id: "light.gone" } }],
      [{ action: "light.turn_on", target: { entity_id: "light.a", area_id: "home" } }], [{ action: "light.turn_on", target: { entity_id: "light.a" }, data: { brightness: "{{ 1 }}" } }], []]) {
      expect(one({ tap, icon: "lamp", name: "  " })).toEqual({ entity: "light.a", size: "1x1" });
    }
  });

  it("moves a hold's page with the pages that are left", () => {
    const pages = draftOf(JSON.stringify({ pages: [{ tiles: ["light.gone"] }, { tiles: [{ entity: "light.a", hold: { page: 3 } }, { entity: "scene.x", hold: { page: 1 } }] }, { tiles: ["scene.x"] }] }), states)!;
    expect(pages.map((p) => p.tiles.map((t) => t.hold))).toEqual([[{ page: 2 }, undefined], [undefined]]);
  });
});

describe("an answer never opens the home by itself", () => {
  const cover = (id: string, device_class?: string) => ({ entity_id: id, state: "closed", attributes: device_class ? { device_class } : {} });
  const home = { ...states, "cover.garage": cover("cover.garage", "garage"), "cover.plain": cover("cover.plain"), "cover.blind": cover("cover.blind", "blind"),
    "alarm_control_panel.a": st("alarm_control_panel.a"), "valve.w": st("valve.w"), "script.open": st("script.open") };
  const tile = (entity: string, more: object = {}) => draftOf(JSON.stringify({ tiles: [{ entity, ...more }] }), home)![0].tiles[0];
  const step = (action: string, id: string, data?: object) => [{ action, target: { entity_id: id }, ...(data ? { data } : {}) }];

  it("drops an unlock, a lock's opening, a disarm, a cover's opening and whatever cannot be told", () => {
    for (const [action, id] of [["lock.unlock", "lock.door"], ["lock.open", "lock.door"], ["alarm_control_panel.alarm_disarm", "alarm_control_panel.a"],
      ["cover.open_cover", "cover.garage"], ["cover.toggle", "cover.blind"], ["cover.set_cover_position", "cover.blind"], ["valve.open_valve", "valve.w"], ["script.turn_on", "script.open"]]) {
      const t = tile(id, { tap: step(action, id), hold: step(action, id) });
      expect(JSON.stringify(t)).not.toContain(action);
    }
    expect(tile("light.a", { tap: step("light.turn_on", "light.a", { entity_id: "lock.door" }) }).tap).toBeUndefined();
    expect(tile("cover.blind", { tap: step("cover.close_cover", "cover.blind") }).tap).toEqual(step("cover.close_cover", "cover.blind"));
  });

  it("gives a lock, an alarm, a valve and a garage no tap or hold, whatever the answer says, and a blind its usual ones", () => {
    for (const id of ["lock.door", "alarm_control_panel.a", "valve.w", "cover.garage", "cover.plain"]) {
      expect(tile(id, { tap: "toggle", hold: "more_info" })).toMatchObject({ tap: "none", hold: "none" });
    }
    expect(tile("cover.blind").tap).toBeUndefined();
  });

  it("keeps what the person had on a replace, the usual tap too, and leaves added-to pages alone", () => {
    const mine: Page[] = [{ tiles: [{ entity: "lock.door" }, { entity: "cover.garage", tap: "toggle" }] }];
    const draft = [{ tiles: [tile("lock.door"), tile("cover.garage"), tile("cover.plain")] }];
    expect(withDraft(mine, draft, true, home)[0].tiles.map((t) => [t.tap, t.hold])).toEqual([[undefined, undefined], ["toggle", undefined], ["none", "none"]]);
    const added = withDraft(mine, draft, false, home);
    expect(added[0]).toBe(mine[0]);
    expect(added[1].tiles[0]).toMatchObject({ tap: "none", hold: "none" });
  });
});

describe("where a draft goes", () => {
  const mine: Page[] = [{ title: "Mine", tiles: [{ entity: "light.a", name: "Desk", icon: "mdi:desk", tap: on, hold: { page: 1 } }] }];
  const draft: Page[] = [{ tiles: [{ entity: "light.a", name: "Lamp", hold: { page: 1 } }, { entity: "scene.x" }] }];

  it("is added after the person's pages, which stay as they are", () => {
    const got = withDraft(mine, draft, false);
    expect(got[0]).toBe(mine[0]);
    expect(got[1].tiles[0].hold).toEqual({ page: 2 });
  });

  it("replaces them only when asked, and a device keeps the name, icon and tap the person gave it", () => {
    const got = withDraft(mine, draft, true);
    expect(got).toHaveLength(1);
    expect(got[0].tiles[0]).toEqual({ entity: "light.a", name: "Desk", icon: "mdi:desk", tap: on, hold: { page: 1 } });
    expect(got[0].tiles[1]).toEqual({ entity: "scene.x" });
  });

  it("is the whole design where there was no tile", () => {
    expect(withDraft([{ tiles: [] }], draft, false)).toBe(draft);
  });
});

function Harness({ api, hass }: { api: Api; hass: any }) {
  const [path, setPath] = useState("");
  return <DisplaysApp hass={hass} api={api} narrow={false} path={path} navigate={(p) => setPath(p)} />;
}

describe("Ask AI in the app", () => {
  beforeEach(() => {
    forgetShots();
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
    vi.stubGlobal("IntersectionObserver", class { observe() {} unobserve() {} disconnect() {} });
  });
  afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

  it("is offered at the board step, and adds to a design that has tiles unless told to replace", async () => {
    let answer = "light.kitchen_ceiling";
    const hass = fakeHass({
      callWS: async (m: any): Promise<any> => {
        if (m.type === "conversation/agent/list") return { agents: [{ id: "conversation.claude", name: "Claude" }] };
        if (m.type === "conversation/process") return { response: { speech: { plain: { speech: `{"tiles": ["${answer}"]}` } } } };
        throw { code: "unknown_command", message: "Unknown command." };
      },
    });
    const api = nativeApi();
    render(<Harness api={api} hass={hass} />);
    fireEvent.click(await screen.findByRole("button", { name: /Add a design/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Design with AI" }));
    const draftIt = async () => {
      const sheet = await screen.findByRole("dialog", { name: "Ask AI" });
      fireEvent.input(within(sheet).getByLabelText("What should it show?"), { target: { value: "lights" } });
      await waitFor(() => expect((within(sheet).getByRole("button", { name: "Draft it" }) as HTMLButtonElement).disabled).toBe(false));
      return sheet;
    };
    let sheet = await draftIt();
    // A new design has nothing to keep: nothing to choose.
    expect(within(sheet).queryByRole("radiogroup")).toBeNull();
    fireEvent.click(within(sheet).getByRole("button", { name: "Draft it" }));
    await screen.findByRole("region", { name: "Unsaved changes" });
    answer = "switch.coffee";
    fireEvent.click(screen.getByRole("button", { name: "Ask AI" }));
    sheet = await draftIt();
    expect((within(sheet).getByRole("radio", { name: "Add as new pages" }) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(within(sheet).getByRole("button", { name: "Draft it" }));
    expect((await screen.findAllByText(/pages were added after yours/)).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(async () => expect((await api.listDesigns()).at(-1)!.pages.map((p) => p.tiles.map((t) => t.entity))).toEqual([["light.kitchen_ceiling"], ["switch.coffee"]]));
  });

  it("with no assistant says how to get one as 2026.12 shows it, and opens the page to add Anthropic", async () => {
    const hass = fakeHass({
      callWS: async (m: any): Promise<any> => {
        if (m.type === "conversation/agent/list") return { agents: [{ id: "conversation.home_assistant", name: "Home Assistant" }] };
        throw { code: "unknown_command", message: "Unknown command." };
      },
    });
    render(<Harness api={nativeApi()} hass={hass} />);
    fireEvent.click(await screen.findByRole("button", { name: /Add a design/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Design with AI" }));
    const sheet = await screen.findByRole("dialog", { name: "Ask AI" });
    const said = (await within(sheet).findByRole("status")).textContent ?? "";
    expect(said).toContain("Settings → Devices & services → Add integration");
    expect(said).toContain("API key");
    expect(said).not.toContain("Voice assistants");
    const link = within(sheet).getByRole("link", { name: "Add the Anthropic integration" }) as HTMLAnchorElement;
    expect(link.getAttribute("href")).toBe("/config/integrations/dashboard/add?domain=anthropic");
  });
});
