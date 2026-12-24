import { afterEach, describe, expect, it, vi } from "vitest";
import { leave } from "../src/context";
import { DisplaysPanel } from "../src/main";
import { screenFor } from "../src/route";
import { fakeHass } from "./fixtures";

describe("what /lumilang shows (route.ts)", () => {
  it("keeps ?panel= and ?mirror= as contracts", () => {
    expect(screenFor("?panel=v12345678", true)).toEqual({ kind: "panel" });
    expect(screenFor("?mirror=disp-b2", true)).toEqual({ kind: "mirror", id: "disp-b2" });
  });
  it("gives a kiosk's non-admin user the virtual panel it always had, an admin the Displays home", () => {
    expect(screenFor("", false)).toEqual({ kind: "panel" });
    expect(screenFor("", true)).toEqual({ kind: "app" });
    expect(screenFor("?device", true)).toEqual({ kind: "panel" });
  });
});

describe("the Displays element", () => {
  afterEach(() => {
    document.body.innerHTML = "";
    leave.guard = null;
    history.replaceState(null, "", "/");
  });

  it("sets up lumilang.js's elements only once they are defined", async () => {
    customElements.define("df-test-panel", DisplaysPanel);
    history.replaceState(null, "", "/lumilang?mirror=disp-b2");
    const el = document.createElement("df-test-panel") as DisplaysPanel;
    document.body.append(el);
    el.hass = fakeHass() as any;
    await new Promise((r) => setTimeout(r, 40));
    const card = el.shadowRoot!.querySelector("lumilang-card") as any;
    expect(card).toBeTruthy();
    expect(card.hass).toBeUndefined();
    const setConfig = vi.fn();
    customElements.define("lumilang-card", class extends HTMLElement { setConfig = setConfig; });
    await new Promise((r) => setTimeout(r, 0));
    expect(setConfig).toHaveBeenCalledWith({ mirror: "disp-b2", page: true });
    expect((el.shadowRoot!.querySelector("lumilang-card") as any).hass).toBeTruthy();
  });

  it("wears HA's light or dark mode, and follows a switch without a reload", async () => {
    customElements.define("df-test-panel-mode", class extends DisplaysPanel {});
    history.replaceState(null, "", "/lumilang");
    const el = document.createElement("df-test-panel-mode") as DisplaysPanel;
    document.body.append(el);
    const css = el.shadowRoot!.querySelector("style")!.textContent!;
    expect(css).toContain(':host([mode="dark"]) { color-scheme: dark; }');
    expect(css).toContain(':host([mode="light"]) { color-scheme: light; }');
    el.hass = fakeHass({ themes: { darkMode: true } }) as any;
    expect(el.getAttribute("mode")).toBe("dark");
    el.hass = fakeHass({ themes: { darkMode: false } }) as any;
    expect(el.getAttribute("mode")).toBe("light");
    el.hass = fakeHass() as any;
    expect(el.hasAttribute("mode")).toBe(false);
  });

  it("browser Back with unsaved changes returns to the editor and asks", async () => {
    customElements.define("df-test-panel-2", class extends DisplaysPanel {});
    history.replaceState(null, "", "/lumilang/design/k1");
    const el = document.createElement("df-test-panel-2") as DisplaysPanel;
    document.body.append(el);
    el.hass = fakeHass() as any;
    await new Promise((r) => setTimeout(r, 60));
    const ask = vi.fn().mockResolvedValue(false);
    leave.guard = ask;
    history.pushState(null, "", "/lumilang");
    window.dispatchEvent(new PopStateEvent("popstate"));
    await new Promise((r) => setTimeout(r, 0));
    expect(ask).toHaveBeenCalled();
    expect(location.pathname).toBe("/lumilang/design/k1");
  });
});
