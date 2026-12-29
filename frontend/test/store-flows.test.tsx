/* The store flows the live E2E of 2026-10-13 found broken or missing (research/store-e2e-2026-10): the adopt and update
 * sheets' panel (B6, B5), the update keeping the earlier mapping (B5), "Shown on" for an offline panel (B6), the
 * gate's failed checks (B4), the publish sheet's radios (B7), re-map, remove, My shares, a share link, Home's chip. */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { StoreShare } from "../src/api/types";
import { App } from "../src/context";
import { HomeUpdates } from "../src/store/HomeUpdates";
import { PortRow } from "../src/store/PortRow";
import { PublishSheet } from "../src/store/PublishSheet";
import { StorePage } from "../src/store/StorePage";
import { reachable } from "../src/model/panels";
import { css } from "../src/styles";
import { KITCHEN, mountWith } from "./storeHelpers";

afterEach(cleanup);

const LAB = { ...KITCHEN, panel_id: "disp-a1", name: "Lab board", status: "offline" };
const VIRTUAL = { ...KITCHEN, panel_id: "v1", name: "Virtual panel", status: "online", virtual: true };
const panelSelect = () => within(screen.getByRole("dialog")).getByLabelText("Panel") as HTMLSelectElement;

async function openItem(title: string) {
  fireEvent.click((await screen.findAllByRole("button", { name: `Details: ${title}` }))[0]);
  return screen.findByRole("dialog", { name: title });
}

