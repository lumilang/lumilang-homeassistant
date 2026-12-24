import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/preact";
import { useState } from "preact/hooks";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DisplaysApp } from "../src/App";
import type { Api, CustomTheme, Design, Panel, ThemeMode } from "../src/api/types";
import { apply, themeFor } from "../src/compile/looks";
import { checkMessage, derive, randomTheme, toThemeMessage, TOKENS } from "../src/vendor/lumilang-theme/theme.js";
import { PIN, byMode, grade } from "../src/theme/custom";
import { fakeHass, nativeApi } from "./fixtures";

const BUNDLE = `file://${__dirname}/fake-bundle/panel.js`;

function Harness({ api, start = "/design/k1", lang = "en" }: { api: Api; start?: string; lang?: string }) {
  const [path, setPath] = useState(start);
  const [hass] = useState(() => fakeHass({ language: lang }));
  return <DisplaysApp hass={hass} api={api} narrow={false} path={path} navigate={(p) => setPath(p)} />;
}

const kitchen: Design = {
  id: "k1", name: "Kitchen", board: "dlc35010r", area_id: "kitchen", rev: 1,
  pages: [{ title: "Kitchen", tiles: [{ entity: "light.kitchen_ceiling" }, { entity: "switch.coffee" }] }], panels: [],
};
/** A variant as the editor saves it. */
const variant = (seed: string, direction: string, mode: ThemeMode, overrides: Record<string, string> = {}) => {
  const g = grade({ seed, direction, mode, overrides });
  return { seed, direction, overrides, message: g.message!, shown: g.tokens! };
};
const sunset = (over: Partial<CustomTheme> = {}): CustomTheme =>
  ({ id: "t0000beef", name: "Sunset", variants: { dark: variant("#5b8def", "lumen", "dark") }, pin: PIN, source: "editor", rev: 1, ...over });
const harbour: CustomTheme = {
  id: "y_harbour", name: "Harbour", source: "yaml", read_only: true, key: "k1", pin: null,
  variants: { light: { seed: "#03a9f4", direction: "lumen", overrides: {}, message: null } },
};
const panel = (over: Partial<Panel> = {}): Panel => ({ panel_id: "p1", name: "Hall panel", status: "online", board: "dlc35010r", design_id: "k1", ...over });
const themesOf = (api: Api) => new Promise<CustomTheme[]>((r) => { void api.subscribeThemes(r); });

