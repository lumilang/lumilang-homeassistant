/* HA-300: a design goes on a dashboard from its own menu, and nothing else on that dashboard changes. */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/preact";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fileCard as cardFile } from "../../custom_components/lumilang/frontend/card.js";
import { DisplaysApp } from "../src/App";
import { fakeHass, nativeApi } from "./fixtures";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

/** Home Assistant with these dashboards; what it was told to save and to make. */
async function open(configs: Record<string, any>, opts: { yaml?: string[]; refuse?: boolean } = {}) {
  const saved: any[] = [], made: any[] = [];
  const callWS = async (m: any) => {
    if (m.type === "lovelace/dashboards/list") return Object.keys(configs).filter((k) => k !== "overview").map((url_path) => ({ url_path, title: url_path.replace("my-", ""), mode: opts.yaml?.includes(url_path) ? "yaml" : "storage" }));
    if (m.type === "lovelace/config") { if (!configs[m.url_path ?? "overview"]) throw { code: "config_not_found", message: "No config found." }; return structuredClone(configs[m.url_path ?? "overview"]); }
    if (m.type === "lovelace/config/save") { if (opts.refuse) throw { code: "error", message: "Not supported" }; saved.push(m); return null; }
    if (m.type === "lovelace/dashboards/create") { made.push(m); return m; }
    throw { code: "unknown_command", message: "Unknown command." };
  };
  const api = nativeApi({});
  const design = await api.createDesign({ name: "Evening", board: "dlc35010r", area_id: null } as any);
  render(<DisplaysApp hass={fakeHass({ callWS } as any)} api={api} narrow={false} path="" navigate={() => {}} />);
  fireEvent.click(await screen.findByRole("button", { name: "More actions for Evening" }));
  fireEvent.click(await screen.findByRole("menuitem", { name: "Add to a dashboard…" }));
  const list = await screen.findByLabelText("Dashboard") as HTMLSelectElement;
  return { saved, made, list, card: { type: "custom:lumilang-card", screen: design.id }, options: [...list.options].map((o) => o.textContent), add: () => fireEvent.click(screen.getByRole("button", { name: "Add" })) };
}

