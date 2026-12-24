import { cleanup, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";
import { DisplaysApp } from "../src/App";
import { ApiError } from "../src/api/types";
import { wsApi } from "../src/api/ws";
import { mockApi } from "../src/api/mock";
import { STRINGS, addCatalogue, pickLanguage, translator, type Key } from "../src/i18n";
import { format, parse } from "../src/i18n/icu";
import { CLOSE, OPEN, pseudo } from "../src/i18n/pseudo";
import { fakeHass } from "./fixtures";

afterEach(cleanup);

describe("the editor's catalogues (display-fleet's translation contract)", () => {
  it("every message parses as ICU, in every language", () => {
    for (const [lang, table] of Object.entries(STRINGS)) for (const [key, text] of Object.entries(table)) expect(() => parse(text!), `${lang} ${key}`).not.toThrow();
  });

  it("plurals take the language's categories, and # is the number in its format", () => {
    expect(translator("en")("home.waiting", { n: 1 })).toBe("A panel is waiting to be added.");
    expect(translator("en")("home.waiting", { n: 3 })).toBe("3 panels are waiting to be added.");
    expect(translator("de")("design.card.broken", { n: 1 })).toBe("1 Kachel braucht eine Korrektur");
    expect(translator("de")("design.card.broken", { n: 2 })).toBe("2 Kacheln brauchen eine Korrektur");
    expect(format("{n, plural, =0 {none} one {# item} other {# items}}", { n: 0 }, "en")).toBe("none");
    expect(format("{x, select, a {A} other {?}}", { x: "b" }, "en")).toBe("?");
    expect(format("{cm} cm", { cm: 6.1 }, "de")).toBe("6,1 cm");
    expect(format("It''s '{'literal'}' {n}", { n: 2 }, "en")).toBe("It's {literal} 2");
  });

  it("a key a language lacks falls back to English for that key, never to the key", () => {
    addCatalogue("xx", { "common.cancel": "Xcancel" });
    const t = translator("xx");
    expect(t("common.cancel")).toBe("Xcancel");
    expect(t("home.displays")).toBe(STRINGS.en["home.displays"]);
    expect(t("no.such.key" as Key)).toBe("");
  });

  it("HA's language picks the catalogue: exact, its base language, else English", () => {
    expect(pickLanguage("de-CH")).toBe("de");
    expect(pickLanguage("pt-BR")).toBe("en");
    expect(pickLanguage(undefined)).toBe("en");
  });

  it("the pseudo-locale keeps placeholders and plural branches, accents and lengthens the text", () => {
    const xa = pseudo(STRINGS.en as Record<string, string>);
    for (const [key, text] of Object.entries(xa)) expect(() => parse(text), key).not.toThrow();
    addCatalogue("en-XA", xa);
    const s = translator("en-XA")("home.waiting", { n: 3 });
    expect(s.startsWith(OPEN) && s.endsWith(CLOSE)).toBe(true);
    expect(s).toContain("3 ");
    expect(s).not.toMatch(/panels/);
    expect(s.length).toBeGreaterThan(translator("en")("home.waiting", { n: 3 }).length * 1.3);
  });

  it("an error the integration sends by key is shown in HA's language", async () => {
    const hass = fakeHass({
      callWS: async () => { throw { code: "not_found", message: "There is no design d1.", translation_key: "no_design", translation_domain: "lumilang", translation_placeholders: { design_id: "d1" } }; },
      loadBackendTranslation: async () => (key: string, vars: any) => (key === "component.lumilang.exceptions.no_design.message" ? `Es gibt kein Design ${vars.design_id}.` : ""),
    });
    const err = await wsApi(() => hass).getDesign("d1").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.message).toBe("Es gibt kein Design d1.");
    expect([err.key, err.placeholders]).toEqual(["no_design", { design_id: "d1" }]);
  });

  it("smoke: with HA in German the Displays page speaks German", async () => {
    const hass = { ...fakeHass(), locale: { language: "de" }, language: "de" };
    render(<DisplaysApp hass={hass} api={mockApi()} narrow={false} path="" navigate={() => {}} />);
    expect(await screen.findByText(STRINGS.de["home.empty.title"]!)).toBeTruthy();
    expect(screen.queryByText(STRINGS.en["home.empty.title"])).toBeNull();
  });
});