describe("the adopt sheet's panel", () => {
  it("starts on a panel that is online, not the first in the list", async () => {
    mountWith(<StorePage />, { panels: [LAB, VIRTUAL] });
    await openItem("Room climate");
    fireEvent.click(screen.getByRole("button", { name: "Use on a panel…" }));
    await screen.findByRole("dialog", { name: "Use “Room climate” on a panel" });
    expect(panelSelect().value).toBe("v1");
    expect([...panelSelect().options].map((o) => o.textContent)).toEqual(["Lab board (offline)", "Virtual panel"]);
  });

  it("counts a panel with a repair open as reachable: picked by default, not marked offline", async () => {
    const ATTENTION = { ...VIRTUAL, panel_id: "p-attn", name: "Hall panel", status: "attention" };
    expect(reachable(ATTENTION)).toBe(true);
    expect(reachable({ status: "offline" })).toBe(false);
    mountWith(<StorePage />, { panels: [LAB, ATTENTION] });
    await openItem("Room climate");
    fireEvent.click(screen.getByRole("button", { name: "Use on a panel…" }));
    await screen.findByRole("dialog", { name: "Use “Room climate” on a panel" });
    expect(panelSelect().value).toBe("p-attn");
    expect([...panelSelect().options].map((o) => o.textContent)).toEqual(["Lab board (offline)", "Hall panel"]);
  });

  it("with no panel online, chooses none: the person picks, and Install waits for it", async () => {
    mountWith(<StorePage />, { panels: [LAB] });
    await openItem("Room climate");
    fireEvent.click(screen.getByRole("button", { name: "Use on a panel…" }));
    await screen.findByRole("dialog", { name: "Use “Room climate” on a panel" });
    expect(panelSelect().value).toBe("");
    expect(screen.getByRole("option", { name: "Choose a panel…" })).toBeTruthy();
    await screen.findByText(/°C, the design expects °F/);
    expect((screen.getByRole("button", { name: "Install" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("says at an input without an entity that it stays empty on the panel, and what the preview shows for it (HA-76)", async () => {
    mountWith(<StorePage />, { panels: [VIRTUAL] });
    await openItem("Front door");
    fireEvent.click(screen.getByRole("button", { name: "Use on a panel…" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Use “Front door” on a panel" }));
    expect(await sheet.findByText("Optional: without an entity it stays empty on the panel. The preview shows the sample value disarmed.")).toBeTruthy();
    expect(sheet.queryByText(/shows the demo value/)).toBeNull();
  });

  it("promises no sample a design does not have, and says of a view switch that it works only on the panel (HA-76)", () => {
    const port = { key: "view", direction: "in" as const, domain: "*", required: false, safety: false, candidates: [] };
    mountWith(<><PortRow port={port} value="" onChange={vi.fn()} /><PortRow port={{ ...port, key: "tab", panel_only: true, sample: 2 }} value="" onChange={vi.fn()} /></>);
    expect(within(screen.getByRole("group", { name: "view" })).getByText("Optional: without an entity it stays empty on the panel.")).toBeTruthy();
    expect(within(screen.getByRole("group", { name: "tab" })).getByText("Optional: without an entity this control works only on the panel.")).toBeTruthy();
    expect(screen.queryByText(/sample value/)).toBeNull();
  });

  it("never says an offline panel shows it: sent, shown once it is back", async () => {
    const { api } = mountWith(<StorePage />, { panels: [LAB], shop: { online: false } });
    const install = vi.spyOn(api, "storeInstall");
    await openItem("Room climate");
    fireEvent.click(screen.getByRole("button", { name: "Use on a panel…" }));
    await screen.findByRole("dialog", { name: "Use “Room climate” on a panel" });
    fireEvent.change(panelSelect(), { target: { value: "disp-a1" } });
    await waitFor(() => expect((screen.getByRole("button", { name: "Install" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "Install" }));
    expect(await screen.findByText(/Lab board is offline: it shows it once it is back/)).toBeTruthy();
    expect(within(screen.getByRole("dialog")).queryByText(/^Shown on/)).toBeNull();
    expect(install).toHaveBeenCalledWith(expect.objectContaining({ panelId: "disp-a1" }));
  });
});

describe("the update sheet", () => {
  it("keeps the earlier mapping and panel, and asks only the new port", async () => {
    const { api } = mountWith(<StorePage />, { panels: [LAB, VIRTUAL, KITCHEN] });
    const install = vi.spyOn(api, "storeInstall");
    fireEvent.click(await screen.findByRole("button", { name: "Update available: 1.2.0" }));
    const dlg = await screen.findByRole("dialog", { name: "Update “Weather (e-paper)” to 1.2.0" });
    expect(panelSelect().value).toBe("p1");
    expect(within(dlg).getByRole("option", { name: "Kitchen panel (shows it now)" })).toBeTruthy();
    const earlier = await within(dlg).findByText("Your earlier choices (2 ports)");
    const folded = earlier.closest("details")!;
    expect((within(folded).getByRole("combobox", { name: "Weather forecast" }) as HTMLSelectElement).value).toBe("weather.home");
    expect((within(folded).getByRole("combobox", { name: "Outdoor temperature" }) as HTMLSelectElement).value).toBe("sensor.outdoor_temperature");
    const asked = [...dlg.querySelectorAll(".port-row")].filter((r) => !r.closest("details")).map((r) => r.getAttribute("data-port"));
    expect(asked).toEqual(["humidity"]);
    expect(within(dlg).getByText("New")).toBeTruthy();
    await waitFor(() => expect((screen.getByRole("button", { name: "Apply update" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "Apply update" }));
    await waitFor(() => expect(install).toHaveBeenCalledWith(expect.objectContaining({
      panelId: "p1", name: "weather-e-paper", mapping: expect.objectContaining({ weather: "weather.home", outdoor_temp: "sensor.outdoor_temperature" }) })));
  });
});

describe("an installed design", () => {
  it("is re-mapped from its item sheet, starting from the mapping it has", async () => {
    const { api } = mountWith(<StorePage />);
    const remap = vi.spyOn(api, "storeRemap");
    const sheet = await openItem("Weather (e-paper)");
    fireEvent.click(within(sheet).getByRole("button", { name: "Re-map entities…" }));
    const dlg = await screen.findByRole("dialog", { name: "Re-map “Weather (e-paper)”" });
    expect(within(dlg).queryByLabelText("Panel")).toBeNull();
    expect((await within(dlg).findByRole("combobox", { name: "Weather forecast" }) as HTMLSelectElement).value).toBe("weather.home");
    await waitFor(() => expect((screen.getByRole("button", { name: "Save mapping" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "Save mapping" }));
    await waitFor(() => expect(remap).toHaveBeenCalledWith({ file: "weather-e-paper.lumi.json", mapping: { weather: "weather.home", outdoor_temp: "sensor.outdoor_temperature" } }));
    expect(await screen.findByText(/Mapping saved: every panel showing weather-e-paper.lumi.json follows it/)).toBeTruthy();
  });

  it("is removed from its item sheet after asking, and says where its panels went", async () => {
    const { api, ctx } = mountWith(<StorePage />);
    const remove = vi.spyOn(api, "storeRemove");
    const sheet = await openItem("Weather (e-paper)");
    fireEvent.click(within(sheet).getByRole("button", { name: "Remove…" }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith("weather-e-paper.lumi.json"));
    expect(ctx.confirm).toHaveBeenCalledWith(expect.objectContaining({ title: "Remove “Weather (e-paper)”?", danger: true }));
    await waitFor(() => expect(ctx.toast).toHaveBeenCalledWith("Removed weather-e-paper.lumi.json. 1 panel went back to its room screen."));
    await waitFor(() => expect(within(sheet).queryByRole("button", { name: "Remove…" })).toBeNull());
  });
});

describe("On your panels", () => {
  it("lists every installed store design with its panels, and re-maps or removes one without a Store card", async () => {
    const { api, ctx } = mountWith(<StorePage />);
    const remove = vi.spyOn(api, "storeRemove");
    const region = await screen.findByRole("region", { name: "On your panels" });
    const row = await within(region).findByText("weather-e-paper.lumi.json");
    await waitFor(() => expect(row.closest("li")!.textContent).toContain("Shown on Kitchen panel"));
    fireEvent.click(within(region).getByRole("button", { name: "Re-map entities…" }));
    const re = await screen.findByRole("dialog", { name: "Re-map “weather-e-paper”" });
    fireEvent.click(within(re).getAllByRole("button", { name: "Close" }).at(-1)!);
    fireEvent.click(within(region).getByRole("button", { name: "Remove…" }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith("weather-e-paper.lumi.json"));
    await waitFor(() => expect(ctx.toast).toHaveBeenCalledWith("Removed weather-e-paper.lumi.json. 1 panel went back to its room screen."));
    await waitFor(() => expect(screen.queryByRole("region", { name: "On your panels" })).toBeNull());
  });
});

describe("My shares and share links", () => {
  const share = (): StoreShare => ({ id: "20000000-0000-4000-8000-000000000001", title: "Living room climate", visibility: "unlisted", versions: 2, updated_at: null,
    share_url: "https://store.example/v1/s/Q2xhdWRlU2hhcmVUb2tlbjAx", submission: { id: "s1", target: "public", approve_url: "https://store.example/store/submissions/s1", expires_at: null } });

  it("lists each share with its link to copy, a waiting approval, and makes one private", async () => {
    const { api } = mountWith(<StorePage />, { shop: { shares: [share()] } });
    const unlist = vi.spyOn(api, "storeUnlist");
    const mine = await screen.findByRole("region", { name: "My shares" });
    expect((await within(mine).findByLabelText("Share link") as HTMLInputElement).value).toBe("https://store.example/v1/s/Q2xhdWRlU2hhcmVUb2tlbjAx");
    expect(within(mine).getByRole("button", { name: "Copy link" })).toBeTruthy();
    expect(within(mine).getByText("Waiting for your approval: Public")).toBeTruthy();
    expect(within(mine).getByRole("link", { name: "Approve on the store website" }).getAttribute("href")).toBe("https://store.example/store/submissions/s1");
    fireEvent.click(within(mine).getByRole("button", { name: "Make private" }));
    await waitFor(() => expect(unlist).toHaveBeenCalledWith(share().id));
    await waitFor(() => expect(within(mine).getByText("Private")).toBeTruthy());
    expect(within(mine).queryByLabelText("Share link")).toBeNull();
  });

  it("says an account is needed instead of an empty list", async () => {
    mountWith(<StorePage />, { account: false });
    expect(await screen.findByText("Link your account to see what you shared.")).toBeTruthy();
  });

  it("opens a share link into the adopt sheet, and names a link that is none", async () => {
    mountWith(<StorePage />, { shop: { share: { Q2xhdWRlU2hhcmVUb2tlbjAx: "10000000-0000-4000-8000-000000000002" } } });
    fireEvent.click(await screen.findByRole("button", { name: "Open a share link…" }));
    const field = await screen.findByLabelText("Share link");
    fireEvent.input(field, { target: { value: "hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(await screen.findByText("Something went wrong: that is not a share link")).toBeTruthy();
    fireEvent.input(field, { target: { value: "https://store.example/v1/s/Q2xhdWRlU2hhcmVUb2tlbjAx" } });
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    // The link opens the item sheet (details, ports, version); Use on a panel goes on to the adopt sheet.
    const sheet = await screen.findByRole("dialog", { name: "Room climate" });
    expect(within(sheet).getByText("Ports")).toBeTruthy();
    expect(sheet.querySelectorAll("[data-port]").length).toBeGreaterThan(0);
    expect(within(sheet).getByText("Versions")).toBeTruthy();
    fireEvent.click(within(sheet).getByRole("button", { name: "Use on a panel…" }));
    expect(await screen.findByRole("dialog", { name: "Use “Room climate” on a panel" })).toBeTruthy();
  });

  it("rates a design from a share link only once it is installed", async () => {
    const id = "10000000-0000-4000-8000-000000000002";
    const token = "Q2xhdWRlU2hhcmVUb2tlbjAx";
    const open = async () => {
      fireEvent.click(await screen.findByRole("button", { name: "Open a share link…" }));
      fireEvent.input(await screen.findByLabelText("Share link"), { target: { value: token } });
      fireEvent.click(screen.getByRole("button", { name: "Open" }));
      return screen.findByRole("dialog", { name: "Room climate" });
    };
    const { api } = mountWith(<StorePage />, { shop: { share: { [token]: id } } });
    const item = vi.spyOn(api, "storeItem");
    const first = await open();
    expect(await within(first).findByText("Install this design on a panel to rate it.")).toBeTruthy();
    expect(within(first).queryByRole("radiogroup")).toBeNull();
    expect(item).toHaveBeenCalledWith(id, token);
    cleanup();
    // Installed from the link: On your panels has Details, and the sheet takes the rating.
    const pin = { item: id, version: "v", sha256: "a".repeat(64), file: "room.lumi.json", share: token, label: "1.0.0" };
    const base = mountWith(<StorePage />, { shop: { share: { [token]: id } } }).api;
    cleanup();
    const stars = vi.spyOn(base, "storeRate");
    mountWith(<StorePage />, { shop: { share: { [token]: id } }, api: {
      storeInstalled: async () => [pin],
      storeItem: async (i, sh) => { const d = await base.storeItem!(i, sh); return { ...d, item: { ...d.item, installed: pin } }; },
      storeRate: stars,
    } });
    fireEvent.click(await screen.findByRole("button", { name: "Details and rating…" }));
    const sheet = await screen.findByRole("dialog", { name: "Room climate" });
    fireEvent.click(await within(sheet).findByRole("radio", { name: "4 of 5 stars" }));
    fireEvent.click(within(sheet).getByRole("button", { name: "Save rating" }));
    await waitFor(() => expect(stars).toHaveBeenCalledWith(expect.objectContaining({ item: id, stars: 4 })));
  });
});

describe("the publish sheet", () => {
  const entry = { id: "e1", link: "l1", time: "2026-10-13T08:00:00Z", document: { lumilang: 1, id: "x", root: { type: "label", text: "{sensor.outdoor_temperature}" } }, state: {} };

  it("lists each check the store refused a link with, in the store's words, and says the draft is saved", async () => {
    const storePublish = vi.fn(async () => ({ item_id: "i", version_id: "v", seq: 3, created: false, submission: null,
      gate: { target: "unlisted" as const, failed: [
        { id: "manifest", status: "fail", what: "placeholders used but not declared: none; declared but not used: lamp", fix: "declare every {{placeholder}} …" },
        { id: "store-open", status: "fail", what: "the store is not open", fix: "keep it private for now" }] } }));
    mountWith(<PublishSheet entryId="e1" title="Climate" onClose={() => {}} />, { entries: [entry], api: { storePublish } });
    await screen.findByText("What leaves Home Assistant");
    fireEvent.click(screen.getByLabelText("Unlisted link"));
    fireEvent.click(screen.getByRole("button", { name: "Share" }));
    expect(await screen.findByText("Saved as a private draft (v3). The store's checks did not let it become “Unlisted link”:")).toBeTruthy();
    expect(screen.getByText(/declared but not used: lamp/)).toBeTruthy();
    expect(screen.getByText("What to do: keep it private for now")).toBeTruthy();
    expect(screen.queryByText("The store's checks refused it.")).toBeNull();
  });

  it("says a public listing needs a summary before Share, and lets Share through once there is one", async () => {
    const storePublish = vi.fn(async () => ({ item_id: "i", version_id: "v", seq: 1, created: true, submission: null }));
    mountWith(<PublishSheet entryId="e1" title="Climate" onClose={() => {}} />, { entries: [entry], api: { storePublish } });
    await screen.findByText("What leaves Home Assistant");
    const share = () => screen.getByRole("button", { name: "Share" }) as HTMLButtonElement;
    fireEvent.click(screen.getByLabelText("Public"));
    expect((await screen.findByRole("alert")).textContent).toMatch(/needs a summary/);
    expect(share().disabled).toBe(true);
    fireEvent.input(screen.getByLabelText("Summary"), { target: { value: "Room climate at a glance" } });
    await waitFor(() => expect(share().disabled).toBe(false));
    expect(screen.queryByText(/needs a summary/)).toBeNull();
    // Unlisted and private never needed one.
    fireEvent.input(screen.getByLabelText("Summary"), { target: { value: "" } });
    fireEvent.click(screen.getByLabelText("Unlisted link"));
    await waitFor(() => expect(share().disabled).toBe(false));
  });

  it("labels every port cell so the narrow layout can stack a port as a block", async () => {
    mountWith(<PublishSheet entryId="e1" title="Climate" onClose={() => {}} />, { entries: [entry] });
    await screen.findByText("What leaves Home Assistant");
    const cells = [...document.querySelectorAll(".publish-ports tbody tr:first-child td")].map((td) => td.getAttribute("data-label"));
    expect(cells).toEqual(["Now reads", "Port name", "Hint", "Required"]);
    expect(css).toMatch(/@media \(max-width: 600px\) \{\s*\.publish-ports thead/);
  });

  it("draws the target choices as radios of their own size, each named by its label", async () => {
    const style = document.createElement("style");
    style.textContent = css;
    document.head.append(style);
    try {
      mountWith(<PublishSheet entryId="e1" title="Climate" onClose={() => {}} />, { entries: [entry] });
      for (const name of ["Private draft", "Unlisted link", "Public"]) {
        const radio = (await screen.findByLabelText(name)) as HTMLInputElement;
        expect(radio.type).toBe("radio");
        const cs = getComputedStyle(radio);
        expect([cs.width, cs.height]).toEqual(["18px", "18px"]);
      }
      expect(getComputedStyle(screen.getByLabelText("Title")).height).toBe("40px");
    } finally { style.remove(); }
  });
});

describe("Home", () => {
  it("shows each update with its chip, which opens the update sheet on the panel it is on", async () => {
    const { ctx, api } = mountWith(<div />, { panels: [LAB, KITCHEN] });
    cleanup();
    render(<App.Provider value={ctx}><HomeUpdates panels={[LAB, KITCHEN]} /></App.Provider>);
    const region = await screen.findByRole("region", { name: "Store updates" });
    expect(within(region).getByText("Weather (e-paper): 1.2.0 is ready for weather-e-paper.lumi.json.")).toBeTruthy();
    const install = vi.spyOn(api, "storeInstall");
    fireEvent.click(within(region).getByRole("button", { name: "Update available: 1.2.0" }));
    await screen.findByRole("dialog", { name: "Update “Weather (e-paper)” to 1.2.0" });
    expect(panelSelect().value).toBe("p1");
    await waitFor(() => expect((screen.getByRole("button", { name: "Apply update" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "Apply update" }));
    await waitFor(() => expect(install).toHaveBeenCalledWith(expect.objectContaining({ panelId: "p1", mapping: expect.objectContaining({ weather: "weather.home" }) })));
    // The applied update leaves the list; its sheet stays and says where it is shown (store E2E run 2).
    await waitFor(() => expect(screen.queryByRole("region", { name: "Store updates" })).toBeNull());
    expect(screen.getByRole("dialog").textContent).toContain("Shown on Kitchen panel as weather-e-paper.lumi.json");
  });
});

describe("a design that names no ports, on a thermostat (HA-240)", () => {
  const legacy = (auto: string | null) => async () => ({
    source: "state_keys" as const,
    ports: [{ key: "state", direction: "in" as const, domain: "*", safety: false, candidates: [], auto }],
  });
  const openAdopt = async () => {
    await openItem("Room climate");
    fireEvent.click(screen.getByRole("button", { name: "Use on a panel…" }));
    await screen.findByRole("dialog", { name: "Use “Room climate” on a panel" });
  };

  it("says its number buttons may set the thermostat chosen", async () => {
    mountWith(<StorePage />, { panels: [VIRTUAL], api: { storePorts: legacy("climate.living") } as any });
    await openAdopt();
    expect(await screen.findByText(/may set the temperature of the thermostat you chose/)).toBeTruthy();
  });

  it("says nothing of it for another kind of entity", async () => {
    mountWith(<StorePage />, { panels: [VIRTUAL], api: { storePorts: legacy("sensor.outdoor_temperature") } as any });
    await openAdopt();
    await screen.findByText(/names no ports|Each is optional/);
    expect(screen.queryByText(/may set the temperature of the thermostat you chose/)).toBeNull();
  });
});