/** A seeded uniform [0, 1), for Random. */
function rng(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const open = async (name = "Themes") => {
  // Themes is in the editor's ⋮ menu (More actions).
  fireEvent.click(await screen.findByRole("button", { name: /^(More actions|Weitere Aktionen)$/ }));
  fireEvent.click(await screen.findByRole("menuitem", { name }));
  return screen.findByRole("dialog", { name });
};
const field = (dlg: HTMLElement, label: string) => within(dlg).getByLabelText(label) as HTMLInputElement;
const setSeed = (dlg: HTMLElement, hex: string) => fireEvent.change(dlg.querySelector("#df-th-seed")!, { target: { value: hex } });
const button = (dlg: HTMLElement, name: string | RegExp) => within(dlg).getByRole("button", { name }) as HTMLButtonElement;
const saved = async (dlg: HTMLElement, name: string) => {
  await waitFor(() => expect(within(dlg).getByRole("button", { name: new RegExp(`^${name}`) }).getAttribute("aria-current")).toBe("true"));
};

beforeEach(() => {
  localStorage.clear();
  vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({ createImageData: (w: number, h: number) => ({ data: new Uint8ClampedArray(w * h * 4) }), putImageData() {} } as any);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("custom themes", () => {
  it("a new theme from one colour is saved derived, at the editor's pin, and can be renamed and duplicated", async () => {
    const api = nativeApi({ designs: [kitchen] });
    render(<Harness api={api} />);
    const dlg = await open();
    expect(within(dlg).getByText(/no themes of your own yet/)).toBeTruthy();
    fireEvent.input(field(dlg, "Name"), { target: { value: "Ocean" } });
    setSeed(dlg, "#0077BE");
    fireEvent.click(button(dlg, "Save theme"));
    await saved(dlg, "Ocean");
    const [made] = await themesOf(api);
    const d = { seed: "#0077be", direction: "hearth", mode: "dark" as const, overrides: {} };
    expect(made).toMatchObject({ name: "Ocean", pin: PIN, variants: { dark: { seed: "#0077be", message: toThemeMessage(d), shown: derive(d).tokens } } });
    expect(checkMessage(made.variants.dark!.message).refused).toEqual({});
    expect(within(dlg).queryByText("Unsaved theme changes")).toBeNull();
    fireEvent.input(field(dlg, "Name"), { target: { value: "Deep sea" } });
    fireEvent.click(button(dlg, "Save theme"));
    await waitFor(async () => expect((await themesOf(api))[0].name).toBe("Deep sea"));
    fireEvent.click(button(dlg, "More actions for Deep sea"));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Duplicate" }));
    await waitFor(async () => expect((await themesOf(api)).map((x) => x.name)).toEqual(["Deep sea", "Deep sea copy"]));
  });

  it("Random makes a theme that always derives, and a light and dark pair from one colour", async () => {
    const r = rng(7), again = rng(7);
    vi.spyOn(Math, "random").mockImplementation(r);
    const api = nativeApi({ designs: [kitchen], themes: [sunset()] });
    render(<Harness api={api} />);
    const dlg = await open();
    fireEvent.click(button(dlg, "Light and dark"));
    expect(within(dlg).getByRole("tab", { name: "Dark variant" }).getAttribute("aria-selected")).toBe("true");
    fireEvent.click(button(dlg, /^Random$/));
    const want = randomTheme({ rng: again, mode: "dark" });
    expect(field(dlg, "Style").value).toBe(want.direction);
    fireEvent.click(within(dlg).getByRole("tab", { name: "Light variant" }));
    expect((dlg.querySelector("#df-th-seed") as HTMLInputElement).value).toBe(want.seed);
    fireEvent.click(button(dlg, "Save theme"));
    await waitFor(async () => expect(Object.keys((await themesOf(api))[0].variants).sort()).toEqual(["dark", "light"]));
    const [pair] = await themesOf(api);
    expect(pair.variants.light!.message).toEqual(toThemeMessage({ ...want, mode: "light" }));
    expect(pair.variants.dark!.message).toEqual(toThemeMessage({ ...want, mode: "dark" }));
  });

  it("a colour the floors refuse says which, against what, and what the panel shows instead", async () => {
    const api = nativeApi({ designs: [kitchen], themes: [sunset()] });
    render(<Harness api={api} />);
    const dlg = await open();
    fireEvent.change(field(dlg, "Change Secondary text"), { target: { value: "#444444" } });
    const warn = await within(dlg).findByText(/Your Secondary text #444444 is too hard to read on Background/);
    const shown = derive({ seed: "#5b8def", direction: "lumen", mode: "dark", overrides: { muted: "#444444" } }).walked.muted[1];
    expect(warn.textContent).toContain(`so the panel shows ${shown} instead`);
    fireEvent.click(button(dlg, "Save theme"));
    await waitFor(async () => expect((await themesOf(api))[0].variants.dark!.message!.colors!.muted).toBe(shown));
  });

  it("a colour no theme can be made from says why in plain words, and can't be saved or used", async () => {
    const api = nativeApi({ designs: [kitchen], themes: [sunset()] });
    render(<Harness api={api} />);
    const dlg = await open();
    fireEvent.change(field(dlg, "Style"), { target: { value: "signal" } });
    fireEvent.click(button(dlg, "Light"));
    setSeed(dlg, "#00ee66");
    const alert = await within(dlg).findByRole("alert");
    expect(alert.textContent).toBe("This colour can't make a readable theme in this style and brightness: no colour for Text on accent area reads on Accent area. Try another colour, style or brightness, or press Random.");
    expect(button(dlg, "Save theme").disabled).toBe(true);
    expect(button(dlg, "Use for this design").disabled).toBe(true);
    fireEvent.click(button(dlg, /^Random$/));
    expect(within(dlg).queryByRole("alert")).toBeNull();
  });

  it("at night the preview shows the panel's own night colours, and the message carries none", async () => {
    const { sent } = await import(/* @vite-ignore */ BUNDLE);
    const api = nativeApi({ designs: [kitchen], themes: [sunset()] });
    render(<Harness api={api} />);
    const dlg = await open();
    fireEvent.change(field(dlg, "Change Background"), { target: { value: "#ff0000" } });
    fireEvent.click(button(dlg, "Night"));
    expect(await within(dlg).findByText(/Your design at night/)).toBeTruthy();
    const night = derive({ seed: "#5b8def", direction: "lumen", mode: "night" }).tokens!;
    const bg = dlg.querySelector('.th-tok[data-token="bg"] code')!.textContent;
    expect(bg).toBe(night.bg); // the panel's night ground, not the red the theme gives by day
    const themes = () => sent.filter(([l]: [string]) => l === "lumilang/theme").map(([, x]: [string, string]) => x);
    await waitFor(() => expect(themes().at(-1)).toBe(JSON.stringify({ seed: "#5b8def", mode: "night" })), { timeout: 10000 });
  });

  it("Use for this design makes the design wear it; a worn theme isn't deleted", async () => {
    const api = nativeApi({ designs: [kitchen], themes: [sunset()] });
    render(<Harness api={api} />);
    const dlg = await open();
    fireEvent.click(button(dlg, "Use for this design"));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Themes" })).toBeNull());
    expect((await screen.findByLabelText("Theme") as HTMLSelectElement).value).toBe("custom:t0000beef");
    fireEvent.click(screen.getByRole("button", { name: /^Save/ }));
    await waitFor(async () => expect((await api.getDesign("k1")).theme).toBe("custom:t0000beef"));
    const again = await open();
    fireEvent.click(button(again, "More actions for Sunset"));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Delete" }));
    fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
    expect(await screen.findByText("“Sunset” can't be deleted while designs wear it: Kitchen.")).toBeTruthy();
  });

  it("a YAML theme is read-only, and Duplicate opens a copy to change and save", async () => {
    const api = nativeApi({ designs: [kitchen], themes: [harbour] });
    render(<Harness api={api} />);
    const dlg = await open();
    expect(within(dlg).getByText("From YAML")).toBeTruthy();
    expect(within(dlg).getByText(/defined in Home Assistant's configuration.yaml/)).toBeTruthy();
    const fields = () => dlg.querySelector("fieldset.th-fields") as HTMLFieldSetElement;
    expect(fields().disabled).toBe(true);
    expect(within(dlg).queryByRole("button", { name: "Save theme" })).toBeNull();
    fireEvent.click(button(dlg, "Duplicate to change it"));
    await waitFor(() => expect(field(dlg, "Name").value).toBe("Harbour copy"));
    expect(fields().disabled).toBe(false);
    fireEvent.click(button(dlg, "Save theme"));
    await waitFor(async () => expect((await themesOf(api)).map((x) => x.name)).toContain("Harbour copy"));
    const copy = (await themesOf(api)).find((x) => x.name === "Harbour copy")!;
    expect(copy.variants.light!.message).toEqual(toThemeMessage({ seed: "#03a9f4", direction: "lumen", mode: "light" }));
  });

  it("a panel that names its own colours gets those: its own token a plain colour, a token it lacks left out", async () => {
    const own = [...TOKENS.filter((x) => x !== "grass"), "glow"];
    const api = nativeApi({ designs: [kitchen], themes: [sunset()], panels: [panel({ theme_tokens: own })] });
    render(<Harness api={api} />);
    const dlg = await open();
    expect(field(dlg, "Colours of").value).toBe("p1"); // the panel showing the design
    expect(within(dlg).queryByText("Plants")).toBeNull();
    const glow = dlg.querySelector('.th-tok[data-token="glow"]')!;
    expect(glow.textContent).toContain("pick one to send it");
    fireEvent.change(field(dlg, "Change glow"), { target: { value: "#ffcc00" } });
    expect(dlg.querySelector('.th-tok[data-token="glow"]')!.textContent).toContain("without a contrast check");
    fireEvent.click(button(dlg, "Save theme"));
    await waitFor(async () => expect((await themesOf(api))[0].variants.dark!.message!.colors!.glow).toBe("#ffcc00"));
    fireEvent.change(field(dlg, "Colours of"), { target: { value: "" } });
    expect(within(dlg).getByText("Plants")).toBeTruthy();
    expect(dlg.querySelector('.th-tok[data-token="glow"]')).toBeNull();
  });

  it("a theme derived with an older lumilang-theme is derived again on load and says so; a YAML one is derived", async () => {
    const old = sunset({ pin: "0".repeat(40), variants: { dark: { ...variant("#5b8def", "lumen", "dark"), shown: {} } } });
    const api = nativeApi({ designs: [kitchen], themes: [old, harbour] });
    const update = vi.spyOn(api, "updateTheme"), derived = vi.spyOn(api, "deriveTheme");
    render(<Harness api={api} />);
    await waitFor(() => expect(update).toHaveBeenCalledWith("t0000beef", expect.objectContaining({ pin: PIN }), true));
    expect(derived).toHaveBeenCalledWith("y_harbour", "k1", PIN, { light: expect.objectContaining({ message: toThemeMessage({ seed: "#03a9f4", direction: "lumen", mode: "light" }) }) });
    const dlg = await open();
    expect(within(dlg).getAllByText("Updated for the new colour library").length).toBeGreaterThan(0);
  });

  it("the preview is the design's glass on the panel's renderer, sent the theme as the colours change", async () => {
    const { sent } = await import(/* @vite-ignore */ BUNDLE);
    const api = nativeApi({ designs: [kitchen], themes: [sunset()] });
    const compile = vi.spyOn(api, "compile");
    render(<Harness api={api} />);
    const dlg = await open();
    const themes = () => sent.filter(([l]: [string]) => l === "lumilang/theme").map(([, x]: [string, string]) => x);
    await waitFor(() => expect(themes()).toContain(JSON.stringify(sunset().variants.dark!.message)), { timeout: 10000 });
    expect(compile).toHaveBeenCalledWith(expect.objectContaining({ id: "k1", theme: "panel" }), "dlc35010r", { page: 0, preview: true });
    setSeed(dlg, "#aa3366");
    const want = toThemeMessage({ seed: "#aa3366", direction: "lumen", mode: "dark", overrides: {} });
    await waitFor(() => expect(themes().at(-1)).toBe(JSON.stringify(want)));
    fireEvent.change(field(dlg, "Style"), { target: { value: "signal" } });
    fireEvent.click(button(dlg, "Light"));
    setSeed(dlg, "#00ee66");
    await act(async () => { await new Promise((r) => setTimeout(r, 50)); });
    expect(themes().at(-1)).not.toContain("#00ee66");
  });

  it("the editor's message is lumilang-theme's toThemeMessage, in every mode, with or without changed colours", () => {
    const r = rng(3);
    for (let i = 0; i < 24; i++) {
      const mode = (["dark", "light", "night"] as const)[i % 3];
      const overrides: Record<string, string> = i % 2 ? { muted: "#444444" } : {};
      const d = { ...randomTheme({ rng: r, mode }), mode, overrides };
      const g = grade(d);
      if (g.message) expect(g.message).toEqual(toThemeMessage(d));
      else expect(() => toThemeMessage(d)).toThrow(RangeError);
    }
    // A panel's own token goes as given, beside lumilang-theme's.
    expect(grade({ seed: "#c9743a", direction: "hearth", mode: "dark", overrides: { glow: "#ffcc00" } }).message!.colors!.glow).toBe("#ffcc00");
  });

  it("the browser's compiler wears a custom look as the integration does: a pair by the glass, else the sun", () => {
    const pair = sunset({ variants: { dark: variant("#5b8def", "lumen", "dark"), light: variant("#5b8def", "lumen", "light") } });
    const themes = { themes: {}, default: null, default_dark: null, custom: byMode([pair]) };
    const shown = (m: "dark" | "light") => ({ ...pair.variants[m]!.message, colors: pair.variants[m]!.shown });
    expect(themeFor(themes, "custom:t0000beef")).toEqual(shown("dark"));
    expect(themeFor(themes, "custom:t0000beef", "light")).toEqual(shown("light"));
    expect(themeFor(themes, "custom:t0000beef", null, "light")).toEqual(shown("light"));
    expect(themeFor(themes, "custom:t0000dead")).toBeNull();
    const msg = shown("dark");
    const doc = { classes: { tone_light: { "background-color": "light_tint" }, tile: { "background-color": "surface-1" } } };
    expect(apply(JSON.parse(JSON.stringify(doc)), "custom:t0000beef", msg).classes).toEqual({
      tone_light: { "background-color": msg.colors!["surface-3"] }, tile: { "background-color": msg.colors!["surface-1"] },
    });
  });

  it("German says it all in German", async () => {
    render(<Harness api={nativeApi({ designs: [kitchen], themes: [sunset()] })} lang="de" />);
    const dlg = await open("Farbschemata");
    expect(button(dlg, /^Zufall$/)).toBeTruthy();
    expect(button(dlg, "Hell und dunkel")).toBeTruthy();
    expect(within(dlg).getByText("Hintergrund")).toBeTruthy();
  });
});
