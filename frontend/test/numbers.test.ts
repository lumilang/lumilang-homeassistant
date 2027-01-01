import { describe, expect, it } from "vitest";
import { make } from "../src/model/kinds";

/** The editor's own tile, before Home Assistant answers, writes numbers as the panel does (tests/test_decimal_mark.py). @req HA-310 */
const hass = (own: string) => ({
  states: {
    "sensor.t": { entity_id: "sensor.t", state: "21.46", attributes: { unit_of_measurement: "°C", friendly_name: "T" } },
    "sensor.h": { entity_id: "sensor.h", state: "60", attributes: { unit_of_measurement: "%", friendly_name: "H" } },
    "light.a": { entity_id: "light.a", state: "on", attributes: { supported_color_modes: ["brightness"], brightness: 153, friendly_name: "A" } },
    "climate.c": { entity_id: "climate.c", state: "heat", attributes: { temperature: 21.5, current_temperature: 20.5, target_temp_step: 0.5, min_temp: 7, max_temp: 30, hvac_modes: ["heat", "off"], supported_features: 1, friendly_name: "C" } },
  },
  entities: { "sensor.t": { entity_id: "sensor.t", display_precision: 1 } },
  formatEntityState: (s: { state: string }) => own + s.state, // the person's own format, which is no panel's
}) as never;
const shown = (entity: string, kind: string, texts: Record<string, string>, own: string) => {
  const m = make({ entity, size: "2x1" } as never, "t0", "2x1", kind, hass(own), "mdi:x", "X", texts, false)!;
  return { ...m.state, node: JSON.stringify(m.node) } as Record<string, unknown>;
};

describe("numbers in the house's language", () => {
  for (const [language, texts, mark, percent] of [["German", { decimal: ",", percent: "{n} %" }, ",", "60 %"], ["English", { decimal: ".", percent: "{n}%" }, ".", "60%"]] as const)
    it(language, () => {
      expect(shown("sensor.t", "sensor", texts, "#")).toMatchObject({ "t0.num": `21${mark}5`, "t0.unit": "°C" });
      expect(shown("sensor.h", "sensor", texts, "#")).toMatchObject({ "t0.num": percent, "t0.unit": "" });
      expect(shown("light.a", "light", texts, "").node).toContain(texts.percent.replace("{n}", "{round(t0.lvl / 2.55)}"));
      expect(shown("climate.c", "climate", texts, "#")).toMatchObject({ "t0.cur": `20${mark}5` });
    });
});
