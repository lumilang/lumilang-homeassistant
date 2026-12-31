/* HA-305: a tab that was open while LumiLang was updated keeps its old page; the new file says so. */
import { expect, it, vi } from "vitest";

it("asks for a reload where the page of an earlier version stands already, and only there", async () => {
  customElements.define("home-assistant", class extends HTMLElement { hass = { language: "de" }; });
  const home = document.body.appendChild(document.createElement("home-assistant")), said: any[] = [];
  home.addEventListener("hass-notification", (e) => said.push((e as CustomEvent).detail));
  await import("../src/main");
  expect(customElements.get("lumilang-displays")).toBeTruthy();
  expect(said).toEqual([]);
  vi.resetModules(); // the file under its new address
  await import("../src/main");
  expect(said).toMatchObject([{ message: "LumiLang wurde aktualisiert. Lade die Seite neu, um die neue Version zu nutzen.", duration: -1, action: { text: "Neu laden" } }]);
});
