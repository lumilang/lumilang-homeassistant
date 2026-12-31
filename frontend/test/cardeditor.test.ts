/* The dashboard card's editor: what an AI's drawing can open is allowed once, before Home Assistant gets the card. */
import { cleanup, fireEvent, waitFor, within } from "@testing-library/preact";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
// @ts-ignore: plain JavaScript the integration serves as it is
import { defineEditor } from "../../custom_components/lumilang/frontend/card-editor.js";
import text from "../../custom_components/lumilang/frontend/text.json";

const LOCK = { entity: "lock.front", name: "Front door" };
const made = (screen: string, opens: { entity: string; name: string }[] = [], more = {}) => ({ screen, title: screen, note: "", rows: 4, measured: true, uses: [], opens, missing: [], back: false, ...more });
let drafts: Record<string, any> = {};

beforeAll(() => {
  class Card extends HTMLElement {
    static offered = null;
    static texts = async () => text;
    layout = ""; hass: unknown;
    setConfig() {}
    getGridOptions() { return { rows: 4 }; }
    drawnTree = async () => [];
  }
  customElements.define("lumilang-card", Card);
  defineEditor({ devicesFor: () => [], bestRoom: () => null, faultsOf: () => [], rowsOf: () => 4, entitiesOf: () => [] }, Card);
});
afterEach(() => { cleanup(); document.body.replaceChildren(); });

async function editor(config: object, answer?: any) {
  const el: any = document.createElement("lumilang-card-editor"), sent: any[] = [];
  el.addEventListener("config-changed", (e: any) => sent.push(e.detail.config));
  el.setConfig({ type: "custom:lumilang-card", ...config });
  el.hass = {
    locale: { language: "en" }, states: {}, entities: {}, devices: {}, areas: {},
    callWS: async (m: any) => {
      if (m.type === "lumilang/draft/agents") return { agents: [{ id: "ai", name: "AI" }], preferred: "ai" };
      if (m.type === "lumilang/draft/get") return m.back ? drafts.back : drafts[m.draft];
      if (m.type === "lumilang/draft/limit") return {};
      return [];
    },
    connection: { subscribeMessage: vi.fn(async (cb: any) => { setTimeout(() => cb({ made: answer }), 0); return () => {}; }) },
  };
  document.body.append(el);
  const page = within(el.shadowRoot as unknown as HTMLElement);
  const wish = async () => {
    await waitFor(() => expect(el.shadowRoot.querySelector("textarea")).not.toBeNull());
    fireEvent.input(el.shadowRoot.querySelector("textarea"), { target: { value: "the lock" } });
    fireEvent.click(page.getByRole("button", { name: "Make it" }));
  };
  return { el, sent, page, wish };
}
const settle = () => new Promise((r) => setTimeout(r, 30));

// @req HA-294
it("holds a card that can unlock back from Home Assistant until the one click", async () => {
  drafts = { new: made("new", [LOCK]) };
  const { sent, page, wish } = await editor({}, drafts.new);
  await wish();
  const allow = await page.findByRole("button", { name: "Allow all and continue" });
  await settle();
  page.getByText(/^This card can open or unlock: Front door\./);
  expect(sent).toEqual([]);
  fireEvent.click(allow);
  expect(sent.map((c) => c.screen)).toEqual(["new"]);
  await settle();
  expect(page.queryByRole("button", { name: "Allow all and continue" })).toBeNull();
});

it("asks nothing for a lamp, nor for a lock the card had already", async () => {
  drafts = { new: made("new"), old: made("old", [LOCK]) };
  const lamp = await editor({}, drafts.new);
  await lamp.wish();
  await waitFor(() => expect(lamp.sent.map((c) => c.screen)).toEqual(["new"]));
  drafts.new = made("new", [LOCK]);
  const lock = await editor({ screen: "old" }, drafts.new);
  await settle();
  await lock.wish();
  await waitFor(() => expect(lock.sent.map((c) => c.screen)).toEqual(["new"]));
});

it("asks again where a step back brings a lock nobody allowed", async () => {
  drafts = { lamp: made("lamp", [], { back: true }), back: made("locked", [LOCK]) };
  const { sent, page } = await editor({ screen: "lamp" });
  fireEvent.click(await page.findByRole("button", { name: (text as any).en.ed_back }));
  await page.findByRole("button", { name: "Allow all and continue" });
  expect(sent).toEqual([]);
});
