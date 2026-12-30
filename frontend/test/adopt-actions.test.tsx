/* What a stranger's buttons do is read before anything is made (HA-76): in names, with what nobody chose said in words. */
import { cleanup, screen } from "@testing-library/preact";
import { afterEach, expect, it } from "vitest";
import { FALLBACK_BOARDS } from "../src/model/boards";
import { AdoptSheet } from "../src/store/AdoptSheet";
import { KITCHEN, mountWith } from "./storeHelpers";

afterEach(cleanup);

it("names the device a tile stands for, not its slot, and says when an action reaches every device", async () => {
  const slot = (key: string, name_hint: string, auto: string | null) => ({ key, name_hint, auto, direction: "out", domain: "sensor", required: false, safety: false, candidates: [], sample: null });
  const act = (tile: string, reaches: string[] = [], slots: string[] = []) => ({ tile, on: "tap", call: "lock.unlock", slots, reaches, data: "" });
  const ports: any = { source: "design", ports: [slot("sensor_1", "Humidity", "sensor.living_humidity"), slot("sensor_2", "Temperature", null)], actions: [act("{{sensor_1}}", ["all"]), act("{{sensor_2}}", [], ["sensor_2"])] };
  mountWith(<AdoptSheet item={{ id: "i", version: "v", title: "Hall", summary: "", boards: [], tags: [], licensed: true } as any} mode="adopt" panels={[KITCHEN]} board={Object.values(FALLBACK_BOARDS)[0] as any} onClose={() => {}} onDone={() => {}} />, { api: { storePorts: async () => ports } as any });
  await screen.findByText("What its buttons do");
  const rows = [...document.querySelectorAll(".adopt-actions li")].map((x) => x.textContent);
  expect(rows).toEqual(["Living room humidity lock.unlock all devices of that kind", "Temperature lock.unlock Temperature"]);
});