describe("a design is added to a dashboard from its menu (HA-300)", () => {
  it("adds one card to the view that was chosen and leaves the rest as it was", async () => {
    const home = { title: "Mine", views: [{ title: "Down", cards: [{ type: "tile" }] }, { title: "Up", type: "sections", path: "up", max_columns: 3, sections: [{ type: "grid", cards: [{ type: "clock" }] }] }] };
    const { saved, list, card, options, add } = await open({ "my-home": home });
    expect(options).toEqual(["home – Down", "home – Up", "New dashboard"]);
    fireEvent.change(list, { target: { value: "1" } });
    add();
    expect((await screen.findByRole("status")).textContent).toContain("home");
    expect(saved).toEqual([{ type: "lovelace/config/save", url_path: "my-home", config: { ...home, views: [home.views[0], { ...home.views[1], sections: [{ type: "grid", cards: [{ type: "clock" }, card] }] }] } }]);
    expect(screen.getByRole("link", { name: "Open dashboard" }).getAttribute("href")).toBe("/my-home/up");
  });

  it("makes a dashboard where the home has none of its own, under an address that is free", async () => {
    const { saved, made, card, options, add } = await open({ "dashboard-lumilang": null });
    expect(options).toEqual(["New dashboard"]);
    add();
    await screen.findByRole("status");
    expect(made).toMatchObject([{ url_path: "dashboard-lumilang-2", title: "Evening", require_admin: false }]);
    expect(saved[0]).toMatchObject({ url_path: "dashboard-lumilang-2", config: { views: [{ sections: [{ cards: [card] }] }] } });
  });

  it("a second try after a failed save goes on in the dashboard that was made", async () => {
    const opts = { refuse: true };
    const { saved, made, card, add } = await open({}, opts);
    add();
    await screen.findByRole("alert");
    opts.refuse = false;
    add();
    await screen.findByRole("status");
    expect(made).toHaveLength(1);
    expect(saved).toMatchObject([{ url_path: made[0].url_path, config: { views: [{ sections: [{ cards: [card] }] }] } }]);
  });

  it("offers Home Assistant's own Overview once the person edited it, listed or not", async () => {
    const { saved, options, add } = await open({ overview: { views: [{ title: "Home", cards: [] }] } });
    expect(options).toEqual(["Overview – Home", "New dashboard"]);
    add();
    await screen.findByRole("status");
    expect(saved[0].url_path).toBe(null);
    expect(screen.getByRole("link", { name: "Open dashboard" }).getAttribute("href")).toBe("/lovelace/0");
    cleanup();
    expect((await open({ lovelace: { views: [{ title: "Home" }] } })).options).toEqual(["lovelace – Home", "New dashboard"]);
  });

  it("offers no view that Home Assistant fills itself, that one card fills, or that is written in YAML", async () => {
    const { options } = await open({
      "my-own": { strategy: { type: "original-states" } }, "my-yaml": { views: [{ title: "Y" }] },
      "my-home": { views: [{ title: "S", strategy: {} }, { title: "P", type: "panel", cards: [{}] }, {}] },
    }, { yaml: ["my-yaml"] });
    expect(options).toEqual(["home – View 3", "New dashboard"]);
  });

  it("writes nothing over a dashboard whose view is another one by now", async () => {
    const configs: any = { "my-home": { views: [{ title: "Down", cards: [] }] } };
    const { saved, add } = await open(configs);
    configs["my-home"] = { views: [{ title: "New first", cards: [] }, { title: "Down", cards: [] }] };
    add();
    expect((await screen.findByRole("alert")).textContent).toContain("changed in the meantime");
    expect(saved).toEqual([]);
  });

  it("shows the steps and the card's YAML when Home Assistant refuses", async () => {
    const { card, add } = await open({ "my-home": { views: [{ title: "Down" }] } }, { refuse: true });
    add();
    await screen.findByRole("alert");
    await waitFor(() => expect(document.querySelector("details")!.open).toBe(true));
    expect(document.querySelector("pre")!.textContent).toBe(`type: custom:lumilang-card\nscreen: ${card.screen}`);
  });

  it("a screen kept from an AI goes there too, in its own colours and its own shape", async () => {
    const saved: any[] = [];
    const callWS = async (m: any) => {
      if (m.type === "lovelace/dashboards/list") return [{ url_path: "my-home", title: "home" }];
      if (m.type === "lovelace/config") return { views: [{ title: "Down", cards: [] }] };
      if (m.type === "lovelace/config/save") { saved.push(m); return null; }
      throw { code: "unknown_command", message: "Unknown command." };
    };
    const api = Object.assign(nativeApi({}), { listScreens: async () => [{ file: "wall.lumi.json", origin: "assistant", board: "dlc35010r", glass: { w: 480, h: 320 } }] });
    render(<DisplaysApp hass={fakeHass({ callWS } as any)} api={api as any} narrow={false} path="" navigate={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "More actions for wall" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Add to a dashboard…" }));
    expect((await screen.findByText(/^type: custom:lumilang-card/)).textContent).toBe("type: custom:lumilang-card\nfile: wall.lumi.json\ncolours: own\ngrid_options:\n  columns: 12\n  rows: 5");
    await screen.findByLabelText("Dashboard");
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await screen.findByRole("status");
    expect(saved[0].config.views[0].cards).toEqual([{ type: "custom:lumilang-card", file: "wall.lumi.json", colours: "own", grid_options: { columns: 12, rows: 5 } }]);
  });

  it("one made for a wide panel takes the section's full width, and a wide section of a new dashboard", async () => {
    const saved: any[] = [];
    const callWS = async (m: any) => {
      if (m.type === "lovelace/dashboards/list") return [];
      if (m.type === "lovelace/dashboards/create") return m;
      if (m.type === "lovelace/config/save") { saved.push(m); return null; }
      throw { code: "config_not_found", message: "No config found." };
    };
    const api = Object.assign(nativeApi({}), { listScreens: async () => [{ file: "wall.lumi.json", origin: "assistant", board: null, glass: { w: 1280, h: 720 } }] });
    render(<DisplaysApp hass={fakeHass({ callWS } as any)} api={api as any} narrow={false} path="" navigate={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "More actions for wall" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Add to a dashboard…" }));
    await screen.findByLabelText("Dashboard");
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await screen.findByRole("status");
    const card = { type: "custom:lumilang-card", file: "wall.lumi.json", colours: "own", grid_options: { columns: "full", rows: "auto" } };
    expect(saved[0].config.views[0].sections).toEqual([{ type: "grid", column_span: 3, cards: [card] }]);
    expect({ type: "custom:lumilang-card", ...cardFile({ file: "wall.lumi.json", glass: { w: 1280, h: 720 } }) }).toEqual(card); // the card's own list says the same
    expect(cardFile({ file: "small.lumi.json", glass: { w: 480, h: 480 } }).grid_options).toEqual({ columns: 12, rows: 8 });
  });
});
