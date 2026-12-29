// @vitest-environment node
/* What a list row calls an entity (src/model/rowNames.ts, HA-211): its own name where the whole one is long or its device
 * has other rows, the device beside the state; two rows that would read alike keep their full names. */
import { describe, expect, it } from "vitest";
import { nameParts, rowTitles } from "../src/model/rowNames";

const hass = {
  entities: { "sensor.nozzle": { entity_id: "sensor.nozzle", device_id: "p" }, "sensor.bed": { entity_id: "sensor.bed", device_id: "p" }, "sensor.oven_bed": { entity_id: "sensor.oven_bed", device_id: "o" }, "light.lone": { entity_id: "light.lone", device_id: "l" }, "light.free": { entity_id: "light.free" } },
  devices: { p: { id: "p", name: "Workshop printer" }, o: { id: "o", name: "Oven", name_by_user: "Cellar oven" }, l: { id: "l", name: "Hall" } },
} as any;
const row = (entityId: string, name: string) => ({ entityId, name, ...nameParts(hass, entityId, name) });

describe("a list row's name", () => {
  it("splits a friendly name into the device's name, as a person named it, and the entity's own", () => {
    expect(nameParts(hass, "sensor.oven_bed", "Cellar oven Bed temperature")).toEqual({ deviceId: "o", device: "Cellar oven", own: "Bed temperature" });
    expect(nameParts(hass, "sensor.oven_bed", "Oven Bed temperature").own).toBeNull(); // not the device's name now
    expect(nameParts(hass, "light.free", "Lamp")).toEqual({ deviceId: null, device: null, own: null });
  });

  it("is the entity's own where its device has other rows, with the device beside the state", () => {
    const t = rowTitles([row("sensor.nozzle", "Workshop printer Nozzle"), row("sensor.bed", "Workshop printer Bed"), row("light.lone", "Hall Lamp")]);
    expect(t.get("sensor.nozzle")).toEqual({ title: "Nozzle", device: "Workshop printer" });
    expect(t.get("light.lone")).toEqual({ title: "Hall Lamp", device: null }); // short, alone: as it was
  });

  it("is the entity's own where the whole name is longer than a line, and the whole one where two would read alike", () => {
    const long = rowTitles([row("light.lone", "Hall Lamp with a very long name")]);
    expect(long.get("light.lone")).toEqual({ title: "Lamp with a very long name", device: "Hall" });
    const alike = rowTitles([row("sensor.bed", "Workshop printer Bed temperature"), row("sensor.oven_bed", "Cellar oven Bed temperature"), row("sensor.nozzle", "Workshop printer Nozzle temperature")]);
    expect(alike.get("sensor.bed")!.title).toBe("Workshop printer Bed temperature");
    expect(alike.get("sensor.oven_bed")!.title).toBe("Cellar oven Bed temperature");
    expect(alike.get("sensor.nozzle")!.title).toBe("Nozzle temperature");
  });
});
