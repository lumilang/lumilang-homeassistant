/* Community Designs' four additions (HA-284, HA-285, HA-286): Make it yours with credit, "On N panels", the link to add a
 * photo, our pick and the starters. */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { sampleStore } from "../src/api/mockStore";
import { translator } from "../src/i18n";
import { App } from "../src/context";
import { Credit, OnPanels } from "../src/store/Credit";
import { StorePage } from "../src/store/StorePage";
import { KITCHEN, mountWith } from "./storeHelpers";

afterEach(cleanup);

const MADE = "https://store.example/d/1-room/made";

function shop() {
  const items = sampleStore();
  Object.assign(items[1].item, { based_on: { title: "Sky", author: "ada", url: "https://store.example/d/2-sky", gone: false }, on_panels: 3, made_url: MADE });
  return items;
}

const card = async (title: string) => (await screen.findAllByRole("group", { name: title }))[0];

describe("Make it yours", () => {
  it("takes two taps: the copy goes to the panel and opens where it is changed", async () => {
    const { api, ctx, entries } = mountWith(<StorePage />, { panels: [KITCHEN], shop: { items: shop() } });
    const made = vi.spyOn(api, "storeMake");
    fireEvent.click(within(await card("Room climate")).getByRole("button", { name: "Make it yours" }));
    const sheet = await screen.findByRole("dialog", { name: "Make “Room climate” yours" });
    const go = within(sheet).getByRole("button", { name: "Make my copy" }) as HTMLButtonElement;
    await waitFor(() => expect(go.disabled).toBe(false));
    fireEvent.click(go);
    await waitFor(() => expect(ctx.navigate).toHaveBeenCalledWith("/ai"));
    expect(made).toHaveBeenCalledWith(expect.objectContaining({ panelId: "p1", name: "Room climate" }));
    expect(ctx.toast).toHaveBeenCalledWith("Your copy is on Kitchen panel.");
    expect(entries[0].source?.copy).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("makes the copy with no panel online", async () => {
    const { api, ctx } = mountWith(<StorePage />, { panels: [{ ...KITCHEN, status: "offline" }], shop: { items: shop() } });
    const made = vi.spyOn(api, "storeMake");
    fireEvent.click(within(await card("Room climate")).getByRole("button", { name: "Make it yours" }));
    const sheet = await screen.findByRole("dialog", { name: "Make “Room climate” yours" });
    expect(await within(sheet).findByText("No panel is online. Your copy is made without one.")).toBeTruthy();
    const go = within(sheet).getByRole("button", { name: "Make my copy" }) as HTMLButtonElement;
    await waitFor(() => expect(go.disabled).toBe(false));
    fireEvent.click(go);
    await waitFor(() => expect(ctx.toast).toHaveBeenCalledWith("Your copy is made. It is on no panel yet."));
    expect(made.mock.calls[0][0].panelId).toBeUndefined();
  });
});

describe("credit and the count", () => {
  it("stand on the card and the sheet", async () => {
    mountWith(<StorePage />, { panels: [KITCHEN], shop: { items: shop() } });
    const c = await card("Room climate");
    expect(within(c).getByRole("link", { name: "Based on ada's design" })).toBeTruthy();
    expect(within(c).getByText("On 3 panels")).toBeTruthy();
    expect(within(await card("Front door")).queryByText(/On \d+ panel/)).toBeNull();
    fireEvent.click(within(c).getByRole("button", { name: "Details: Room climate" }));
    const sheet = await screen.findByRole("dialog", { name: "Room climate" });
    expect(within(sheet).getByText("On 3 panels")).toBeTruthy();
    expect(within(sheet).queryByRole("link", { name: "Add a photo of it on your wall" })).toBeNull();
  });

  it("say what is gone or unnamed, and nothing at 0, in both languages", () => {
    const say = (lang: string) => {
      const { container, unmount } = render(<App.Provider value={{ t: translator(lang) } as any}>
        <Credit of={{ title: null, author: null, url: null, gone: true }} />|<Credit of={{ author: null }} />|<OnPanels n={1} />|<OnPanels n={0} />
      </App.Provider>);
      const text = container.textContent;
      unmount();
      return text;
    };
    expect(say("en")).toBe("Based on a design that is no longer shared|Based on a design by a LumiLang member|On 1 panel|");
    expect(say("de")).toBe("Nach einem Design, das nicht mehr geteilt wird|Nach einem Design eines LumiLang-Mitglieds|Auf 1 Panel|");
  });
});

describe("photos", () => {
  it("are linked after installing, and on the installed design's sheet", async () => {
    mountWith(<StorePage />, { panels: [KITCHEN], shop: { items: shop(), counting: { on: true, said: false } } });
    fireEvent.click(within(await card("Room climate")).getByRole("button", { name: "Details: Room climate" }));
    fireEvent.click(await screen.findByRole("button", { name: "Put on a panel" }));
    const sheet = await screen.findByRole("dialog", { name: "Use “Room climate” on a panel" });
    expect(await within(sheet).findByText(/are counted in 'On N panels'/)).toBeTruthy();
    const go = within(sheet).getByRole("button", { name: "Put on this panel" }) as HTMLButtonElement;
    await waitFor(() => expect(go.disabled).toBe(false));
    fireEvent.click(go);
    const link = await within(sheet).findByRole("link", { name: "Add a photo of it on your wall" });
    expect(link.getAttribute("href")).toBe(MADE);
    expect(link.getAttribute("rel")).toContain("noopener");
    fireEvent.click(within(sheet).getAllByRole("button", { name: "Close" })[0]);
    fireEvent.click(within(await card("Room climate")).getByRole("button", { name: "Details: Room climate" }));
    const details = await screen.findByRole("dialog", { name: "Room climate" });
    expect(within(details).getByRole("link", { name: "Add a photo of it on your wall" })).toBeTruthy();
  });

  it("from others are counted in My shares, with the way there", async () => {
    mountWith(<StorePage />, { shop: { items: shop(), shares: [{ id: "s", title: "Mine", visibility: "unlisted", versions: 1, updated_at: null, share_url: null, submission: null, made_count: 2, made_url: MADE, on_panels: 1, based_on: { title: "Sky", author: "ada", url: null, gone: false } }] } });
    expect((await screen.findByRole("link", { name: "Photos from others: 2" })).getAttribute("href")).toBe(MADE);
  });
});

describe("the pick and the starters", () => {
  const picked = (current: boolean) => {
    const items = shop();
    return { items, picks: { pick: items[1].item.id, current, starters: [items[0].item.id] } };
  };

  it("stand on top, this week's named so, and step aside for a search", async () => {
    mountWith(<StorePage />, { panels: [KITCHEN], shop: picked(true) });
    const week = await screen.findByRole("region", { name: "This week's pick" });
    expect(within(week).getByRole("group", { name: "Room climate" })).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "Starters" })).getByRole("group", { name: "Weather (e-paper)" })).toBeTruthy();
    fireEvent.input(screen.getByRole("searchbox"), { target: { value: "door" } });
    await waitFor(() => expect(screen.queryByRole("region", { name: "Starters" })).toBeNull());
  });

  it("call an older pick ours", async () => {
    mountWith(<StorePage />, { shop: picked(false) });
    expect(await screen.findByRole("region", { name: "Our pick" })).toBeTruthy();
  });

  it("and the switch to be counted show nothing on a store before them", async () => {
    mountWith(<StorePage />, { shop: { items: shop() } });
    await card("Room climate");
    expect(screen.queryByRole("region", { name: "Starters" })).toBeNull();
    expect(screen.queryByRole("checkbox", { name: /Count my panels/ })).toBeNull();
  });

  it("the switch turns counting off", async () => {
    const { api } = mountWith(<StorePage />, { shop: picked(true) });
    const set = vi.spyOn(api, "storeCounting");
    const box = (await screen.findByRole("checkbox", { name: "Count my panels in 'On N panels'. No name, no home." })) as HTMLInputElement;
    expect(box.checked).toBe(true);
    fireEvent.click(box);
    await waitFor(() => expect(set).toHaveBeenCalledWith({ on: false }));
  });
});
